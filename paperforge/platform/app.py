"""PaperForge FastAPI 应用：多形态平台后端（SaaS API + 自托管 Web 工作台）。

启动：`paperforge serve` 或 `uvicorn paperforge.platform.app:app --host 0.0.0.0 --port 8000`
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Body, Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from starlette.exceptions import HTTPException as StarletteHTTPException

from .. import __product_name__, __version__
from ..aigc import build_external_from_env  # noqa: F401
from ..formatting import FormatError, format_docx
from ..profile import get_builtin_profile, list_builtin_profiles, normalize_profile
from ..providers.paperpass import MockPaperPassProvider, PaperPassClient, PaperPassError, assert_no_cnki
from ..providers.payments import MockPaymentGateway, PaymentGateway, PaymentGatewayError, build_payment_gateway
from ..report import render_check_docx, render_check_html, render_check_md, render_check_pdf
from ..preflight import preflight_document
from ..preflight_docx import render_preflight_docx
from ..references import analyze_references, extract_references_from_document
from ..references_docx import render_references_docx
from ..rewrite import RewriteError, build_llm_from_env, rewrite_docx, rewrite_text
from ..text import DocumentParseError, mask_filename, parse_document
from ..tiers import normalize_tier, premium_on_sale
from .cache import TTLCache
from .database import (
    AuditLog,
    Complaint,
    Library,
    LibraryDocument,
    LibraryMember,
    Order,
    PaymentEvent,
    PricingConfig,
    PrivacySettings,
    SchoolProfile,
    Task,
    UpstreamConfig,
    User,
    iso,
    utcnow,
)
from .multipart import field_one, file_one, parse_bool, parse_json_field, parse_multipart, read_limited_body
from .security import (
    TokenError,
    create_access_token,
    decode_access_token,
    decrypt_secret,
    encrypt_secret,
    hash_password,
    mask_secret,
    validate_email,
    validate_password,
    verify_password,
)
from .services import (
    CHECK_TYPE_LABELS,
    CHECK_TYPE_ORDER,
    MAX_BATCH_DOCS,
    DEFAULT_CLASS_PACKAGE_CREDITS,
    ServiceError,
    activate_zero_amount_order,
    add_audit,
    add_library_document,
    add_library_member,
    admin_refund_order,
    admin_stats,
    bad_request,
    can_manage_library,
    cleanup_expired,
    complaint_to_dict,
    confirm_mock_payment,
    conflict,
    consume_rewrite_order,
    create_check_task,
    create_class_package_order,
    create_library,
    create_library_batch_task,
    create_rewrite_order,
    create_school_profile,
    delete_school_profile,
    delete_task_record,
    forbidden,
    get_pricing,
    get_report_payload,
    get_school_profile_model,
    get_task_for_user,
    latest_task_order,
    library_doc_to_dict,
    library_role,
    library_to_dict,
    list_libraries_for_user,
    list_library_members,
    list_school_profiles,
    not_found,
    order_to_dict,
    parse_requirement_helper,
    pricing_to_dict,
    process_payment_notification,
    public_privacy_payload,
    quote_rewrite,
    remove_library_member,
    require_library,
    retry_task,
    rewrite_hash,
    run_task,
    schedule_order_task,
    start_order_payment,
    task_to_dict,
    task_paid_status,
    update_pricing,
    update_school_profile,
    user_to_dict,
)
from .settings import Settings

logger = logging.getLogger("paperforge.app")


class AppState:
    def __init__(
        self,
        settings: Settings,
        db,
        cache: TTLCache,
        gateway: PaymentGateway,
        *,
        academic_override=None,
        academic_factory=None,
        paperpass_override=None,
        paperpass_factory=None,
        aigc_external_override=None,
        llm_factory=None,
    ):
        self.settings = settings
        self.db = db
        self.cache = cache
        self.gateway = gateway
        self.academic_override = academic_override
        self.academic_factory = academic_factory
        self.paperpass_override = paperpass_override
        self.paperpass_factory = paperpass_factory
        self.aigc_external_override = aigc_external_override
        self.llm_factory = llm_factory
        self.executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="paperforge-task")
        self.stop_event = threading.Event()
        self.login_attempts: dict[str, list[float]] = {}
        self.login_lock = threading.Lock()
        self._schedule_lock = threading.Lock()
        self._scheduled: set[str] = set()

    def schedule(self, task_id: str) -> None:
        with self._schedule_lock:
            if task_id in self._scheduled:
                return
            self._scheduled.add(task_id)

        def _run() -> None:
            try:
                run_task(self, task_id)
            except Exception:
                logger.exception("background task %s crashed", task_id)
            finally:
                with self._schedule_lock:
                    self._scheduled.discard(task_id)

        self.executor.submit(_run)


# ---------------------------------------------------------------------------
# 请求模型
# ---------------------------------------------------------------------------


class RegisterBody(BaseModel):
    email: str
    password: str
    name: str = ""


class LoginBody(BaseModel):
    email: str
    password: str


class PayOrderBody(BaseModel):
    payMethod: str


class MockConfirmBody(BaseModel):
    orderNo: str


class LibraryCreateBody(BaseModel):
    name: str
    description: str = ""
    scope: str = "class"


class LibraryPatchBody(BaseModel):
    name: str | None = None
    description: str | None = None
    scope: str | None = None


class MemberAddBody(BaseModel):
    email: str
    role: str = "member"


class RewriteBody(BaseModel):
    text: str
    mode: str = "balanced"
    orderNo: str | None = None


class ComplaintBody(BaseModel):
    content: str
    orderNo: str | None = None
    contact: str | None = None


class RefundBody(BaseModel):
    amountCents: int | None = None
    reason: str = ""


class ComplaintPatchBody(BaseModel):
    status: str


class ReferencesBody(BaseModel):
    text: str = ""
    format: str = "json"


# ---------------------------------------------------------------------------
# 辅助函数
# ---------------------------------------------------------------------------


async def read_multipart(request: Request, max_bytes: int):
    """读取请求体并在内存中解析 multipart，不创建任何磁盘临时文件。"""
    body = await read_limited_body(request, max_bytes)
    content_type = request.headers.get("content-type") or ""
    return parse_multipart(body, content_type)


def _parse_check_types(raw: str | None) -> list[str]:
    if raw is None or not str(raw).strip():
        raise bad_request("请选择检测类型（paperpass / academic / private / aigc）", "invalid_check_types")
    raw = str(raw).strip()
    if raw.startswith("["):
        try:
            val = json.loads(raw)
        except ValueError as exc:
            raise bad_request("checkTypes 不是合法的 JSON 数组", "invalid_check_types") from exc
        if not isinstance(val, list):
            raise bad_request("checkTypes 必须为数组", "invalid_check_types")
        types = [str(x).strip() for x in val if str(x).strip()]
    else:
        types = [x.strip() for x in re.split(r"[,，\s]+", raw) if x.strip()]
    for t in types:
        if t not in CHECK_TYPE_ORDER:
            raise bad_request(f"不支持的检测类型：{t}", "invalid_check_types")
    if not types:
        raise bad_request("请至少选择一种检测类型", "invalid_check_types")
    return types


def _compact_report(report: dict) -> dict:
    integrity = report.get("integrity") if isinstance(report.get("integrity"), dict) else {}
    compact = {
        "success": report.get("success"),
        "allPassed": report.get("allPassed"),
        "profile": (report.get("profile") or {}).get("id") if isinstance(report.get("profile"), dict) else report.get("profile"),
        "checks": report.get("checks"),
        "counts": report.get("counts"),
        "sectionCount": len(report.get("sections") or []),
        "tocEntryCount": len(report.get("tocEntries") or []),
        "warnings": (report.get("warnings") or [])[:8],
        "missingSections": report.get("missingSections"),
        "integrity": {
            k: integrity.get(k)
            for k in ("preserved", "checkedOriginalParagraphs", "checkedOutputParagraphs", "filledMetadataFields", "normalizedHeadingSpacing", "removedOldTocParagraphs")
            if k in integrity
        },
    }
    return compact


def _short_error(exc: Exception | str, fallback: str = "服务异常") -> str:
    msg = str(exc) if not isinstance(exc, str) else exc
    return (msg or fallback)[:160]


def _authorize_rewrite_order(s: "AppState", user: User, text: str, mode: str, order_no: str | None) -> tuple[str | None, int]:
    """校验已支付改写订单，或在未提供订单时创建待支付订单；不在改写成功前消费订单。"""
    if order_no:
        with s.db.session() as db:
            order = db.get(Order, order_no)
            if order is None or (order.user_id != user.id and user.role != "admin"):
                raise not_found("订单不存在", "order_not_found")
            if order.purpose != "rewrite":
                raise bad_request("该订单不是辅助改写订单", "order_purpose_mismatch")
            if order.status == "pending":
                raise ServiceError("订单尚未支付，请先完成支付", 402, "payment_required", {"orderNo": order.order_no, "amountCents": order.amount_cents})
            if order.status != "paid":
                raise conflict("该订单已退款或已使用，无法再次改写", "order_not_usable")
            if order.consumed_at is not None:
                raise conflict("改写订单已使用，请重新下单", "order_consumed")
            if order.content_hash != rewrite_hash(text, mode):
                raise bad_request("订单与待改写文本或模式不匹配，请重新下单", "rewrite_mismatch")
            return order.order_no, int(order.amount_cents)
    pending_error: ServiceError | None = None
    with s.db.session() as db:
        pricing = get_pricing(db)
        word_count = len(re.sub(r"\s", "", text))
        quote = quote_rewrite(word_count, pricing)
        if quote["totalCents"] > 0:
            order, quote = create_rewrite_order(db, user, text, mode, pricing, s.gateway.name)
            pending_error = ServiceError(
                "需支付后执行改写",
                402,
                "payment_required",
                {"orderNo": order.order_no, "amountCents": quote["totalCents"], "quote": quote, "requiresPayment": True, "mode": mode},
            )
        else:
            return None, 0
    if pending_error is not None:
        raise pending_error
    return None, 0


def _consume_rewrite_order_or_conflict(s: "AppState", order_no: str) -> None:
    with s.db.session() as db:
        order = db.get(Order, order_no)
        if order is None or not consume_rewrite_order(db, order):
            raise conflict("改写订单已使用，请重新下单", "order_consumed")


def _execute_rewrite_text(s: "AppState", user: User, text: str, mode: str, order_no: str | None) -> dict:
    if mode not in ("light", "balanced", "deep"):
        raise bad_request("改写模式仅支持 light / balanced / deep", "invalid_mode")
    if not text.strip():
        raise bad_request("请输入需要改写的文本", "empty_text")
    if len(text) > 60000:
        raise bad_request("单次在线改写最多 60000 个字符，长论文请使用 CLI / Skill 分批处理", "text_too_long")
    order_no, charged = _authorize_rewrite_order(s, user, text, mode, order_no)
    llm = s.llm_factory() if callable(getattr(s, "llm_factory", None)) else build_llm_from_env()
    try:
        result = rewrite_text(text, mode, llm=llm)
    except (RewriteError, ValueError) as exc:
        raise bad_request(str(exc), "rewrite_failed") from exc
    if order_no:
        _consume_rewrite_order_or_conflict(s, order_no)
    out = dict(result)
    out["orderNo"] = order_no
    out["chargedCents"] = charged
    out["paid"] = True
    return out


def premium_is_live(s) -> bool:
    """高级版是否真的可售：上游真的接通（PaperPass 走 http）才算开卖，否则只做「预约」。"""
    try:
        # 测试/二次开发注入的 provider 视为已接通（生产环境无 override）
        if getattr(s, "paperpass_override", None) is not None:
            return True
        with s.db.session() as db:
            up = db.get(UpstreamConfig, 1)
        return bool(premium_on_sale(getattr(s, "settings", None), up))
    except Exception:
        return False


def _upstream_to_dict(up: UpstreamConfig, settings: Settings) -> dict:
    token = decrypt_secret(settings.secret_key, up.paperpass_token_enc)
    cb = decrypt_secret(settings.secret_key, up.paperpass_callback_secret_enc)
    zk = decrypt_secret(settings.secret_key, up.zhuque_api_key_enc)
    return {
        "paperpassMode": up.paperpass_mode,
        "paperpassApiUrl": up.paperpass_api_url,
        "paperpassTokenConfigured": bool(token),
        "paperpassTokenMasked": mask_secret(token) if token else "",
        "paperpassCallbackSecretConfigured": bool(cb),
        "zhuqueEnabled": bool(up.zhuque_enabled),
        "zhuqueApiUrl": up.zhuque_api_url,
        "zhuqueApiKeyConfigured": bool(zk),
        "zhuqueApiKeyMasked": mask_secret(zk) if zk else "",
        "updatedAt": iso(up.updated_at),
        "updatedBy": up.updated_by,
        "note": "Token / API Key 加密存储，仅返回掩码；留空表示保持原值。",
    }


def create_app(
    settings: Settings | None = None,
    *,
    gateway: PaymentGateway | None = None,
    academic_override=None,
    academic_factory=None,
    paperpass_override=None,
    paperpass_factory=None,
    aigc_external_override=None,
    llm_factory=None,
    cache_clock=None,
    start_maintenance: bool | None = None,
) -> FastAPI:
    from .database import Database

    settings = settings or Settings.from_env()
    db = Database(settings.database_url)
    db.create_all()
    db.seed_defaults(settings)
    cache = TTLCache(clock=cache_clock)

    explicit_gateway = gateway is not None
    if gateway is None:
        try:
            gateway = build_payment_gateway(settings.payment_gateway)
        except PaymentGatewayError as exc:
            raise RuntimeError(f"支付网关初始化失败：{exc}") from exc
        if isinstance(gateway, MockPaymentGateway):
            gateway.secret = settings.mock_pay_secret

    state = AppState(
        settings,
        db,
        cache,
        gateway,
        academic_override=academic_override,
        academic_factory=academic_factory,
        paperpass_override=paperpass_override,
        paperpass_factory=paperpass_factory,
        aigc_external_override=aigc_external_override,
        llm_factory=llm_factory,
    )

    if start_maintenance is None:
        start_maintenance = not settings.testing

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_maintenance:
            def _loop() -> None:
                while not state.stop_event.wait(30):
                    try:
                        cleanup_expired(state)
                    except Exception:
                        logger.exception("privacy maintenance cleanup failed")

            threading.Thread(target=_loop, name="paperforge-maintenance", daemon=True).start()
        try:
            yield
        finally:
            state.stop_event.set()
            state.executor.shutdown(wait=False, cancel_futures=False)
            try:
                db.engine.dispose()
            except Exception:
                pass

    app = FastAPI(
        title=f"{__product_name__} API",
        description="论文一站式平台：学校规则排版、查重预检、自建库纵横互查、AIGC 预检、辅助改写、支付订单与后台管理。",
        version=__version__,
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )
    app.state.pf = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-PaperForge-Report", "X-PaperForge-Rewrite-Report"],
    )

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        if request.url.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    # 异常处理 -------------------------------------------------------------
    @app.exception_handler(ServiceError)
    async def _service_error_handler(_request: Request, exc: ServiceError):
        content: dict[str, Any] = {"detail": exc.message, "code": exc.code}
        for k, v in (exc.extra or {}).items():
            content.setdefault(k, v)
        return JSONResponse(status_code=exc.status_code, content=content)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(_request: Request, exc: RequestValidationError):
        errors = []
        for err in exc.errors()[:10]:
            errors.append(
                {
                    "loc": ".".join(str(x) for x in (err.get("loc") or [])),
                    "msg": str(err.get("msg") or "")[:120],
                    "type": str(err.get("type") or "")[:60],
                }
            )
        return JSONResponse(status_code=422, content={"detail": "请求参数校验失败", "code": "validation_error", "errors": errors})

    @app.exception_handler(StarletteHTTPException)
    async def _http_error_handler(_request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "请求失败"
        return JSONResponse(status_code=exc.status_code, content={"detail": detail, "code": "http_error"}, headers=getattr(exc, "headers", None))

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception):
        logger.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": "服务器内部错误，请稍后重试", "code": "internal_error"})

    # 鉴权依赖 -------------------------------------------------------------
    def _st(request: Request) -> AppState:
        return request.app.state.pf

    def get_current_user(request: Request) -> User:
        s = _st(request)
        auth = request.headers.get("authorization") or ""
        if not auth.lower().startswith("bearer "):
            raise ServiceError("请先登录", 401, "unauthorized")
        token = auth[7:].strip()
        if not token:
            raise ServiceError("请先登录", 401, "unauthorized")
        try:
            payload = decode_access_token(token, s.settings.secret_key)
        except TokenError as exc:
            raise ServiceError(str(exc), 401, "unauthorized") from exc
        with s.db.session() as sdb:
            user = sdb.get(User, int(payload["sub"]))
            if user is None or not user.is_active:
                raise ServiceError("账号不存在或已停用", 401, "unauthorized")
            return user

    def get_admin_user(user: User = Depends(get_current_user)) -> User:
        if user.role != "admin":
            raise ServiceError("需要管理员权限", 403, "admin_required")
        return user

    def _rate_limit(s: AppState, request: Request) -> None:
        key = request.client.host if request.client else "unknown"
        now = time.time()
        limit = max(1, int(s.settings.login_rate_limit_per_minute))
        with s.login_lock:
            attempts = [t for t in s.login_attempts.get(key, []) if now - t < 60]
            if len(attempts) >= limit:
                raise ServiceError("操作过于频繁，请稍后再试", 429, "rate_limited")
            attempts.append(now)
            s.login_attempts[key] = attempts

    # ------------------------------------------------------------------
    # 公共接口
    # ------------------------------------------------------------------
    @app.get("/api/health")
    def health(request: Request):
        s = _st(request)
        db_ok = True
        try:
            with s.db.session() as sdb:
                sdb.execute(select(func.count(User.id)))
        except Exception:
            db_ok = False
        return {
            "status": "ok" if db_ok else "degraded",
            "product": __product_name__,
            "version": __version__,
            "time": datetime.now(timezone.utc).isoformat(),
            "database": "ok" if db_ok else "error",
            "paymentGateway": s.gateway.name,
            "cache": s.cache.stats(),
        }

    @app.get("/api/privacy")
    def privacy_public(request: Request):
        return public_privacy_payload(_st(request))

    @app.post("/api/preflight/upload")
    async def preflight_upload(request: Request):
        """免费论文体检：结构与引用规范预检（仅内存解析，不保存原文、不创建任务）。"""
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 2 * 1024 * 1024)
        info = file_one(files, "file")
        if info is None:
            raise bad_request("请上传论文文件（multipart 字段名 file）", "file_required")
        data = info.get("data") or b""
        if not data:
            raise bad_request("上传文件为空", "empty_file")
        if len(data) > s.settings.max_upload_bytes:
            raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
        filename = info.get("filename") or "document.docx"
        try:
            report = preflight_document(data, filename, max_bytes=s.settings.max_upload_bytes)
        except DocumentParseError as exc:
            raise ServiceError(f"文档解析失败：{exc}", 400, "document_parse_error") from exc
        except Exception as exc:
            raise ServiceError("文档解析失败，请确认上传的是有效的 .docx / .pdf / .txt / .md 文件", 400, "document_parse_error") from exc
        fmt = (field_one(fields, "format") or "json").strip().lower()
        if fmt in {"md", "markdown"}:
            return Response(
                content=report["markdown"],
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="paperforge-preflight.md"'},
            )
        if fmt == "docx":
            return Response(
                content=render_preflight_docx(report),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": 'attachment; filename="paperforge-preflight-report.docx"'},
            )
        return report

    def _references_response(report: dict[str, Any], fmt: str) -> Any:
        fmt = (fmt or "json").strip().lower()
        if fmt in {"md", "markdown"}:
            return Response(
                content=report.get("markdown") or "",
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="paperforge-references.md"'},
            )
        if fmt == "docx":
            return Response(
                content=render_references_docx(report),
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers={"Content-Disposition": 'attachment; filename="paperforge-references.docx"'},
            )
        return report

    @app.post("/api/tools/references")
    def references_from_text(body: ReferencesBody):
        """参考文献工坊（公开、仅内存）：粘贴文献列表，输出 GB/T 7714 常见规范化结果。"""
        text = (body.text or "").strip()
        if not text:
            raise bad_request("请粘贴参考文献文本（每行一条，或带 [n] 编号）", "text_required")
        if len(text) > 200_000:
            raise ServiceError("参考文献文本过长（上限约 20 万字符），请分批整理", 413, "text_too_long")
        report = analyze_references(text)
        report["source"] = {"mode": "text", "fileName": "", "format": "txt"}
        report["markdown"] = report.get("markdown") or ""
        return _references_response(report, body.format)

    @app.post("/api/tools/references/upload")
    async def references_upload(request: Request):
        """参考文献工坊（公开、仅内存）：上传论文/文献文件或表单 text 字段。"""
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 2 * 1024 * 1024)
        info = file_one(files, "file")
        text_field = (field_one(fields, "text") or "").strip()
        if info is None and not text_field:
            raise bad_request("请上传论文/文献文件，或粘贴参考文献文本", "file_required")
        source = {"mode": "text", "fileName": "", "format": "txt"}
        if info is not None:
            data = info.get("data") or b""
            if not data:
                raise bad_request("上传文件为空", "empty_file")
            if len(data) > s.settings.max_upload_bytes:
                raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
            filename = info.get("filename") or "references.docx"
            ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
            try:
                text = extract_references_from_document(data, filename, max_bytes=s.settings.max_upload_bytes)
            except DocumentParseError as exc:
                raise ServiceError(f"文档解析失败：{exc}", 400, "document_parse_error") from exc
            except Exception as exc:
                raise ServiceError("文档解析失败，请确认上传的是有效的 .docx / .pdf / .txt / .md 文件", 400, "document_parse_error") from exc
            source = {"mode": "file", "fileName": mask_filename(filename), "format": ext or "txt"}
        else:
            text = text_field
            if len(text) > 200_000:
                raise ServiceError("参考文献文本过长（上限约 20 万字符），请分批整理", 413, "text_too_long")
        report = analyze_references(text)
        report["source"] = source
        return _references_response(report, field_one(fields, "format") or "json")

    @app.get("/api/pricing")
    def pricing_public(request: Request):
        """公开价目（供前端工作台、网站接入方展示，不暴露成本限价之外的后台字段）。"""
        s = _st(request)
        live = premium_is_live(s)
        with s.db.session() as db:
            p = get_pricing(db)
            full = pricing_to_dict(p, premium_live=live)
        return {
            "items": [
                {"key": "paperpass", "label": "PaperPass 公共库", "unit": "per_1000_chars", "unitPriceCents": p.paperpass_per_1000_cents, "unitPriceYuan": full["display"]["paperpassPer1000Yuan"], "note": "按千字计费，不足千字向上取整"},
                {"key": "academic", "label": "公开学术源预检", "unit": "per_1000_chars", "unitPriceCents": p.academic_per_1000_cents, "unitPriceYuan": full["display"]["academicPer1000Yuan"], "note": "OpenAlex / Crossref / Semantic Scholar 题录与摘要比对"},
                {"key": "private", "label": "自建库互查", "unit": "per_document", "unitPriceCents": p.private_per_item_cents, "unitPriceYuan": full["display"]["privatePerItemYuan"], "note": "按篇计费，空库纵向互查同样按篇计费"},
                {"key": "aigc", "label": "AIGC 预检", "unit": "per_1000_chars", "unitPriceCents": p.aigc_per_1000_cents, "unitPriceYuan": full["display"]["aigcPer1000Yuan"], "note": "结果仅供写作自检，不承诺任何第三方检测结论"},
                {"key": "rewrite", "label": "辅助改写", "unit": "per_1000_chars", "unitPriceCents": p.rewrite_per_1000_cents, "unitPriceYuan": full["display"]["rewritePer1000Yuan"], "note": "辅助表达优化，不承诺降低 AIGC 率或保过"},
            ],
            "comboDiscountPercent": p.combo_discount_percent,
            "comboMinItems": 3,
            "classPackagePriceCents": p.class_package_price_cents,
            "classPackagePriceYuan": full["display"]["classPackageYuan"],
            "classPackageCredits": DEFAULT_CLASS_PACKAGE_CREDITS,
            "currency": "CNY",
            # 版本分层：items 是「按检测项」的价目（兼容旧前端），tiers 是「按版本」的 SKU 目录
            "tiers": full["tiers"],
        }

    @app.post("/api/auth/register", status_code=201)
    def register(body: RegisterBody, request: Request):
        s = _st(request)
        _rate_limit(s, request)
        try:
            email = validate_email(body.email)
            password = validate_password(body.password)
        except ValueError as exc:
            raise bad_request(str(exc), "invalid_credentials") from exc
        name = (body.name or "").strip()[:60] or email.split("@")[0]
        with s.db.session() as sdb:
            if sdb.scalar(select(User).where(User.email == email)) is not None:
                raise conflict("该邮箱已注册，请直接登录", "email_exists")
            user = User(email=email, name=name, password_hash=hash_password(password), role="user", is_active=True)
            sdb.add(user)
            sdb.flush()
            add_audit(sdb, user.id, "user_registered", "user", user.id, {})
            token = create_access_token(user.id, user.role, s.settings.secret_key, s.settings.token_expire_minutes)
            return {"token": token, "tokenType": "Bearer", "user": user_to_dict(user)}

    @app.post("/api/auth/login")
    def login(body: LoginBody, request: Request):
        s = _st(request)
        _rate_limit(s, request)
        email = (body.email or "").strip().lower()
        with s.db.session() as sdb:
            user = sdb.scalar(select(User).where(User.email == email))
        if user is None or not verify_password(body.password or "", user.password_hash):
            raise ServiceError("邮箱或密码错误", 401, "invalid_credentials")
        if not user.is_active:
            raise ServiceError("账号已停用，请联系管理员", 403, "account_disabled")
        token = create_access_token(user.id, user.role, s.settings.secret_key, s.settings.token_expire_minutes)
        return {"token": token, "tokenType": "Bearer", "user": user_to_dict(user)}

    @app.get("/api/auth/me")
    def me(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        return {
            "user": user_to_dict(user),
            "permissions": {"admin": user.role == "admin"},
            "paymentGateway": s.gateway.name,
            "mockPaymentEnabled": s.gateway.name == "mock",
        }

    # ------------------------------------------------------------------
    # 支付回调与演示收银台
    # ------------------------------------------------------------------
    def _ack_provider(provider: str, result: dict | None = None):
        if provider in ("alipay", "epay"):
            return PlainTextResponse("success")
        return {"code": "SUCCESS", "message": "成功", "duplicate": bool((result or {}).get("duplicate")), "newlyPaid": bool((result or {}).get("newlyPaid"))}

    async def _handle_payment_notify(provider: str, request: Request):
        s = _st(request)
        prov = (provider or "").lower()
        if s.gateway.name == prov:
            gw = s.gateway
        elif prov == "mock":
            gw = MockPaymentGateway(secret=s.settings.mock_pay_secret)
        elif prov in ("epay", "wechat", "alipay"):
            try:
                gw = build_payment_gateway(prov)
            except Exception as exc:
                raise ServiceError("支付网关未配置或不可用", 400, "payment_gateway_unavailable") from exc
        else:
            raise not_found("未知支付网关", "payment_gateway_not_found")
        try:
            body = await read_limited_body(request, 1024 * 1024)
        except ServiceError:
            raise
        headers = {k: v for k, v in request.headers.items()}
        query = {k: v for k, v in request.query_params.items()}
        try:
            notification = gw.verify_notify(headers=headers, body=body, query=query)
        except PaymentGatewayError as exc:
            raise ServiceError("支付回调验签失败：" + _short_error(exc, "签名无效"), 400, "invalid_notification") from exc
        except Exception as exc:
            raise ServiceError("支付回调处理失败", 400, "invalid_notification") from exc
        if notification.status != "success":
            return _ack_provider(prov)
        result = process_payment_notification(s, notification)
        schedule_order_task(s, result.get("order"))
        return _ack_provider(prov, result)

    @app.get("/api/payments/{provider}/notify")
    async def payment_notify_get(provider: str, request: Request):
        return await _handle_payment_notify(provider, request)

    @app.post("/api/payments/{provider}/notify")
    async def payment_notify_post(provider: str, request: Request):
        return await _handle_payment_notify(provider, request)

    @app.get("/pay/mock/{order_no}", response_class=HTMLResponse)
    def mock_pay_page(order_no: str, request: Request):
        s = _st(request)
        if s.gateway.name != "mock":
            raise not_found("页面不存在", "not_found")
        with s.db.session() as sdb:
            order = sdb.get(Order, order_no)
            if order is None:
                raise not_found("订单不存在", "order_not_found")
            status = order.status
            amount = order.amount_cents
            purpose = order.purpose
        order_js = json.dumps(order_no)
        paid = status != "pending"
        html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PaperForge 演示收银台</title>
<style>body{{margin:0;background:#f3f5fb;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;color:#172033;display:flex;align-items:center;justify-content:center;min-height:100vh}}
.card{{background:#fff;border:1px solid #dfe4ee;border-radius:18px;padding:30px 32px;max-width:440px;width:92%;box-shadow:0 12px 40px rgba(16,42,107,.08)}}
h1{{font-size:20px;margin:0 0 6px}}p{{color:#5b6780;font-size:14px;line-height:1.7}}.amount{{font-size:32px;font-weight:700;margin:12px 0;color:#1f5eff}}
button{{width:100%;padding:12px 16px;border:0;border-radius:11px;background:#1f5eff;color:#fff;font-size:15px;font-weight:600;cursor:pointer}}
button:disabled{{background:#94a3b8;cursor:not-allowed}}a{{color:#1f5eff}} .note{{font-size:12px;color:#8a94a8;margin-top:14px}}</style></head>
<body><div class="card"><h1>PaperForge 演示收银台</h1>
<p>订单号：<code>{order_no}</code><br>用途：{purpose}</p>
<div class="amount">¥{amount / 100:.2f}</div>
<p id="status">{'该订单已支付或已关闭，无需重复支付。' if paid else '当前为演示支付模式（Mock）：点击下方按钮即模拟支付成功，不会产生真实扣款。'}</p>
<button id="pay" {'disabled' if paid else ''}>{'已支付' if paid else '模拟支付成功'}</button>
<p class="note">正式收款请在后台配置微信支付 V3 / 支付宝 / 易支付网关。</p>
<p><a href="/#/pay/{order_no}">返回 PaperForge 订单页</a></p></div>
<script>
const btn=document.getElementById('pay'),st=document.getElementById('status');
btn.addEventListener('click',async()=>{{btn.disabled=true;btn.textContent='处理中…';try{{const r=await fetch('/api/payments/mock/page-confirm',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify({{orderNo:{order_js}}})}});const j=await r.json();if(r.ok){{st.textContent='支付成功，正在返回…';location.href='/#/pay/{order_no}';}}else{{st.textContent='支付失败：'+(j.detail||'未知错误');btn.disabled=false;btn.textContent='重试';}}}}catch(e){{st.textContent='网络错误，请重试';btn.disabled=false;btn.textContent='重试';}}}});
</script></body></html>"""
        return HTMLResponse(html)

    @app.post("/api/payments/mock/page-confirm")
    def mock_page_confirm(body: MockConfirmBody, request: Request):
        s = _st(request)
        result = confirm_mock_payment(s, body.orderNo, None)
        return {"ok": True, "orderNo": body.orderNo, "newlyPaid": bool(result.get("newlyPaid")), "alreadyPaid": not bool(result.get("newlyPaid"))}

    @app.get("/pay/wechat/{order_no}", include_in_schema=False)
    def wechat_pay_page(order_no: str):
        # 微信 Native 下单返回相对 payUrl /pay/wechat/{orderNo}，统一跳转到工作台订单支付页展示二维码/状态
        return RedirectResponse(url=f"/#/pay/{order_no}", status_code=302)

    @app.get("/pay/alipay/{order_no}", include_in_schema=False)
    def alipay_pay_page(order_no: str):
        return RedirectResponse(url=f"/#/pay/{order_no}", status_code=302)

    # ------------------------------------------------------------------
    # 查重任务
    # ------------------------------------------------------------------
    @app.post("/api/check/upload", status_code=201)
    async def check_upload(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 3 * 1024 * 1024)
        info = file_one(files, "file")
        if info is None:
            raise bad_request("请上传论文文件（multipart 字段名 file）", "file_required")
        data = info.get("data") or b""
        if not data:
            raise bad_request("上传文件为空", "empty_file")
        if len(data) > s.settings.max_upload_bytes:
            raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
        filename = info.get("filename") or "document.docx"
        try:
            parsed = parse_document(data, filename, max_bytes=s.settings.max_upload_bytes)
        except DocumentParseError as exc:
            raise ServiceError(f"文档解析失败：{exc}", 400, "document_parse_error") from exc
        except Exception as exc:
            raise ServiceError("文档解析失败，请确认上传的是有效的 .docx / .pdf / .txt / .md 文件", 400, "document_parse_error") from exc
        if parsed.word_count <= 0 or len(parsed.text.strip()) < 10:
            raise bad_request("未解析到有效文本（可能为扫描件、空白文档或仅含图片）", "empty_document")
        types = _parse_check_types(field_one(fields, "checkTypes"))
        tier = normalize_tier(field_one(fields, "tier"))
        if tier == "premium" and not premium_is_live(s):
            raise ServiceError(
                "高级版还在预约中（PaperPass / 朱雀上游尚未接通），先用标准版",
                403,
                "premium_not_on_sale",
            )
        lib_raw = field_one(fields, "libraryId")
        library_id = None
        if lib_raw not in (None, ""):
            try:
                library_id = int(lib_raw)
            except ValueError as exc:
                raise bad_request("libraryId 必须为整数", "invalid_library") from exc
        add_flag = parse_bool(field_one(fields, "addToLibrary"), False)
        masked = mask_filename(filename) or "论文文档"
        with s.db.session() as sdb:
            pricing = get_pricing(sdb)
            privacy = sdb.get(PrivacySettings, 1) or PrivacySettings(id=1)
            task, order, quote = create_check_task(
                sdb,
                s.cache,
                user,
                parsed,
                types,
                library_id=library_id,
                add_to_library=add_flag,
                pricing=pricing,
                privacy=privacy,
                masked_file_name=masked,
                gateway_name=s.gateway.name,
                ttl_seconds=int(privacy.text_ttl_seconds or s.settings.text_ttl_seconds),
                tier=tier,
            )
            response = {
                "tier": tier,
                "taskId": task.id,
                "orderNo": order.order_no,
                "estimatedPrice": round(order.amount_cents / 100, 2),
                "estimatedPriceCents": order.amount_cents,
                "quote": quote,
                "wordCount": parsed.word_count,
                "charCount": parsed.char_count,
                "maskedFileName": masked,
                "checkTypes": quote["checkTypes"],
                "requiresPayment": order.amount_cents > 0,
                "order": order_to_dict(order),
            }
        if order.amount_cents == 0:
            od = activate_zero_amount_order(s, response["orderNo"])
            schedule_order_task(s, od)
            response["requiresPayment"] = False
        return response

    @app.post("/api/check/{task_id}/pay")
    def check_task_pay(task_id: str, body: PayOrderBody, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            task, _ = get_task_for_user(sdb, task_id, user)
            if task.status != "pending_payment":
                raise conflict("任务当前状态不是待支付", "task_not_pending_payment")
            order = latest_task_order(sdb, task.id)
            if order is None:
                raise conflict("该任务无需支付", "no_order")
            order_no = order.order_no
        return start_order_payment(s, user, order_no, body.payMethod)

    @app.get("/api/check/{task_id}/report")
    def check_task_report(task_id: str, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            task, _ = get_task_for_user(sdb, task_id, user)
            return get_report_payload(sdb, task, user)

    @app.get("/api/check/{task_id}/report/download")
    def check_task_report_download(
        task_id: str,
        request: Request,
        format: str = "html",
        user: User = Depends(get_current_user),
    ):
        s = _st(request)
        fmt = (format or "html").strip().lower()
        if fmt not in ("html", "json", "md", "pdf", "docx"):
            raise bad_request("format 仅支持 html / json / md / pdf / docx", "invalid_format")
        with s.db.session() as sdb:
            task, _ = get_task_for_user(sdb, task_id, user)
            payload = get_report_payload(sdb, task, user)
            tdict = {
                "id": task.id,
                "kind": task.kind,
                "mode": task.mode,
                "file_name_masked": task.file_name_masked,
                "word_count": task.word_count,
                "document_count": task.document_count,
                "check_types": list(task.check_types or []),
            }
        if not payload.get("paid"):
            raise ServiceError("支付后解锁完整报告", 402, "payment_required", {"order": payload.get("order")})
        if payload.get("reportStatus") != "completed" or not payload.get("report"):
            raise ServiceError("报告尚未生成：" + str(payload.get("message") or "请稍后再试"), 409, "report_not_ready")
        full = payload["report"]
        if fmt == "html":
            content = render_check_html(tdict, full).encode("utf-8")
            media = "text/html; charset=utf-8"
        elif fmt == "md":
            content = render_check_md(tdict, full).encode("utf-8")
            media = "text/markdown; charset=utf-8"
        elif fmt == "pdf":
            content = render_check_pdf(tdict, full)
            media = "application/pdf"
        elif fmt == "docx":
            content = render_check_docx(tdict, full)
            media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            content = json.dumps({"report": full, "task": tdict, "exportedAt": iso(utcnow())}, ensure_ascii=False, indent=2).encode("utf-8")
            media = "application/json; charset=utf-8"
        filename = f"paperforge-report-{task_id[:8]}.{fmt}"
        return Response(content=content, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})

    @app.delete("/api/check/{task_id}")
    def check_task_delete(task_id: str, request: Request, user: User = Depends(get_current_user)):
        return delete_task_record(_st(request), task_id, user)

    @app.get("/api/tasks")
    def my_tasks(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            tasks = sdb.scalars(select(Task).where(Task.user_id == user.id).order_by(Task.created_at.desc()).limit(100)).all()
            ids = [t.id for t in tasks]
            orders_by_task: dict[str, Order] = {}
            if ids:
                for o in sdb.scalars(select(Order).where(Order.task_id.in_(ids)).order_by(Order.created_at.asc())).all():
                    if o.task_id:
                        orders_by_task[o.task_id] = o
            items = []
            for t in tasks:
                d = task_to_dict(t)
                o = orders_by_task.get(t.id)
                d["order"] = order_to_dict(o) if o else None
                d["paid"] = task_paid_status(t, o)
                items.append(d)
            return {"items": items, "total": len(items)}

    # ------------------------------------------------------------------
    # 用户订单
    # ------------------------------------------------------------------
    @app.get("/api/orders")
    def my_orders(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            orders = sdb.scalars(select(Order).where(Order.user_id == user.id).order_by(Order.created_at.desc()).limit(100)).all()
            return {"items": [order_to_dict(o) for o in orders]}

    @app.get("/api/orders/{order_no}")
    def order_detail(order_no: str, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            order = sdb.get(Order, order_no)
            if order is None or (order.user_id != user.id and user.role != "admin"):
                raise not_found("订单不存在", "order_not_found")
            task = sdb.get(Task, order.task_id) if order.task_id else None
            return {"order": order_to_dict(order), "task": task_to_dict(task) if task else None}

    @app.post("/api/orders/{order_no}/pay")
    def order_pay(order_no: str, body: PayOrderBody, request: Request, user: User = Depends(get_current_user)):
        return start_order_payment(_st(request), user, order_no, body.payMethod)

    @app.post("/api/orders/{order_no}/mock-pay")
    def order_mock_pay(order_no: str, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        result = confirm_mock_payment(s, order_no, user_id=user.id)
        newly = bool(result.get("newlyPaid"))
        return {"ok": True, "orderNo": order_no, "newlyPaid": newly, "alreadyPaid": not newly, "order": result.get("order")}

    # ------------------------------------------------------------------
    # 辅助改写
    # ------------------------------------------------------------------
    @app.post("/api/rewrite")
    def rewrite_endpoint(body: RewriteBody, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        text = body.text or ""
        mode = (body.mode or "balanced").strip().lower()
        return _execute_rewrite_text(s, user, text, mode, body.orderNo)

    @app.post("/api/rewrite/docx")
    async def rewrite_docx_endpoint(request: Request, user: User = Depends(get_current_user)):
        """Word 文档辅助改写：保持标题、图表、公式与参考文献不变，只改写普通正文段落。"""
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 2 * 1024 * 1024)
        info = file_one(files, "file")
        if info is None:
            raise bad_request("请上传需要改写的 Word 文档（multipart 字段名 file）", "file_required")
        filename = info.get("filename") or "thesis.docx"
        if not filename.lower().endswith(".docx"):
            raise bad_request("文档改写仅支持 .docx 格式，旧版 .doc 请先另存为 .docx", "invalid_file_type")
        data = info.get("data") or b""
        if len(data) > s.settings.max_upload_bytes:
            raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
        mode = (field_one(fields, "mode") or "balanced").strip().lower()
        if mode not in ("light", "balanced", "deep"):
            raise bad_request("改写模式仅支持 light / balanced / deep", "invalid_mode")
        try:
            parsed = parse_document(data, filename)
        except DocumentParseError as exc:
            raise bad_request(str(exc), "document_parse_error") from exc
        text = parsed.text
        if not text.strip():
            raise bad_request("文档中未解析到可改写文本", "empty_text")
        if len(text) > 60000:
            raise bad_request("单次文档改写最多处理约 60000 个字符，超长论文请使用 CLI / Skill 分批处理", "text_too_long")
        order_no = field_one(fields, "orderNo")
        order_no, charged = _authorize_rewrite_order(s, user, text, mode, order_no or None)
        llm = s.llm_factory() if callable(getattr(s, "llm_factory", None)) else build_llm_from_env()
        try:
            out_bytes, report = rewrite_docx(data, mode, llm=llm)
        except (RewriteError, ValueError) as exc:
            raise bad_request(str(exc), "rewrite_failed") from exc
        if order_no:
            _consume_rewrite_order_or_conflict(s, order_no)
        compact = {
            "changed": bool(report.get("changed")),
            "mode": mode,
            "wordCount": parsed.word_count,
            "changedParagraphs": report.get("changedParagraphs"),
            "changesCount": report.get("changesCount"),
            "engine": report.get("engine") or "local_rule",
            "fallback": bool(report.get("fallback")),
            "warning": report.get("warning"),
            "disclaimers": report.get("disclaimers") or [],
            "orderNo": order_no,
            "chargedCents": charged,
        }
        header_val = quote(json.dumps(compact, ensure_ascii=False, separators=(",", ":"), default=str), safe="")
        if len(header_val) > 6500:
            header_val = quote(json.dumps({k: compact.get(k) for k in ("changed", "mode", "engine", "fallback", "changedParagraphs", "changesCount")}, ensure_ascii=False), safe="")
        out_name = f"paperforge-{Path(filename).stem[:40] or 'rewritten'}-改写.docx"
        headers = {
            "Content-Disposition": f"attachment; filename=\"paperforge-rewritten.docx\"; filename*=UTF-8''{quote(out_name)}",
            "X-PaperForge-Rewrite-Report": header_val,
        }
        return Response(content=out_bytes, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers=headers)

    # ------------------------------------------------------------------
    # 学校规则排版
    # ------------------------------------------------------------------
    @app.get("/api/format/profiles")
    def format_profiles(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            rows = sdb.scalars(select(SchoolProfile).order_by(SchoolProfile.id.asc())).all()
            items = []
            for p in rows:
                if not p.is_public and user.role != "admin":
                    continue
                items.append(
                    {
                        "id": p.id,
                        "builtinKey": p.builtin_key,
                        "name": p.name,
                        "school": p.school,
                        "description": p.description,
                        "source": p.source,
                        "isPublic": bool(p.is_public),
                        "isBuiltin": p.builtin_key is not None,
                        "profile": p.profile_json,
                        "updatedAt": iso(p.updated_at),
                    }
                )
            return {"items": items, "defaultProfileKey": "dxat"}

    @app.post("/api/format/profile/parse")
    async def format_profile_parse(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 3 * 1024 * 1024)
        info = file_one(files, "requirementFile") or file_one(files, "file")
        if info is None:
            raise bad_request("请上传学校排版要求文档（multipart 字段名 requirementFile）", "file_required")
        filename = info.get("filename") or "requirements.docx"
        if not filename.lower().endswith(".docx"):
            raise bad_request("学校排版要求文档仅支持 .docx 格式", "invalid_file_type")
        data = info.get("data") or b""
        if len(data) > s.settings.max_upload_bytes:
            raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
        result = parse_requirement_helper(data)
        result["fileName"] = mask_filename(filename)
        return result

    @app.post("/api/format")
    async def format_endpoint(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes * 2 + 5 * 1024 * 1024)
        info = file_one(files, "file")
        if info is None:
            raise bad_request("请上传需要排版的 Word 文档（multipart 字段名 file）", "file_required")
        filename = info.get("filename") or "thesis.docx"
        if not filename.lower().endswith(".docx"):
            raise bad_request("排版功能仅支持 .docx 文档，旧版 .doc 请先用 Word/WPS 另存为 .docx", "invalid_file_type")
        docx_bytes = info.get("data") or b""
        if not docx_bytes:
            raise bad_request("上传文件为空", "empty_file")
        if len(docx_bytes) > s.settings.max_upload_bytes:
            raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
        metadata = parse_json_field(field_one(fields, "metadata"), "metadata", {})
        options = parse_json_field(field_one(fields, "options"), "options", {})
        if not isinstance(metadata, dict):
            raise bad_request("metadata 必须为 JSON 对象", "invalid_metadata")
        if not isinstance(options, dict):
            raise bad_request("options 必须为 JSON 对象", "invalid_options")
        metadata = {str(k)[:40]: str(v)[:200] for k, v in metadata.items() if v is not None}
        dry_run = parse_bool(field_one(fields, "dryRun"), False)
        profile_json_raw = field_one(fields, "profileJson")
        profile_id = field_one(fields, "profileId")
        req_info = file_one(files, "requirementFile")
        profile_source: Any = None
        with s.db.session() as sdb:
            if profile_json_raw:
                parsed_json = parse_json_field(profile_json_raw, "profileJson", None)
                if not isinstance(parsed_json, dict):
                    raise bad_request("profileJson 必须为 JSON 对象", "invalid_profile")
                try:
                    profile_source = normalize_profile(parsed_json)
                except ValueError as exc:
                    raise bad_request("自定义排版规则校验失败：" + str(exc), "invalid_profile") from exc
            elif req_info is not None:
                req_name = req_info.get("filename") or "requirements.docx"
                if not req_name.lower().endswith(".docx"):
                    raise bad_request("学校要求文档需为 .docx 格式", "invalid_file_type")
                parsed_req = parse_requirement_helper(req_info.get("data") or b"")
                profile_source = parsed_req["profile"]
            elif profile_id:
                key = str(profile_id).strip()
                if key.isdigit():
                    p = sdb.get(SchoolProfile, int(key))
                    if p is None:
                        raise not_found("学校排版规则不存在", "profile_not_found")
                    if not p.is_public and user.role != "admin":
                        raise forbidden("无权使用该私有排版规则", "profile_forbidden")
                    profile_source = p.profile_json
                else:
                    p = sdb.scalar(select(SchoolProfile).where(SchoolProfile.builtin_key == key))
                    if p is not None:
                        profile_source = p.profile_json
                    else:
                        try:
                            profile_source = get_builtin_profile(key)
                        except ValueError as exc:
                            raise not_found("学校排版规则不存在", "profile_not_found") from exc
            else:
                p = sdb.scalar(select(SchoolProfile).where(SchoolProfile.builtin_key == "dxat"))
                profile_source = p.profile_json if p is not None else get_builtin_profile("dxat")
        try:
            out_bytes, report = format_docx(docx_bytes, profile_source, metadata=metadata, options=options)
        except FormatError as exc:
            raise ServiceError(f"排版失败：{exc}", 422, "format_failed") from exc
        except ValueError as exc:
            raise ServiceError(f"排版失败：{exc}", 422, "format_failed") from exc
        if dry_run:
            return {"report": report}
        compact = _compact_report(report)
        header_val = quote(json.dumps(compact, ensure_ascii=False, separators=(",", ":"), default=str), safe="")
        if len(header_val) > 6500:
            header_val = quote(json.dumps({"success": compact.get("success"), "allPassed": compact.get("allPassed"), "warnings": (compact.get("warnings") or [])[:3]}, ensure_ascii=False, separators=(",", ":")), safe="")
        out_name = f"paperforge-{Path(filename).stem[:40] or 'formatted'}-排版.docx"
        headers = {
            "Content-Disposition": f"attachment; filename=\"paperforge-formatted.docx\"; filename*=UTF-8''{quote(out_name)}",
            "X-PaperForge-Report": header_val,
        }
        return Response(content=out_bytes, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers=headers)

    # ------------------------------------------------------------------
    # 自建库
    # ------------------------------------------------------------------
    @app.get("/api/libraries")
    def libraries_list(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            return {"items": list_libraries_for_user(sdb, user)}

    @app.post("/api/libraries", status_code=201)
    def libraries_create(body: LibraryCreateBody, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = create_library(sdb, user, body.name, body.description, body.scope)
            return {"library": library_to_dict(lib, doc_count=0, role=role, member_count=1), "role": role}

    @app.get("/api/libraries/{library_id}")
    def library_detail(library_id: int, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            docs = sdb.scalars(select(LibraryDocument).where(LibraryDocument.library_id == lib.id).order_by(LibraryDocument.created_at.desc())).all()
            members = list_library_members(sdb, lib)
            return {
                "library": library_to_dict(lib, doc_count=len(docs), role=role, member_count=len(members)),
                "documents": [library_doc_to_dict(d) for d in docs],
                "members": members,
                "canManage": can_manage_library(role),
            }

    @app.patch("/api/libraries/{library_id}")
    def library_update(library_id: int, body: LibraryPatchBody, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            if not can_manage_library(role):
                raise forbidden("仅库所有者/管理员可修改自建库信息")
            if body.name is not None:
                name = body.name.strip()
                if not name or len(name) > 80:
                    raise bad_request("自建库名称长度需为 1–80 个字符")
                lib.name = name
            if body.description is not None:
                lib.description = body.description.strip()[:500]
            if body.scope is not None:
                if body.scope not in ("class", "department", "group", "other"):
                    raise bad_request("scope 仅支持 class / department / group / other")
                lib.scope = body.scope
            add_audit(sdb, user.id, "library_updated", "library", lib.id, {})
            return {"library": library_to_dict(lib, role=role)}

    @app.delete("/api/libraries/{library_id}")
    def library_delete(library_id: int, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            if role not in ("owner", "admin"):
                raise forbidden("仅自建库所有者或平台管理员可删除自建库")
            add_audit(sdb, user.id, "library_deleted", "library", lib.id, {"name": lib.name})
            sdb.execute(delete(LibraryDocument).where(LibraryDocument.library_id == lib.id))
            sdb.execute(delete(LibraryMember).where(LibraryMember.library_id == lib.id))
            sdb.execute(delete(Library).where(Library.id == lib.id))
            return {"deleted": True, "libraryId": library_id}

    async def _library_import_impl(library_id: int, request: Request, user: User):
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 3 * 1024 * 1024)
        info = file_one(files, "file")
        if info is None:
            raise bad_request("请上传要入库的文档（multipart 字段名 file）", "file_required")
        filename = info.get("filename") or "document.docx"
        data = info.get("data") or b""
        if not data:
            raise bad_request("上传文件为空", "empty_file")
        if len(data) > s.settings.max_upload_bytes:
            raise ServiceError(f"文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
        try:
            parsed = parse_document(data, filename, max_bytes=s.settings.max_upload_bytes)
        except DocumentParseError as exc:
            raise ServiceError(f"文档解析失败：{exc}", 400, "document_parse_error") from exc
        except Exception as exc:
            raise ServiceError("文档解析失败，请确认文件格式", 400, "document_parse_error") from exc
        if parsed.word_count <= 0 or len(parsed.text.strip()) < 20:
            raise bad_request("文档内容过短或未解析到有效文本（至少 20 个字符）", "empty_document")
        title = (field_one(fields, "title") or "").strip() or (parsed.title_hint or "").strip() or mask_filename(filename) or "未命名文档"
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            doc, created = add_library_document(sdb, lib, title=title[:160], text=parsed.text, created_by=user.id, source="manual")
            add_audit(sdb, user.id, "library_doc_imported", "library", lib.id, {"docId": doc.id, "created": bool(created), "charCount": doc.char_count})
            return {"document": library_doc_to_dict(doc), "created": bool(created), "libraryId": lib.id, "libraryVersion": lib.version, "role": role}

    @app.post("/api/library/{library_id}/import", status_code=201)
    async def library_import(library_id: int, request: Request, user: User = Depends(get_current_user)):
        return await _library_import_impl(library_id, request, user)

    @app.post("/api/libraries/{library_id}/import", status_code=201, include_in_schema=False)
    async def libraries_import_alias(library_id: int, request: Request, user: User = Depends(get_current_user)):
        return await _library_import_impl(library_id, request, user)

    @app.delete("/api/library/{library_id}/documents/{doc_id}")
    @app.delete("/api/libraries/{library_id}/documents/{doc_id}", include_in_schema=False)
    def library_doc_delete(library_id: int, doc_id: int, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            doc = sdb.get(LibraryDocument, doc_id)
            if doc is None or doc.library_id != lib.id:
                raise not_found("库内文档不存在", "document_not_found")
            if not (can_manage_library(role) or doc.created_by == user.id):
                raise forbidden("仅库管理员或文档上传者可删除该文档")
            sdb.delete(doc)
            lib.version = int(lib.version or 0) + 1
            add_audit(sdb, user.id, "library_doc_deleted", "library", lib.id, {"docId": doc_id})
            return {"deleted": True, "docId": doc_id}

    @app.get("/api/library/{library_id}/members")
    @app.get("/api/libraries/{library_id}/members", include_in_schema=False)
    def library_members_list(library_id: int, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, _role = require_library(sdb, library_id, user)
            return {"items": list_library_members(sdb, lib)}

    @app.post("/api/library/{library_id}/members", status_code=201)
    @app.post("/api/libraries/{library_id}/members", status_code=201, include_in_schema=False)
    def library_members_add(library_id: int, body: MemberAddBody, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            member = add_library_member(sdb, lib, user, role, body.email, body.role)
            return {"member": member}

    @app.delete("/api/library/{library_id}/members/{member_user_id}")
    @app.delete("/api/libraries/{library_id}/members/{member_user_id}", include_in_schema=False)
    def library_members_remove(library_id: int, member_user_id: int, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            remove_library_member(sdb, lib, user, role, member_user_id)
            return {"removed": True, "userId": member_user_id}

    @app.post("/api/library/check", status_code=201)
    async def library_batch_check(request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes * 4 + 10 * 1024 * 1024)
        file_list = files.get("files") or files.get("file") or []
        if not file_list:
            raise bad_request("请上传至少 1 篇文档（multipart 字段名 files，可一次选多个文件）", "file_required")
        if len(file_list) > MAX_BATCH_DOCS:
            raise bad_request(f"单次批量互查最多 {MAX_BATCH_DOCS} 篇文档", "too_many_files")
        mode = (field_one(fields, "mode") or "horizontal").strip().lower()
        lib_raw = field_one(fields, "libraryId")
        if not lib_raw:
            raise bad_request("请指定 libraryId（自建库编号）", "library_required")
        try:
            lib_id = int(lib_raw)
        except ValueError as exc:
            raise bad_request("libraryId 必须为整数", "invalid_library") from exc
        add_flag = parse_bool(field_one(fields, "addToLibrary"), False)
        docs = []
        for idx, info in enumerate(file_list, start=1):
            data = info.get("data") or b""
            if not data:
                raise bad_request(f"第 {idx} 个文件为空", "empty_file")
            if len(data) > s.settings.max_upload_bytes:
                raise ServiceError(f"第 {idx} 个文件超过大小上限（{s.settings.max_upload_mb} MB）", 413, "file_too_large")
            filename = info.get("filename") or f"doc{idx}.docx"
            try:
                parsed = parse_document(data, filename, max_bytes=s.settings.max_upload_bytes)
            except DocumentParseError as exc:
                raise ServiceError(f"第 {idx} 个文件解析失败：{exc}", 400, "document_parse_error") from exc
            except Exception as exc:
                raise ServiceError(f"第 {idx} 个文件解析失败，请确认格式正确", 400, "document_parse_error") from exc
            if parsed.word_count <= 0 or len(parsed.text.strip()) < 20:
                raise bad_request(f"第 {idx} 个文件未解析到足够文本（可能为扫描件或空文档）", "empty_document")
            title = (parsed.title_hint or "").strip() or mask_filename(filename) or f"文档{idx}"
            docs.append({"title": title[:120], "text": parsed.text, "word_count": parsed.word_count, "char_count": parsed.char_count})
        with s.db.session() as sdb:
            pricing = get_pricing(sdb)
            privacy = sdb.get(PrivacySettings, 1) or PrivacySettings(id=1)
            res = create_library_batch_task(
                sdb,
                s.cache,
                user,
                docs,
                mode,
                library_id=lib_id,
                add_to_library=add_flag,
                pricing=pricing,
                privacy=privacy,
                gateway_name=s.gateway.name,
                ttl_seconds=int(privacy.text_ttl_seconds or s.settings.text_ttl_seconds),
            )
            task: Task = res["task"]
            order: Order | None = res["order"]
            quote = res["quote"]
            body = {
                "taskId": task.id,
                "orderNo": order.order_no if order else None,
                "estimatedPrice": round(order.amount_cents / 100, 2) if order else 0.0,
                "estimatedPriceCents": order.amount_cents if order else 0,
                "quote": quote,
                "documentCount": len(docs),
                "wordCount": task.word_count,
                "mode": mode,
                "creditsUsed": bool(res["creditsUsed"]),
                "requiresPayment": bool(order is not None and order.amount_cents > 0),
                "order": order_to_dict(order) if order else None,
            }
        if res["creditsUsed"]:
            s.schedule(task.id)
            body["requiresPayment"] = False
        elif order is not None and order.amount_cents == 0:
            od = activate_zero_amount_order(s, order.order_no)
            schedule_order_task(s, od)
            body["requiresPayment"] = False
        return body

    @app.post("/api/library/{library_id}/package", status_code=201)
    @app.post("/api/libraries/{library_id}/package", status_code=201, include_in_schema=False)
    def library_buy_package(library_id: int, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        with s.db.session() as sdb:
            lib, role = require_library(sdb, library_id, user)
            if not can_manage_library(role):
                raise forbidden("仅库所有者/管理员可购买班级套餐")
            pricing = get_pricing(sdb)
            order, quote = create_class_package_order(sdb, lib, user, pricing, s.gateway.name)
            resp = {
                "orderNo": order.order_no,
                "amountCents": order.amount_cents,
                "estimatedPrice": round(order.amount_cents / 100, 2),
                "estimatedPriceCents": order.amount_cents,
                "quote": quote,
                "description": order.description,
                "requiresPayment": order.amount_cents > 0,
                "order": order_to_dict(order),
            }
        if order.amount_cents == 0:
            activate_zero_amount_order(s, order.order_no)
            resp["requiresPayment"] = False
        return resp

    # ------------------------------------------------------------------
    # 投诉与反馈
    # ------------------------------------------------------------------
    @app.post("/api/complaints", status_code=201)
    def complaint_create(body: ComplaintBody, request: Request, user: User = Depends(get_current_user)):
        s = _st(request)
        content = (body.content or "").strip()
        if len(content) < 5 or len(content) > 2000:
            raise bad_request("投诉/反馈内容需为 5–2000 个字符")
        order_no = (body.orderNo or "").strip() or None
        contact = (body.contact or user.email).strip()[:160]
        with s.db.session() as sdb:
            if order_no:
                o = sdb.get(Order, order_no)
                if o is None or (o.user_id != user.id and user.role != "admin"):
                    raise bad_request("关联订单不存在")
            c = Complaint(user_id=user.id, order_no=order_no, contact=contact, content=content, status="open")
            sdb.add(c)
            sdb.flush()
            add_audit(sdb, user.id, "complaint_created", "complaint", c.id, {})
            return complaint_to_dict(c)

    # ------------------------------------------------------------------
    # 管理后台
    # ------------------------------------------------------------------
    @app.get("/api/admin/stats")
    def admin_stats_endpoint(request: Request, admin: User = Depends(get_admin_user)):
        return admin_stats(_st(request))

    @app.get("/api/admin/pricing")
    def admin_pricing_get(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            return pricing_to_dict(get_pricing(sdb))

    @app.put("/api/admin/pricing")
    def admin_pricing_put(request: Request, payload: dict = Body(...), admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            p = update_pricing(sdb, payload, admin.id)
            return pricing_to_dict(p)

    @app.get("/api/admin/orders")
    def admin_orders(request: Request, admin: User = Depends(get_admin_user), status: str | None = None, purpose: str | None = None, limit: int = 100):
        s = _st(request)
        limit = max(1, min(int(limit or 100), 500))
        with s.db.session() as sdb:
            stmt = select(Order, User).join(User, User.id == Order.user_id).order_by(Order.created_at.desc())
            if status:
                stmt = stmt.where(Order.status == status)
            if purpose:
                stmt = stmt.where(Order.purpose == purpose)
            rows = sdb.execute(stmt.limit(limit)).all()
            items = []
            for o, u in rows:
                d = order_to_dict(o)
                d["userEmail"] = u.email
                d["userName"] = u.name
                items.append(d)
            return {"items": items, "total": len(items)}

    @app.post("/api/admin/orders/{order_no}/refund")
    def admin_refund(order_no: str, body: RefundBody, request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        result = admin_refund_order(s, order_no, body.amountCents, body.reason or "管理员退款", admin)
        return {"order": result}

    @app.get("/api/admin/tasks")
    def admin_tasks(request: Request, admin: User = Depends(get_admin_user), status: str | None = None, kind: str | None = None, limit: int = 100):
        s = _st(request)
        limit = max(1, min(int(limit or 100), 500))
        with s.db.session() as sdb:
            stmt = select(Task, User).join(User, User.id == Task.user_id).order_by(Task.created_at.desc())
            if status:
                stmt = stmt.where(Task.status == status)
            if kind:
                stmt = stmt.where(Task.kind == kind)
            rows = sdb.execute(stmt.limit(limit)).all()
            items = []
            for t, u in rows:
                d = task_to_dict(t)
                d["userEmail"] = u.email
                d["userName"] = u.name
                d["hasFullReport"] = bool(t.result_full)
                items.append(d)
            return {"items": items, "total": len(items)}

    @app.post("/api/admin/tasks/{task_id}/retry")
    def admin_task_retry(task_id: str, request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        return {"task": retry_task(s, task_id, admin)}

    @app.get("/api/admin/upstream")
    def admin_upstream_get(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            up = sdb.get(UpstreamConfig, 1)
            if up is None:
                raise not_found("上游配置不存在")
            return _upstream_to_dict(up, s.settings)

    @app.put("/api/admin/upstream")
    def admin_upstream_put(request: Request, payload: dict = Body(...), admin: User = Depends(get_admin_user)):
        s = _st(request)
        if not isinstance(payload, dict):
            raise bad_request("配置参数格式错误")
        with s.db.session() as sdb:
            up = sdb.get(UpstreamConfig, 1)
            if up is None:
                up = UpstreamConfig(id=1)
                sdb.add(up)
                sdb.flush()
            mode = str(payload.get("paperpassMode", up.paperpass_mode) or "mock").strip().lower()
            if mode not in ("mock", "http"):
                raise bad_request("paperpassMode 仅支持 mock 或 http")
            url = str(payload.get("paperpassApiUrl", up.paperpass_api_url) or "").strip()[:400]
            if url:
                if not url.startswith(("http://", "https://")):
                    raise bad_request("PaperPass 上游地址必须以 http:// 或 https:// 开头")
                try:
                    assert_no_cnki(url)
                except PaperPassError as exc:
                    raise bad_request(str(exc), "cnki_forbidden") from exc
            if payload.get("clearPaperpassToken"):
                up.paperpass_token_enc = ""
            new_token = str(payload.get("paperpassToken") or "").strip()
            if new_token:
                up.paperpass_token_enc = encrypt_secret(s.settings.secret_key, new_token[:400])
            if payload.get("paperpassCallbackSecret"):
                up.paperpass_callback_secret_enc = encrypt_secret(s.settings.secret_key, str(payload["paperpassCallbackSecret"]).strip()[:400])
            if payload.get("clearPaperpassCallbackSecret"):
                up.paperpass_callback_secret_enc = ""
            token = decrypt_secret(s.settings.secret_key, up.paperpass_token_enc or "")
            if mode == "http" and (not url or not token):
                raise bad_request("切换到真实 PaperPass 模式前，请填写上游地址并配置 Token", "upstream_incomplete")
            up.paperpass_mode = mode
            up.paperpass_api_url = url
            # 外部 AIGC
            z_enabled = bool(payload.get("zhuqueEnabled", up.zhuque_enabled))
            z_url = str(payload.get("zhuqueApiUrl", up.zhuque_api_url) or "").strip()[:400]
            if z_url and not z_url.startswith(("http://", "https://")):
                raise bad_request("外部 AIGC 服务地址必须以 http:// 或 https:// 开头")
            if payload.get("clearZhuqueKey"):
                up.zhuque_api_key_enc = ""
            z_key = str(payload.get("zhuqueApiKey") or "").strip()
            if z_key:
                up.zhuque_api_key_enc = encrypt_secret(s.settings.secret_key, z_key[:400])
            z_key_existing = decrypt_secret(s.settings.secret_key, up.zhuque_api_key_enc or "")
            if z_enabled and (not z_url or not z_key_existing):
                raise bad_request("启用外部 AIGC 服务前，请填写服务地址与 API Key", "aigc_incomplete")
            up.zhuque_enabled = z_enabled
            up.zhuque_api_url = z_url
            up.updated_at = utcnow()
            up.updated_by = admin.id
            add_audit(sdb, admin.id, "upstream_updated", "upstream", "1", {"paperpassMode": mode, "zhuqueEnabled": z_enabled})
            sdb.flush()
            return _upstream_to_dict(up, s.settings)

    @app.post("/api/admin/upstream/test")
    def admin_upstream_test(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            up = sdb.get(UpstreamConfig, 1) or UpstreamConfig(id=1)
            mode = up.paperpass_mode
            url = up.paperpass_api_url
            token = decrypt_secret(s.settings.secret_key, up.paperpass_token_enc or "")
        if mode == "mock":
            bal = MockPaperPassProvider().getBalance()
            return {"ok": True, "mode": "mock", "balance": bal, "testedAt": iso(utcnow()), "note": "当前为演示模式：未连接真实 PaperPass 上游，仅返回示例余额。"}
        try:
            if not token:
                raise PaperPassError("PaperPass Token 未配置")
            client = PaperPassClient(url, token, timeout=10.0)
            bal = client.getBalance()
        except Exception as exc:
            err = _short_error(exc, "上游连接失败")
            with s.db.session() as sdb:
                add_audit(sdb, admin.id, "upstream_test_failed", "upstream", "1", {"error": err})
            raise ServiceError("PaperPass 上游连接测试失败：" + err, 502, "upstream_test_failed") from exc
        with s.db.session() as sdb:
            add_audit(sdb, admin.id, "upstream_test_ok", "upstream", "1", {"mode": "http"})
        return {"ok": True, "mode": "http", "balance": bal, "testedAt": iso(utcnow())}

    @app.get("/api/admin/privacy")
    def admin_privacy_get(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            p = sdb.get(PrivacySettings, 1) or PrivacySettings(id=1)
            return {
                "textTtlSeconds": int(p.text_ttl_seconds),
                "allowUserAddToLibrary": bool(p.allow_user_add_to_library),
                "reportRetentionDays": int(p.report_retention_days),
                "updatedAt": iso(p.updated_at),
                "updatedBy": p.updated_by,
                "cache": s.cache.stats(),
                "storageGuarantees": {
                    "rawUploadStoredOnDisk": False,
                    "fullTextStoredInDatabase": False,
                    "uploadsParsedInMemory": True,
                    "tempTextLocation": "process-memory-ttl-cache",
                },
            }

    @app.put("/api/admin/privacy")
    def admin_privacy_put(request: Request, payload: dict = Body(...), admin: User = Depends(get_admin_user)):
        s = _st(request)
        if not isinstance(payload, dict):
            raise bad_request("参数格式错误")
        with s.db.session() as sdb:
            p = sdb.get(PrivacySettings, 1)
            if p is None:
                p = PrivacySettings(id=1)
                sdb.add(p)
                sdb.flush()
            if "textTtlSeconds" in payload and payload["textTtlSeconds"] is not None:
                try:
                    ttl = int(payload["textTtlSeconds"])
                except (TypeError, ValueError) as exc:
                    raise bad_request("textTtlSeconds 必须为整数") from exc
                if ttl < 1 or ttl > 3600:
                    raise bad_request("临时文本 TTL 需在 1–3600 秒之间（推荐 300 秒）")
                p.text_ttl_seconds = ttl
            if "allowUserAddToLibrary" in payload and payload["allowUserAddToLibrary"] is not None:
                val = payload["allowUserAddToLibrary"]
                if isinstance(val, bool):
                    p.allow_user_add_to_library = val
                elif isinstance(val, str):
                    p.allow_user_add_to_library = parse_bool(val, p.allow_user_add_to_library)
                else:
                    raise bad_request("allowUserAddToLibrary 必须为布尔值")
            if "reportRetentionDays" in payload and payload["reportRetentionDays"] is not None:
                try:
                    days = int(payload["reportRetentionDays"])
                except (TypeError, ValueError) as exc:
                    raise bad_request("reportRetentionDays 必须为整数") from exc
                if days < 1 or days > 3650:
                    raise bad_request("报告保留天数需在 1–3650 天之间")
                p.report_retention_days = days
            p.updated_at = utcnow()
            p.updated_by = admin.id
            add_audit(sdb, admin.id, "privacy_settings_updated", "privacy", "1", {"ttl": p.text_ttl_seconds, "allowUserAdd": bool(p.allow_user_add_to_library)})
            sdb.flush()
            return {
                "textTtlSeconds": int(p.text_ttl_seconds),
                "allowUserAddToLibrary": bool(p.allow_user_add_to_library),
                "reportRetentionDays": int(p.report_retention_days),
                "updatedAt": iso(p.updated_at),
                "cache": s.cache.stats(),
            }

    @app.post("/api/admin/privacy/purge")
    def admin_privacy_purge(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        res = cleanup_expired(s)
        add_audit_session = s.db.session()
        with add_audit_session as sdb:
            add_audit(sdb, admin.id, "privacy_manual_purge", "privacy", "1", res)
        return {**res, "cache": s.cache.stats()}

    @app.get("/api/admin/profiles")
    def admin_profiles(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            rows = sdb.scalars(select(SchoolProfile).order_by(SchoolProfile.id.asc())).all()
            items = [
                {
                    "id": p.id,
                    "builtinKey": p.builtin_key,
                    "name": p.name,
                    "school": p.school,
                    "description": p.description,
                    "source": p.source,
                    "isPublic": bool(p.is_public),
                    "isBuiltin": p.builtin_key is not None,
                    "profile": p.profile_json,
                    "createdBy": p.created_by,
                    "createdAt": iso(p.created_at),
                    "updatedAt": iso(p.updated_at),
                }
                for p in rows
            ]
            return {"items": items}

    @app.post("/api/admin/profiles", status_code=201)
    async def admin_profiles_create(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        fields, files = await read_multipart(request, s.settings.max_upload_bytes + 3 * 1024 * 1024)
        name = (field_one(fields, "name") or "").strip()
        school = (field_one(fields, "school") or "").strip()
        description = (field_one(fields, "description") or "").strip()
        is_public = parse_bool(field_one(fields, "isPublic"), True)
        profile_json_raw = field_one(fields, "profileJson")
        req_info = file_one(files, "requirementFile")
        profile_data = None
        source = "custom"
        if profile_json_raw:
            parsed = parse_json_field(profile_json_raw, "profileJson", None)
            if not isinstance(parsed, dict):
                raise bad_request("profileJson 必须为 JSON 对象", "invalid_profile")
            profile_data = parsed
        elif req_info is not None:
            rname = req_info.get("filename") or "requirements.docx"
            if not rname.lower().endswith(".docx"):
                raise bad_request("学校要求文档需为 .docx 格式", "invalid_file_type")
            parsed_req = parse_requirement_helper(req_info.get("data") or b"")
            profile_data = parsed_req["profile"]
            source = "requirement_docx"
            if not description:
                description = f"由学校要求文档自动解析（识别 {parsed_req.get('parsedCount', 0)} 条要求），请管理员复核后使用。"
        else:
            raise bad_request("请提供 profileJson 或上传 requirementFile 学校要求文档", "profile_required")
        if not name and isinstance(profile_data, dict):
            name = str(profile_data.get("name") or "").strip()
        with s.db.session() as sdb:
            try:
                p = create_school_profile(sdb, admin, name, school, description, profile_data, source=source, is_public=is_public)
            except ValueError as exc:
                raise bad_request("排版规则校验失败：" + str(exc), "invalid_profile") from exc
            return {"profile": {"id": p.id, "name": p.name, "school": p.school, "description": p.description, "source": p.source, "isPublic": bool(p.is_public), "isBuiltin": False, "profile": p.profile_json}}

    @app.put("/api/admin/profiles/{profile_id}")
    def admin_profiles_update(profile_id: int, request: Request, payload: dict = Body(...), admin: User = Depends(get_admin_user)):
        s = _st(request)
        if not isinstance(payload, dict):
            raise bad_request("参数格式错误")
        with s.db.session() as sdb:
            try:
                p = update_school_profile(sdb, admin, profile_id, payload)
            except ValueError as exc:
                raise bad_request("排版规则校验失败：" + str(exc), "invalid_profile") from exc
            return {"profile": {"id": p.id, "builtinKey": p.builtin_key, "name": p.name, "school": p.school, "description": p.description, "source": p.source, "isPublic": bool(p.is_public), "isBuiltin": p.builtin_key is not None, "profile": p.profile_json}}

    @app.delete("/api/admin/profiles/{profile_id}")
    def admin_profiles_delete(profile_id: int, request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            delete_school_profile(sdb, admin, profile_id)
            return {"deleted": True, "profileId": profile_id}

    @app.get("/api/admin/libraries")
    def admin_libraries(request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        with s.db.session() as sdb:
            libs = sdb.scalars(select(Library).order_by(Library.created_at.desc())).all()
            items = []
            for lib in libs:
                doc_count = sdb.scalar(select(func.count(LibraryDocument.id)).where(LibraryDocument.library_id == lib.id)) or 0
                member_count = sdb.scalar(select(func.count(LibraryMember.id)).where(LibraryMember.library_id == lib.id)) or 0
                owner = sdb.get(User, lib.owner_id)
                d = library_to_dict(lib, doc_count=int(doc_count), role="admin", member_count=int(member_count))
                d["ownerEmail"] = owner.email if owner else ""
                d["ownerName"] = owner.name if owner else ""
                items.append(d)
            return {"items": items, "total": len(items)}

    @app.get("/api/admin/users")
    def admin_users(request: Request, admin: User = Depends(get_admin_user), limit: int = 200):
        s = _st(request)
        limit = max(1, min(int(limit or 200), 500))
        with s.db.session() as sdb:
            users = sdb.scalars(select(User).order_by(User.created_at.desc()).limit(limit)).all()
            return {"items": [user_to_dict(u) for u in users]}

    @app.get("/api/admin/complaints")
    def admin_complaints(request: Request, admin: User = Depends(get_admin_user), status: str | None = None, limit: int = 100):
        s = _st(request)
        limit = max(1, min(int(limit or 100), 500))
        with s.db.session() as sdb:
            stmt = select(Complaint).order_by(Complaint.created_at.desc())
            if status:
                stmt = stmt.where(Complaint.status == status)
            rows = sdb.scalars(stmt.limit(limit)).all()
            return {"items": [complaint_to_dict(c) for c in rows], "total": len(rows)}

    @app.patch("/api/admin/complaints/{complaint_id}")
    def admin_complaint_patch(complaint_id: int, body: ComplaintPatchBody, request: Request, admin: User = Depends(get_admin_user)):
        s = _st(request)
        st = (body.status or "").strip().lower()
        if st not in ("open", "resolved"):
            raise bad_request("status 仅支持 open 或 resolved")
        with s.db.session() as sdb:
            c = sdb.get(Complaint, complaint_id)
            if c is None:
                raise not_found("投诉记录不存在", "complaint_not_found")
            c.status = st
            c.resolved_at = utcnow() if st == "resolved" else None
            add_audit(sdb, admin.id, "complaint_updated", "complaint", c.id, {"status": st})
            return complaint_to_dict(c)

    @app.get("/api/admin/audit")
    def admin_audit(request: Request, admin: User = Depends(get_admin_user), action: str | None = None, limit: int = 100):
        s = _st(request)
        limit = max(1, min(int(limit or 100), 300))
        with s.db.session() as sdb:
            stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
            if action:
                stmt = stmt.where(AuditLog.action == action)
            rows = sdb.scalars(stmt.limit(limit)).all()
            return {
                "items": [
                    {"id": a.id, "actorId": a.actor_id, "action": a.action, "targetType": a.target_type, "targetId": a.target_id, "meta": a.meta, "createdAt": iso(a.created_at)}
                    for a in rows
                ],
                "total": len(rows),
            }

    # ------------------------------------------------------------------
    # 自托管 Web 工作台（纯静态、无 CDN）
    # ------------------------------------------------------------------
    web_dir = Path(__file__).resolve().parent.parent / "web"
    if settings.serve_web:
        if web_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(web_dir)), name="paperforge-assets")

        def _index_response():
            index = web_dir / "index.html"
            if not index.is_file():
                raise ServiceError("前端静态资源不存在，请使用 CLI 或 API", 404, "web_not_found")
            return FileResponse(str(index), media_type="text/html; charset=utf-8")

        @app.get("/", include_in_schema=False)
        def web_root():
            return _index_response()

        @app.get("/privacy", include_in_schema=False)
        def web_privacy():
            return _index_response()

    return app


# 供 uvicorn 直接使用：`uvicorn paperforge.platform.app:app` 或 `paperforge serve`
class _LazyApp:
    """延迟创建 FastAPI 实例：导入模块不产生数据库/后台线程副作用，首次请求时再初始化。"""

    def __init__(self):
        self._app: FastAPI | None = None
        self._lock = threading.Lock()

    def _ensure(self) -> FastAPI:
        if self._app is None:
            with self._lock:
                if self._app is None:
                    self._app = create_app()
        return self._app

    async def __call__(self, scope, receive, send):
        await self._ensure()(scope, receive, send)


app: Any = _LazyApp()


def get_app() -> FastAPI:
    return create_app()