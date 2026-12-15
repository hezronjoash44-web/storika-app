"""Shared helpers: phone numbers, reader identity, access checks, covers, etc."""
import hmac
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, time as dtime, timedelta
from io import BytesIO

from flask import current_app, request, url_for
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from PIL import Image, ImageOps

from extensions import db
from models import Access, CoverImage, ReadingProgress, Story, Unit, AdminLog, utcnow

READER_COOKIE = "storika_reader"
READER_COOKIE_SALT = "storika-reader-v1"


# --------------------------------------------------------------------- phones
def normalize_phone(raw) -> str | None:
    """Accept 07xx / 06xx / +255... / 255... and return +255XXXXXXXXX."""
    if raw is None:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if digits.startswith("00255"):
        digits = digits[2:]
    if digits.startswith("0") and len(digits) == 10:
        digits = "255" + digits[1:]
    elif len(digits) == 9 and digits[:1] in {"6", "7"}:
        digits = "255" + digits
    if len(digits) == 12 and digits.startswith("255") and digits[3] in {"6", "7"}:
        return "+" + digits
    return None


def local_phone(phone: str | None) -> str:
    if not phone:
        return ""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 12 and digits.startswith("255"):
        digits = "0" + digits[3:]
    return digits


def format_phone(phone: str | None) -> str:
    local = local_phone(phone)
    if len(local) == 10:
        return f"{local[:4]} {local[4:7]} {local[7:]}"
    return phone or ""


def tzs(value) -> str:
    try:
        amount = int(value or 0)
    except (TypeError, ValueError):
        amount = 0
    return f"TZS {amount:,}"


def mask_phone(phone: str | None) -> str:
    """For public/admin lists where a full number is not needed."""
    local = local_phone(phone)
    if len(local) == 10:
        return f"{local[:4]} *** {local[-3:]}"
    return phone or ""


# --------------------------------------------------------------- reading auth
def _serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.secret_key, salt=READER_COOKIE_SALT)


def get_reader_phone() -> str | None:
    raw = request.cookies.get(READER_COOKIE)
    if not raw:
        return None
    try:
        data = _serializer().loads(
            raw, max_age=current_app.config["READER_COOKIE_MAX_AGE"]
        )
    except (BadSignature, SignatureExpired, KeyError, TypeError):
        return None
    if isinstance(data, dict):
        return normalize_phone(data.get("phone"))
    return normalize_phone(data)


def set_reader_cookie(response, phone: str):
    token = _serializer().dumps({"phone": phone})
    response.set_cookie(
        READER_COOKIE,
        token,
        max_age=current_app.config["READER_COOKIE_MAX_AGE"],
        httponly=True,
        samesite="Lax",
        secure=request.is_secure,
        path="/",
    )
    return response


def clear_reader_cookie(response):
    response.delete_cookie(READER_COOKIE, path="/")
    return response


# ------------------------------------------------------------------ rate limit
_buckets: dict[str, list[float]] = {}
_bucket_lock = threading.Lock()


def rate_limited(key: str, limit: int, window: int) -> bool:
    """Small in-process limiter. Use Redis in a multi-process deployment."""
    now = time.monotonic()
    with _bucket_lock:
        hits = [t for t in _buckets.get(key, []) if now - t < window]
        if len(hits) >= limit:
            _buckets[key] = hits
            return True
        hits.append(now)
        _buckets[key] = hits
    return False


def reset_rate_limits():  # used by tests
    with _bucket_lock:
        _buckets.clear()


# ------------------------------------------------------------------- access
def has_access(phone: str | None, story: Story) -> bool:
    if story.is_free:
        return True
    if not phone:
        return False
    return (
        db.session.query(Access.id)
        .filter(Access.phone == phone, Access.story_id == story.id)
        .first()
        is not None
    )


def can_read_unit(phone: str | None, unit: Unit) -> bool:
    if unit.is_free:
        return True
    return bool(unit.story) and has_access(phone, unit.story)


def purchased_story_ids(phone: str | None) -> set[int]:
    if not phone:
        return set()
    rows = db.session.query(Access.story_id).filter(Access.phone == phone).all()
    return {r[0] for r in rows}


def grant_access(
    phone: str,
    story: Story,
    *,
    source: str = "admin",
    payment=None,
    admin=None,
    note: str = "",
    commit: bool = True,
):
    """Create the access record if missing. Returns (access, created)."""
    existing = Access.query.filter_by(phone=phone, story_id=story.id).first()
    if existing:
        return existing, False
    access = Access(
        phone=phone,
        story_id=story.id,
        source=source,
        payment_id=payment.id if payment else None,
        note=(note or "").strip()[:255] or None,
        granted_by_id=admin.id if admin else None,
    )
    db.session.add(access)
    if admin is not None:
        db.session.add(
            AdminLog(
                admin_id=admin.id,
                action="grant_access",
                phone=phone,
                story_id=story.id,
                note=(note or "").strip()[:255] or None,
            )
        )
    if commit:
        db.session.commit()
    return access, True


# --------------------------------------------------------------- progress
def get_progress(phone: str | None, story: Story):
    if not phone:
        return None
    progress = ReadingProgress.query.filter_by(phone=phone, story_id=story.id).first()
    if not progress or not progress.unit or progress.unit.story_id != story.id:
        return None
    return progress


