"""版本分层（standard / premium）与 SKU 目录。

- `standard`：只用本地/免费源引擎（公开学术源、自建库互检、本地 AIGC 启发式、本地规则改写、排版）；
- `premium`：需要第三方上游的检测项（PaperPass、外部 AIGC、外部改写）；
- 价格全部来自 `PricingConfig`（单位：分），本模块只做「按 tier 取目录 / 校验检测项 / 估算上游成本」，
  不替代 `services.quote_check` 的计费；`premium_on_sale()` 决定 premium 是否可下单。
"""
from __future__ import annotations

from typing import Any, Iterable

# ---------------------------------------------------------------------------
# 版本定义
# ---------------------------------------------------------------------------

TIER_STANDARD = "standard"
TIER_ENHANCED = "enhanced"
# 兼容旧名字：老调用方仍传 premium，内部统一当 enhanced 处理
TIER_PREMIUM = TIER_ENHANCED
TIERS = (TIER_STANDARD, TIER_ENHANCED)
TIER_ALIASES = {"premium": TIER_ENHANCED, "enhanced": TIER_ENHANCED, "standard": TIER_STANDARD}

TIER_META: dict[str, dict[str, Any]] = {
    TIER_STANDARD: {
        "key": TIER_STANDARD,
        "label": "标准版",
        "tagline": "零成本引擎 · 当天可用",
        "desc": "公开学术源查重 + AIGC 预检 + 辅助改写 + 自建库互检 + 排版",
        "items": ["academic", "aigc", "private", "rewrite", "format"],
    },
    TIER_ENHANCED: {
        "key": TIER_ENHANCED,
        "label": "增强包",
        "tagline": "AIGC 分段检测 + 专业改写，全量放开",
        "desc": "朱雀 AIGC 分段检测全量 + BunnyScholar 专业改写（降重 / 降 AI）+ 学术源上限提升；另含标准版全部能力。PaperPass 为可选上游，接入后才出现。",
        "items": ["academic", "aigc", "private", "rewrite", "format", "paperpass"],
    },
}

# 检测项 → 属于哪个版本（高版本才有的能力单列；PaperPass 现在是可选上游）
ENHANCED_ONLY_ITEMS = ("paperpass",)
PREMIUM_ONLY_ITEMS = ENHANCED_ONLY_ITEMS  # 兼容旧名
STANDARD_ITEMS = ("academic", "aigc", "private", "rewrite", "format")

ITEM_LABELS: dict[str, str] = {
    "paperpass": "PaperPass 全库比对",
    "academic": "公开学术源查重",
    "aigc": "AIGC 疑似度预检",
    "private": "自建库互检",
    "rewrite": "辅助改写（降重润色）",
    "format": "学校规则排版",
}
# 标准版里「免费包含」的项目（不单独收费）
STANDARD_INCLUDED_ITEMS = ("private", "format")

# 高级版各上游「每千字成本」估算（分），供后台统计使用
PREMIUM_UPSTREAM_COST_PER_1000_CENTS: dict[str, int] = {
    "paperpass": 150,   # 上游限价 1.40–1.50 元/千字
    "aigc": 16,         # 朱雀 0.16 元/千字起
    "rewrite": 80,      # BunnyScholar 按量，先按保守值估
}


def normalize_tier(raw: Any) -> str:
    """把外部传进来的 tier 归一：空值/未知值回落 standard（第一阶段默认版本）。"""
    value = str(raw or "").strip().lower()
    return TIER_ALIASES.get(value, TIER_STANDARD)


def is_enhanced(tier: Any) -> bool:
    return normalize_tier(tier) == TIER_ENHANCED

# 兼容旧名
is_premium = is_enhanced


def items_for_tier(tier: Any) -> list[str]:
    return list(TIER_META[normalize_tier(tier)]["items"])


def disallowed_items(tier: Any, check_types: Iterable[str]) -> list[str]:
    """返回该版本不允许的检测项（标准版传了 paperpass 就会被拒）。"""
    allowed = set(items_for_tier(tier))
    return [t for t in (check_types or []) if t not in allowed]


