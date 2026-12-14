"""Application configuration.

Every value can be overridden with an environment variable of the same name,
which is how the app is configured on a real server.  Defaults are safe for
local development only.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


ON_VERCEL = bool(os.environ.get("VERCEL"))
ON_RENDER = bool(os.environ.get("RENDER"))
IS_DEPLOYED = ON_VERCEL or ON_RENDER


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "dev-only-secret-change-me")
    if IS_DEPLOYED and SECRET_KEY == "dev-only-secret-change-me":
        raise RuntimeError(
            "SECRET_KEY is required in production. Generate one with: "
            'python -c "import secrets;print(secrets.token_hex(32))"'
        )

    SQLALCHEMY_DATABASE_URI = os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'storika.db'}"
    )
    # Hosted filesystems are read-only or ephemeral, so SQLite cannot be used
    # there.  Fail loudly at build time instead of 500-ing on every request.
    if IS_DEPLOYED and not os.environ.get("DATABASE_URL"):
        raise RuntimeError(
            "DATABASE_URL is required in production. Create a free Postgres "
            "database (Neon, Supabase), then add its pooled connection string "
            "as the DATABASE_URL environment variable."
        )
    # Flask-SQLAlchemy accepts postgres:// but SQLAlchemy 2 wants postgresql://
    if SQLALCHEMY_DATABASE_URI.startswith("postgres://"):
        SQLALCHEMY_DATABASE_URI = SQLALCHEMY_DATABASE_URI.replace(
            "postgres://", "postgresql://", 1
        )

    SQLALCHEMY_TRACK_MODIFICATIONS = False
    if ON_VERCEL:
        # Serverless instances must not hold idle connections; the Postgres
        # provider (Neon/Supabase) pools connections on its side.
        from sqlalchemy.pool import NullPool

        SQLALCHEMY_ENGINE_OPTIONS = {"poolclass": NullPool, "pool_pre_ping": True}
    else:
        SQLALCHEMY_ENGINE_OPTIONS = {
            "pool_pre_ping": True,
            "pool_recycle": 300,
        }

    UPLOAD_FOLDER = os.environ.get(
        "UPLOAD_FOLDER", str(BASE_DIR / "static" / "uploads")
    )
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024  # 5 MB cover uploads

    # ---------------------------------------------------------------- payments
    # "mock" lets the whole flow run locally with no merchant account.
    # On Vercel payments default to the real ClickPesa integration, because a
    # mock provider would hand out paid stories for free.  Set
    # ALLOW_MOCK_PAYMENTS=1 only for a private demo deployment.
    PAYMENT_PROVIDER = os.environ.get(
        "PAYMENT_PROVIDER", "clickpesa" if IS_DEPLOYED else "mock"
    ).strip().lower()
    if IS_DEPLOYED and PAYMENT_PROVIDER == "mock" and not _env_bool("ALLOW_MOCK_PAYMENTS"):
        raise RuntimeError(
            "PAYMENT_PROVIDER=mock would give stories away for free in production. "
            "Configure ClickPesa, or set ALLOW_MOCK_PAYMENTS=1 for a demo deployment."
        )

    MOCK_PAYMENT_DELAY = float(os.environ.get("MOCK_PAYMENT_DELAY", "5"))
    MOCK_WEBHOOK_SECRET = os.environ.get("MOCK_WEBHOOK_SECRET", "mock-webhook-secret")

    CLICKPESA_BASE_URL = os.environ.get(
        "CLICKPESA_BASE_URL", "https://api.clickpesa.com"
    ).rstrip("/")
    CLICKPESA_CLIENT_ID = os.environ.get("CLICKPESA_CLIENT_ID", "")
    CLICKPESA_API_KEY = os.environ.get("CLICKPESA_API_KEY", "")
    CLICKPESA_CHECKSUM_SECRET = os.environ.get("CLICKPESA_CHECKSUM_SECRET", "")
    CLICKPESA_CURRENCY = os.environ.get("CLICKPESA_CURRENCY", "TZS")
    CLICKPESA_STATUS_PATH = os.environ.get(
        "CLICKPESA_STATUS_PATH", "/third-parties/payment-status/{reference}"
    )
    CLICKPESA_CHECKSUM_HEADER = os.environ.get(
        "CLICKPESA_CHECKSUM_HEADER", "X-ClickPesa-Checksum"
    )
    # Comma separated, in the order they should appear in the payment modal.
    CLICKPESA_NETWORKS = os.environ.get(
        "CLICKPESA_NETWORKS", "M-Pesa,Mixx by Yas,Airtel Money,HaloPesa"
    )

    # ---------------------------------------------------------------- sessions
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _env_bool(
        "SESSION_COOKIE_SECURE", IS_DEPLOYED
    )
    PREFERRED_URL_SCHEME = os.environ.get(
        "PREFERRED_URL_SCHEME", "https" if IS_DEPLOYED else "http"
    )
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 12  # admin session
    CSRF_ENABLED = _env_bool("CSRF_ENABLED", True)
    AUTO_CREATE_DB = _env_bool("AUTO_CREATE_DB", True)
    # While a free preview is being prepared, checkout can be closed without
    # touching the code; the Buy buttons are replaced by a short notice.
    SALES_OPEN = _env_bool("SALES_OPEN", True)

    READER_COOKIE_MAX_AGE = 60 * 60 * 24 * 400  # remember the reader's number
    NEW_LABEL_DAYS = 7
    PAYMENT_EXPIRY_MINUTES = int(os.environ.get("PAYMENT_EXPIRY_MINUTES", "30"))
    MAX_ACTIVE_PENDING_PAYMENTS = int(
        os.environ.get("MAX_ACTIVE_PENDING_PAYMENTS", "3")
    )

    # Rate limits (attempts / window in seconds)
    LOOKUP_LIMIT = (12, 10 * 60)
    PAYMENT_LIMIT = (20, 10 * 60)
    LOGIN_LIMIT = (8, 10 * 60)

    JSON_SORT_KEYS = False
    TEMPLATES_AUTO_RELOAD = _env_bool("TEMPLATES_AUTO_RELOAD", True)
