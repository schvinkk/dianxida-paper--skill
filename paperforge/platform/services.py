"""PaperForge 平台核心业务：定价、订单、支付幂等、检测流水线、自建库、隐私清理、后台管理。"""
from __future__ import annotations

import hashlib
import math
import re
import secrets
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from ..aigc import ExternalAIGCProvider, run_aigc
from ..profile import get_builtin_profile
from ..report import build_check_summary, build_batch_summary, summarize_result
from ..tiers import disallowed_items, normalize_tier, tier_catalog
from ..similarity import SimilarityEngine, SourceDocument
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
from .security import decrypt_secret, mask_secret
from ..providers.paperpass import (
    MockPaperPassProvider,
    PaperPassClient,
    PaperPassError,
    PaperPassProvider,
    assert_no_cnki,
)
from ..providers.payments import (
    PaymentGateway,
    PaymentGatewayError,
    PaymentNotification,
    build_payment_gateway,
)

CHECK_TYPE_ORDER = ("paperpass", "academic", "private", "aigc")
CHECK_TYPE_LABELS = {
    "paperpass": "PaperPass 公共库",
    "academic": "公开学术源预检",
    "private": "自建库互查",
    "aigc": "AIGC 预检",
}
PURPOSE_LABELS = {"check": "论文检测", "library_batch": "自建库批量互查", "rewrite": "辅助改写", "class_package": "班级套餐"}
DEFAULT_CLASS_PACKAGE_CREDITS = 50
MAX_LIBRARY_DOC_CHARS = 600_000
MAX_BATCH_DOCS = 50


class ServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "bad_request", extra: dict | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.extra = extra or {}


def bad_request(message: str, code: str = "bad_request") -> ServiceError:
    return ServiceError(message, 400, code)


def forbidden(message: str = "无权执行该操作", code: str = "forbidden") -> ServiceError:
    return ServiceError(message, 403, code)


def not_found(message: str = "记录不存在", code: str = "not_found") -> ServiceError:
    return ServiceError(message, 404, code)


def conflict(message: str, code: str = "conflict") -> ServiceError:
    return ServiceError(message, 409, code)


def _sanitize_error(exc: Exception | str, fallback: str = "服务暂时不可用") -> str:
    msg = str(exc) if not isinstance(exc, str) else exc
    if not msg:
        msg = fallback
    msg = re.sub(r"(?i)(authorization|bearer|token|api[_-]?key|secret)\s*[:=]?\s*[A-Za-z0-9._\-]{6,}", r"\1=***", msg)
    msg = re.sub(r"https?://\S+", "[上游地址]", msg)
    return msg[:160]


def add_audit(db, actor_id: int | None, action: str, target_type: str = "", target_id: str = "", meta: dict | None = None) -> None:
    db.add(
        AuditLog(
            actor_id=actor_id,
            action=action[:80],
            target_type=target_type[:40],
            target_id=str(target_id or "")[:80],
            meta=meta or {},
        )
    )


def _ceil_div(a: int, b: int) -> int:
    return (a + b - 1) // b if b > 0 else 0


def content_hash(text: str) -> str:
    return hashlib.sha256((text or "").strip().encode("utf-8")).hexdigest()


def rewrite_hash(text: str, mode: str) -> str:
    return hashlib.sha256(f"rewrite:{mode}:{text}".encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# 定价
# ---------------------------------------------------------------------------

PRICING_FIELDS = (
    "paperpass_per_1000_cents",
    "paperpass_floor_cents",
    "academic_per_1000_cents",
    "private_per_item_cents",
    "aigc_per_1000_cents",
    "rewrite_per_1000_cents",
    "combo_discount_percent",
    "class_package_price_cents",
)


def get_pricing(db) -> PricingConfig:
    pricing = db.get(PricingConfig, 1)
    if pricing is None:
        pricing = PricingConfig(id=1)
        db.add(pricing)
        db.flush()
    return pricing


def pricing_to_dict(p: PricingConfig, *, premium_live: bool | None = None) -> dict:
    out = {k: int(getattr(p, k)) for k in PRICING_FIELDS}
    out["updatedAt"] = iso(p.updated_at)
    out["updatedBy"] = p.updated_by
    out["priceFloorSatisfied"] = int(p.paperpass_per_1000_cents) >= int(p.paperpass_floor_cents)
    # 版本分层（标准版 / 高级版）的 SKU 目录：价格来自同一份 PricingConfig；
    # 上游没接通时高级版一律 onSale=False（前端显示「预约中」，不允许下单）。
    out["tiers"] = tier_catalog(p, premium_live=bool(premium_live))
    out["display"] = {
        "paperpassPer1000Yuan": f"{p.paperpass_per_1000_cents / 100:.2f}",
        "paperpassFloorYuan": f"{p.paperpass_floor_cents / 100:.2f}",
        "academicPer1000Yuan": f"{p.academic_per_1000_cents / 100:.2f}",
        "privatePerItemYuan": f"{p.private_per_item_cents / 100:.2f}",
        "aigcPer1000Yuan": f"{p.aigc_per_1000_cents / 100:.2f}",
        "rewritePer1000Yuan": f"{p.rewrite_per_1000_cents / 100:.2f}",
        "classPackageYuan": f"{p.class_package_price_cents / 100:.2f}",
    }
    return out


def update_pricing(db, patch: dict, actor_id: int | None) -> PricingConfig:
    if not isinstance(patch, dict):
        raise bad_request("价格参数格式错误")
    pricing = get_pricing(db)
    new_values = {k: int(getattr(pricing, k)) for k in PRICING_FIELDS}
    for key in PRICING_FIELDS:
        if key in patch and patch[key] is not None:
            if isinstance(patch[key], bool):
                raise bad_request(f"{key} 必须为非负整数")
            try:
                val = int(patch[key])
            except (TypeError, ValueError):
                raise bad_request(f"{key} 必须为非负整数")
            if val < 0:
                raise bad_request(f"{key} 不得为负数")
            new_values[key] = val
    if new_values["paperpass_per_1000_cents"] < new_values["paperpass_floor_cents"]:
        raise ServiceError(
            "PaperPass 售价不得低于上游限价：当前售价 "
            f"{new_values['paperpass_per_1000_cents'] / 100:.2f} 元/千字 < 限价 {new_values['paperpass_floor_cents'] / 100:.2f} 元/千字",
            422,
            "below_price_floor",
        )
    if new_values["paperpass_floor_cents"] <= 0:
        raise bad_request("PaperPass 上游限价必须大于 0（默认 1.40 元/千字）")
    if new_values["combo_discount_percent"] > 50:
        raise bad_request("组合折扣不得高于 50%")
    for key, val in new_values.items():
        setattr(pricing, key, val)
    pricing.updated_at = utcnow()
    pricing.updated_by = actor_id
    add_audit(db, actor_id, "pricing_updated", "pricing", "1", {"values": new_values})
    db.flush()
    return pricing


def quote_check(check_types: list[str], word_count: int, pricing: PricingConfig, *, document_count: int = 1) -> dict:
    if not isinstance(check_types, list) or not check_types:
        raise bad_request("请至少选择一种检测类型（paperpass / academic / private / aigc）", "invalid_check_types")
    normalized: list[str] = []
    for t in check_types:
        if not isinstance(t, str) or t not in CHECK_TYPE_ORDER:
            raise bad_request(f"不支持的检测类型：{t}", "invalid_check_types")
        if t not in normalized:
            normalized.append(t)
    normalized = [t for t in CHECK_TYPE_ORDER if t in normalized]
    wc = max(1, int(word_count or 0))
    docs = max(1, int(document_count or 1))
    items: list[dict] = []
    for key in normalized:
        if key == "paperpass":
            unit = int(pricing.paperpass_per_1000_cents)
            if unit < int(pricing.paperpass_floor_cents):
                raise ServiceError("PaperPass 售价低于上游限价，已阻止下单，请联系管理员调整价格", 422, "below_price_floor")
            raw = _ceil_div(wc * unit, 1000)
            items.append({"key": key, "label": CHECK_TYPE_LABELS[key], "rawAmountCents": raw, "unitPriceCents": unit, "billedUnits": wc, "unit": "per_1000_chars"})
        elif key == "academic":
            unit = int(pricing.academic_per_1000_cents)
            raw = _ceil_div(wc * unit, 1000)
            items.append({"key": key, "label": CHECK_TYPE_LABELS[key], "rawAmountCents": raw, "unitPriceCents": unit, "billedUnits": wc, "unit": "per_1000_chars"})
        elif key == "private":
            unit = int(pricing.private_per_item_cents)
            raw = docs * unit
            items.append({"key": key, "label": CHECK_TYPE_LABELS[key], "rawAmountCents": raw, "unitPriceCents": unit, "billedUnits": docs, "unit": "per_document"})
        elif key == "aigc":
            unit = int(pricing.aigc_per_1000_cents)
            raw = _ceil_div(wc * unit, 1000)
            items.append({"key": key, "label": CHECK_TYPE_LABELS[key], "rawAmountCents": raw, "unitPriceCents": unit, "billedUnits": wc, "unit": "per_1000_chars"})
    subtotal = sum(it["rawAmountCents"] for it in items)
    discount_pct = int(pricing.combo_discount_percent) if len(items) >= 3 else 0
    discount = subtotal * discount_pct // 100
    total = subtotal - discount
    # 按比例把组合折扣分摊到每一项，保证失败项退款可精确计算
    if items:
        allocated_sum = 0
        for idx, it in enumerate(items):
            if subtotal <= 0:
                net = 0
            elif idx == len(items) - 1:
                net = total - allocated_sum
            else:
                net = it["rawAmountCents"] * total // subtotal
                allocated_sum += net
            it["amountCents"] = max(0, net)
    return {
        "checkTypes": normalized,
        "wordCount": wc,
        "documentCount": docs,
        "items": items,
        "subtotalCents": subtotal,
        "discountPercent": discount_pct,
        "discountCents": discount,
        "totalCents": total,
        "pricingSnapshot": {
            "paperpassPer1000Cents": int(pricing.paperpass_per_1000_cents),
            "paperpassFloorCents": int(pricing.paperpass_floor_cents),
        },
    }


def quote_rewrite(word_count: int, pricing: PricingConfig) -> dict:
    wc = max(1, int(word_count or 0))
    unit = int(pricing.rewrite_per_1000_cents)
    total = _ceil_div(wc * unit, 1000)
    return {
        "wordCount": wc,
        "items": [{"key": "rewrite", "label": "辅助改写", "rawAmountCents": total, "amountCents": total, "unitPriceCents": unit, "billedUnits": wc, "unit": "per_1000_chars"}],
        "subtotalCents": total,
        "discountPercent": 0,
        "discountCents": 0,
        "totalCents": total,
    }


# ---------------------------------------------------------------------------
# 序列化
# ---------------------------------------------------------------------------


def user_to_dict(u: User) -> dict:
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "isActive": bool(u.is_active), "createdAt": iso(u.created_at)}


