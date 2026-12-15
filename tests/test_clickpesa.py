"""Unit tests for the ClickPesa wire format (no network calls)."""
import hashlib
import hmac
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from flask import Flask

from payments.clickpesa import (
    ClickPesaProvider,
    _token_cache,
    normalize_webhook,
    payload_checksum,
)
from utils import webhook_signature


class FakeResponse:
    def __init__(self, status_code=200, json_data=None):
        self.status_code = status_code
        self._json = json_data
        self.content = b"" if json_data is None else json.dumps(json_data).encode()

    def json(self):
        if self._json is None:
            raise ValueError("no json")
        return self._json


class ClickPesaProviderTests(unittest.TestCase):
    def setUp(self):
        self.secret = "test-checksum-secret"
        self.app = Flask(__name__)
        self.app.config.update(
            CLICKPESA_BASE_URL="https://api.clickpesa.com",
            CLICKPESA_CLIENT_ID="client-123",
            CLICKPESA_API_KEY="api-key-xyz",
            CLICKPESA_CHECKSUM_SECRET=self.secret,
            CLICKPESA_CHECKSUM_HEADER="X-ClickPesa-Checksum",
            CLICKPESA_CURRENCY="TZS",
            CLICKPESA_NETWORKS="M-Pesa,Mixx by Yas,Airtel Money,HaloPesa",
            CLICKPESA_STATUS_PATH="/third-parties/payments/{reference}",
        )
        self.ctx = self.app.app_context()
        self.ctx.push()
        _token_cache.clear()
        self.provider = ClickPesaProvider()

    def tearDown(self):
        _token_cache.clear()
        self.ctx.pop()

    def test_checksum_is_canonical_and_excludes_checksum_fields(self):
        payload = {
            "reference": "TX123",
            "amount": 100,
            "currency": "USD",
            "customer": {"phone": "+255123456789", "name": "John Doe"},
            "exchange": {"toCurrency": "TZS", "fromCurrency": "TZS", "rate": "1"},
        }
        canonical = (
            '{"amount":100,"currency":"USD","customer":'
            '{"name":"John Doe","phone":"+255123456789"},"exchange":'
            '{"fromCurrency":"TZS","rate":"1","toCurrency":"TZS"},'
            '"reference":"TX123"}'
        )
        expected = hmac.new(
            self.secret.encode(), canonical.encode(), hashlib.sha256
        ).hexdigest()
        self.assertEqual(payload_checksum(self.secret, payload), expected)
        with_checksum = dict(
            payload, checksum="anything", checksumMethod="canonical"
        )
        self.assertEqual(payload_checksum(self.secret, with_checksum), expected)

    def test_token_uses_headers_and_normalises_bearer_prefix(self):
        calls = []

        def fake_post(url, **kwargs):
            calls.append((url, kwargs))
            return FakeResponse(json_data={"success": True, "token": "Bearer jwt.abc"})

        with patch("payments.clickpesa.requests.post", side_effect=fake_post):
            self.assertEqual(self.provider._token(), "jwt.abc")
            # Cached on the second call.
            self.assertEqual(self.provider._token(), "jwt.abc")

        self.assertEqual(len(calls), 1)
        url, kwargs = calls[0]
        self.assertEqual(url, "https://api.clickpesa.com/third-parties/generate-token")
        self.assertEqual(kwargs["headers"]["client-id"], "client-123")
        self.assertEqual(kwargs["headers"]["api-key"], "api-key-xyz")
        self.assertNotIn("json", kwargs)

    def test_push_payload_matches_current_clickpesa_api(self):
        payment = SimpleNamespace(
            amount=1500,
            order_reference="STK260101000000ABCD",
            phone="+255712345678",
            provider_tx_id=None,
        )
        with patch(
            "payments.clickpesa.requests.post",
            return_value=FakeResponse(json_data={"token": "jwt.abc"}),
        ), patch(
            "payments.clickpesa.requests.request",
            return_value=FakeResponse(
                json_data={"id": "TX-77", "status": "PROCESSING"}
            ),
        ) as request_mock:
            self.provider.push(payment)

        self.assertEqual(payment.provider_tx_id, "TX-77")
        args, kwargs = request_mock.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(
            args[1],
            "https://api.clickpesa.com/third-parties/payments/initiate-ussd-push-request",
        )
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer jwt.abc")
        sent = kwargs["json"]
        self.assertEqual(sent["amount"], "1500")
        self.assertIsInstance(sent["amount"], str)
        self.assertEqual(sent["currency"], "TZS")
        self.assertEqual(sent["orderReference"], "STK260101000000ABCD")
        self.assertEqual(sent["phoneNumber"], "255712345678")
        self.assertNotIn("network", sent)
        checksum = sent.pop("checksum")
        self.assertEqual(checksum, payload_checksum(self.secret, sent))

    def test_status_handles_list_response_and_picks_order(self):
        payment = SimpleNamespace(
            order_reference="STK260101000000ABCD", provider_tx_id=None
        )
        payload = [
            {
                "id": "OLD",
                "status": "FAILED",
                "orderReference": "OTHER",
                "collectedAmount": 1500,
            },
            {
                "id": "NEW",
                "status": "SETTLED",
                "orderReference": "STK260101000000ABCD",
                "collectedAmount": 1500,
                "message": "ok",
            },
        ]
        with patch.object(self.provider, "_request", return_value=payload):
            outcome = self.provider.status(payment)
        self.assertEqual(outcome.status, "successful")
        self.assertEqual(outcome.provider_tx_id, "NEW")

        with patch.object(
            self.provider,
            "_request",
            return_value={"data": {"id": "X", "status": "FAILED", "message": "no funds"}},
        ):
            outcome = self.provider.status(payment)
        self.assertEqual(outcome.status, "failed")
        self.assertIn("no funds", outcome.message)

    def test_webhook_verifies_documented_body_checksum(self):
        payload = {
            "event": "PAYMENT RECEIVED",
            "data": {
                "id": "ORD123",
                "status": "SUCCESS",
                "orderReference": "STK260101000000ABCD",
                "collectedAmount": "1500",
                "paymentPhoneNumber": "255712345678",
                "message": "success",
            },
        }
        checksum = payload_checksum(self.secret, payload)
        body = json.dumps(dict(payload, checksum=checksum)).encode()
        self.assertTrue(self.provider.verify_webhook(body, {}))

        tampered = json.loads(body.decode())
        tampered["data"]["collectedAmount"] = "1"
        self.assertFalse(
            self.provider.verify_webhook(json.dumps(tampered).encode(), {})
        )

        legacy_body = json.dumps(payload).encode()
        header = webhook_signature(self.secret, legacy_body)
        self.assertTrue(
            self.provider.verify_webhook(
                legacy_body, {"X-ClickPesa-Checksum": header}
            )
        )

    def test_normalize_nested_webhook_payload(self):
        fields = normalize_webhook(
            {
                "event": "PAYMENT RECEIVED",
                "data": {
                    "id": "ORD123",
                    "status": "SUCCESS",
                    "orderReference": "STK260101000000ABCD",
                    "collectedAmount": "1500",
                    "paymentPhoneNumber": "255712345678",
                    "message": "success",
                },
            }
        )
        self.assertEqual(fields["order_reference"], "STK260101000000ABCD")
        self.assertEqual(fields["status"], "successful")
        self.assertEqual(fields["amount"], "1500")
        self.assertEqual(fields["phone"], "+255712345678")
        self.assertEqual(fields["provider_tx_id"], "ORD123")


if __name__ == "__main__":
    unittest.main()
