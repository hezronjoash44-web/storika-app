import os
import re
import secrets

import click
from flask import (
    Flask,
    current_app,
    jsonify,
    render_template,
    request,
    send_from_directory,
    session,
)
from werkzeug.exceptions import HTTPException  # noqa: F401
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config
from extensions import db
from models import (
    ACCESS_SOURCE_LABELS,
    PAYMENT_STATUS_LABELS,
    STORY_TYPE_SHORT,
    SW_MONTHS,
    utcnow,
)
from payments.base import network_display_name, network_logo
from utils import (
    cover_url,
    format_phone,
    get_reader_phone,
    local_phone,
    tzs,
)


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=False)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Vercel terminates TLS and forwards the original scheme/host.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    db.init_app(app)

    from blueprints.admin import bp as admin_bp
    from blueprints.payments import bp as payments_bp
    from blueprints.public import bp as public_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(admin_bp)

    # ------------------------------------------------------------- Jinja globals
    # Macros imported with `{% from %}` do not receive context processors, so
    # helpers used inside macros must live in the Jinja globals.
    app.jinja_env.globals.update(
        local_phone=local_phone,
        format_phone=format_phone,
        cover_for=cover_url,
        csrf_token=lambda: session.get("_csrf", ""),
        SALES_OPEN=app.config.get("SALES_OPEN", True),
    )

    # ------------------------------------------------------------- session/CSRF
    @app.before_request
    def ensure_csrf_token():
        if current_app.config.get("CSRF_ENABLED", True) and "_csrf" not in session:
            session["_csrf"] = secrets.token_urlsafe(24)

    # ------------------------------------------------------------------ filters
    @app.template_filter("tzs")
    def _tzs(value):
        return tzs(value)

    @app.template_filter("phone_fmt")
    def _phone_fmt(value):
        return format_phone(value)

    @app.template_filter("local_phone")
    def _local_phone(value):
        return local_phone(value)

    @app.template_filter("network_name")
    def _network_name(value):
        return network_display_name(value)

    @app.template_filter("network_logo")
    def _network_logo(value):
        return network_logo(value)

    @app.template_filter("status_label")
    def _status_label(value):
        return PAYMENT_STATUS_LABELS.get(value, value)

    @app.template_filter("access_label")
    def _access_label(value):
        return ACCESS_SOURCE_LABELS.get(value, value)

    def _swahili_date(value, fmt):
        if not value:
            return "—"
        text = value.strftime(fmt)
        for english, swahili in SW_MONTHS.items():
            text = re.sub(rf"\b{english}\b", swahili, text)
        return text

    @app.template_filter("dt")
    def _dt(value, fmt="%d %b %Y, %H:%M"):
        return _swahili_date(value, fmt)

    @app.template_filter("d")
    def _d(value, fmt="%d %b %Y"):
        return _swahili_date(value, fmt)

    # --------------------------------------------------------- template context
    @app.context_processor
    def inject_globals():
        from payments.service import networks

        try:
            network_options = networks()
        except Exception:  # pragma: no cover - config problem should not break pages
            network_options = []

        admin_user = None
        try:
            from blueprints.admin import current_admin

            admin_user = current_admin()
        except Exception:  # pragma: no cover
            admin_user = None

        return {
            "current_phone": get_reader_phone(),
            "network_options": network_options,
            "story_type_short": STORY_TYPE_SHORT,
            "cover_for": cover_url,
            "csrf_token": lambda: session.get("_csrf", ""),
            "admin_user": admin_user,
            "now": utcnow,
        }

    # ------------------------------------------------------------------ errors
    @app.errorhandler(404)
    def not_found(error):
        return render_template("error.html", code=404, message="Ukurasa huu haukupatikana."), 404

    @app.errorhandler(400)
    def bad_request(error):
        message = getattr(error, "description", "Ombi hilo lilikuwa na hitilafu.")
        return render_template("error.html", code=400, message=message), 400

    @app.errorhandler(403)
    def forbidden(error):
        return render_template("error.html", code=403, message="Huna ufikiaji wa ukurasa huu."), 403

    @app.errorhandler(413)
    def too_large(error):
        return render_template("error.html", code=413, message="Faili hilo ni kubwa mno (kiwango cha juu ni MB 5)."), 413

    @app.errorhandler(500)
    def server_error(error):  # pragma: no cover - safety net
        db.session.rollback()
        return render_template("error.html", code=500, message="Hitilafu imetokea. Tafadhali jaribu tena."), 500

    # -------------------------------------------------------------- PWA/monitor
    @app.get("/sw.js")
    def service_worker():
        response = send_from_directory(app.static_folder, "sw.js")
        response.headers["Cache-Control"] = "no-cache"
        return response

    @app.get("/healthz")
    def healthz():
        try:
            db.session.execute(db.text("SELECT 1"))
            return jsonify(ok=True, time=utcnow().isoformat())
        except Exception:  # pragma: no cover
            return jsonify(ok=False), 503

    # --------------------------------------------------------------- responses
    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "script-src 'self'; connect-src 'self'; font-src 'self'; form-action 'self'; "
            "frame-ancestors 'self'",
        )
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=2592000; includeSubDomains"
            )
        return response

    # ------------------------------------------------------------------- CLI
    @app.cli.command("init-db")
    def init_db_command():
        """Create all database tables."""
        db.create_all()
        click.echo("Database tables created.")

    @app.cli.command("create-admin")
    @click.option("--username", prompt="Admin username")
    @click.option(
        "--password",
        prompt="Admin password",
        hide_input=True,
        confirmation_prompt=True,
    )
    def create_admin_command(username, password):
        """Create an admin account (or reset an existing one's password)."""
        from models import Admin

        admin = Admin.query.filter_by(username=username).first()
        if admin is None:
            admin = Admin(username=username)
            db.session.add(admin)
            action = "created"
        else:
            action = "updated"
        admin.set_password(password)
        db.session.commit()
        click.echo(f"Admin '{username}' {action}.")

    @app.cli.command("seed-demo")
    def seed_demo_command():
        """Load demo stories and a demo admin (development only)."""
        import seed

        seed.seed()

    with app.app_context():
        if app.config.get("AUTO_CREATE_DB", True):
            db.create_all()

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=int(os.environ.get("PORT", "5000")))