def task_to_dict(t: Task, *, includeSummary: bool = True) -> dict:
    data = {
        "id": t.id,
        "kind": t.kind,
        "mode": t.mode,
        "checkTypes": list(t.check_types or []),
        "libraryId": t.library_id,
        "fileName": t.file_name_masked,
        "wordCount": t.word_count,
        "charCount": t.char_count,
        "documentCount": t.document_count,
        "status": t.status,
        "addToLibrary": bool(t.add_to_library),
        "errorMessage": t.error_message,
        "createdAt": iso(t.created_at),
        "updatedAt": iso(t.updated_at),
        "completedAt": iso(t.completed_at),
        "hasReport": bool(t.result_full),
    }
    if includeSummary:
        data["summary"] = t.result_summary
    return data


def order_to_dict(o: Order) -> dict:
    return {
        "orderNo": o.order_no,
        "taskId": o.task_id,
        "purpose": o.purpose,
        "purposeLabel": PURPOSE_LABELS.get(o.purpose, o.purpose),
        "status": o.status,
        "amountCents": o.amount_cents,
        "refundedCents": o.refunded_cents,
        "payMethod": o.pay_method,
        "gateway": o.gateway,
        "description": o.description,
        "items": o.items or [],
        "meta": o.meta or {},
        "contentHash": o.content_hash,
        "consumedAt": iso(o.consumed_at),
        "refundReason": o.refund_reason,
        "createdAt": iso(o.created_at),
        "paidAt": iso(o.paid_at),
        "refundedAt": iso(o.refunded_at),
    }


def library_to_dict(lib: Library, *, doc_count: int | None = None, role: str | None = None, member_count: int | None = None) -> dict:
    return {
        "id": lib.id,
        "name": lib.name,
        "description": lib.description,
        "scope": lib.scope,
        "ownerId": lib.owner_id,
        "checkCredits": lib.check_credits,
        "version": lib.version,
        "role": role,
        "documentCount": doc_count,
        "memberCount": member_count,
        "createdAt": iso(lib.created_at),
    }


def library_doc_to_dict(d: LibraryDocument) -> dict:
    # 注意：不返回全文，保护入库文档隐私
    return {
        "id": d.id,
        "libraryId": d.library_id,
        "title": d.title,
        "charCount": d.char_count,
        "source": d.source,
        "createdBy": d.created_by,
        "createdAt": iso(d.created_at),
    }


def complaint_to_dict(c: Complaint) -> dict:
    return {
        "id": c.id,
        "userId": c.user_id,
        "orderNo": c.order_no,
        "contact": c.contact,
        "content": c.content,
        "status": c.status,
        "createdAt": iso(c.created_at),
        "resolvedAt": iso(c.resolved_at),
    }


# ---------------------------------------------------------------------------
# 自建库
# ---------------------------------------------------------------------------


def library_role(db, library: Library, user: User) -> str | None:
    if user.role == "admin":
        return "admin"
    if library.owner_id == user.id:
        return "owner"
    member = db.scalar(select(LibraryMember).where(LibraryMember.library_id == library.id, LibraryMember.user_id == user.id))
    return member.role if member else None


def get_library_or_404(db, library_id: int) -> Library:
    lib = db.get(Library, int(library_id))
    if lib is None:
        raise not_found("自建库不存在", "library_not_found")
    return lib


def require_library(db, library_id: int, user: User, *, write: bool = False) -> tuple[Library, str]:
    lib = get_library_or_404(db, library_id)
    role = library_role(db, lib, user)
    if role is None:
        raise forbidden("你不是该自建库成员，无权访问", "not_library_member")
    if write and role == "member" and False:
        raise forbidden("仅库管理员可执行该操作", "library_readonly")
    return lib, role


def can_manage_library(role: str | None) -> bool:
    return role in ("owner", "manager", "admin")


def create_library(db, user: User, name: str, description: str = "", scope: str = "class") -> tuple[Library, str]:
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise bad_request("自建库名称长度需为 1–80 个字符")
    if scope not in ("class", "department", "group", "other"):
        scope = "other"
    lib = Library(name=name, description=(description or "").strip()[:500], scope=scope, owner_id=user.id)
    db.add(lib)
    db.flush()
    db.add(LibraryMember(library_id=lib.id, user_id=user.id, role="owner"))
    add_audit(db, user.id, "library_created", "library", lib.id, {"scope": scope})
    db.flush()
    return lib, "owner"


def list_libraries_for_user(db, user: User) -> list[dict]:
    if user.role == "admin":
        libs = db.scalars(select(Library).order_by(Library.created_at.desc())).all()
        roles = {lib.id: "admin" for lib in libs}
    else:
        member_rows = db.execute(
            select(Library, LibraryMember.role)
            .join(LibraryMember, LibraryMember.library_id == Library.id)
            .where(LibraryMember.user_id == user.id)
            .order_by(Library.created_at.desc())
        ).all()
        libs = [row[0] for row in member_rows]
        roles = {row[0].id: row[1] for row in member_rows}
    out = []
    for lib in libs:
        doc_count = db.scalar(select(func.count(LibraryDocument.id)).where(LibraryDocument.library_id == lib.id)) or 0
        member_count = db.scalar(select(func.count(LibraryMember.id)).where(LibraryMember.library_id == lib.id)) or 0
        out.append(library_to_dict(lib, doc_count=int(doc_count), role=roles.get(lib.id), member_count=int(member_count)))
    return out


def add_library_document(db, library: Library, *, title: str, text: str, created_by: int | None, source: str = "manual") -> tuple[LibraryDocument, bool]:
    text = (text or "").strip()
    if len(text) < 20:
        raise bad_request("文档内容过短（至少 20 个字符），无法入库")
    if len(text) > MAX_LIBRARY_DOC_CHARS:
        raise bad_request(f"单篇入库文档不得超过 {MAX_LIBRARY_DOC_CHARS} 字符")
    h = content_hash(text)
    existing = db.scalar(select(LibraryDocument).where(LibraryDocument.library_id == library.id, LibraryDocument.content_hash == h))
    if existing is not None:
        return existing, False
    doc = LibraryDocument(
        library_id=library.id,
        title=((title or "").strip() or "未命名文档")[:160],
        text=text,
        char_count=len(text),
        content_hash=h,
        source=source,
        created_by=created_by,
    )
    db.add(doc)
    library.version = int(library.version or 0) + 1
    db.flush()
    return doc, True


def add_library_member(db, library: Library, actor: User, actor_role: str, email: str, role: str = "member") -> dict:
    if not can_manage_library(actor_role):
        raise forbidden("仅库所有者/管理员可管理成员")
    if role not in ("manager", "member"):
        raise bad_request("成员角色仅支持 manager 或 member")
    target = db.scalar(select(User).where(User.email == (email or "").strip().lower()))
    if target is None:
        raise not_found("该邮箱尚未注册 PaperForge 账号，请对方先注册后再加入", "user_not_found")
    if target.id == library.owner_id:
        raise bad_request("该用户已是自建库所有者")
    existing = db.scalar(select(LibraryMember).where(LibraryMember.library_id == library.id, LibraryMember.user_id == target.id))
    if existing is not None:
        if existing.role == "owner":
            raise bad_request("不能修改所有者角色")
        existing.role = role
    else:
        db.add(LibraryMember(library_id=library.id, user_id=target.id, role=role))
    add_audit(db, actor.id, "library_member_added", "library", library.id, {"memberId": target.id, "role": role})
    db.flush()
    return {"userId": target.id, "email": target.email, "name": target.name, "role": role}


def list_library_members(db, library: Library) -> list[dict]:
    rows = db.execute(
        select(LibraryMember, User).join(User, User.id == LibraryMember.user_id).where(LibraryMember.library_id == library.id)
    ).all()
    seen = set()
    out = []
    owner = db.get(User, library.owner_id)
    for member, u in rows:
        if u.id in seen:
            continue
        seen.add(u.id)
        role = "owner" if u.id == library.owner_id else member.role
        out.append({"userId": u.id, "email": u.email, "name": u.name, "role": role, "createdAt": iso(member.created_at)})
    if owner is not None and owner.id not in seen:
        out.insert(0, {"userId": owner.id, "email": owner.email, "name": owner.name, "role": "owner", "createdAt": iso(library.created_at)})
    out.sort(key=lambda x: (0 if x["role"] == "owner" else 1 if x["role"] == "manager" else 2))
    return out


