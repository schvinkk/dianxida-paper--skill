# 版本分层：standard / premium

> 产品面上有两档：`standard`（零成本的本地/免费源引擎）与 `premium`（需要第三方上游的能力）。
> 本文只说明**代码结构与接口**。

## 两档能力

| 项目 | standard | premium |
| --- | --- | --- |
| 查重 | 公开学术源（OpenAlex / Crossref / Semantic Scholar 题录与摘要） | PaperPass 公共库 |
| AIGC | 本地启发式 2.0 | 第三方 AIGC 接口 |
| 降重 / 改写 | 本地规则改写 | 外部改写服务 |
| 自建库互检 | ✅ | ✅ |
| 学校规则排版 | ✅ | ✅ |

代码位置：`paperforge/tiers.py`（`TIER_META`、`sku_catalog()`、`bundles()`、`tier_catalog()`、
`disallowed_items()`、`premium_on_sale()`、`upstream_cost_cents()`、`margin()`、`margin_summary()`）。

## SKU 目录

`sku_catalog(pricing, premium_live=False)` 由 `PricingConfig` 生成 SKU：`sku / tier / item / unit /
priceCents / minChargeCents / included / onSale / sort`。
`unit` 取值：`per_1k_chars`（按千字）、`free`（该档包含，不单独收费）、`bundle`（按份固定价）。

## 开卖开关

```python
premium_on_sale(settings, upstream) -> bool   # 上游接通（paperpass_mode == "http"）才为 True
```

- `GET /api/pricing` 的 `tiers.skus[].onSale` 与 `tiers.tiers[].live` 跟随该开关；
- `POST /api/check/upload` 传 `tier=premium` 但上游未接通 → `403 premium_not_on_sale`；
- `standard` 传了仅 `premium` 才有的检测项 → `422 tier_not_allowed`。

## 接口变化（向后兼容的加法）

| 位置 | 变化 |
| --- | --- |
| `GET /api/pricing` | 新增 `tiers` 块（版本元信息 + SKU + 组合包），`items` 保留 |
| `POST /api/check/upload` | 新增可选表单字段 `tier`（默认 `standard`），响应带 `tier` |
| 订单 | `orders.meta.tier` 记录版本（不改表结构） |
| 报价 | `quote["tier"]` 回显 |

## 成本口径（后台）

`upstream_cost_cents(check_types, word_count)` 与 `margin(order_amount_cents, check_types, word_count)`
按千字估算上游花费，`margin_summary(orders)` 可按 `tier` 分组汇总，供后台接口使用；
这些数值只在服务端计算，不通过公开接口返回。
