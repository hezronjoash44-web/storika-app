"""ClickPesa USSD-Push mobile money integration.

Only this module knows the ClickPesa wire format.  Everything else in Storika
talks to `payments.service`, so another provider can be added later without
touching the app.

Endpoints used (confirm them against your ClickPesa sandbox documentation —
the dashboard is the source of truth for your account's enabled networks):

    POST /third-parties/generate-token
    POST /third-parties/ussd-push-request
    POST /third-parties/ussd-push-request/preview
    GET  /third-parties/payment-status/{orderReference}

Webhooks are verified with an HMAC-SHA256 checksum of the raw request body
using the checksum secret from the merchant dashboard.
"""
import base64
import time

import requests
from flask import current_app

from payments.base import (
    NETWORK_BY_NAME,
    NETWORKS,
    PaymentOutcome,
    PaymentProvider,
    PaymentProviderError,
    network_display_name,
)
from utils import constant_time_eq, normalize_phone, webhook_signature

_token_cache: dict[str, tuple[str, float]] = {}


def _dig(data, *keys, default=None):
    """First present key in a dict, also looking one level into 'data'."""
    if not isinstance(data, dict):
        return default
    candidates = [data]
    if isinstance(data.get("data"), dict):
        candidates.append(data["data"])
    for source in candidates:
        for key in keys:
            if key in source and source[key] not in (None, ""):
                return source[key]
    return default