def remove_library_member(db, library: Library, actor: User, actor_role: str, member_user_id: int) -> None:
    if not can_manage_library(actor_role):
        raise forbidden("仅库所有者/管理员可管理成员")
    if int(member_user_id) == library.owner_id:
        raise bad_request("不能移除自建库所有者")
    target = db.scalar(select(LibraryMember).where(LibraryMember.library_id == library.id, LibraryMember.user_id == int(member_user_id)))
    if target is None:
        raise not_found("该成员不在自建库中", "member_not_found")
    db.delete(target)
    add_audit(db, actor.id, "library_member_removed", "library", library.id, {"memberId": int(member_user_id)})
    db.flush()


def library_doc_sources(db, library_id: int) -> tuple[list[SourceDocument], str]:
    lib = db.get(Library, library_id)
    if lib is None:
        raise ValueError("自建库不存在或已被删除")
    docs = db.scalars(select(LibraryDocument).where(LibraryDocument.library_id == library_id)).all()
    sources = [
        SourceDocument(id=f"lib-{d.id}", title=d.title, text=d.text, source_type="private_library", extra={"libraryId": library_id, "docId": d.id})
        for d in docs
    ]
    return sources, lib.name


# ---------------------------------------------------------------------------
# 任务创建（只把原文放入内存 TTL 缓存，不落库）
# ---------------------------------------------------------------------------


def _order_no() -> str:
    return "PF" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + secrets.token_hex(3).upper()


def _create_order(db, *, user_id: int, purpose: str, task_id: str | None, amount_cents: int, items: list, description: str, gateway_name: str = "mock", content_hash: str | None = None, meta: dict | None = None, status: str = "pending") -> Order:
    order = Order(
        order_no=_order_no(),
        user_id=user_id,
        task_id=task_id,
        purpose=purpose,
        status=status,
        amount_cents=int(amount_cents),
        items=items,
        description=description[:200],
        gateway=gateway_name,
        content_hash=content_hash,
        meta=meta or {},
    )
    db.add(order)
    db.flush()
    return order


def tier_label(tier: str) -> str:
    """版本中文名（用于报错文案）。"""
    return "高级版" if normalize_tier(tier) == "premium" else "标准版"


def create_check_task(db, cache, user: User, parsed, check_types: list[str], *, library_id: int | None, add_to_library: bool, pricing: PricingConfig, privacy: PrivacySettings, masked_file_name: str, gateway_name: str, ttl_seconds: int, tier: str = "standard") -> tuple[Task, Order, dict]:
    tier = normalize_tier(tier)
    blocked = disallowed_items(tier, check_types)
    if blocked:
        raise ServiceError(
            f"{tier_label(tier)}不包含：{'、'.join(blocked)}（属于高级版，需先开通）",
            422,
            "tier_not_allowed",
        )
    if library_id is not None:
        require_library(db, int(library_id), user)
    if add_to_library:
        if not privacy.allow_user_add_to_library and user.role != "admin":
            raise forbidden("平台已关闭“用户主动入库”功能，如有需要请联系管理员", "optin_disabled")
        if library_id is None:
            raise bad_request("勾选“加入自建库”时必须指定目标自建库")
    quote = quote_check(check_types, parsed.word_count, pricing, document_count=1)
    quote["tier"] = tier
    task_id = uuid.uuid4().hex
    task = Task(
        id=task_id,
        user_id=user.id,
        kind="check",
        check_types=quote["checkTypes"],
        library_id=int(library_id) if library_id is not None else None,
        file_name_masked=masked_file_name[:100],
        word_count=parsed.word_count,
        char_count=parsed.char_count,
        document_count=1,
        status="pending_payment",
        add_to_library=bool(add_to_library),
    )
    db.add(task)
    db.flush()
    order = _create_order(
        db,
        user_id=user.id,
        purpose="check",
        task_id=task_id,
        amount_cents=quote["totalCents"],
        items=quote["items"],
        description=f"论文检测：{' + '.join(CHECK_TYPE_LABELS[k] for k in quote['checkTypes'])}（{parsed.word_count} 字）",
        gateway_name=gateway_name,
        meta={"wordCount": parsed.word_count, "checkTypes": quote["checkTypes"], "documentCount": 1, "tier": tier},
    )
    cache.put(
        task_id,
        {"kind": "check", "text": parsed.text, "titleHint": getattr(parsed, "title_hint", "") or "", "fileName": masked_file_name},
        ttl_seconds,
    )
    add_audit(db, user.id, "check_task_created", "task", task_id, {"checkTypes": quote["checkTypes"], "wordCount": parsed.word_count, "totalCents": quote["totalCents"]})
    db.flush()
    return task, order, quote


def create_library_batch_task(db, cache, user: User, docs: list[dict], mode: str, *, library_id: int, add_to_library: bool, pricing: PricingConfig, privacy: PrivacySettings, gateway_name: str, ttl_seconds: int) -> dict:
    if mode not in ("vertical", "horizontal"):
        raise bad_request("批量互查模式仅支持 vertical（纵向查重）或 horizontal（横向互查）")
    if not docs or len(docs) > MAX_BATCH_DOCS:
        raise bad_request(f"批量互查需上传 1–{MAX_BATCH_DOCS} 篇文档")
    if mode == "horizontal" and len(docs) < 2:
        raise bad_request("横向互查至少需要 2 篇文档")
    lib, role = require_library(db, int(library_id), user)
    if add_to_library:
        if not privacy.allow_user_add_to_library and user.role != "admin":
            raise forbidden("平台已关闭“用户主动入库”功能，如有需要请联系管理员", "optin_disabled")
    total_words = sum(int(d["word_count"]) for d in docs)
    quote = quote_check(["private"], total_words, pricing, document_count=len(docs))
    task_id = uuid.uuid4().hex
    task = Task(
        id=task_id,
        user_id=user.id,
        kind="library_batch",
        mode=mode,
        check_types=["private"],
        library_id=lib.id,
        file_name_masked=f"{len(docs)} 篇文档批量互查",
        word_count=total_words,
        char_count=sum(int(d.get("char_count") or len(d.get("text") or "")) for d in docs),
        document_count=len(docs),
        status="pending_payment",
        add_to_library=bool(add_to_library),
    )
    db.add(task)
    db.flush()
    payload = {
        "kind": "library_batch",
        "mode": mode,
        "libraryId": lib.id,
        "documents": [{"id": f"doc-{idx + 1}", "title": d["title"][:160], "text": d["text"], "wordCount": int(d["word_count"]), "charCount": int(d.get("char_count") or len(d["text"]))} for idx, d in enumerate(docs)],
    }
    credits_used = False
    order = None
    if lib.check_credits >= len(docs):
        # 班级套餐次数抵扣：无需支付，直接排队；失败时退回次数
        lib.check_credits -= len(docs)
        credits_used = True
        payload["freeByCredits"] = len(docs)
        task.status = "queued"
    else:
        order = _create_order(
            db,
            user_id=user.id,
            purpose="library_batch",
            task_id=task_id,
            amount_cents=quote["totalCents"],
            items=quote["items"],
            description=f"自建库批量{'横向互查' if mode == 'horizontal' else '纵向查重'}（{len(docs)} 篇）",
            gateway_name=gateway_name,
            meta={"documentCount": len(docs), "mode": mode, "libraryId": lib.id},
        )
    cache.put(task_id, payload, ttl_seconds)
    add_audit(db, user.id, "library_batch_created", "task", task_id, {"mode": mode, "documents": len(docs), "creditsUsed": credits_used, "totalCents": quote["totalCents"]})
    db.flush()
    return {"task": task, "order": order, "quote": quote, "creditsUsed": credits_used}


def create_rewrite_order(db, user: User, text: str, mode: str, pricing: PricingConfig, gateway_name: str) -> tuple[Order, dict]:
    if mode not in ("light", "balanced", "deep"):
        raise bad_request("改写模式仅支持 light / balanced / deep")
    word_count = len(re.sub(r"\s", "", text))
    quote = quote_rewrite(word_count, pricing)
    h = rewrite_hash(text, mode)
    order = _create_order(
        db,
        user_id=user.id,
        purpose="rewrite",
        task_id=None,
        amount_cents=quote["totalCents"],
        items=quote["items"],
        description=f"辅助改写（{mode} 模式，{word_count} 字）",
        gateway_name=gateway_name,
        content_hash=h,
        meta={"mode": mode, "wordCount": word_count},
    )
    add_audit(db, user.id, "rewrite_order_created", "order", order.order_no, {"wordCount": word_count, "mode": mode, "totalCents": quote["totalCents"]})
    db.flush()
    return order, quote


def consume_rewrite_order(db, order: Order) -> bool:
    """原子消费已支付的改写订单，防止同一订单被重复使用。"""
    if order.purpose != "rewrite" or order.status != "paid" or order.consumed_at is not None:
        return False
    res = db.execute(
        update(Order)
        .where(Order.order_no == order.order_no, Order.status == "paid", Order.consumed_at.is_(None))
        .values(consumed_at=utcnow())
    )
    return res.rowcount == 1


