"""Payment orchestration: create -> push -> poll/webhook -> grant access."""
from flask import current_app

from extensions import db
from models import Payment, Story, utcnow
from payments.base import NETWORK_BY_NAME, PaymentOutcome, PaymentProviderError
from payments.clickpesa import ClickPesaProvider, normalize_webhook
from payments.mock import MockProvider
from utils import grant_access, has_access, make_order_reference, normalize_phone


class PaymentError(Exception):
    """A payment could not be started."""


class AlreadyUnlocked(PaymentError):
    pass


class WebhookError(Exception):
    """The callback is malformed, unverified or does not match the payment."""


def get_provider():
    if current_app.config.get("PAYMENT_PROVIDER") == "clickpesa":
        return ClickPesaProvider()
    return MockProvider()


def networks():
    return get_provider().networks()


def network_names():
    return [n["name"] for n in networks()]


def start_payment(story: Story, phone: str, network: str) -> Payment:
    if story.price <= 0:
        raise PaymentError("Hadithi hii ni bure kusoma.")
    if not story.is_published:
        raise PaymentError("Hadithi hii haipatikani bado.")
    if network not in network_names():
        raise PaymentError("Tafadhali chagua mtandao wa pesa kwa simu.")
    if has_access(phone, story):
        raise AlreadyUnlocked("Hadithi hii tayari imefunguliwa kwa namba hii.")

    # Re-use a very recent pending attempt (double-tap on Pay) instead of
    # starting a second USSD push that could charge twice.
    recent = (
        Payment.query.filter_by(phone=phone, story_id=story.id, status="pending")
        .order_by(Payment.created_at.desc())
        .first()
    )
    if recent and (utcnow() - recent.created_at).total_seconds() < 120:
        return recent

    active_pending = Payment.query.filter_by(phone=phone, status="pending").count()
    limit = current_app.config.get("MAX_ACTIVE_PENDING_PAYMENTS", 3)
    if active_pending >= limit:
        raise PaymentError(
            "Tayari kuna malipo yanayosubiri uthibitisho. Tafadhali yakamilishe au subiri muda wake uishe."
        )

    payment = Payment(
        phone=phone,
        story_id=story.id,
        amount=int(story.price),
        network=network,
        order_reference=make_order_reference(),
        status="pending",
        message="Inasubiri msomaji athibitishe kwenye simu yake.",
    )
    db.session.add(payment)
    db.session.commit()

    try:
        get_provider().push(payment)
    except PaymentProviderError as exc:
        payment.status = "failed"
        payment.message = str(exc)[:255]
        db.session.commit()
        raise PaymentError(str(exc)) from exc

    db.session.commit()
    return payment


def ensure_access(payment: Payment):
    return grant_access(
        payment.phone,
        payment.story,
        source="payment",
        payment=payment,
        commit=False,
    )


def apply_outcome(payment: Payment, outcome: PaymentOutcome) -> Payment:
    """Apply a provider result. Safe to call repeatedly (idempotent)."""
    if outcome.status == "successful":
        if payment.status != "successful":
            payment.status = "successful"
            payment.paid_at = payment.paid_at or utcnow()
        if outcome.provider_tx_id:
            payment.provider_tx_id = outcome.provider_tx_id
        if outcome.message:
            payment.message = outcome.message[:255]
        ensure_access(payment)  # unique (phone, story) makes this idempotent
        db.session.commit()
        return payment

    if payment.status == "pending" and outcome.status in {"failed", "expired"}:
        payment.status = outcome.status
        if outcome.provider_tx_id:
            payment.provider_tx_id = outcome.provider_tx_id
        payment.message = (outcome.message or "Malipo hayakukamilika.")[:255]
        db.session.commit()
    return payment


def refresh_payment(payment: Payment) -> Payment:
    if payment.status != "pending":
        return payment

    expiry_minutes = current_app.config.get("PAYMENT_EXPIRY_MINUTES", 30)
    age_minutes = (utcnow() - payment.created_at).total_seconds() / 60
    if age_minutes > expiry_minutes:
        return apply_outcome(
            payment,
            PaymentOutcome(
                "expired",
                payment.provider_tx_id,
                "Ombi la malipo liliisha muda. Tafadhali jaribu tena.",
            ),
        )

    payment.checked_at = utcnow()
    try:
        outcome = get_provider().status(payment)
    except PaymentProviderError as exc:
        payment.message = str(exc)[:255]
        db.session.commit()
        return payment
    return apply_outcome(payment, outcome)


def process_webhook(data: dict) -> Payment:
    fields = normalize_webhook(data or {})
    reference = fields.get("order_reference")
    if not reference:
        raise WebhookError("Kumbukumbu ya oda haipo.")

    payment = Payment.query.filter_by(order_reference=reference).first()
    if payment is None:
        raise WebhookError("Kumbukumbu ya oda haijulikani.")

    if fields.get("amount") is not None:
        try:
            amount = int(round(float(fields["amount"])))
        except (TypeError, ValueError) as exc:
            raise WebhookError("Kiasi si sahihi.") from exc
        if amount != payment.amount:
            raise WebhookError("Kiasi hakitoshani na oda.")

    if fields.get("phone"):
        phone = normalize_phone(fields["phone"])
        if phone != payment.phone:
            raise WebhookError("Namba ya simu haitoshani na oda.")

    return apply_outcome(
        payment,
        PaymentOutcome(
            fields["status"],
            fields.get("provider_tx_id"),
            fields.get("message", ""),
        ),
    )