def enhanced_on_sale(settings: Any = None, upstream: Any = None) -> bool:
    """增强包是否可卖。

    判定不再以 PaperPass 为前置：只要 AIGC（朱雀）与专业改写（BunnyScholar）任一可用，
    增强包就能开卖；PaperPass 若后续接通，"paperpass" 检测项会自动多出来。
    """
    def _flag(obj: Any, name: str, default: bool = False) -> bool:
        value = getattr(obj, name, None)
        return bool(value) if value is not None else default

    if upstream is not None and getattr(upstream, "enhanced_on_sale", None) is not None:
        return bool(getattr(upstream, "enhanced_on_sale"))

    aigc_ok = _flag(settings, "aigc_configured") or _flag(upstream, "aigc_configured")
    rewrite_ok = _flag(settings, "rewrite_configured") or _flag(upstream, "rewrite_configured")
    pp_mode = str(getattr(upstream, "paperpass_mode", None) or getattr(settings, "paperpass_mode", "") or "").lower()
    paperpass_ok = pp_mode == "http"
    return bool(aigc_ok or rewrite_ok or paperpass_ok)

# 兼容旧名
premium_on_sale = enhanced_on_sale


# ---------------------------------------------------------------------------
# SKU 目录（价格全部来自 PricingConfig，单位分）
# ---------------------------------------------------------------------------

def _get(pricing: Any, name: str, default: int) -> int:
    value = getattr(pricing, name, None)
    try:
        return int(value) if value is not None else default
    except (TypeError, ValueError):
        return default


def sku_catalog(pricing: Any = None, *, premium_live: bool = False) -> list[dict]:
    """按 tier × 功能出 SKU 清单。`included=True` 表示该版本内免费包含。"""
    academic = _get(pricing, "academic_per_1000_cents", 50)
    aigc = _get(pricing, "aigc_per_1000_cents", 80)
    private = _get(pricing, "private_per_item_cents", 250)
    rewrite = _get(pricing, "rewrite_per_1000_cents", 200)
    paperpass = _get(pricing, "paperpass_per_1000_cents", 200)
    paperpass_floor = _get(pricing, "paperpass_floor_cents", 140)

    rows = [
        # 标准版
        dict(sku="std_academic", tier=TIER_STANDARD, item="academic", label=ITEM_LABELS["academic"],
             unit="per_1k_chars", priceCents=academic, minChargeCents=0, included=False, onSale=True, sort=10),
        dict(sku="std_aigc", tier=TIER_STANDARD, item="aigc", label=ITEM_LABELS["aigc"],
             unit="per_1k_chars", priceCents=aigc, minChargeCents=0, included=False, onSale=True, sort=20),
        dict(sku="std_library", tier=TIER_STANDARD, item="private", label=ITEM_LABELS["private"],
             unit="free", priceCents=0, minChargeCents=0, included=True, onSale=True, sort=40),
        dict(sku="std_format", tier=TIER_STANDARD, item="format", label=ITEM_LABELS["format"],
             unit="free", priceCents=0, minChargeCents=0, included=True, onSale=True, sort=50),
        dict(sku="std_rewrite", tier=TIER_STANDARD, item="rewrite", label=ITEM_LABELS["rewrite"],
             unit="per_1k_chars", priceCents=rewrite, minChargeCents=0, included=False, onSale=True, sort=30),
        # 高级版（未接通上游时 onSale=False → 前端显示「预约」）
        dict(sku="pre_paperpass", tier=TIER_PREMIUM, item="paperpass", label=ITEM_LABELS["paperpass"],
             unit="per_1k_chars", priceCents=paperpass, minChargeCents=paperpass_floor,
             included=False, onSale=bool(premium_live), sort=110),
        dict(sku="pre_aigc", tier=TIER_PREMIUM, item="aigc", label="朱雀 AIGC 检测",
             unit="per_1k_chars", priceCents=100, minChargeCents=0, included=False,
             onSale=bool(premium_live), sort=120),
        dict(sku="pre_rewrite", tier=TIER_PREMIUM, item="rewrite", label="BunnyScholar 改写",
             unit="per_1k_chars", priceCents=250, minChargeCents=0, included=False,
             onSale=bool(premium_live), sort=130),
        dict(sku="pre_library", tier=TIER_PREMIUM, item="private", label=ITEM_LABELS["private"],
             unit="free", priceCents=0, minChargeCents=0, included=True, onSale=bool(premium_live), sort=140),
        dict(sku="pre_format", tier=TIER_PREMIUM, item="format", label=ITEM_LABELS["format"],
             unit="free", priceCents=0, minChargeCents=0, included=True, onSale=bool(premium_live), sort=150),
    ]
    return sorted(rows, key=lambda r: r["sort"])


