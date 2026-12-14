"""Database models for Storika.

Dates are stored as naive UTC.  Formatting happens in the templates/filters.
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db

STORY_TYPES = ("single", "parts", "series")
STORY_TYPE_LABELS = {
    "single": "Hadithi moja",
    "parts": "Hadithi yenye sehemu",
    "series": "Mfululizo",
}
STORY_TYPE_SHORT = {"single": "Moja", "parts": "Sehemu", "series": "Mfululizo"}

PAYMENT_STATUSES = ("pending", "successful", "failed", "expired")
PAYMENT_STATUS_LABELS = {
    "pending": "Inasubiri",
    "successful": "Imefanikiwa",
    "failed": "Imeshindikana",
    "expired": "Imeisha muda",
}
ACCESS_SOURCE_LABELS = {
    "payment": "Malipo",
    "admin": "Msimamizi",
    "none": "Hakuna",
}

# Swahili month abbreviations used by the date filters.
SW_MONTHS = {
    "Jan": "Jan",
    "Feb": "Feb",
    "Mar": "Mac",
    "Apr": "Apr",
    "May": "Mei",
    "Jun": "Jun",
    "Jul": "Jul",
    "Aug": "Ago",
    "Sep": "Sep",
    "Oct": "Okt",
    "Nov": "Nov",
    "Dec": "Des",
}


def utcnow() -> datetime:
    """Naive UTC timestamp, consistent across SQLite and PostgreSQL."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = value.encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value).strip("-").lower()
    return value or "story"


def unique_slug(title: str, story_id: int | None = None) -> str:
    base = slugify(title)[:100]
    candidate = base
    n = 2
    while True:
        query = Story.query.filter_by(slug=candidate)
        if story_id is not None:
            query = query.filter(Story.id != story_id)
        if query.first() is None:
            return candidate
        candidate = f"{base}-{n}"
        n += 1


class Admin(db.Model):
    __tablename__ = "admins"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def set_password(self, raw: str) -> None:
        self.password_hash = generate_password_hash(raw)

    def check_password(self, raw: str) -> bool:
        return check_password_hash(self.password_hash, raw)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Admin {self.username}>"


class Story(db.Model):
    __tablename__ = "stories"

    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(140), unique=True, nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    writer = db.Column(db.String(120), nullable=False)
    cover = db.Column(db.String(255), nullable=True)
    synopsis = db.Column(db.Text, nullable=False, default="")
    type = db.Column(db.String(16), nullable=False, default="single", index=True)
    price = db.Column(db.Integer, nullable=False, default=0)
    free_episodes = db.Column(db.Integer, nullable=False, default=2)
    status = db.Column(db.String(16), nullable=False, default="draft", index=True)
    published_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    seasons = db.relationship(
        "Season",
        back_populates="story",
        cascade="all, delete-orphan",
        order_by="Season.position",
        lazy="selectin",
    )
    units = db.relationship(
        "Unit",
        back_populates="story",
        cascade="all, delete-orphan",
        order_by="Unit.position",
        lazy="selectin",
    )

    # ------------------------------------------------------------------ helpers
    @property
    def is_published(self) -> bool:
        return self.status == "published"

    @property
    def is_new(self) -> bool:
        if not self.published_at or not self.is_published:
            return False
        return self.published_at >= utcnow() - timedelta(days=7)

    @property
    def is_free(self) -> bool:
        return self.price is not None and self.price <= 0

    @property
    def type_label(self) -> str:
        return STORY_TYPE_LABELS.get(self.type, self.type)

    @property
    def type_short(self) -> str:
        return STORY_TYPE_SHORT.get(self.type, self.type)

    @property
    def ordered_units(self):
        return sorted(self.units, key=lambda u: u.position)

    @property
    def first_unit(self):
        units = self.ordered_units
        return units[0] if units else None

    @property
    def unit_count(self) -> int:
        return len(self.units)

    @property
    def free_unit_count(self) -> int:
        return sum(1 for u in self.units if u.is_free)

    def publish(self) -> None:
        self.status = "published"
        self.published_at = utcnow()

    def unpublish(self) -> None:
        self.status = "draft"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Story {self.id} {self.title!r}>"