def create_class_package_order(db, library: Library, user: User, pricing: PricingConfig, gateway_name: str) -> tuple[Order, dict]:
    amount = int(pricing.class_package_price_cents)
    items = [{"key": "class_package", "label": "班级套餐（50 次互查额度）", "rawAmountCents": amount, "amountCents": amount, "unitPriceCents": amount, "billedUnits": 1, "unit": "package"}]
    quote = {"items": items, "subtotalCents": amount, "discountPercent": 0, "discountCents": 0, "totalCents": amount}
    order = _create_order(
        db,
        user_id=user.id,
        purpose="class_package",
        task_id=None,
        amount_cents=amount,
        items=items,
        description=f"班级套餐：{library.name}（50 次互查额度）",
        gateway_name=gateway_name,
        meta={"libraryId": library.id, "credits": DEFAULT_CLASS_PACKAGE_CREDITS},
    )
    add_audit(db, user.id, "class_package_order_created", "order", order.order_no, {"libraryId": library.id, "amountCents": amount})
    db.flush()
    return order, quote


# ---------------------------------------------------------------------------
# 支付与退款
# ---------------------------------------------------------------------------


def _gateway_for_order(state, order: Order) -> PaymentGateway:
    if state.gateway is not None and state.gateway.name == order.gateway:
        return state.gateway
    if order.gateway in ("", "mock") and state.gateway is not None:
        return state.gateway
    try:
        return build_payment_gateway(order.gateway)
    except Exception as exc:
        raise PaymentGatewayError(f"订单支付网关 {order.gateway} 当前不可用") from exc


def start_order_payment(state, user: User, order_no: str, pay_method: str) -> dict:
    if pay_method not in ("wechat", "alipay"):
        raise bad_request("支付方式仅支持 wechat（微信支付）或 alipay（支付宝）")
    expired = False
    result: dict | None = None
    with state.db.session() as db:
        order = db.get(Order, order_no)
        if order is None or order.user_id != user.id:
            raise not_found("订单不存在", "order_not_found")
        if order.status != "pending":
            raise conflict("订单已支付或已关闭，无法重复发起支付", "order_not_pending")
        if order.purpose in ("check", "library_batch") and order.task_id:
            if state.cache.get(order.task_id) is None:
                # 注意：状态变更必须在事务提交后再抛错，否则 raise 会触发 session 回滚，取消/过期状态不会落库。
                order.status = "cancelled"
                task = db.get(Task, order.task_id)
                if task is not None and task.status in ("pending_payment", "queued"):
                    task.status = "expired"
                    task.error_message = "临时文本已过期，请重新上传"
                    task.updated_at = utcnow()
                    task.completed_at = utcnow()
                add_audit(db, user.id, "order_cancelled_temp_expired", "order", order.order_no, {"taskId": order.task_id})
                expired = True
        if not expired:
            subject = f"{PURPOSE_LABELS.get(order.purpose, '订单')} {order.order_no[-6:]}"
            notify_url = f"{state.settings.public_base_url}/api/payments/{state.gateway.name}/notify"
            return_url = f"{state.settings.public_base_url}/#/pay/{order.order_no}"
            try:
                creation = state.gateway.create_payment(
                    order_no=order.order_no,
                    amount_cents=order.amount_cents,
                    subject=subject,
                    pay_method=pay_method,
                    notify_url=notify_url,
                    return_url=return_url,
                )
            except PaymentGatewayError as exc:
                raise ServiceError(f"支付下单失败：{_sanitize_error(exc, '支付网关异常')}", 502, "payment_gateway_error") from exc
            except Exception as exc:
                raise ServiceError("支付下单失败，请稍后重试", 502, "payment_gateway_error") from exc
            order.pay_method = creation.pay_method
            order.gateway = creation.gateway
            if creation.trade_no:
                order.gateway_trade_no = creation.trade_no
            # 持久化支付跳转地址/二维码文本，便于用户刷新支付页后仍能继续支付（仅订单所有者与管理员可见）
            order.meta = {**(order.meta or {}), "payUrl": creation.pay_url, "qrText": creation.qr_text, "payMethod": creation.pay_method}
            add_audit(db, user.id, "payment_created", "order", order.order_no, {"gateway": creation.gateway, "method": creation.pay_method})
            result = {
                "orderNo": order.order_no,
                "amountCents": order.amount_cents,
                "payMethod": creation.pay_method,
                "gateway": creation.gateway,
                "payUrl": creation.pay_url,
                "qrText": creation.qr_text,
                "mock": creation.gateway == "mock",
            }
    if expired:
        raise conflict("临时文本已过期或服务已重启，请重新上传后再支付", "temp_text_expired")
    return result or {}


def _apply_order_paid(db, order: Order, trade_no: str, gateway_name: str) -> bool:
    """幂等地把订单置为已支付；仅首次生效，返回是否首次。"""
    if order.status != "pending":
        return False
    order.status = "paid"
    order.paid_at = utcnow()
    order.gateway = gateway_name or order.gateway
    order.gateway_trade_no = trade_no
    if order.purpose in ("check", "library_batch") and order.task_id:
        task = db.get(Task, order.task_id)
        if task is not None and task.status == "pending_payment":
            task.status = "queued"
            task.updated_at = utcnow()
    elif order.purpose == "class_package":
        library_id = (order.meta or {}).get("libraryId")
        credits = int((order.meta or {}).get("credits") or DEFAULT_CLASS_PACKAGE_CREDITS)
        lib = db.get(Library, int(library_id)) if library_id else None
        if lib is not None:
            lib.check_credits = int(lib.check_credits or 0) + credits
            add_audit(db, order.user_id, "class_package_credits_added", "library", lib.id, {"credits": credits, "orderNo": order.order_no})
    return True


def process_payment_notification(state, notification: PaymentNotification) -> dict:
    if notification.status != "success":
        return {"ok": True, "ignored": True, "duplicate": False, "newlyPaid": False}
    if not notification.order_no:
        raise bad_request("支付回调缺少订单号")
    mismatch: tuple[int, int] | None = None
    result: dict | None = None
    with state.db.session() as db:
        order = db.get(Order, notification.order_no)
        if order is None:
            raise not_found("订单不存在", "order_not_found")
        existing = db.scalar(select(PaymentEvent).where(PaymentEvent.provider == notification.gateway, PaymentEvent.event_id == notification.event_id))
        if existing is not None:
            newly = _apply_order_paid(db, order, notification.trade_no, notification.gateway)
            return {"ok": True, "duplicate": True, "newlyPaid": newly, "order": order_to_dict(order)}
        if int(notification.amount_cents) != int(order.amount_cents):
            # 先提交审计记录，再在事务外抛出业务错误，避免 raise 导致审计被回滚丢失。
            add_audit(db, None, "payment_amount_mismatch", "order", order.order_no, {"expected": order.amount_cents, "actual": notification.amount_cents, "gateway": notification.gateway})
            mismatch = (int(order.amount_cents), int(notification.amount_cents))
        else:
            db.add(PaymentEvent(provider=notification.gateway, event_id=notification.event_id[:160], order_no=order.order_no, amount_cents=notification.amount_cents))
            try:
                db.flush()
            except IntegrityError:
                db.rollback()
                return {"ok": True, "duplicate": True, "newlyPaid": False, "orderNo": notification.order_no}
            newly = _apply_order_paid(db, order, notification.trade_no, notification.gateway)
            add_audit(db, None, "payment_received", "order", order.order_no, {"gateway": notification.gateway, "tradeTail": (notification.trade_no or "")[-4:], "amountCents": order.amount_cents, "newlyPaid": newly})
            result = {"ok": True, "duplicate": False, "newlyPaid": newly, "order": order_to_dict(order)}
    if mismatch is not None:
        raise ServiceError("支付金额与订单金额不一致，已拒绝入账", 400, "amount_mismatch")
    return result or {"ok": False}


def activate_zero_amount_order(state, order_no: str) -> dict | None:
    """0 元订单（如管理员将某项价格设为 0）无需经过支付网关，直接置为已支付。"""
    with state.db.session() as db:
        order = db.get(Order, order_no)
        if order is None or order.status != "pending" or int(order.amount_cents) != 0:
            return None
        newly = _apply_order_paid(db, order, "FREE-" + order.order_no, order.gateway)
        if newly:
            add_audit(db, None, "free_order_activated", "order", order.order_no, {"purpose": order.purpose})
            db.flush()
            return order_to_dict(order)
        return None


def schedule_order_task(state, order_dict: dict | None) -> None:
    if not order_dict:
        return
    if order_dict.get("purpose") in ("check", "library_batch") and order_dict.get("taskId"):
        state.schedule(order_dict["taskId"])


def confirm_mock_payment(state, order_no: str, user_id: int | None = None) -> dict:
    with state.db.session() as db:
        if state.gateway.name != "mock":
            raise bad_request("当前未启用演示支付", "mock_disabled")
        order = db.get(Order, order_no)
        if order is None:
            raise not_found("订单不存在", "order_not_found")
        if user_id is not None and order.user_id != user_id:
            raise not_found("订单不存在", "order_not_found")
        if order.status == "pending" and order.gateway != "mock":
            raise conflict("该订单由正式支付网关创建，不能使用演示支付", "not_mock_order")
        if order.status == "pending":
            trade_no = "MOCK" + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + secrets.token_hex(4).upper()
            notif = PaymentNotification(gateway="mock", order_no=order.order_no, trade_no=trade_no, amount_cents=order.amount_cents, event_id=f"mock:{trade_no}", status="success")
        else:
            return {"ok": True, "alreadyPaid": True, "order": order_to_dict(order)}
    result = process_payment_notification(state, notif)
    schedule_order_task(state, result.get("order"))
    return result