def bundles(pricing: Any = None, *, premium_live: bool = False) -> list[dict]:
    """组合包（按篇/按份的固定价产品，价格同样来自 PricingConfig 的折扣口径之外）。"""
    return [
        dict(sku="std_bundle", tier=TIER_STANDARD, label="排版 + 标准版查重 + AIGC",
             contents=["format", "academic", "aigc"], priceCents=990, onSale=True, note="约等于一篇 1 万字论文/1 次"),
        dict(sku="pre_bundle", tier=TIER_PREMIUM, label="排版 + PaperPass + 朱雀 + 降重",
             contents=["format", "paperpass", "aigc", "rewrite"], priceCents=2990,
             onSale=bool(premium_live), note="按预约价，开卖后随上游成本调整"),
    ]


def tier_catalog(pricing: Any = None, *, premium_live: bool = False) -> dict:
    """给 `GET /api/pricing` 用的分层块（只暴露售价，不暴露上游成本/限价）。"""
    tiers = []
    for key in TIERS:
        meta = dict(TIER_META[key])
        meta["live"] = bool(premium_live) if key == TIER_PREMIUM else True
        if key == TIER_PREMIUM and not premium_live:
            meta["tagline"] = "付费上游 · 预约中"
        tiers.append(meta)
    return {
        "tiers": tiers,
        "skus": [r for r in sku_catalog(pricing, premium_live=premium_live)],
        "bundles": bundles(pricing, premium_live=premium_live),
    }


# ---------------------------------------------------------------------------
# 成本与毛利（后台用；不对外暴露）
# ---------------------------------------------------------------------------

def upstream_cost_cents(check_types: Iterable[str], word_count: int) -> int:
    """按千字估上游成本（分）。标准版项目成本为 0。"""
    wc = max(1, int(word_count or 0))
    total = 0
    for key in (check_types or []):
        unit = PREMIUM_UPSTREAM_COST_PER_1000_CENTS.get(str(key))
        if unit:
            total += (wc * unit + 999) // 1000
    return total


def margin(order_amount_cents: int, check_types: Iterable[str], word_count: int) -> dict:
    """单笔毛利：收入 − 上游成本。标准版成本为 0，毛利=收入。"""
    revenue = int(order_amount_cents or 0)
    cost = upstream_cost_cents(check_types, word_count)
    return {
        "revenueCents": revenue,
        "upstreamCostCents": cost,
        "grossProfitCents": revenue - cost,
        "marginPercent": round((revenue - cost) / revenue * 100, 1) if revenue > 0 else 0.0,
    }


def margin_summary(orders: Iterable[dict], pricing: Any = None) -> dict:
    """把一批订单（含 amountCents / wordCount / checkTypes）汇总成经营看板数字。"""
    total_rev = 0
    total_cost = 0
    by_tier: dict[str, dict[str, int]] = {TIER_STANDARD: {"revenueCents": 0, "upstreamCostCents": 0, "orders": 0},
                                          TIER_PREMIUM: {"revenueCents": 0, "upstreamCostCents": 0, "orders": 0}}
    for o in orders or []:
        amount = int(o.get("amountCents", o.get("amount_cents", 0)) or 0)
        wc = int(o.get("wordCount", o.get("word_count", 0)) or 0)
        types = o.get("checkTypes", o.get("check_types", [])) or []
        tier = normalize_tier(o.get("tier"))
        cost = upstream_cost_cents(types, wc)
        total_rev += amount
        total_cost += cost
        slot = by_tier[tier]
        slot["revenueCents"] += amount
        slot["upstreamCostCents"] += cost
        slot["orders"] += 1
    return {
        "revenueCents": total_rev,
        "upstreamCostCents": total_cost,
        "grossProfitCents": total_rev - total_cost,
        "grossMarginPercent": round((total_rev - total_cost) / total_rev * 100, 1) if total_rev > 0 else 0.0,
        "byTier": by_tier,
    }


__all__ = [
    "TIER_STANDARD", "TIER_PREMIUM", "TIERS", "TIER_META", "ITEM_LABELS",
    "STANDARD_ITEMS", "PREMIUM_ONLY_ITEMS",
    "normalize_tier", "is_premium", "is_enhanced", "items_for_tier", "disallowed_items", "premium_on_sale", "enhanced_on_sale",
    "sku_catalog", "bundles", "tier_catalog",
    "upstream_cost_cents", "margin", "margin_summary",
]
