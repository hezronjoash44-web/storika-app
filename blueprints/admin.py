import csv
import io
import re
import secrets
from datetime import timedelta
from functools import wraps
from urllib.parse import urlencode

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import and_, func, or_

from extensions import db
from models import (
    PAYMENT_STATUS_LABELS,
    PAYMENT_STATUSES,
    STORY_TYPES,
    Access,
    Admin,
    AdminLog,
    Payment,
    ReadingProgress,
    Season,
    Story,
    Unit,
    unique_slug,
    utcnow,
)
from utils import (
    constant_time_eq,
    date_range,
    day_start,
    delete_cover,
    format_phone,
    grant_access,
    local_phone,
    normalize_phone,
    parse_date,
    parse_int,
    recompute_free_units,
    safe_next,
    save_cover,
    tzs,
)

bp = Blueprint("admin", __name__, url_prefix="/admin")


# --------------------------------------------------------------------- auth
def current_admin():
    admin_id = session.get("admin_id")
    if not admin_id:
        return None
    return db.session.get(Admin, admin_id)


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin_id") or current_admin() is None:
            session.pop("admin_id", None)
            return redirect(url_for("admin.login", next=request.full_path))
        return view(*args, **kwargs)

    return wrapped


def back(default_endpoint: str):
    """Return to the previous admin page only if it is on this host."""
    referrer = request.referrer or ""
    if referrer.startswith(request.host_url):
        return redirect(referrer)
    return redirect(url_for(default_endpoint))


@bp.before_request
def csrf_guard():
    if not current_app.config.get("CSRF_ENABLED", True):
        return None
    if request.method != "POST":
        return None
    expects_token = request.path.startswith("/admin")
    if not expects_token:
        return None
    sent = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
    if not sent or not constant_time_eq(sent, session.get("_csrf", "")):
        abort(400, description="Kipindi chako kimeisha. Tafadhali rudi nyuma kisha ujaribu tena.")
    return None


@bp.route("/login", methods=["GET", "POST"])
def login():
    if session.get("admin_id"):
        return redirect(url_for("admin.dashboard"))

    if request.method == "POST":
        limit, window = current_app.config["LOGIN_LIMIT"]
        key = f"login:{request.remote_addr}"
        # Rate limit only counts failures.
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        admin = Admin.query.filter_by(username=username).first()
        if admin and admin.check_password(password):
            session.clear()
            session["admin_id"] = admin.id
            session["_csrf"] = secrets.token_urlsafe(24)
            session.permanent = True
            flash(f"Karibu tena, {admin.username}.", "success")
            return redirect(
                safe_next(request.args.get("next"), url_for("admin.dashboard"))
            )
        from utils import rate_limited

        if rate_limited(key, limit, window):
            flash("Majaribio mengi ya kuingia yameshindikana. Jaribu tena baada ya dakika chache.", "error")
        else:
            flash("Jina la mtumiaji au neno la siri si sahihi.", "error")

    return render_template("admin/login.html")


@bp.get("/logout")
def logout():
    session.pop("admin_id", None)
    flash("Umetoka kwenye mfumo.", "info")
    return redirect(url_for("admin.login"))


# ---------------------------------------------------------------- dashboard
@bp.get("/")
@admin_required
def dashboard():
    period = request.args.get("period", "month")
    if period not in {"today", "week", "month", "custom", "all"}:
        period = "month"
    start, end = date_range(period, request.args.get("from"), request.args.get("to"))

    success_filter = (
        Payment.status == "successful",
        Payment.paid_at >= start,
        Payment.paid_at < end,
    )

    total = (
        db.session.query(func.coalesce(func.sum(Payment.amount), 0))
        .filter(*success_filter)
        .scalar()
        or 0
    )
    payment_count = Payment.query.filter(*success_filter).count()
    buyer_count = (
        db.session.query(func.count(func.distinct(Payment.phone)))
        .filter(*success_filter)
        .scalar()
        or 0
    )
    pending_count = Payment.query.filter(Payment.status == "pending").count()

    per_story = (
        db.session.query(
            Story,
            func.count(func.distinct(Payment.phone)).label("buyers"),
            func.coalesce(func.sum(Payment.amount), 0).label("revenue"),
        )
        .join(Payment, Payment.story_id == Story.id)
        .filter(*success_filter)
        .group_by(Story.id)
        .order_by(func.sum(Payment.amount).desc())
        .all()
    )

    recent = Payment.query.order_by(Payment.created_at.desc()).limit(10).all()

    return render_template(
        "admin/dashboard.html",
        period=period,
        start=start,
        end=end,
        total=total,
        payment_count=payment_count,
        buyer_count=buyer_count,
        pending_count=pending_count,
        per_story=per_story,
        recent=recent,
    )