def refund_order(db, state, order: Order, amount_cents: int, reason: str, gateway: PaymentGateway, *, actor_id: int | None = None, raise_on_error: bool = True) -> dict:
    if order.status == "pending":
        order.status = "cancelled"
        order.refund_reason = reason[:300]
        add_audit(db, actor_id, "order_cancelled", "order", order.order_no, {"reason": reason[:120]})
        return {"status": "cancelled", "amountCents": 0, "reason": reason}
    remaining = int(order.amount_cents) - int(order.refunded_cents or 0)
    if remaining <= 0:
        return {"status": "already_refunded", "amountCents": 0, "reason": reason}
    amount = max(0, min(int(amount_cents), remaining))
    if amount <= 0:
        return {"status": "none", "amountCents": 0, "reason": reason}
    try:
        res = gateway.refund(order_no=order.order_no, amount_cents=amount, total_amount_cents=int(order.amount_cents), reason=reason[:100])
    except Exception as exc:
        err = _sanitize_error(exc, "退款网关调用失败")
        add_audit(db, actor_id, "refund_failed", "order", order.order_no, {"requestedCents": amount, "error": err})
        if raise_on_error:
            raise ServiceError(f"退款失败：{err}", 502, "refund_failed")
        return {"status": "failed", "amountCents": 0, "requestedAmountCents": amount, "reason": reason, "error": err}
    if str(res.get("status", "")).lower() not in ("succeeded", "success", "processing", "processing_ok", "ok"):
        err = f"支付网关退款状态异常：{str(res.get('status'))[:40]}"
        add_audit(db, actor_id, "refund_failed", "order", order.order_no, {"requestedCents": amount, "error": err})
        if raise_on_error:
            raise ServiceError(err, 502, "refund_failed")
        return {"status": "failed", "amountCents": 0, "requestedAmountCents": amount, "reason": reason, "error": err}
    order.refunded_cents = int(order.refunded_cents or 0) + amount
    order.refunded_at = utcnow()
    order.refund_reason = reason[:300]
    if order.refunded_cents >= order.amount_cents:
        order.status = "refunded"
    else:
        order.status = "partially_refunded"
    add_audit(db, actor_id, "refund_succeeded", "order", order.order_no, {"amountCents": amount, "refundId": str(res.get("refundId", ""))[:40], "reason": reason[:80]})
    db.flush()
    return {"status": "succeeded", "amountCents": amount, "requestedAmountCents": amount, "refundId": str(res.get("refundId", ""))[:40], "reason": reason}


def admin_refund_order(state, order_no: str, amount_cents: int | None, reason: str, actor: User) -> dict:
    with state.db.session() as db:
        order = db.get(Order, order_no)
        if order is None:
            raise not_found("订单不存在", "order_not_found")
        remaining = int(order.amount_cents) - int(order.refunded_cents or 0)
        amount = remaining if amount_cents is None else int(amount_cents)
        if order.status == "pending":
            refund_order(db, state, order, 0, reason or "管理员取消待支付订单", state.gateway, actor_id=actor.id)
            return order_to_dict(order)
        if remaining <= 0:
            raise conflict("该订单已全额退款", "already_refunded")
        if amount <= 0 or amount > remaining:
            raise bad_request(f"退款金额需在 0–{remaining} 分之间")
        try:
            gw = _gateway_for_order(state, order)
        except PaymentGatewayError as exc:
            raise ServiceError(str(exc), 502, "payment_gateway_unavailable") from exc
        refund_order(db, state, order, amount, reason or "管理员退款", gw, actor_id=actor.id, raise_on_error=True)
        return order_to_dict(order)


# ---------------------------------------------------------------------------
# 检测流水线
# ---------------------------------------------------------------------------


def _paperpass_from_state(state, upstream: UpstreamConfig) -> PaperPassProvider:
    override = getattr(state, "paperpass_override", None)
    if override is not None:
        return override
    factory = getattr(state, "paperpass_factory", None)
    if callable(factory):
        return factory(upstream)
    if upstream.paperpass_mode == "http":
        assert_no_cnki(upstream.paperpass_api_url)
        token = decrypt_secret(state.settings.secret_key, upstream.paperpass_token_enc)
        return PaperPassClient(upstream.paperpass_api_url, token or "", timeout=20.0, poll_timeout=60.0)
    return MockPaperPassProvider()


def _academic_from_state(state):
    override = getattr(state, "academic_override", None)
    if override is not None:
        return override
    factory = getattr(state, "academic_factory", None)
    if callable(factory):
        return factory()
    from ..academic import AcademicSourcesClient

    return AcademicSourcesClient(timeout=float(state.settings.academic_timeout), mailto=state.settings.academic_mailto or None)


def _aigc_external_from_state(state, upstream: UpstreamConfig):
    override = getattr(state, "aigc_external_override", None)
    if override is not None:
        return override
    if upstream.zhuque_enabled and upstream.zhuque_api_url:
        key = decrypt_secret(state.settings.secret_key, upstream.zhuque_api_key_enc)
        return ExternalAIGCProvider(upstream.zhuque_api_url, key or "")
    return None


def _run_check_pipeline(state, payload: dict, snap: dict) -> tuple[dict, str, str | None]:
    """返回 (full_result, task_status, error_message)。不会抛出业务异常（内部已捕获并标记失败）。"""
    check_types = list(snap["check_types"] or [])
    word_count = int(snap["word_count"] or 0)
    text = payload.get("text") or ""
    title_hint = payload.get("titleHint") or ""
    selected = [k for k in CHECK_TYPE_ORDER if k in check_types]
    with state.db.session() as db:
        upstream = db.get(UpstreamConfig, 1) or UpstreamConfig(id=1)
        library_sources: list[SourceDocument] | None = None
        library_name = ""
        library_error: str | None = None
        if "private" in selected:
            if snap["library_id"] is None:
                library_error = "未指定参与比对的自建库"
            else:
                try:
                    with state.db.session() as db2:
                        lib = db2.get(Library, int(snap["library_id"]))
                        user = db2.get(User, int(snap["user_id"]))
                        if lib is None:
                            library_error = "自建库不存在或已被删除"
                        elif user is None or library_role(db2, lib, user) is None:
                            library_error = "你已不在该自建库成员范围内，无法比对"
                        else:
                            library_sources, library_name = library_doc_sources(db2, lib.id)
                except Exception as exc:
                    library_error = _sanitize_error(exc, "自建库读取失败")

        def run_paperpass() -> dict:
            provider = _paperpass_from_state(state, upstream)
            comp = provider.run_check(text, payload.get("fileName") or snap["file_name_masked"], word_count)
            comp.setdefault("provider", f"paperpass_{getattr(provider, 'provider_mode', 'http')}")
            comp.setdefault("providerMode", getattr(provider, "provider_mode", "http"))
            comp.setdefault("providerModeLabel", "真实 PaperPass 上游" if getattr(provider, "provider_mode", "http") == "http" else "演示模式（非真实 PaperPass）")
            comp.setdefault("status", "completed")
            if comp.get("status") not in ("completed",):
                raise PaperPassError(str(comp.get("error") or "PaperPass 上游返回非完成状态"))
            return comp

        def run_academic() -> dict:
            client = _academic_from_state(state)
            comp = client.combined_check(text, title_hint=title_hint)
            comp.setdefault("provider", "academic_sources")
            comp.setdefault("providerLabel", "OpenAlex / Crossref / Semantic Scholar（仅题录摘要）")
            if comp.get("status") not in ("ok", "partial", "empty"):
                raise RuntimeError(str(comp.get("error") or "公开学术源暂时不可用"))
            if not comp.get("sources"):
                comp["sources"] = []
            if not comp.get("fragments"):
                comp["fragments"] = []
            return comp

        def run_private() -> dict:
            if library_error:
                raise RuntimeError(library_error)
            engine = SimilarityEngine()
            comp = engine.against_library(text, library_sources or [])
            comp["status"] = "ok"
            comp["provider"] = "private_library"
            comp["providerLabel"] = "自建库纵向查重"
            comp["libraryId"] = snap["library_id"]
            comp["libraryName"] = library_name
            return comp

        def run_aigc_comp() -> dict:
            external = _aigc_external_from_state(state, upstream)
            comp = run_aigc(text, external)
            comp["status"] = "ok"
            return comp

        runners = {"paperpass": run_paperpass, "academic": run_academic, "private": run_private, "aigc": run_aigc_comp}
        components: dict[str, dict] = {k: {"status": "not_selected"} for k in CHECK_TYPE_ORDER}
        if not selected:
            components = {k: {"status": "failed", "error": "未选择检测项"} for k in CHECK_TYPE_ORDER}
        else:
            with ThreadPoolExecutor(max_workers=len(selected)) as pool:
                futures = {key: pool.submit(runners[key]) for key in selected}
                for key, fut in futures.items():
                    try:
                        comp = fut.result(timeout=150)
                    except Exception as exc:
                        comp = {"status": "failed", "error": _sanitize_error(exc)}
                    if not isinstance(comp, dict):
                        comp = {"status": "failed", "error": "检测组件返回格式异常"}
                    if key == "academic":
                        if comp.get("status") not in ("ok", "partial", "empty"):
                            comp["status"] = "failed"
                            comp.setdefault("error", "公开学术源暂时不可用")
                    elif key == "paperpass":
                        if comp.get("status") not in ("completed",):
                            comp["status"] = "failed"
                            comp.setdefault("error", "PaperPass 上游未完成检测")
                    else:
                        if comp.get("status") not in ("ok", "empty"):
                            comp["status"] = "failed"
                            comp.setdefault("error", "检测组件异常")
                    components[key] = comp
    full = {
        "version": 1,
        "taskId": snap["id"],
        "kind": "check",
        "generatedAt": iso(utcnow()),
        "file": snap["file_name_masked"],
        "wordCount": word_count,
        "checkTypes": selected,
        "paperpass": components["paperpass"],
        "academic": components["academic"],
        "private": components["private"],
        "aigc": components["aigc"],
    }
    failed = [k for k in selected if (components.get(k) or {}).get("status") == "failed"]
    all_failed = (not selected) or (len(failed) == len(selected))
    return full, failed, all_failed


