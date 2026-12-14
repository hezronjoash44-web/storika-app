from flask import Blueprint, current_app, jsonify, request, url_for

from extensions import db
from models import Payment, Story
from payments import AlreadyUnlocked, PaymentError, WebhookError
from payments import process_webhook, refresh_payment, start_payment
from payments.service import get_provider
from utils import (
    continue_url_for,
    normalize_phone,
    parse_int,
    rate_limited,
    set_reader_cookie,
)

bp = Blueprint("payments", __name__)


@bp.post("/api/payments/start")
def start():
    if not current_app.config.get("SALES_OPEN", True):
        return jsonify(ok=False, error="Uuzaji wa hadithi unafunguliwa hivi karibuni."), 403

    limit, window = current_app.config["PAYMENT_LIMIT"]
    if rate_limited(f"pay:{request.remote_addr}", limit, window):
        return jsonify(ok=False, error="Majaribio mengi ya malipo. Tafadhali subiri dakika chache."), 429

    data = request.get_json(silent=True) or {}
    story = db.session.get(Story, parse_int(data.get("story_id")))
    if story is None or not story.is_published:
        return jsonify(ok=False, error="Hadithi hii haipatikani."), 404

    phone = normalize_phone(data.get("phone"))
    if not phone:
        return (
            jsonify(
                ok=False,
                error="Weka namba sahihi ya pesa kwa simu ya Tanzania, kwa mfano 0712 345 678.",
            ),
            400,
        )

    network = (data.get("network") or "").strip()

    try:
        payment = start_payment(story, phone, network)
    except AlreadyUnlocked:
        response = jsonify(
            ok=True,
            already_unlocked=True,
            status="successful",
            reference=None,
            redirect=continue_url_for(story, phone),
            message="Hadithi hii tayari imefunguliwa kwa namba hii.",
        )
        set_reader_cookie(response, phone)
        return response
    except PaymentError as exc:
        return jsonify(ok=False, error=str(exc)), 400

    response = jsonify(
        ok=True,
        reference=payment.order_reference,
        status=payment.status,
        poll_url=url_for("payments.status", reference=payment.order_reference),
        message=payment.message or "Inasubiri uthibitisho.",
    )
    set_reader_cookie(response, phone)
    return response


@bp.get("/api/payments/<reference>")
def status(reference):
    payment = Payment.query.filter_by(order_reference=reference).first()
    if payment is None:
        return jsonify(ok=False, error="Malipo hayajulikani."), 404

    payment = refresh_payment(payment)
    body = {
        "ok": True,
        "reference": payment.order_reference,
        "status": payment.status,
        "message": payment.message or "",
    }
    if payment.status == "successful":
        body["redirect"] = continue_url_for(payment.story, payment.phone)
    return jsonify(body)


@bp.post("/webhooks/clickpesa")
def webhook():
    raw = request.get_data()
    provider = get_provider()
    if not provider.verify_webhook(raw, request.headers):
        current_app.logger.warning("Rejected ClickPesa webhook: bad checksum")
        return jsonify(ok=False, error="Checksum si sahihi."), 401

    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not data:
        return jsonify(ok=False, error="Data si sahihi."), 400

    try:
        payment = process_webhook(data)
    except WebhookError as exc:
        current_app.logger.warning("Rejected ClickPesa webhook: %s", exc)
        return jsonify(ok=False, error=str(exc)), 400

    return jsonify(ok=True, status=payment.status)
