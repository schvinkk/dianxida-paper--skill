"""数据库模型与会话管理（SQLAlchemy 2.0，默认 SQLite，可切换 PostgreSQL/MySQL）。"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    select,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="user")  # user | admin
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class Library(Base):
    __tablename__ = "libraries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    scope: Mapped[str] = mapped_column(String(30), nullable=False, default="class")  # class | department | group | other
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    check_credits: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class LibraryMember(Base):
    __tablename__ = "library_members"
    __table_args__ = (UniqueConstraint("library_id", "user_id", name="uq_library_member"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(20), nullable=False, default="member")  # owner | manager | member
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class LibraryDocument(Base):
    __tablename__ = "library_documents"
    __table_args__ = (UniqueConstraint("library_id", "content_hash", name="uq_library_doc_hash"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    library_id: Mapped[int] = mapped_column(ForeignKey("libraries.id", ondelete="CASCADE"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="未命名文档")
    text: Mapped[str] = mapped_column(Text, nullable=False)  # 仅显式入库存全文
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="manual")  # manual | admin_import | check_optin | batch
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class Task(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(30), nullable=False, default="check")  # check | library_batch
    mode: Mapped[str | None] = mapped_column(String(20), nullable=True)  # vertical | horizontal（library_batch）
    check_types: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    library_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    file_name_masked: Mapped[str] = mapped_column(String(120), nullable=False, default="论文文档")
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    document_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending_payment", index=True)
    # pending_payment | queued | running | completed | failed | expired | cancelled
    add_to_library: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    result_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    result_full: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Order(Base):
    __tablename__ = "orders"
    order_no: Mapped[str] = mapped_column(String(40), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    task_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False, default="check")  # check | library_batch | rewrite
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending", index=True)
    # pending | paid | partially_refunded | refunded | failed | cancelled
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    refunded_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pay_method: Mapped[str | None] = mapped_column(String(20), nullable=True)
    gateway: Mapped[str] = mapped_column(String(20), nullable=False, default="mock")
    gateway_trade_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    items: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    meta: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refund_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    refunded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PaymentEvent(Base):
    __tablename__ = "payment_events"
    __table_args__ = (UniqueConstraint("provider", "event_id", name="uq_payment_event"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    event_id: Mapped[str] = mapped_column(String(160), nullable=False)
    order_no: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class PricingConfig(Base):
    __tablename__ = "pricing_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    paperpass_per_1000_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    paperpass_floor_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=140)
    academic_per_1000_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=50)
    private_per_item_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=250)
    aigc_per_1000_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=80)
    rewrite_per_1000_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=200)
    combo_discount_percent: Mapped[int] = mapped_column(Integer, nullable=False, default=10)
    class_package_price_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=15000)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class UpstreamConfig(Base):
    __tablename__ = "upstream_config"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    paperpass_mode: Mapped[str] = mapped_column(String(20), nullable=False, default="mock")  # mock | http
    paperpass_api_url: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    paperpass_token_enc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    paperpass_callback_secret_enc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    zhuque_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    zhuque_api_url: Mapped[str] = mapped_column(String(400), nullable=False, default="")
    zhuque_api_key_enc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PrivacySettings(Base):
    __tablename__ = "privacy_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    text_ttl_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=300)
    allow_user_add_to_library: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    report_retention_days: Mapped[int] = mapped_column(Integer, nullable=False, default=180)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_by: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SchoolProfile(Base):
    __tablename__ = "school_profiles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    builtin_key: Mapped[str | None] = mapped_column(String(40), unique=True, nullable=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    school: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    profile_json: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    source: Mapped[str] = mapped_column(String(40), nullable=False, default="builtin")
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class Complaint(Base):
    __tablename__ = "complaints"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    order_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    contact: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", index=True)  # open | resolved
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    target_type: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    target_id: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    meta: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow, index=True)


class Database:
    def __init__(self, url: str, *, echo: bool = False):
        self.url = url
        is_sqlite = url.startswith("sqlite")
        connect_args = {"check_same_thread": False, "timeout": 30} if is_sqlite else {}
        self.engine: Engine = create_engine(url, echo=echo, future=True, pool_pre_ping=True, connect_args=connect_args)
        if is_sqlite:
            @event.listens_for(self.engine, "connect")
            def _sqlite_pragma(dbapi_conn, _record):  # pragma: no cover - driver callback
                cur = dbapi_conn.cursor()
                try:
                    cur.execute("PRAGMA foreign_keys=ON")
                    cur.execute("PRAGMA busy_timeout=15000")
                    if ":memory:" not in url:
                        cur.execute("PRAGMA journal_mode=WAL")
                finally:
                    cur.close()
        self.SessionLocal = sessionmaker(bind=self.engine, autoflush=False, expire_on_commit=False, class_=Session)

    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)

    def drop_all(self) -> None:
        Base.metadata.drop_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def seed_defaults(self, settings) -> None:
        """初始化默认价格、上游配置、隐私开关、内置学校规则与管理员账号。"""
        from ..profile import get_builtin_profile, list_builtin_profiles
        from .security import encrypt_secret, hash_password

        with self.session() as db:
            if db.get(PricingConfig, 1) is None:
                db.add(PricingConfig(id=1))
            if db.get(PrivacySettings, 1) is None:
                db.add(PrivacySettings(id=1, text_ttl_seconds=max(1, int(settings.text_ttl_seconds))))
            if db.get(UpstreamConfig, 1) is None:
                db.add(
                    UpstreamConfig(
                        id=1,
                        paperpass_mode=settings.paperpass_mode if settings.paperpass_mode in ("mock", "http") else "mock",
                        paperpass_api_url=settings.paperpass_api_url or "",
                        paperpass_token_enc=encrypt_secret(settings.secret_key, settings.paperpass_api_token) if settings.paperpass_api_token else "",
                        paperpass_callback_secret_enc=encrypt_secret(settings.secret_key, settings.paperpass_callback_secret) if settings.paperpass_callback_secret else "",
                        zhuque_enabled=bool(settings.aigc_api_url and settings.aigc_api_key),
                        zhuque_api_url=settings.aigc_api_url or "",
                        zhuque_api_key_enc=encrypt_secret(settings.secret_key, settings.aigc_api_key) if settings.aigc_api_key else "",
                    )
                )
            # 管理员账号
            admin = db.scalar(select(User).where(User.email == settings.admin_email))
            if admin is None:
                db.add(
                    User(
                        email=settings.admin_email,
                        name=settings.admin_name,
                        password_hash=hash_password(settings.admin_password),
                        role="admin",
                        is_active=True,
                    )
                )
            # 内置学校排版规则
            for pid in ("dxat", "generic"):
                existing = db.scalar(select(SchoolProfile).where(SchoolProfile.builtin_key == pid))
                if existing is None:
                    profile = get_builtin_profile(pid)
                    db.add(
                        SchoolProfile(
                            builtin_key=pid,
                            name=str(profile.get("name") or pid),
                            school=str(profile.get("school") or ""),
                            description=str(profile.get("description") or ""),
                            profile_json=profile,
                            source="builtin",
                            is_public=True,
                            created_by=None,
                        )
                    )
            db.flush()