def _run_batch_pipeline(state, payload: dict, snap: dict) -> tuple[dict, str | None]:
    docs = payload.get("documents") or []
    mode = payload.get("mode") or snap.get("mode") or "vertical"
    library_id = int(payload.get("libraryId") or snap.get("library_id") or 0)
    engine = SimilarityEngine()
    with state.db.session() as db:
        lib = db.get(Library, library_id)
        if lib is None:
            raise RuntimeError("自建库不存在或已被删除")
        user = db.get(User, int(snap["user_id"]))
        if user is None or library_role(db, lib, user) is None:
            raise RuntimeError("你已不在该自建库成员范围内")
        if mode == "horizontal":
            if len(docs) < 2:
                raise RuntimeError("横向互查至少需要 2 篇文档")
            res = engine.horizontal_check(docs)
            full = {
                "version": 1,
                "taskId": snap["id"],
                "kind": "library_batch",
                "mode": "horizontal",
                "generatedAt": iso(utcnow()),
                "documentCount": len(docs),
                "result": res,
            }
            return full, None
        # vertical：逐篇文档与自建库比对（库为空时返回 0 并说明）
        lib_sources, lib_name = library_doc_sources(db, library_id)
        documents_out = []
        for d in docs:
            comp = engine.against_library(d.get("text") or "", lib_sources)
            comp["status"] = "ok"
            comp["provider"] = "private_library"
            comp["libraryName"] = lib_name
            comp["libraryId"] = library_id
            documents_out.append({"docId": d.get("id"), "title": d.get("title") or "未命名文档", "wordCount": int(d.get("wordCount") or 0), "library": comp})
        full = {
            "version": 1,
            "taskId": snap["id"],
            "kind": "library_batch",
            "mode": "vertical",
            "generatedAt": iso(utcnow()),
            "libraryId": library_id,
            "libraryName": lib_name,
            "documents": documents_out,
        }
        return full, None


def _auto_refund_failed_items(state, task_id: str, failed_keys: list[str], reason: str) -> dict:
    """根据失败检测项在订单 items 中的净额自动退款（幂等受 refunded_cents 约束）。"""
    with state.db.session() as db:
        order = db.scalar(
            select(Order).where(Order.task_id == task_id, Order.purpose.in_(("check", "library_batch"))).order_by(Order.created_at.desc())
        )
        if order is None:
            return {"status": "none", "amountCents": 0, "reason": reason}
        if order.status not in ("paid", "partially_refunded"):
            return {"status": "none", "amountCents": 0, "reason": reason}
        failed_set = set(failed_keys)
        amount = sum(int(it.get("amountCents") or 0) for it in (order.items or []) if isinstance(it, dict) and it.get("key") in failed_set)
        remaining = int(order.amount_cents) - int(order.refunded_cents or 0)
        amount = min(amount, remaining)
        if amount <= 0:
            return {"status": "none", "amountCents": 0, "reason": reason}
        try:
            gw = _gateway_for_order(state, order)
        except PaymentGatewayError as exc:
            add_audit(db, None, "refund_failed", "order", order.order_no, {"requestedCents": amount, "error": str(exc)[:120]})
            return {"status": "failed", "amountCents": 0, "requestedAmountCents": amount, "reason": reason, "error": _sanitize_error(exc)}
        return refund_order(db, state, order, amount, reason, gw, actor_id=None, raise_on_error=False)


def _refund_full_remaining(state, order_no: str, reason: str) -> dict:
    with state.db.session() as db:
        order = db.get(Order, order_no)
        if order is None:
            return {"status": "none", "amountCents": 0, "reason": reason}
        if order.status == "pending":
            return refund_order(db, state, order, 0, reason, state.gateway, actor_id=None)
        remaining = int(order.amount_cents) - int(order.refunded_cents or 0)
        if remaining <= 0:
            return {"status": "already_refunded", "amountCents": 0, "reason": reason}
        try:
            gw = _gateway_for_order(state, order)
        except PaymentGatewayError as exc:
            add_audit(db, None, "refund_failed", "order", order.order_no, {"requestedCents": remaining, "error": str(exc)[:120]})
            return {"status": "failed", "amountCents": 0, "requestedAmountCents": remaining, "reason": reason, "error": _sanitize_error(exc)}
        return refund_order(db, state, order, remaining, reason, gw, actor_id=None, raise_on_error=False)


def _mark_missing_payload(state, task_id: str, *, reason: str = "临时文本已过期或服务已重启，请重新上传") -> None:
    with state.db.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            return
        if task.status in ("completed", "failed", "expired", "cancelled"):
            return
        task.status = "expired"
        task.error_message = reason
        task.updated_at = utcnow()
        task.completed_at = utcnow()
        add_audit(db, None, "task_expired", "task", task.id, {})
        order = db.scalar(select(Order).where(Order.task_id == task.id, Order.purpose.in_(("check", "library_batch"))).order_by(Order.created_at.desc()))
        if order is None:
            # 使用班级套餐次数的免费任务：退回次数
            if task.kind == "library_batch" and task.library_id:
                lib = db.get(Library, task.library_id)
                if lib is not None:
                    lib.check_credits += int(task.document_count or 0)
                    add_audit(db, None, "library_credits_refunded", "library", lib.id, {"credits": int(task.document_count or 0), "taskId": task.id})
            return
        order_no = order.order_no
        if order.status == "pending":
            order.status = "cancelled"
    if order_no:
        _refund_full_remaining(state, order_no, "临时文本已过期，自动全额退款")


def _finalize_check_task(state, task_id: str, full: dict, failed: list[str], all_failed: bool) -> None:
    self_check = all_failed
    selected = list(full.get("checkTypes") or [])
    refund_res = {"status": "none", "amountCents": 0}
    if failed:
        labels = "、".join(CHECK_TYPE_LABELS.get(k, k) for k in failed)
        refund_res = _auto_refund_failed_items(state, task_id, failed, f"检测项失败自动退款：{labels}")
    full["refund"] = refund_res
    refund_ok = refund_res.get("status") == "succeeded"
    refund_failed = refund_res.get("status") == "failed"
    if self_check:
        if refund_ok:
            error_message = f"所选检测项均未完成，已自动退款 ¥{refund_res.get('amountCents', 0) / 100:.2f}，请稍后重新上传或联系客服。"
        elif refund_failed:
            error_message = "所选检测项均未完成，自动退款处理失败，请联系管理员处理退款。"
        elif refund_res.get("status") == "none":
            error_message = "所选检测项均未完成。"
        else:
            error_message = "所选检测项均未完成。"
        task_status = "failed"
    else:
        error_message = None
        task_status = "completed"
    # 先尝试写入自建库（仅主动勾选）
    library_added = None
    cache_payload = state.cache.get(task_id)
    with state.db.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            state.cache.delete(task_id)
            return
        privacy = db.get(PrivacySettings, 1) or PrivacySettings(id=1)
        if task_status == "completed" and task.add_to_library and task.library_id:
            try:
                lib = db.get(Library, task.library_id)
                user = db.get(User, task.user_id)
                if lib is None:
                    library_added = {"added": False, "reason": "目标自建库不存在"}
                elif user is None or library_role(db, lib, user) is None:
                    library_added = {"added": False, "reason": "你已不在该自建库成员范围内"}
                elif not privacy.allow_user_add_to_library and user.role != "admin":
                    library_added = {"added": False, "reason": "平台已关闭用户主动入库"}
                else:
                    text = (cache_payload or {}).get("text") or ""
                    title = ((cache_payload or {}).get("titleHint") or "").strip()[:80] or task.file_name_masked
                    doc, created = add_library_document(db, lib, title=title, text=text, created_by=task.user_id, source="check_optin")
                    library_added = {"added": bool(created), "documentId": doc.id}
                    if not created:
                        library_added["reason"] = "库中已存在相同内容"
                    add_audit(db, task.user_id, "library_doc_added_optin", "library", lib.id, {"docId": doc.id, "created": bool(created), "taskId": task.id})
            except Exception as exc:
                library_added = {"added": False, "reason": _sanitize_error(exc, "入库失败")}
            full["libraryAdded"] = library_added
        if task_status == "failed":
            full["summary"] = build_check_summary(full)
        else:
            full["summary"] = build_check_summary(full)
        task.result_full = full
        task.result_summary = full["summary"]
        task.status = task_status
        task.error_message = error_message[:500] if error_message else None
        task.updated_at = utcnow()
        task.completed_at = utcnow()
    # 成功/部分成功：立即删除内存原文；全失败：保留到 TTL 以便管理员重试
    if task_status == "completed":
        state.cache.delete(task_id)


