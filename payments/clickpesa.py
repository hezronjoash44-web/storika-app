"""ClickPesa USSD-Push mobile money integration.

Only this module knows the ClickPesa wire format.  Everything else in Storika
talks to `payments.service`, so another provider can be added later without
touching the app.

Endpoints used (see https://docs.clickpesa.com):

    POST /third-parties/generate-token
    POST /third-parties/payments/initiate-ussd-push-request
    POST /third-parties/payments/preview-ussd-push-request
    GET  /third-parties/payments/{orderReference}

The token endpoint takes the application Client ID and API key as the
`client-id` and `api-key` headers.  The returned JWT already has (or is used
with) the `Bearer` prefix, so we normalise it to a single prefix here.

When Checksum Security is enabled in the ClickPesa dashboard, request bodies
must include a `checksum` field and webhook bodies arrive with a `checksum`
field.  The checksum is HMAC-SHA256 over the canonical JSON of the payload
(keys sorted recursively, compact JSON) excluding `checksum` and
`checksumMethod`, using the checksum secret from the dashboard.
"""
import base64
import hashlib
import hmac
import json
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


def _canonicalize(value):
    """Recursively sort object keys, leaving list order untouched."""
    if isinstance(value, dict):
        return {key: _canonicalize(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_canonicalize(item) for item in value]
    return value


def payload_checksum(secret: str, payload: dict, *, ensure_ascii: bool = False) -> str:
    """ClickPesa canonical-JSON HMAC-SHA256 checksum, without checksum fields."""
    clean = {
        key: value
        for key, value in (payload or {}).items()
        if key not in ("checksum", "checksumMethod")
    }
    canonical = _canonicalize(clean)
    body = json.dumps(canonical, separators=(",", ":"), ensure_ascii=ensure_ascii)
    return hmac.new(
        secret.encode("utf-8"), body.encode("utf-8"), hashlib.sha256
    ).hexdigest()


def _pick_status_record(data, reference: str | None):
    """Pick the record for this order from the status endpoint's response."""
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        nested = data.get("data")
        records = nested if isinstance(nested, list) else [data]
    else:
        records = []

    records = [item for item in records if isinstance(item, dict)]
    if not records:
        return {}
    if reference:
        for item in records:
            if str(_dig(item, "orderReference", "order_reference", default="")) == reference:
                return item
    return max(
        records,
        key=lambda item: str(_dig(item, "updatedAt", "createdAt", default="")),
    )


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
    def _token(self, force_refresh: bool = False) -> str:
        client_id = current_app.config["CLICKPESA_CLIENT_ID"]
        api_key = current_app.config["CLICKPESA_API_KEY"]
        if not client_id or not api_key:
            raise PaymentProviderError(
                "ClickPesa imechaguliwa lakini CLICKPESA_CLIENT_ID / CLICKPESA_API_KEY hazijawekwa."
            )
        cache_key = f"{client_id}:{self.base_url}"
        cached = _token_cache.get(cache_key)
        if not force_refresh and cached and cached[1] > time.time():
            return cached[0]

        try:
            response = requests.post(
                f"{self.base_url}/third-parties/generate-token",
                headers={
                    "client-id": client_id,
                    "api-key": api_key,
                    "Accept": "application/json",
                },
                timeout=20,
            )
        except requests.RequestException as exc:
            raise PaymentProviderError("Imeshindwa kufikia ClickPesa.") from exc

        if response.status_code >= 400:
            try:
                detail = response.json().get("message", "")
            except ValueError:
                detail = ""
            raise PaymentProviderError(
                f"ClickPesa authentication failed ({response.status_code}). {detail}".strip()
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise PaymentProviderError("ClickPesa imerudisha jibu batili.") from exc

        token = _dig(data, "token", "accessToken", "access_token", "jwt")
        if not token:
            raise PaymentProviderError("ClickPesa haikurudisha token ya ufikiaji.")
        token = str(token).strip()
        if token.lower().startswith("bearer "):
            token = token[7:].strip()
        _token_cache[cache_key] = (token, time.time() + 45 * 60)
        return token

    def _request(self, method: str, path: str, **kwargs):
        extra_headers = kwargs.pop("headers", {})
        for attempt in range(2):
            headers = {
                "Authorization": f"Bearer {self._token(force_refresh=attempt > 0)}",
                "Accept": "application/json",
            }
            headers.update(extra_headers)
            try:
                response = requests.request(
                    method,
                    f"{self.base_url}{path}",
                    headers=headers,
                    timeout=25,
                    **kwargs,
                )
            except requests.RequestException as exc:
                raise PaymentProviderError("Imeshindwa kufikia ClickPesa.") from exc
            if response.status_code == 401 and attempt == 0:
                # Token expired or checksum settings changed: mint a new one.
                continue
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
        payload = {
            "amount": str(int(payment.amount)),
            "currency": self.currency,
            "orderReference": payment.order_reference,
            "phoneNumber": payment.phone.lstrip("+"),
        }
        secret = current_app.config.get("CLICKPESA_CHECKSUM_SECRET") or ""
        if secret:
            payload["checksum"] = payload_checksum(secret, payload)
        return payload

    def preview(self, payment) -> dict:
        """Available methods / fees for this payment (optional pre-check)."""
        return self._request(
            "POST",
            "/third-parties/payments/preview-ussd-push-request",
            json=self._payload(payment),
        )

    def push(self, payment) -> None:
        data = self._request(
            "POST",
            "/third-parties/payments/initiate-ussd-push-request",
            json=self._payload(payment),
        )
        tx_id = _dig(data, "id", "transactionId", "transaction_id", "reference")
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

        record = _pick_status_record(data, payment.order_reference)
        raw_status = str(
            _dig(record, "status", "paymentStatus", "state", default="PENDING")
        )
        tx_id = _dig(record, "id", "transactionId", "transaction_id")
        message = _dig(record, "message", "description", default="") or ""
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

        # Documented ClickPesa webhook signature: checksum inside the JSON body
        # over the canonical payload (excluding checksum/checksumMethod).
        try:
            payload = json.loads(
                raw_body.decode("utf-8")
                if isinstance(raw_body, (bytes, bytearray))
                else raw_body
            )
        except (ValueError, UnicodeDecodeError, AttributeError):
            payload = None
        if isinstance(payload, dict):
            provided = payload.get("checksum")
            if provided:
                provided = str(provided).strip().lower()
                for ensure_ascii in (False, True):
                    expected = payload_checksum(
                        secret, payload, ensure_ascii=ensure_ascii
                    )
                    if constant_time_eq(provided, expected):
                        return True

        # Legacy/header signature over the raw request body.
        header_name = current_app.config["CLICKPESA_CHECKSUM_HEADER"]
        provided_header = headers.get(header_name) or headers.get("X-Checksum")
        if not provided_header:
            return False
        expected_hex = webhook_signature(secret, raw_body)
        if constant_time_eq(provided_header, expected_hex):
            return True
        # Some gateway versions send the digest base64 encoded.
        expected_b64 = base64.b64encode(bytes.fromhex(expected_hex)).decode()
        return constant_time_eq(provided_header, expected_b64)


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
    phone = normalize_phone(
        _dig(
            data,
            "paymentPhoneNumber",
            "phoneNumber",
            "phone",
            "customerPhoneNumber",
            "msisdn",
        )
    )
    tx_id = _dig(data, "id", "transactionId", "transaction_id")
    message = _dig(data, "message", "description", "failureReason", default="") or ""
    return {
        "order_reference": str(ref) if ref else None,
        "status": status,
        "amount": amount,
        "phone": phone,
        "provider_tx_id": str(tx_id)[:80] if tx_id else None,
        "message": str(message)[:255],
    }
