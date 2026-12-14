"""Local development provider: behaves like a USSD push, without real money.

A payment succeeds a few seconds after it is created (configurable with
MOCK_PAYMENT_DELAY), except for numbers ending in 0000 which fail, so the
"Try again" path can be tested.  The delay is 0 in the test suite.
"""
import secrets

from flask import current_app

from extensions import db
from models import utcnow
from payments.base import PaymentOutcome, PaymentProvider
from utils import constant_time_eq


class MockProvider(PaymentProvider):
    key = "mock"

    def push(self, payment) -> None:
        payment.provider_tx_id = "MOCK" + secrets.token_hex(4).upper()
        payment.message = "Inasubiri msomaji aweke PIN yake."
        db.session.commit()

    def status(self, payment) -> PaymentOutcome:
        if payment.status != "pending":
            return PaymentOutcome(payment.status, payment.provider_tx_id, payment.message or "")

        delay = float(current_app.config.get("MOCK_PAYMENT_DELAY", 5))
        age = (utcnow() - payment.created_at).total_seconds()
        if age < delay:
            return PaymentOutcome("pending", payment.provider_tx_id, "Inasubiri uthibitisho.")

        if payment.phone.endswith("0000"):
            return PaymentOutcome(
                "failed",
                payment.provider_tx_id,
                "Mtandao umekataa malipo haya (kwa majaribio). Tafadhali jaribu tena.",
            )
        return PaymentOutcome(
            "successful",
            payment.provider_tx_id,
            "Malipo yamepokelewa. Asante!",
        )

    def verify_webhook(self, raw_body: bytes, headers) -> bool:
        secret = current_app.config.get("MOCK_WEBHOOK_SECRET")
        if not secret:
            return True
        provided = headers.get("X-ClickPesa-Checksum") or headers.get("X-Mock-Checksum")
        if not provided:
            return True  # local testing convenience
        from utils import webhook_signature

        return constant_time_eq(provided, webhook_signature(secret, raw_body))