def _finalize_batch_task(state, task_id: str, full: dict, error: str | None) -> None:
    failed = error is not None
    refund_res = {"status": "none", "amountCents": 0}
    order_info = None
    with state.db.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            state.cache.delete(task_id)
            return
        order = db.scalar(select(Order).where(Order.task_id == task.id, Order.purpose == "library_batch").order_by(Order.created_at.desc()))
        if order is not None:
            order_info = order.order_no
        elif task.library_id:
            order_info = None
    if failed:
        if order_info:
            refund_res = _refund_full_remaining(state, order_info, "自建库批量互查失败，自动全额退款")
        else:
            with state.db.session() as db:
                t = db.get(Task, task_id)
                lib = db.get(Library, t.library_id) if t and t.library_id else None
                if lib is not None:
                    credits = int(t.document_count or 0)
                    lib.check_credits += credits
                    refund_res = {"status": "succeeded", "amountCents": 0, "creditsRefunded": credits, "reason": "退还班级套餐次数"}
                    add_audit(db, None, "library_credits_refunded", "library", lib.id, {"credits": credits, "taskId": task_id})
        full["refund"] = refund_res
        full["error"] = error
        task_status = "failed"
        error_message = error
    else:
        full["refund"] = refund_res
        task_status = "completed"
        error_message = None
        # 主动勾选入库：批量成功文档逐篇入库
        cache_payload = state.cache.get(task_id) or {}
        with state.db.session() as db:
            task = db.get(Task, task_id)
            if task is None:
                state.cache.delete(task_id)
                return
            privacy = db.get(PrivacySettings, 1) or PrivacySettings(id=1)
            added_count = 0
            skipped_count = 0
            if task.add_to_library and task.library_id:
                lib = db.get(Library, task.library_id)
                user = db.get(User, task.user_id)
                if lib is not None and user is not None and library_role(db, lib, user) is not None and (privacy.allow_user_add_to_library or user.role == "admin"):
                    for d in cache_payload.get("documents") or []:
                        try:
                            _, created = add_library_document(db, lib, title=d.get("title") or "批量文档", text=d.get("text") or "", created_by=task.user_id, source="batch")
                            if created:
                                added_count += 1
                            else:
                                skipped_count += 1
                        except Exception:
                            skipped_count += 1
                    full["libraryAdded"] = {"addedCount": added_count, "skippedCount": skipped_count}
                else:
                    full["libraryAdded"] = {"addedCount": 0, "skippedCount": len(cache_payload.get("documents") or []), "reason": "无权限或平台已关闭用户主动入库"}
    with state.db.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            state.cache.delete(task_id)
            return
        full["summary"] = build_batch_summary(full)
        task.result_full = full
        task.result_summary = full["summary"]
        task.status = task_status
        task.error_message = error_message[:500] if error_message else None
        task.updated_at = utcnow()
        task.completed_at = utcnow()
    if task_status == "completed":
        state.cache.delete(task_id)


def run_task(state, task_id: str) -> None:
    """后台执行检测任务（必须幂等：只有 queued -> running 的调用者继续）。"""
    import logging

    logger = logging.getLogger("paperforge.tasks")
    try:
        with state.db.session() as db:
            res = db.execute(update(Task).where(Task.id == task_id, Task.status == "queued").values(status="running", updated_at=utcnow()))
            if res.rowcount != 1:
                return
            task = db.get(Task, task_id)
            if task is None:
                return
            snap = {
                "id": task.id,
                "user_id": task.user_id,
                "kind": task.kind,
                "mode": task.mode,
                "check_types": list(task.check_types or []),
                "library_id": task.library_id,
                "file_name_masked": task.file_name_masked,
                "word_count": task.word_count,
                "document_count": task.document_count,
            }
        payload = state.cache.get(task_id)
        if payload is None:
            _mark_missing_payload(state, task_id)
            state.cache.delete(task_id)
            return
        if snap["kind"] == "library_batch":
            try:
                full, error = _run_batch_pipeline(state, payload, snap)
            except Exception as exc:
                err = _sanitize_error(exc, "批量互查失败")
                full = {"version": 1, "taskId": task_id, "kind": "library_batch", "mode": snap.get("mode") or payload.get("mode"), "generatedAt": iso(utcnow()), "error": err}
                error = "批量互查失败：" + err
            _finalize_batch_task(state, task_id, full, error)
            return
        # 普通查重
        try:
            full, failed, all_failed = _run_check_pipeline(state, payload, snap)
        except Exception as exc:
            # 未预期异常：按全失败处理并退款
            err = _sanitize_error(exc, "检测流程异常")
            selected = [k for k in CHECK_TYPE_ORDER if k in (snap["check_types"] or [])]
            full = {
                "version": 1,
                "taskId": task_id,
                "kind": "check",
                "generatedAt": iso(utcnow()),
                "file": snap["file_name_masked"],
                "wordCount": snap["word_count"],
                "checkTypes": selected,
                **{k: ({"status": "failed", "error": err} if k in selected else {"status": "not_selected"}) for k in CHECK_TYPE_ORDER},
            }
            failed, all_failed = selected, True
        _finalize_check_task(state, task_id, full, failed, all_failed)
    except Exception:  # pragma: no cover - 兜底避免后台线程静默崩溃
        logger.exception("task %s failed unexpectedly", task_id)
        try:
            _mark_missing_payload(state, task_id, reason="任务执行异常，已终止并自动退款（如已支付）")
        except Exception:
            logger.exception("task %s cleanup failed", task_id)


def retry_task(state, task_id: str, actor: User) -> dict:
    with state.db.session() as db:
        task = db.get(Task, task_id)
        if task is None:
            raise not_found("任务不存在", "task_not_found")
        if task.status not in ("failed", "expired"):
            raise conflict("仅失败或过期的任务可以重试", "task_not_retryable")
        if state.cache.get(task_id) is None:
            raise conflict("临时文本已过期或服务已重启，无法重试，请让用户重新上传", "temp_text_expired")
        task.status = "queued"
        task.error_message = None
        task.result_full = None
        task.result_summary = None
        task.completed_at = None
        task.updated_at = utcnow()
        add_audit(db, actor.id, "task_retry", "task", task_id, {})
        result = task_to_dict(task, includeSummary=False)
    # 必须等 queued 状态提交后再调度后台线程，避免后台线程先读旧状态而直接返回、任务永久卡在 queued。
    state.schedule(task_id)
    return result


# ---------------------------------------------------------------------------
# 报告获取与记录删除
# ---------------------------------------------------------------------------


def get_task_for_user(db, task_id: str, user: User) -> tuple[Task, str]:
    task = db.get(Task, task_id)
    if task is None:
        raise not_found("检测记录不存在或已删除", "task_not_found")
    role = "owner" if task.user_id == user.id else ("admin" if user.role == "admin" else None)
    if role is None:
        raise not_found("检测记录不存在或已删除", "task_not_found")
    return task, role


def latest_task_order(db, task_id: str) -> Order | None:
    return db.scalar(select(Order).where(Order.task_id == task_id, Order.purpose.in_(("check", "library_batch"))).order_by(Order.created_at.desc()))


def task_paid_status(task: Task, order: Order | None) -> bool:
    if order is None:
        # 使用班级套餐次数抵扣的免费任务没有订单
        return task.status in ("queued", "running", "completed", "failed", "expired")
    return order.status in ("paid", "partially_refunded", "refunded") or order.paid_at is not None


def get_report_payload(db, task: Task, user: User) -> dict:
    order = latest_task_order(db, task.id)
    paid = task_paid_status(task, order)
    base = {
        "taskId": task.id,
        "kind": task.kind,
        "status": task.status,
        "fileName": task.file_name_masked,
        "wordCount": task.word_count,
        "documentCount": task.document_count,
        "checkTypes": list(task.check_types or []),
        "mode": task.mode,
        "createdAt": iso(task.created_at),
    }
    if order is not None:
        base["order"] = order_to_dict(order)
    if not paid:
        base.update(
            {
                "paid": False,
                "reportStatus": "unpaid",
                "message": "支付完成后解锁完整报告；当前仅展示任务摘要",
                "summary": None,
                "report": None,
            }
        )
        return base
    if task.status in ("queued", "running"):
        base.update({"paid": True, "reportStatus": "running", "message": "检测进行中，请稍后刷新", "report": None, "errorMessage": task.error_message})
        return base
    if task.status in ("failed", "expired"):
        base.update(
            {
                "paid": True,
                "reportStatus": task.status,
                "message": task.error_message or ("检测失败" if task.status == "failed" else "临时文本已过期，报告未生成"),
                "summary": task.result_summary,
                "report": task.result_full,
                "refund": (task.result_full or {}).get("refund") if task.result_full else None,
            }
        )
        return base
    if task.result_full is None:
        base.update({"paid": True, "reportStatus": "unavailable", "message": "报告数据不可用（可能已超过保留期）", "report": None})
        return base
    base.update({"paid": True, "reportStatus": "completed", "summary": task.result_summary or summarize_result(task.kind, task.result_full), "report": task.result_full})
    return base


def delete_task_record(state, task_id: str, user: User) -> dict:
    with state.db.session() as db:
        task, _role = get_task_for_user(db, task_id, user)
        if task.status in ("queued", "running"):
            raise conflict("任务正在检测中，请完成后再删除记录", "task_running")
        orders = db.scalars(select(Order).where(Order.task_id == task_id)).all()
        for order in orders:
            order.task_id = None
            order.description = "已删除检测记录的订单"
            order.meta = {}
        if task.status == "pending_payment" and orders:
            for order in orders:
                if order.status == "pending":
                    order.status = "cancelled"
        db.delete(task)
        state.cache.delete(task_id)
        add_audit(db, user.id, "task_deleted", "task", task_id, {"deletedBy": "user"})
    return {"deleted": True, "taskId": task_id}


# ---------------------------------------------------------------------------
# 隐私清理、统计、学校规则
# ---------------------------------------------------------------------------


