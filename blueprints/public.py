from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    url_for,
)

from extensions import db
from models import STORY_TYPES, Access, CoverImage, ReadingProgress, Story, Unit
from utils import (
    can_read_unit,
    clear_reader_cookie,
    continue_url_for,
    format_phone,
    get_progress,
    get_reader_phone,
    has_access,
    normalize_phone,
    parse_int,
    purchased_story_ids,
    rate_limited,
    save_progress,
    set_reader_cookie,
)

bp = Blueprint("public", __name__)


@bp.get("/")
def index():
    q = (request.args.get("q") or "").strip()
    type_filter = (request.args.get("type") or "").strip()

    query = Story.query.filter(Story.status == "published")
    if q:
        like = f"%{q}%"
        query = query.filter(db.or_(Story.title.ilike(like), Story.writer.ilike(like)))
    if type_filter in STORY_TYPES:
        query = query.filter(Story.type == type_filter)

    stories = query.order_by(Story.published_at.desc(), Story.id.desc()).all()
    phone = get_reader_phone()
    purchased = purchased_story_ids(phone)
    featured = stories[0] if stories and not q and not type_filter else None

    return render_template(
        "index.html",
        stories=stories,
        featured=featured,
        purchased=purchased,
        q=q,
        type_filter=type_filter,
    )


@bp.get("/story/<int:story_id>")
def story_detail(story_id):
    story = db.session.get(Story, story_id)
    if story is None or not story.is_published:
        abort(404)

    phone = get_reader_phone()
    access = has_access(phone, story)
    progress = get_progress(phone, story)
    units = story.ordered_units

    season_ids = {s.id for s in story.seasons}
    groups = []
    if story.type == "series":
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

    readable = {u.id for u in units if access or u.is_free or story.is_free}
    first_readable = next((u for u in units if u.id in readable), None)
    modal_open = bool(request.args.get("unlock")) and not access and not story.is_free

    return render_template(
        "story.html",
        story=story,
        access=access,
        progress=progress,
        groups=groups,
        readable=readable,
        first_readable=first_readable,
        continue_url=continue_url_for(story, phone),
        modal_open=modal_open,
        phone=phone,
    )


@bp.get("/covers/<path:filename>")
def cover_image(filename):
    """Serve cover art from the database, with a local-file fallback."""
    if not filename or "/" in filename or "\\" in filename or filename.startswith("."):
        abort(404)
    cover = CoverImage.query.filter_by(filename=filename).first()
    if cover is not None:
        response = Response(cover.data, mimetype="image/jpeg")
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response
    folder = current_app.config["UPLOAD_FOLDER"]
    return send_from_directory(folder, filename, max_age=31536000)


@bp.get("/read/<int:unit_id>")
def read_unit(unit_id):
    unit = db.session.get(Unit, unit_id)
    if unit is None:
        abort(404)
    story = unit.story
    if story is None or not story.is_published:
        abort(404)

    phone = get_reader_phone()
    if not can_read_unit(phone, unit):
        # The text is never rendered before this check passes.
        return redirect(
            url_for("public.story_detail", story_id=story.id, unlock=unit.id)
        )

    if phone:
        save_progress(phone, unit)

    units = story.ordered_units
    try:
        index = next(i for i, u in enumerate(units) if u.id == unit.id)
    except StopIteration:
        index = 0

    prev_unit = units[index - 1] if index > 0 else None
    next_unit = units[index + 1] if index + 1 < len(units) else None
    prev_readable = prev_unit is not None and can_read_unit(phone, prev_unit)
    next_readable = next_unit is not None and can_read_unit(phone, next_unit)

    return render_template(
        "reader.html",
        story=story,
        unit=unit,
        prev_unit=prev_unit,
        next_unit=next_unit,
        prev_readable=prev_readable,
        next_readable=next_readable,
        index=index,
        total=len(units),
        percent=round((index + 1) / max(1, len(units)) * 100),
        phone=phone,
    )


@bp.route("/my-stories", methods=["GET", "POST"])
def my_stories():
    phone = get_reader_phone()
    entered = ""

    if request.method == "POST":
        entered = (request.form.get("phone") or "").strip()
        limit, window = current_app.config["LOOKUP_LIMIT"]
        if rate_limited(f"lookup:{request.remote_addr}", limit, window):
            flash("Umetafuta mara nyingi mno. Tafadhali subiri dakika chache kisha ujaribu tena.", "error")
        else:
            candidate = normalize_phone(entered)
            if not candidate:
                flash(
                    "Weka namba sahihi ya simu ya Tanzania, kwa mfano 0712 345 678.",
                    "error",
                )
            else:
                found = (
                    Access.query.join(Story)
                    .filter(
                        Access.phone == candidate,
                        Story.status == "published",
                    )
                    .count()
                )
                if not found:
                    flash(
                        "Hakuna hadithi zilizopatikana kwa namba hii. Angalia namba kisha ujaribu tena.",
                        "error",
                    )
                else:
                    response = redirect(url_for("public.my_stories"))
                    set_reader_cookie(response, candidate)
                    flash("Karibu tena. Hizi hapa hadithi zako.", "success")
                    return response

    items = []
    if phone:
        accesses = (
            Access.query.join(Story)
            .filter(Access.phone == phone, Story.status == "published")
            .order_by(Access.granted_at.desc())
            .all()
        )
        for access in accesses:
            story = access.story
            progress = get_progress(phone, story)
            items.append(
                {
                    "access": access,
                    "story": story,
                    "progress": progress,
                    "continue_url": continue_url_for(story, phone),
                }
            )

    return render_template(
        "my_stories.html",
        items=items,
        phone=phone,
        entered=entered,
        pretty_phone=format_phone(phone),
    )


@bp.get("/my-stories/forget")
def forget_number():
    response = redirect(url_for("public.my_stories"))
    clear_reader_cookie(response)
    flash("Kifaa hiki hakikumbuki namba yako tena.", "info")
    return response


@bp.post("/api/progress")
def api_progress():
    phone = get_reader_phone()
    if not phone:
        return jsonify(ok=False, error="Hakuna namba ya msomaji kwenye kifaa hiki."), 401
    data = request.get_json(silent=True) or request.form
    unit = db.session.get(Unit, parse_int(data.get("unit_id")))
    if unit is None:
        return jsonify(ok=False, error="Sehemu hii haijulikani."), 404
    if not can_read_unit(phone, unit):
        return jsonify(ok=False, error="Haijafunguliwa."), 403
    save_progress(phone, unit)
    return jsonify(ok=True)