@bp.get("/revenue")
@admin_required
def revenue():
    period = request.args.get("period", "month")
    if period not in {"today", "week", "month", "custom", "all"}:
        period = "month"
    start, end = date_range(period, request.args.get("from"), request.args.get("to"))
    q = (request.args.get("q") or "").strip()

    success = and_(
        Payment.status == "successful",
        Payment.paid_at >= start,
        Payment.paid_at < end,
    )

    query = (
        db.session.query(
            Story,
            func.count(func.distinct(Payment.phone)).label("buyers"),
            func.count(Payment.id).label("payments"),
            func.coalesce(func.sum(Payment.amount), 0).label("revenue"),
            func.max(Payment.paid_at).label("last_paid"),
        )
        .outerjoin(Payment, and_(Payment.story_id == Story.id, success))
        .group_by(Story.id)
    )
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Story.title.ilike(like), Story.writer.ilike(like)))

    rows = query.order_by(
        func.coalesce(func.sum(Payment.amount), 0).desc(), Story.title.asc()
    ).all()

    if request.args.get("export") == "csv":
        buffer = io.StringIO()
        buffer.write("\ufeff")  # Excel-friendly UTF-8
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Hadithi",
                "Mwandishi",
                "Aina",
                "Bei (TZS)",
                "Wanunuzi",
                "Malipo yaliyofanikiwa",
                "Zilizokusanywa (TZS)",
                "Malipo ya mwisho",
            ]
        )
        for story, buyers, payments, amount, last_paid in rows:
            writer.writerow(
                [
                    story.title,
                    story.writer,
                    story.type_label,
                    story.price,
                    buyers,
                    payments,
                    amount,
                    last_paid.strftime("%Y-%m-%d %H:%M") if last_paid else "",
                ]
            )
        filename = f"storika-revenue-{utcnow().strftime('%Y%m%d-%H%M')}.csv"
        return Response(
            buffer.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    total = sum(row[3] for row in rows)
    payment_total = sum(row[2] for row in rows)
    selling = sum(1 for row in rows if row[3])
    buyer_query = (
        db.session.query(func.count(func.distinct(Payment.phone)))
        .select_from(Payment)
        .join(Story, Story.id == Payment.story_id)
        .filter(success)
    )
    if q:
        like = f"%{q}%"
        buyer_query = buyer_query.filter(
            or_(Story.title.ilike(like), Story.writer.ilike(like))
        )
    overall_buyers = buyer_query.scalar() or 0

    params = request.args.to_dict(flat=True)
    params.pop("export", None)
    base_qs = urlencode(params)

    return render_template(
        "admin/revenue.html",
        rows=rows,
        period=period,
        start=start,
        end=end,
        q=q,
        total=total,
        payment_total=payment_total,
        selling=selling,
        overall_buyers=overall_buyers,
        base_qs=base_qs,
        args=request.args,
    )


# ------------------------------------------------------------------ stories
def _story_rows():
    buyers = dict(
        db.session.query(Payment.story_id, func.count(func.distinct(Payment.phone)))
        .filter(Payment.status == "successful")
        .group_by(Payment.story_id)
        .all()
    )
    revenue = dict(
        db.session.query(Payment.story_id, func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.status == "successful")
        .group_by(Payment.story_id)
        .all()
    )
    stories = Story.query.order_by(Story.updated_at.desc()).all()
    return [
        {
            "story": story,
            "buyers": buyers.get(story.id, 0),
            "revenue": revenue.get(story.id, 0),
        }
        for story in stories
    ]


@bp.get("/stories")
@admin_required
def stories():
    return render_template("admin/stories.html", rows=_story_rows())


def _story_form_defaults(story):
    if story is None:
        return {
            "title": "",
            "writer": "",
            "synopsis": "",
            "type": "single",
            "price": 3000,
            "free_episodes": 2,
            "status": "draft",
            "story_text": "",
        }
    return {
        "title": story.title,
        "writer": story.writer,
        "synopsis": story.synopsis or "",
        "type": story.type,
        "price": story.price,
        "free_episodes": story.free_episodes,
        "status": story.status,
        "story_text": "",
    }


_BLOCK_SEPARATOR = re.compile(r"(?m)^\s*---+\s*$")
_BLOCK_HEADING = re.compile(r"^#{1,3}\s+(.+)$")


def _parse_story_text(raw: str, story_type: str):
    """Split pasted text into (title, text) blocks.

    Parts and series are separated by a line containing only ``---``.  A block
    may start with a Markdown heading (``## Episode title``) which becomes the
    part/episode title and is removed from the text.  A single story is kept in
    one block; scene-break dashes inside it are not treated as separators.
    """
    raw = (raw or "").replace("\r\n", "\n").strip()
    if not raw:
        return []
    if story_type == "single":
        blocks = [raw]
    else:
        blocks = [block.strip() for block in _BLOCK_SEPARATOR.split(raw)]
    result = []
    for block in blocks:
        if not block:
            continue
        lines = block.splitlines()
        title = ""
        first = lines[0].strip() if lines else ""
        match = _BLOCK_HEADING.match(first)
        if match:
            title = match.group(1).strip()[:200]
            block = "\n".join(lines[1:]).strip()
        if block:
            result.append((title, block))
    return result


@bp.route("/stories/new", methods=["GET", "POST"])
@bp.route("/stories/<int:story_id>/edit", methods=["GET", "POST"])
@admin_required
def story_form(story_id=None):
    story = db.session.get(Story, story_id) if story_id else None
    if story_id and story is None:
        abort(404)

    data = _story_form_defaults(story)
    errors = []

    if request.method == "POST":
        data = {
            "title": (request.form.get("title") or "").strip(),
            "writer": (request.form.get("writer") or "").strip(),
            "synopsis": (request.form.get("synopsis") or "").strip(),
            "type": (request.form.get("type") or "single").strip(),
            "price": (request.form.get("price") or "").strip(),
            "free_episodes": (request.form.get("free_episodes") or "0").strip(),
            "status": story.status if story else "draft",
            "story_text": (request.form.get("story_text") or "").strip(),
        }
        action = request.form.get("action", "draft")

        if not data["title"]:
            errors.append("Jina la hadithi linahitajika.")
        if not data["writer"]:
            errors.append("Jina la mwandishi linahitajika.")
        if data["type"] not in STORY_TYPES:
            errors.append("Chagua aina sahihi ya hadithi.")

        price = parse_int(data["price"])
        if price is None or price < 0:
            errors.append("Bei lazima iwe namba kamili ya TZS (0 kwa bure).")
            price = 0
        free_episodes = parse_int(data["free_episodes"], 2)
        free_episodes = max(0, min(50, free_episodes))

        new_cover = None
        try:
            new_cover = save_cover(request.files.get("cover"))
        except ValueError as exc:
            errors.append(str(exc))

        if errors:
            for message in errors:
                flash(message, "error")
            return render_template(
                "admin/story_form.html", story=story, data=data, errors=errors
            )

        previous_type = story.type if story else None
        previous_cover = story.cover if story else None
        if story is None:
            story = Story(slug=unique_slug(data["title"]))
            db.session.add(story)

        story.title = data["title"]
        story.writer = data["writer"]
        story.synopsis = data["synopsis"]
        story.type = data["type"]
        story.price = price
        story.free_episodes = free_episodes
        story.updated_at = utcnow()

        if new_cover:
            story.cover = new_cover
        if request.form.get("remove_cover") == "1":
            delete_cover(previous_cover)
            delete_cover(new_cover)
            story.cover = None

        if previous_type and previous_type != story.type and story.type != "series":
            # Seasons do not exist for parts/single stories.
            for unit in list(story.units):
                unit.season_id = None
            for season in list(story.seasons):
                db.session.delete(season)

        db.session.flush()

        pasted_units = 0
        if data["story_text"] and story.unit_count == 0:
            blocks = _parse_story_text(data["story_text"], story.type)
            season = None
            if story.type == "series" and blocks:
                season = min(story.seasons, key=lambda s: s.position) if story.seasons else None
                if season is None:
                    season = Season(
                        story_id=story.id, number=1, title="Msimu 1", position=1
                    )
                    db.session.add(season)
                    db.session.flush()
            for index, (block_title, text) in enumerate(blocks, start=1):
                if story.type == "series":
                    fallback_title = f"Kipindi {index}"
                elif story.type == "parts":
                    fallback_title = f"Sehemu {index}"
                else:
                    fallback_title = story.title
                unit = Unit(
                    number=index,
                    title=block_title or fallback_title,
                    text=text,
                    position=index,
                )
                unit.season = season
                story.units.append(unit)
                pasted_units += 1
            if pasted_units:
                db.session.flush()
                noun = (
                    "kipindi" if story.type == "series" else "sehemu"
                ) if story.type != "single" else "hadithi"
                flash(
                    f"Maandishi yaliyobandikwa yameongezwa kama {noun} {pasted_units}.",
                    "success",
                )

        recompute_free_units(story)

        if action == "publish":
            if story.unit_count == 0:
                flash(
                    "Ongeza angalau sehemu au kipindi kimoja kabla ya kuchapisha. Imehifadhiwa kama rasimu.",
                    "error",
                )
                story.unpublish()
            else:
                story.publish()
        elif story.status != "published":
            story.status = "draft"

        db.session.commit()
        flash("Hadithi imehifadhiwa.", "success")

        if action == "publish" or story.unit_count == 0:
            return redirect(url_for("admin.story_content", story_id=story.id))
        return redirect(url_for("admin.stories"))

    return render_template("admin/story_form.html", story=story, data=data, errors=errors)


@bp.post("/stories/<int:story_id>/publish")
@admin_required
def publish_story(story_id):
    story = db.session.get(Story, story_id) or abort(404)
    if story.unit_count == 0:
        flash("Ongeza angalau sehemu au kipindi kimoja kabla ya kuchapisha.", "error")
    else:
        recompute_free_units(story)
        story.publish()
        db.session.commit()
        flash(f"“{story.title}” imechapishwa.", "success")
    return back("admin.stories")


@bp.post("/stories/<int:story_id>/unpublish")
@admin_required
def unpublish_story(story_id):
    story = db.session.get(Story, story_id) or abort(404)
    story.unpublish()
    db.session.commit()
    flash(f"“{story.title}” sasa ni rasimu.", "info")
    return back("admin.stories")


def _renumber_units(story: Story):
    if story.type == "series":
        for season in story.seasons:
            units = sorted(
                [u for u in story.units if u.season_id == season.id],
                key=lambda u: u.position,
            )
            for index, unit in enumerate(units, start=1):
                unit.number = index
    else:
        for index, unit in enumerate(story.ordered_units, start=1):
            unit.number = index


def _delete_progress_for_units(units):
    ids = [u.id for u in units if u.id]
    if ids:
        ReadingProgress.query.filter(ReadingProgress.unit_id.in_(ids)).delete(
            synchronize_session=False
        )


@bp.route("/stories/<int:story_id>/content", methods=["GET", "POST"])
@admin_required
def story_content(story_id):
    story = db.session.get(Story, story_id) or abort(404)
    units = story.ordered_units

    if request.method == "POST":
        action = request.form.get("action")

        if action == "add_season":
            number = max([s.number for s in story.seasons], default=0) + 1
            title = (request.form.get("title") or "").strip() or f"Msimu {number}"
            season = Season(
                story_id=story.id,
                number=number,
                title=title,
                position=max([s.position for s in story.seasons], default=0) + 1,
            )
            db.session.add(season)
            db.session.commit()
            flash(f"Msimu {number} umeongezwa.", "success")

        elif action == "add_unit":
            title = (request.form.get("title") or "").strip()
            text = (request.form.get("text") or "").strip()
            season_id = parse_int(request.form.get("season_id"))
            season = None
            if story.type == "series":
                season = db.session.get(Season, season_id) if season_id else None
                if season is None or season.story_id != story.id:
                    flash("Chagua msimu kwa kipindi hiki.", "error")
                    return redirect(url_for("admin.story_content", story_id=story.id))
            if not title or not text:
                flash("Jina na maandishi ya kipindi vinahitajika.", "error")
                return redirect(url_for("admin.story_content", story_id=story.id))

            position = max([u.position for u in story.units], default=0) + 1
            if season is not None:
                number = (
                    max(
                        [u.number for u in story.units if u.season_id == season.id],
                        default=0,
                    )
                    + 1
                )
            else:
                number = len(story.units) + 1
            unit = Unit(
                story_id=story.id,
                season_id=season.id if season else None,
                number=number,
                title=title,
                text=text,
                position=position,
            )
            db.session.add(unit)
            db.session.commit()
            recompute_free_units(story)
            db.session.commit()
            flash("Sehemu ya kusoma imeongezwa.", "success")

        elif action == "update_unit":
            unit = db.session.get(Unit, parse_int(request.form.get("unit_id")))
            if unit is None or unit.story_id != story.id:
                abort(404)
            unit.title = (request.form.get("title") or unit.title).strip()
            unit.text = (request.form.get("text") or "").strip()
            db.session.commit()
            recompute_free_units(story)
            db.session.commit()
            flash("Sehemu ya kusoma imehaririwa.", "success")

        elif action == "delete_unit":
            unit = db.session.get(Unit, parse_int(request.form.get("unit_id")))
            if unit is None or unit.story_id != story.id:
                abort(404)
            _delete_progress_for_units([unit])
            db.session.delete(unit)
            db.session.commit()
            _renumber_units(story)
            db.session.commit()
            flash("Sehemu ya kusoma imefutwa.", "info")

        elif action == "delete_season":
            season = db.session.get(Season, parse_int(request.form.get("season_id")))
            if season is None or season.story_id != story.id:
                abort(404)
            _delete_progress_for_units(season.units)
            db.session.delete(season)
            db.session.commit()
            _renumber_units(story)
            db.session.commit()
            flash("Msimu umefutwa.", "info")

        elif action == "move_unit":
            unit = db.session.get(Unit, parse_int(request.form.get("unit_id")))
            if unit is None or unit.story_id != story.id:
                abort(404)
            direction = request.form.get("direction")
            ordered = story.ordered_units
            index = next((i for i, u in enumerate(ordered) if u.id == unit.id), None)
            target_index = None
            if index is not None:
                target_index = index - 1 if direction == "up" else index + 1
            if target_index is not None and 0 <= target_index < len(ordered):
                other = ordered[target_index]
                unit.position, other.position = other.position, unit.position
                db.session.commit()
                _renumber_units(story)
                db.session.commit()
                flash("Mpangilio umesasishwa.", "success")

        elif action == "publish":
            if story.unit_count == 0:
                flash("Ongeza angalau sehemu au kipindi kimoja kabla ya kuchapisha.", "error")
            else:
                recompute_free_units(story)
                story.publish()
                db.session.commit()
                flash("Hadithi imechapishwa.", "success")

        elif action == "unpublish":
            story.unpublish()
            db.session.commit()
            flash("Hadithi imeondolewa kwenye uchapishaji. Wasomaji hawawezi kuiona tena.", "info")

        elif action == "delete_story":
            if story.payments.count() or story.accesses.count():
                flash(
                    "Hadithi hii ina malipo au kumbukumbu za ufikiaji. Ondoa uchapishaji badala ya kuifuta.",
                    "error",
                )
            else:
                delete_cover(story.cover)
                db.session.delete(story)
                db.session.commit()
                flash("Hadithi imefutwa.", "info")
                return redirect(url_for("admin.stories"))

        return redirect(url_for("admin.story_content", story_id=story.id))

    groups = []
    if story.type == "series":
        season_ids = {s.id for s in story.seasons}
        for season in story.seasons:
            groups.append(
                {
                    "season": season,
                    "units": [u for u in units if u.season_id == season.id],
                }
            )
        leftovers = [u for u in units if u.season_id not in season_ids]
        if leftovers:
            groups.append({"season": None, "units": leftovers})
    else:
        groups = [{"season": None, "units": units}]

    return render_template(
        "admin/story_content.html",
        story=story,
        groups=groups,
        units=units,
        money=tzs,
    )


# --------------------------------------------------------- buyers & payments
def _payment_query(args):
    query = Payment.query.join(Story, Payment.story_id == Story.id)
    text = (args.get("q") or "").strip()
    if text:
        conditions = [
            Payment.order_reference.ilike(f"%{text}%"),
            Payment.provider_tx_id.ilike(f"%{text}%"),
        ]
        digits = re.sub(r"\D", "", text)
        if digits:
            conditions.append(Payment.phone.ilike(f"%{digits}%"))
            if digits.startswith("0") and len(digits) > 1:
                conditions.append(Payment.phone.ilike(f"%255{digits[1:]}%"))
        phone = normalize_phone(text)
        if phone:
            conditions.append(Payment.phone == phone)
        query = query.filter(or_(*conditions))

    story_id = parse_int(args.get("story"))
    if story_id:
        query = query.filter(Payment.story_id == story_id)

    status = (args.get("status") or "").strip()
    if status in PAYMENT_STATUSES:
        query = query.filter(Payment.status == status)

    start = parse_date(args.get("from"))
    end = parse_date(args.get("to"))
    if start:
        query = query.filter(Payment.created_at >= day_start(start))
    if end:
        query = query.filter(Payment.created_at < day_start(end + timedelta(days=1)))

    return query


def _csv_rows(payments):
    for payment in payments:
        access = Access.query.filter_by(
            phone=payment.phone, story_id=payment.story_id
        ).first()
        yield [
            payment.order_reference,
            payment.created_at.strftime("%Y-%m-%d %H:%M"),
            payment.phone,
            payment.story.title if payment.story else "",
            payment.story.writer if payment.story else "",
            payment.network,
            payment.amount,
            payment.status,
            payment.provider_tx_id or "",
            access.source if access else "none",
            access.granted_at.strftime("%Y-%m-%d %H:%M") if access else "",
            (payment.message or "")[:200],
        ]


@bp.get("/buyers")
@admin_required
def buyers():
    query = _payment_query(request.args)

    if request.args.get("export") == "csv":
        payments = query.order_by(Payment.created_at.desc()).limit(20000).all()
        buffer = io.StringIO()
        buffer.write("\ufeff")  # Excel-friendly UTF-8
        writer = csv.writer(buffer)
        writer.writerow(
            [
                "Kumbukumbu ya oda",
                "Tarehe",
                "Namba ya simu",
                "Hadithi",
                "Mwandishi",
                "Mtandao",
                "Kiasi (TZS)",
                "Hali ya malipo",
                "Namba ya muamala ya ClickPesa",
                "Chanzo cha ufikiaji",
                "Ufikiaji uliotolewa lini",
                "Ujumbe",
            ]
        )
        writer.writerows(_csv_rows(payments))
        filename = f"storika-payments-{utcnow().strftime('%Y%m%d-%H%M')}.csv"
        return Response(
            buffer.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    page = max(1, parse_int(request.args.get("page"), 1) or 1)
    pagination = query.order_by(Payment.created_at.desc()).paginate(
        page=page, per_page=50, error_out=False
    )

    access_map = {}
    for payment in pagination.items:
        key = f"{payment.phone}:{payment.story_id}"
        if key not in access_map:
            access_map[key] = Access.query.filter_by(
                phone=payment.phone, story_id=payment.story_id
            ).first()

    success_total = (
        query.with_entities(func.coalesce(func.sum(Payment.amount), 0))
        .filter(Payment.status == "successful")
        .scalar()
        or 0
    )

    params = request.args.to_dict(flat=True)
    params.pop("page", None)
    params.pop("export", None)
    base_qs = urlencode(params)

    return render_template(
        "admin/buyers.html",
        pagination=pagination,
        access_map=access_map,
        stories=Story.query.order_by(Story.title).all(),
        success_total=success_total,
        args=request.args,
        base_qs=base_qs,
    )


@bp.post("/payments/<int:payment_id>/check")
@admin_required
def check_payment(payment_id):
    payment = db.session.get(Payment, payment_id) or abort(404)
    from payments import refresh_payment

    before = payment.status
    refresh_payment(payment)
    if payment.status == "successful":
        flash(
            f"{payment.order_reference}: malipo yamethibitishwa na ufikiaji umetolewa.",
            "success",
        )
    elif before == payment.status:
        flash(
            f"{payment.order_reference}: bado {PAYMENT_STATUS_LABELS.get(payment.status, payment.status)}. Jaribu tena baadaye.",
            "info",
        )
    else:
        flash(
            f"{payment.order_reference}: imewekwa kama {PAYMENT_STATUS_LABELS.get(payment.status, payment.status)}.",
            "info",
        )
    return back("admin.buyers")


@bp.post("/payments/<int:payment_id>/grant")
@admin_required
def grant_from_payment(payment_id):
    payment = db.session.get(Payment, payment_id) or abort(404)
    note = (
        request.form.get("note") or f"Umetolewa kupitia malipo {payment.order_reference}"
    ).strip()
    access, created = grant_access(
        payment.phone,
        payment.story,
        source="admin",
        admin=current_admin(),
        note=note,
    )
    if created:
        flash(f"Ufikiaji umetolewa kwa {format_phone(payment.phone)}.", "success")
    else:
        flash("Namba hiyo tayari ina ufikiaji wa hadithi hii.", "info")
    return back("admin.buyers")


# -------------------------------------------------------------------- grant
@bp.route("/grant", methods=["GET", "POST"])
@admin_required
def grant():
    if request.method == "POST":
        phone = normalize_phone(request.form.get("phone"))
        story = db.session.get(Story, parse_int(request.form.get("story_id")))
        note = (request.form.get("note") or "").strip()

        if not phone:
            flash("Weka namba sahihi ya Tanzania, kwa mfano 0712 345 678.", "error")
        elif story is None:
            flash("Chagua hadithi.", "error")
        elif not note:
            flash("Ongeza maelezo mafupi yanayoeleza kwa nini ufikiaji unatolewa.", "error")
        else:
            access, created = grant_access(
                phone,
                story,
                source="admin",
                admin=current_admin(),
                note=note,
            )
            if created:
                flash(
                    f"Ufikiaji umetolewa kwa {format_phone(phone)} kwa “{story.title}”.",
                    "success",
                )
            else:
                flash("Namba hiyo tayari ilikuwa na ufikiaji wa hadithi hii.", "info")
            return redirect(url_for("admin.grant", q=local_phone(phone)))

        return redirect(url_for("admin.grant"))

    q = (request.args.get("q") or "").strip()
    payments = []
    accesses = []
    if q:
        payments = (
            _payment_query({"q": q})
            .order_by(Payment.created_at.desc())
            .limit(50)
            .all()
        )
        phone = normalize_phone(q)
        if phone:
            accesses = (
                Access.query.filter_by(phone=phone)
                .order_by(Access.granted_at.desc())
                .all()
            )

    recent_grants = (
        AdminLog.query.filter_by(action="grant_access")
        .order_by(AdminLog.created_at.desc())
        .limit(15)
        .all()
    )

    return render_template(
        "admin/grant.html",
        q=q,
        payments=payments,
        accesses=accesses,
        stories=Story.query.order_by(Story.title).all(),
        recent_grants=recent_grants,
    )