def cleanup_expired(state) -> dict:
    purged = state.cache.purge_expired()
    cleaned = 0
    with state.db.session() as db:
        stale_pending = db.scalars(select(Task).where(Task.status == "pending_payment")).all()
        pending_ids = []
        for t in stale_pending:
            if state.cache.get(t.id) is None:
                pending_ids.append(t.id)
        for tid in pending_ids:
            t = db.get(Task, tid)
            if t is None:
                continue
            t.status = "expired"
            t.error_message = "临时文本已过期，请重新上传"
            t.updated_at = utcnow()
            t.completed_at = utcnow()
            for order in db.scalars(select(Order).where(Order.task_id == tid, Order.status == "pending")).all():
                order.status = "cancelled"
            cleaned += 1
        # 排队中但缓存丢失（服务重启等）→ 交给 run_task 执行退款逻辑
        stale_queued = []
        for t in db.scalars(select(Task).where(Task.status == "queued")).all():
            if state.cache.get(t.id) is None:
                stale_queued.append(t.id)
    for tid in stale_queued:
        _mark_missing_payload(state, tid)
    return {"purgedCacheEntries": purged, "expiredPendingTasks": cleaned, "recoveredQueuedTasks": len(stale_queued)}


def admin_stats(state) -> dict:
    with state.db.session() as db:
        now = utcnow()
        user_count = db.scalar(select(func.count(User.id))) or 0
        task_counts = dict(db.execute(select(Task.status, func.count(Task.id)).group_by(Task.status)).all())
        order_status_counts = dict(db.execute(select(Order.status, func.count(Order.order_no)).group_by(Order.status)).all())
        paid_orders = db.scalars(select(Order).where(Order.paid_at.is_not(None))).all()
        gross_paid = sum(int(o.amount_cents) for o in paid_orders)
        refunded = sum(int(o.refunded_cents or 0) for o in paid_orders)
        library_count = db.scalar(select(func.count(Library.id))) or 0
        doc_count = db.scalar(select(func.count(LibraryDocument.id))) or 0
        open_complaints = db.scalar(select(func.count(Complaint.id)).where(Complaint.status == "open")) or 0
        recent_complaints = db.scalars(select(Complaint).where(Complaint.status == "open").order_by(Complaint.created_at.desc()).limit(5)).all()
        pricing = get_pricing(db)
        upstream = db.get(UpstreamConfig, 1)
        privacy = db.get(PrivacySettings, 1)
        price_floor_warnings = []
        if pricing.paperpass_per_1000_cents < pricing.paperpass_floor_cents:
            price_floor_warnings.append("PaperPass 售价低于上游限价，请立即调整价格")
        recent_audits = db.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(10)).all()
    return {
        "users": int(user_count),
        "tasks": {"byStatus": {k: int(v) for k, v in task_counts.items()}, "total": int(sum(task_counts.values()))},
        "orders": {"byStatus": {k: int(v) for k, v in order_status_counts.items()}, "total": int(sum(order_status_counts.values())), "grossPaidCents": gross_paid, "refundedCents": refunded, "netRevenueCents": gross_paid - refunded},
        "libraries": {"count": int(library_count), "documents": int(doc_count)},
        "alerts": {
            "priceFloorWarnings": price_floor_warnings,
            "priceFloorSatisfied": not price_floor_warnings,
            "openComplaints": int(open_complaints),
            "recentComplaints": [complaint_to_dict(c) for c in recent_complaints],
            "paperpassMockMode": (upstream.paperpass_mode if upstream else "mock") == "mock",
            "paymentGateway": state.gateway.name,
        },
        "privacy": {
            "textTtlSeconds": privacy.text_ttl_seconds if privacy else 300,
            "allowUserAddToLibrary": bool(privacy.allow_user_add_to_library) if privacy else True,
            "cache": state.cache.stats(),
        },
        "recentAudits": [
            {"id": a.id, "actorId": a.actor_id, "action": a.action, "targetType": a.target_type, "targetId": a.target_id, "meta": a.meta, "createdAt": iso(a.created_at)}
            for a in recent_audits
        ],
        "generatedAt": iso(now),
    }


def public_privacy_payload(state) -> dict:
    with state.db.session() as db:
        privacy = db.get(PrivacySettings, 1) or PrivacySettings(id=1)
        upstream = db.get(UpstreamConfig, 1) or UpstreamConfig(id=1)
        processors = [
            {
                "name": "PaperPass（上游查重服务）",
                "enabled": True,
                "mode": upstream.paperpass_mode,
                "purpose": "提供公共库相似度检测；仅将待检测文本发送至已配置的上游接口，是否留存以其官方协议为准。",
                "policyUrl": "https://www.paperpass.com/",
            },
            {
                "name": "OpenAlex / Crossref / Semantic Scholar",
                "enabled": True,
                "purpose": "公开学术源预检：仅发送检索关键词（标题线索/首句），不发送论文全文；只比对题录与摘要。",
            },
            {
                "name": "外部 AIGC 参考服务（可选）",
                "enabled": bool(upstream.zhuque_enabled and upstream.zhuque_api_url),
                "purpose": "仅在管理员配置后启用；未配置时使用本地可解释启发式，不向第三方发送文本。",
            },
        ]
        db_list = db.scalars(select(PrivacySettings)).all()
    return {
        "product": "PaperForge 论文工坊",
        "effectiveAt": iso(db_list[0].updated_at) if db_list else None,
        "textTtlSeconds": int(privacy.text_ttl_seconds),
        "allowUserAddToLibrary": bool(privacy.allow_user_add_to_library),
        "reportRetentionDays": int(privacy.report_retention_days),
        "commitments": [
            "原始 Word / PDF 与检测文本仅在内存中解析，不落盘、不上传到对象存储。",
            "主站数据库不保存论文原文与完整检测文本副本，只保存字数、指标摘要与命中片段摘录。",
            "待检测文本放在进程内存临时缓存，超过 TTL 自动清理；服务重启即清空并自动取消未支付订单。",
            "用户可在“我的记录”中随时删除检测记录；管理员后台亦支持按需清理。",
            "自建库默认不入库：仅用户上传时主动勾选，或管理员导入的文档才会保存全文并参与互查。",
            "日志脱敏：不记录论文正文与完整文件名（仅保存脱敏文件名，如“我的***.docx”）。",
            "不接入知网，不提供任何“包过/保证降 AI 率”承诺。",
        ],
        "dataProcessors": processors,
        "userRights": ["删除检测记录", "申请退款/投诉", "退出自建库并删除本人贡献文档（联系管理员）"],
        "complaintsContact": "站内“投诉与反馈”入口或管理员邮箱",
    }


def parse_requirement_helper(data: bytes) -> dict:
    from ..profile import parse_requirements_docx
    from ..text import DocumentParseError

    try:
        return parse_requirements_docx(data)
    except DocumentParseError as exc:
        raise ServiceError(str(exc), 400, "requirement_parse_failed") from exc
    except Exception as exc:
        raise ServiceError("学校要求文档解析失败：" + _sanitize_error(exc, "文件格式不支持"), 400, "requirement_parse_failed") from exc


# ---------------------------------------------------------------------------
# 学校规则管理
# ---------------------------------------------------------------------------


def list_school_profiles(db, *, include_private: bool = False) -> list[dict]:
    query = select(SchoolProfile).order_by(SchoolProfile.id.asc())
    rows = db.scalars(query).all()
    out = []
    for p in rows:
        if not include_private and not p.is_public:
            continue
        out.append(
            {
                "id": p.id,
                "builtinKey": p.builtin_key,
                "name": p.name,
                "school": p.school,
                "description": p.description,
                "source": p.source,
                "isPublic": bool(p.is_public),
                "isBuiltin": p.builtin_key is not None,
                "createdAt": iso(p.created_at),
                "updatedAt": iso(p.updated_at),
            }
        )
    return out


def get_school_profile_model(db, profile_id: int) -> SchoolProfile:
    p = db.get(SchoolProfile, int(profile_id))
    if p is None:
        raise not_found("学校排版规则不存在", "profile_not_found")
    return p


def create_school_profile(db, actor: User, name: str, school: str, description: str, profile_json: dict, *, source: str = "custom", is_public: bool = True) -> SchoolProfile:
    from ..profile import normalize_profile

    if not name or len(name.strip()) < 2:
        raise bad_request("规则名称至少需要 2 个字符")
    normalized = normalize_profile(profile_json or {})
    p = SchoolProfile(
        builtin_key=None,
        name=name.strip()[:160],
        school=(school or "").strip()[:160],
        description=(description or "").strip()[:500],
        profile_json=normalized,
        source=source[:40],
        is_public=bool(is_public),
        created_by=actor.id,
    )
    db.add(p)
    db.flush()
    add_audit(db, actor.id, "school_profile_created", "school_profile", p.id, {"name": p.name})
    return p


def update_school_profile(db, actor: User, profile_id: int, patch: dict) -> SchoolProfile:
    from ..profile import normalize_profile

    p = get_school_profile_model(db, profile_id)
    if "name" in patch and patch["name"]:
        p.name = str(patch["name"]).strip()[:160]
    if "school" in patch:
        p.school = str(patch["school"] or "").strip()[:160]
    if "description" in patch:
        p.description = str(patch["description"] or "").strip()[:500]
    if "isPublic" in patch:
        p.is_public = bool(patch["isPublic"])
    if "profile" in patch and patch["profile"] is not None:
        normalized = normalize_profile(patch["profile"])
        if p.builtin_key is not None:
            # 内置规则允许覆盖参数，但保留 builtin_key
            p.profile_json = normalized
            p.source = "builtin_override"
        else:
            p.profile_json = normalized
    p.updated_at = utcnow()
    add_audit(db, actor.id, "school_profile_updated", "school_profile", p.id, {})
    db.flush()
    return p


def delete_school_profile(db, actor: User, profile_id: int) -> None:
    p = get_school_profile_model(db, profile_id)
    if p.builtin_key is not None:
        raise bad_request("内置学校规则不可删除，可新增自定义规则或覆盖参数")
    db.delete(p)
    add_audit(db, actor.id, "school_profile_deleted", "school_profile", profile_id, {})
    db.flush()