def save_progress(phone: str, unit: Unit):
    progress = ReadingProgress.query.filter_by(
        phone=phone, story_id=unit.story_id
    ).first()
    if progress is None:
        progress = ReadingProgress(phone=phone, story_id=unit.story_id, unit_id=unit.id)
        db.session.add(progress)
    else:
        progress.unit_id = unit.id
    progress.updated_at = utcnow()
    db.session.commit()
    return progress


def continue_url_for(story: Story, phone: str | None) -> str:
    """Where a 'Continue reading' button should go."""
    units = story.ordered_units
    if not units:
        return url_for("public.story_detail", story_id=story.id)
    progress = get_progress(phone, story)
    if progress and can_read_unit(phone, progress.unit):
        return url_for("public.read_unit", unit_id=progress.unit_id)
    for unit in units:
        if can_read_unit(phone, unit):
            return url_for("public.read_unit", unit_id=unit.id)
    return url_for("public.story_detail", story_id=story.id)


# ------------------------------------------------------------------ covers
def cover_url(story: Story) -> str:
    if not story or not story.cover:
        return ""
    # Covers bundled with the deployment (or written locally) are served by the
    # static/CDN path; covers uploaded at runtime live in the database.
    local = os.path.join(current_app.config["UPLOAD_FOLDER"], story.cover)
    if os.path.exists(local):
        return url_for("static", filename=f"uploads/{story.cover}")
    return url_for("public.cover_image", filename=story.cover)


def save_cover(file_storage) -> str | None:
    """Store an uploaded cover, compressed and normalised to JPEG.

    The bytes are always kept in the database, which makes them durable on
    serverless hosts where the deployment filesystem is read-only.  A copy is
    also written to UPLOAD_FOLDER when that directory is writable, so local
    development still behaves exactly as before.
    """
    if not file_storage or not file_storage.filename:
        return None
    try:
        image = Image.open(file_storage.stream)
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as exc:  # noqa: BLE001 - bad upload should not 500
        raise ValueError("Faili hilo si picha inayoweza kusomwa.") from exc

    # Normalise to a 2:3 portrait, cropped centrally, max 800px wide.
    target = (800, 1200)
    image = ImageOps.fit(image, target, method=Image.LANCZOS, centering=(0.5, 0.5))
    filename = f"cover-{secrets.token_hex(8)}.jpg"

    buffer = BytesIO()
    image.save(buffer, "JPEG", quality=84, optimize=True)
    data = buffer.getvalue()

    db.session.add(CoverImage(filename=filename, data=data))

    try:
        folder = current_app.config["UPLOAD_FOLDER"]
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, filename), "wb") as handle:
            handle.write(data)
    except OSError:
        # Read-only filesystem on Vercel; the database copy is enough.
        pass

    return filename


def delete_cover(filename: str | None) -> None:
    """Remove a cover from the database and the local development folder."""
    if not filename:
        return
    CoverImage.query.filter_by(filename=filename).delete(synchronize_session=False)
    try:
        os.remove(os.path.join(current_app.config["UPLOAD_FOLDER"], filename))
    except OSError:
        pass


# ------------------------------------------------------------------- misc
def make_order_reference() -> str:
    """Unique, letters and numbers only (ClickPesa rejects other characters)."""
    from models import Payment

    # ClickPesa limits orderReference to 20 alphanumeric characters.
    stamp = utcnow().strftime("%y%m%d%H%M%S")
    while True:
        ref = f"STK{stamp}{secrets.token_hex(2).upper()}"
        if Payment.query.filter_by(order_reference=ref).first() is None:
            return ref


def recompute_free_units(story: Story) -> None:
    """Series: the first N episodes are free. Parts/single: nothing is free."""
    units = story.ordered_units
    if story.type == "series":
        free_count = max(0, int(story.free_episodes or 0))
        for index, unit in enumerate(units):
            unit.is_free = index < free_count
    else:
        for unit in units:
            unit.is_free = False


def parse_int(value, default=None):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def parse_date(value) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError:
        return None


def day_start(day: date) -> datetime:
    return datetime.combine(day, dtime.min)


def date_range(period: str, date_from=None, date_to=None, now=None):
    """Return (start, end_exclusive) for dashboard filters."""
    now = now or utcnow()
    today = now.date()
    if period == "today":
        return day_start(today), day_start(today + timedelta(days=1))
    if period == "week":
        monday = today - timedelta(days=today.weekday())
        return day_start(monday), day_start(monday + timedelta(days=7))
    if period == "month":
        first = today.replace(day=1)
        if first.month == 12:
            nxt = first.replace(year=first.year + 1, month=1)
        else:
            nxt = first.replace(month=first.month + 1)
        return day_start(first), day_start(nxt)
    if period == "custom":
        start = day_start(parse_date(date_from) or today.replace(day=1))
        end_day = parse_date(date_to) or today
        return start, day_start(end_day + timedelta(days=1))
    # "all"
    return datetime(2000, 1, 1), day_start(today + timedelta(days=1))


def safe_next(target: str | None, fallback: str) -> str:
    if target and target.startswith("/") and not target.startswith("//"):
        return target
    return fallback


def webhook_signature(secret: str, body: bytes) -> str:
    return hmac.new(secret.encode(), body, "sha256").hexdigest()


def constant_time_eq(a: str, b: str) -> bool:
    return hmac.compare_digest((a or "").encode(), (b or "").encode())
