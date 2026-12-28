"""运行时配置（环境变量优先，全部提供安全默认值用于本地演示）。"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


@dataclass
class Settings:
    data_dir: Path
    database_url: str
    secret_key: str = "paperforge-dev-secret-change-me-please-32bytes"
    token_expire_minutes: int = 1440
    admin_email: str = "admin@paperforge.local"
    admin_password: str = "Admin@123456"
    admin_name: str = "平台管理员"
    public_base_url: str = "http://127.0.0.1:8000"
    cors_origins: list[str] = field(default_factory=lambda: ["*"])
    payment_gateway: str = "mock"
    mock_pay_secret: str = "paperforge-mock-secret"
    paperpass_mode: str = "mock"
    paperpass_api_url: str = ""
    paperpass_api_token: str = ""
    paperpass_callback_secret: str = ""
    academic_mailto: str = ""
    academic_timeout: float = 6.0
    aigc_api_url: str = ""
    aigc_api_key: str = ""
    max_upload_mb: int = 30
    text_ttl_seconds: int = 300
    login_rate_limit_per_minute: int = 20
    serve_web: bool = True
    testing: bool = False

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @classmethod
    def from_env(cls, *, overrides: dict | None = None) -> "Settings":
        overrides = overrides or {}
        data_dir = Path(overrides.get("data_dir") or os.getenv("PAPERFORGE_DATA_DIR", str(Path.cwd() / "var")))
        data_dir = Path(data_dir)
        db_url = overrides.get("database_url") or os.getenv("PAPERFORGE_DATABASE_URL") or f"sqlite:///{(data_dir / 'paperforge.db').as_posix()}"
        cors_raw = overrides.get("cors_origins")
        if cors_raw is None:
            env_cors = os.getenv("PAPERFORGE_CORS_ORIGINS", "*")
            cors_raw = [x.strip() for x in env_cors.split(",") if x.strip()] or ["*"]
        settings = cls(
            data_dir=data_dir,
            database_url=str(db_url),
            secret_key=overrides.get("secret_key") or os.getenv("PAPERFORGE_SECRET_KEY", "paperforge-dev-secret-change-me-please-32bytes"),
            token_expire_minutes=int(overrides.get("token_expire_minutes", _env_int("PAPERFORGE_TOKEN_EXPIRE_MINUTES", 1440))),
            admin_email=str(overrides.get("admin_email") or os.getenv("PAPERFORGE_ADMIN_EMAIL", "admin@paperforge.local")).lower(),
            admin_password=str(overrides.get("admin_password") or os.getenv("PAPERFORGE_ADMIN_PASSWORD", "Admin@123456")),
            admin_name=str(overrides.get("admin_name") or os.getenv("PAPERFORGE_ADMIN_NAME", "平台管理员")),
            public_base_url=str(overrides.get("public_base_url") or os.getenv("PAPERFORGE_PUBLIC_BASE_URL", "http://127.0.0.1:8000")).rstrip("/"),
            cors_origins=list(cors_raw),
            payment_gateway=str(overrides.get("payment_gateway") or os.getenv("PAPERFORGE_PAYMENT_GATEWAY", "mock")).lower(),
            mock_pay_secret=str(overrides.get("mock_pay_secret") or os.getenv("PAPERFORGE_MOCK_PAY_SECRET", "paperforge-mock-secret")),
            paperpass_mode=str(overrides.get("paperpass_mode") or os.getenv("PAPERFORGE_PAPERPASS_MODE", "mock")).lower(),
            paperpass_api_url=str(overrides.get("paperpass_api_url") or os.getenv("PAPERFORGE_PAPERPASS_API_URL", "")),
            paperpass_api_token=str(overrides.get("paperpass_api_token") or os.getenv("PAPERFORGE_PAPERPASS_API_TOKEN", "")),
            paperpass_callback_secret=str(overrides.get("paperpass_callback_secret") or os.getenv("PAPERFORGE_PAPERPASS_CALLBACK_SECRET", "")),
            academic_mailto=str(overrides.get("academic_mailto") or os.getenv("PAPERFORGE_ACADEMIC_MAILTO", "")),
            academic_timeout=float(overrides.get("academic_timeout", os.getenv("PAPERFORGE_ACADEMIC_TIMEOUT", "6.0"))),
            aigc_api_url=str(overrides.get("aigc_api_url") or os.getenv("PAPERFORGE_AIGC_API_URL", "")),
            aigc_api_key=str(overrides.get("aigc_api_key") or os.getenv("PAPERFORGE_AIGC_API_KEY", "")),
            max_upload_mb=int(overrides.get("max_upload_mb", _env_int("PAPERFORGE_MAX_UPLOAD_MB", 30))),
            text_ttl_seconds=int(overrides.get("text_ttl_seconds", _env_int("PAPERFORGE_TEXT_TTL_SECONDS", 300))),
            login_rate_limit_per_minute=int(overrides.get("login_rate_limit_per_minute", _env_int("PAPERFORGE_LOGIN_RATE_LIMIT", 20))),
            serve_web=bool(overrides.get("serve_web", True)),
            testing=bool(overrides.get("testing", False)),
        )
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        return settings