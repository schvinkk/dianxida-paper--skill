"""版本分层（标准版 / 增强包）的纯逻辑测试：不依赖数据库与外部服务。"""
from paperforge import tiers


def test_normalize_tier_defaults_to_standard():
    assert tiers.normalize_tier("") == "standard"
    assert tiers.normalize_tier(None) == "standard"
    assert tiers.normalize_tier("PREMIUM") == "enhanced"
    assert tiers.normalize_tier("enhanced") == "enhanced"
    assert tiers.normalize_tier("whatever") == "standard"


def test_standard_blocks_paperpass_only():
    assert tiers.disallowed_items("standard", ["academic", "aigc", "private"]) == []
    assert tiers.disallowed_items("standard", ["paperpass"]) == ["paperpass"]
    assert tiers.disallowed_items("premium", ["paperpass", "academic"]) == []
    assert tiers.disallowed_items("enhanced", ["aigc", "rewrite"]) == []


def test_enhanced_on_sale_depends_on_aigc_or_rewrite():
    class S:
        paperpass_mode = "mock"
        aigc_configured = False
        rewrite_configured = False

    class Up:
        paperpass_mode = "mock"

    # 三个上游都没配 → 不开卖
    assert tiers.enhanced_on_sale(S(), Up()) is False
    # 只要朱雀 AIGC 配好就能开卖（不再等 PaperPass）
    S.aigc_configured = True
    assert tiers.enhanced_on_sale(S(), Up()) is True
    # 改写配好也能开卖
    S.aigc_configured = False
    S.rewrite_configured = True
    assert tiers.enhanced_on_sale(S(), Up()) is True
    # PaperPass 接通同样是可卖的一种
    S.rewrite_configured = False
    Up.paperpass_mode = "http"
    assert tiers.enhanced_on_sale(S(), Up()) is True
    # 旧名字仍然可用
    assert tiers.premium_on_sale(S(), Up()) is True


def test_sku_catalog_prices_come_from_pricing_config():
    class P:
        academic_per_1000_cents = 80
        aigc_per_1000_cents = 40
        private_per_item_cents = 250
        rewrite_per_1000_cents = 120
        paperpass_per_1000_cents = 280
        paperpass_floor_cents = 140

    rows = {r["sku"]: r for r in tiers.sku_catalog(P(), premium_live=False)}
    assert rows["std_academic"]["priceCents"] == 80
    assert rows["std_aigc"]["priceCents"] == 40
    assert rows["std_library"]["included"] is True
    assert rows["std_format"]["included"] is True
    # 上游没接通：高级版一律不可卖
    assert rows["pre_paperpass"]["onSale"] is False
    assert rows["pre_paperpass"]["minChargeCents"] == 140

    live = {r["sku"]: r for r in tiers.sku_catalog(P(), premium_live=True)}
    assert live["pre_paperpass"]["onSale"] is True


def test_tier_catalog_shape():
    cat = tiers.tier_catalog(None, premium_live=False)
    keys = [t["key"] for t in cat["tiers"]]
    assert keys == ["standard", "enhanced"]
    assert cat["tiers"][0]["live"] is True
    assert cat["tiers"][1]["live"] is False
    assert {b["sku"] for b in cat["bundles"]} == {"std_bundle", "pre_bundle"}
    assert cat["bundles"][0]["priceCents"] == 990


def test_margin_standard_academic_only_is_pure_profit():
    # 纯学术源检索（OpenAlex）不产生按量上游成本
    m = tiers.margin(800, ["academic"], 10000)
    assert m["revenueCents"] == 800
    assert m["upstreamCostCents"] == 0
    assert m["grossProfitCents"] == 800

def test_margin_aigc_carries_upstream_cost():
    # 朱雀 AIGC 是真实第三方调用，按千字计入成本
    unit = tiers.PREMIUM_UPSTREAM_COST_PER_1000_CENTS["aigc"]
    m = tiers.margin(800, ["academic", "aigc"], 10000)
    assert m["upstreamCostCents"] == unit * 10
    assert m["grossProfitCents"] == 800 - unit * 10


def test_margin_premium_counts_upstream_cost():
    unit = tiers.PREMIUM_UPSTREAM_COST_PER_1000_CENTS["paperpass"]
    m = tiers.margin(2800, ["paperpass"], 10000)
    assert m["upstreamCostCents"] == unit * 10
    assert m["grossProfitCents"] == 2800 - unit * 10
    assert m["marginPercent"] > 0


def test_margin_summary_splits_by_tier():
    rows = [
        {"amountCents": 800, "wordCount": 10000, "checkTypes": ["academic"], "tier": "standard"},
        {"amountCents": 2800, "wordCount": 10000, "checkTypes": ["paperpass"], "tier": "enhanced"},
    ]
    s = tiers.margin_summary(rows)
    cost = tiers.PREMIUM_UPSTREAM_COST_PER_1000_CENTS["paperpass"] * 10
    assert s["revenueCents"] == 3600
    assert s["upstreamCostCents"] == cost
    assert s["grossProfitCents"] == 3600 - cost
    assert s["byTier"]["standard"]["orders"] == 1
    assert s["byTier"]["enhanced"]["upstreamCostCents"] == tiers.PREMIUM_UPSTREAM_COST_PER_1000_CENTS["paperpass"] * 10