class CoverImage(db.Model):
    """Cover bytes kept in the database so uploads survive serverless hosts."""

    __tablename__ = "cover_images"

    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), unique=True, nullable=False, index=True)
    data = db.Column(db.LargeBinary, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Season(db.Model):
    __tablename__ = "seasons"

    id = db.Column(db.Integer, primary_key=True)
    story_id = db.Column(db.Integer, db.ForeignKey("stories.id"), nullable=False, index=True)
    number = db.Column(db.Integer, nullable=False, default=1)
    title = db.Column(db.String(200), nullable=False, default="")
    position = db.Column(db.Integer, nullable=False, default=0)

    story = db.relationship("Story", back_populates="seasons")
    units = db.relationship(
        "Unit",
        back_populates="season",
        cascade="all, delete-orphan",
        order_by="Unit.position",
    )


class Unit(db.Model):
    """A part (story with parts) or an episode (series)."""

    __tablename__ = "units"

    id = db.Column(db.Integer, primary_key=True)
    story_id = db.Column(db.Integer, db.ForeignKey("stories.id"), nullable=False, index=True)
    season_id = db.Column(
        db.Integer, db.ForeignKey("seasons.id"), nullable=True, index=True
    )
    number = db.Column(db.Integer, nullable=False, default=1)
    title = db.Column(db.String(200), nullable=False, default="")
    text = db.Column(db.Text, nullable=False, default="")
    is_free = db.Column(db.Boolean, nullable=False, default=False)
    position = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    story = db.relationship("Story", back_populates="units")
    season = db.relationship("Season", back_populates="units")

    @property
    def label(self) -> str:
        if self.story and self.story.type == "series":
            return f"Kipindi {self.number}"
        if self.story and self.story.type == "parts":
            return f"Sehemu {self.number}"
        return "Hadithi"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Unit {self.id} {self.title!r}>"


class Payment(db.Model):
    __tablename__ = "payments"

    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), nullable=False, index=True)
    story_id = db.Column(db.Integer, db.ForeignKey("stories.id"), nullable=False, index=True)
    amount = db.Column(db.Integer, nullable=False)
    network = db.Column(db.String(40), nullable=False)
    order_reference = db.Column(db.String(40), unique=True, nullable=False, index=True)
    provider_tx_id = db.Column(db.String(80), nullable=True)
    status = db.Column(db.String(16), nullable=False, default="pending", index=True)
    message = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)
    paid_at = db.Column(db.DateTime, nullable=True)
    checked_at = db.Column(db.DateTime, nullable=True)

    story = db.relationship("Story", backref=db.backref("payments", lazy="dynamic"))

    @property
    def is_successful(self) -> bool:
        return self.status == "successful"

    @property
    def is_pending(self) -> bool:
        return self.status == "pending"

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Payment {self.order_reference} {self.status}>"


class Access(db.Model):
    __tablename__ = "accesses"
    __table_args__ = (
        db.UniqueConstraint("phone", "story_id", name="uq_access_phone_story"),
    )

    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), nullable=False, index=True)
    story_id = db.Column(db.Integer, db.ForeignKey("stories.id"), nullable=False, index=True)
    source = db.Column(db.String(16), nullable=False, default="payment")  # payment|admin
    payment_id = db.Column(db.Integer, db.ForeignKey("payments.id"), nullable=True)
    note = db.Column(db.String(255), nullable=True)
    granted_by_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True)
    granted_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    story = db.relationship("Story", backref=db.backref("accesses", lazy="dynamic"))
    granted_by = db.relationship("Admin")


class ReadingProgress(db.Model):
    __tablename__ = "reading_progress"
    __table_args__ = (
        db.UniqueConstraint("phone", "story_id", name="uq_progress_phone_story"),
    )

    id = db.Column(db.Integer, primary_key=True)
    phone = db.Column(db.String(20), nullable=False, index=True)
    story_id = db.Column(db.Integer, db.ForeignKey("stories.id"), nullable=False, index=True)
    unit_id = db.Column(db.Integer, db.ForeignKey("units.id"), nullable=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    story = db.relationship("Story")
    unit = db.relationship("Unit")


class AdminLog(db.Model):
    __tablename__ = "admin_logs"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True)
    action = db.Column(db.String(40), nullable=False)
    phone = db.Column(db.String(20), nullable=True, index=True)
    story_id = db.Column(db.Integer, db.ForeignKey("stories.id"), nullable=True)
    note = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    admin = db.relationship("Admin")
    story = db.relationship("Story")