class ClickPesaProvider(PaymentProvider):
    key = "clickpesa"

    # ------------------------------------------------------------------ config
    @property
    def base_url(self) -> str:
        return current_app.config["CLICKPESA_BASE_URL"]

    @property
    def currency(self) -> str:
        return current_app.config["CLICKPESA_CURRENCY"]

    def networks(self):
        wanted = [
            item.strip()
            for item in current_app.config["CLICKPESA_NETWORKS"].split(",")
            if item.strip()
        ]
        result = []
        for name in wanted:
            meta = NETWORK_BY_NAME.get(name) or NETWORK_BY_NAME.get(
                network_display_name(name)
            )
            if meta:
                result.append(meta)
            else:
                result.append(
                    {
                        "name": name,
                        "code": name.upper().replace(" ", "_"),
                        "color": "#2B2D6E",
                        "ink": "#fff",
                        "logo": None,
                    }
                )
        return result

    def network_code(self, name: str) -> str:
        for meta in self.networks():
            if meta["name"] == name:
                return meta["code"]
        raise PaymentProviderError("Mtandao wa pesa kwa simu haujulikani.")

    # -------------------------------------------------------------------- auth
    def _token(self) -> str:
        client_id = current_app.config["CLICKPESA_CLIENT_ID"]
        api_key = current_app.config["CLICKPESA_API_KEY"]
        if not client_id or not api_key:
            raise PaymentProviderError(
                "ClickPesa imechaguliwa lakini CLICKPESA_CLIENT_ID / CLICKPESA_API_KEY hazijawekwa."
            )
        cache_key = f"{client_id}:{self.base_url}"
        cached = _token_cache.get(cache_key)
        if cached and cached[1] > time.time():
            return cached[0]

        try:
            response = requests.post(
                f"{self.base_url}/third-parties/generate-token",
                json={"clientId": client_id, "apiKey": api_key},
                timeout=20,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError("Imeshindwa kufikia ClickPesa.") from exc

        if response.status_code >= 400:
            raise PaymentProviderError(
                f"ClickPesa authentication failed ({response.status_code})."
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise PaymentProviderError("ClickPesa imerudisha jibu batili.") from exc

        token = _dig(data, "token", "accessToken", "access_token", "jwt")
        if not token:
            raise PaymentProviderError("ClickPesa haikurudisha token ya ufikiaji.")
        _token_cache[cache_key] = (token, time.time() + 45 * 60)
        return token

    def _request(self, method: str, path: str, **kwargs):
        headers = {"Authorization": f"Bearer {self._token()}", "Accept": "application/json"}
        headers.update(kwargs.pop("headers", {}))
        try:
            response = requests.request(
                method, f"{self.base_url}{path}", headers=headers, timeout=25, **kwargs
            )
        except requests.RequestException as exc:
            raise PaymentProviderError("Imeshindwa kufikia ClickPesa.") from exc
        if response.status_code >= 400:
            detail = ""
            try:
                payload = response.json()
                detail = _dig(payload, "message", "error", "detail", default="") or ""
            except ValueError:
                pass
            raise PaymentProviderError(
                f"ClickPesa ilikataa ombi ({response.status_code}). {detail}".strip()
            )
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            return {}

    # ------------------------------------------------------------------- push
    def _payload(self, payment) -> dict:
        return {
            "amount": int(payment.amount),
            "currency": self.currency,
            "orderReference": payment.order_reference,
            "phoneNumber": payment.phone.lstrip("+"),
            "network": self.network_code(payment.network),
        }

    def preview(self, payment) -> dict:
        """Available methods / fees for this payment (optional pre-check)."""
        return self._request(
            "POST", "/third-parties/ussd-push-request/preview", json=self._payload(payment)
        )

    def push(self, payment) -> None:
        data = self._request(
            "POST", "/third-parties/ussd-push-request", json=self._payload(payment)
        )
        tx_id = _dig(data, "transactionId", "transaction_id", "id", "reference")
        if tx_id:
            payment.provider_tx_id = str(tx_id)[:80]

    # ----------------------------------------------------------------- status
    def status(self, payment) -> PaymentOutcome:
        path = current_app.config["CLICKPESA_STATUS_PATH"].format(
            reference=payment.order_reference
        )
        try:
            data = self._request("GET", path)
        except PaymentProviderError as exc:
            # A status check failure must not lose a paid order; keep it pending
            # and let the webhook / admin check resolve it later.
            return PaymentOutcome("pending", payment.provider_tx_id, str(exc))

        raw_status = str(_dig(data, "status", "paymentStatus", "state", default="PENDING"))
        tx_id = _dig(data, "transactionId", "transaction_id", "id")
        message = _dig(data, "message", "description", default="") or ""
        return PaymentOutcome(
            map_status(raw_status),
            str(tx_id)[:80] if tx_id else payment.provider_tx_id,
            str(message)[:255],
        )

    # ---------------------------------------------------------------- webhook
    def verify_webhook(self, raw_body: bytes, headers) -> bool:
        secret = current_app.config["CLICKPESA_CHECKSUM_SECRET"]
        if not secret:
            return False
        header_name = current_app.config["CLICKPESA_CHECKSUM_HEADER"]
        provided = headers.get(header_name) or headers.get("X-Checksum")
        if not provided:
            return False
        expected_hex = webhook_signature(secret, raw_body)
        if constant_time_eq(provided, expected_hex):
            return True
        # Some gateway versions send the digest base64 encoded.
        expected_b64 = base64.b64encode(bytes.fromhex(expected_hex)).decode()
        return constant_time_eq(provided, expected_b64)


def map_status(raw: str) -> str:
    value = (raw or "").strip().lower()
    if value in {"successful", "success", "succeeded", "completed", "complete", "paid", "settled", "00", "000"}:
        return "successful"
    if value in {"failed", "failure", "declined", "cancelled", "canceled", "rejected", "reversed", "error"}:
        return "failed"
    if value in {"expired", "timeout", "timed_out", "timedout"}:
        return "expired"
    return "pending"


def normalize_webhook(data: dict) -> dict:
    """Flatten the fields we care about from a ClickPesa callback."""
    ref = _dig(data, "orderReference", "order_reference", "reference")
    status = map_status(str(_dig(data, "status", "paymentStatus", "state", default="pending")))
    amount = _dig(data, "amount", "paidAmount", "collectedAmount")
    phone = normalize_phone(_dig(data, "phoneNumber", "phone", "customerPhoneNumber", "msisdn"))
    tx_id = _dig(data, "transactionId", "transaction_id", "id")
    message = _dig(data, "message", "description", "failureReason", default="") or ""
    return {
        "order_reference": str(ref) if ref else None,
        "status": status,
        "amount": amount,
        "phone": phone,
        "provider_tx_id": str(tx_id)[:80] if tx_id else None,
        "message": str(message)[:255],
    }
