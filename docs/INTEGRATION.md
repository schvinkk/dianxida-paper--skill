# 网站接入指南（给前端 / 后端 / AI 协作方）

本文件面向“把 PaperForge 接入现有网站”的开发者或 AI 助手：按这里的顺序做即可跑通，不需要改 PaperForge 核心代码。接口字段全集见 [API.md](API.md)，机器可读契约为 [`docs/openapi.json`](openapi.json) 与运行时 `/api/openapi.json`。

## 1. 部署拓扑（推荐）

```text
用户浏览器
   │  https://your-site.example.com
   ▼
Nginx / 网关（HTTPS、域名、限流）
   ├── /            → 你的官网（负责展示、登录、下单入口）
   ├── /api/        → PaperForge 服务（127.0.0.1:8000，反代 /api、/pay、/assets）
   └── /pf/         → 可选：直接反代 PaperForge 自带工作台（零构建 SPA）
```

- PaperForge 可以独立部署（Docker / systemd），数据库默认 SQLite，单实例足够起步；网站只通过 HTTP API/SDK 调用，不要直接读写 PaperForge 数据库。
- 生产必须改掉默认密钥与管理员密码（`PAPERFORGE_SECRET_KEY`、`PAPERFORGE_ADMIN_PASSWORD`），并按 [DEPLOYMENT.md](DEPLOYMENT.md) 配 HTTPS、备份与支付/PaperPass 凭据。
- 若网站与 PaperForge 不同源，设置 `PAPERFORGE_CORS_ORIGINS=https://your-site.example.com`；同源反代无需 CORS。

Nginx 最小片段：

```nginx
location /api/ { proxy_pass http://127.0.0.1:8000; proxy_set_header Host $host; proxy_set_header X-Real-IP $remote_addr; client_max_body_size 35m; }
location /pay/ { proxy_pass http://127.0.0.1:8000; }
location /assets/ { proxy_pass http://127.0.0.1:8000; }
```

## 2. 10 分钟接入流程

0. **免费入口（推荐）**：在网站落地页/论文工具页放「论文体检 2.0」与「参考文献工坊」——前者 `POST /api/preflight/upload`（`multipart` 字段 `file`，可选 `format=docx` 下载 Word 报告；SDK：`pf.preflight(file)` / `pf.preflightReportDocx(file)`），后者 `POST /api/tools/references` 或 `/api/tools/references/upload`（SDK：`pf.formatReferences(text, {format})` / `pf.referencesFromFile(file, {format})`）；两者都**无需登录、不落盘、不产生订单**，可作为注册/付费前的低门槛钩子，再引导到登录→检测→支付。
1. 登录网站用户体系：可直接调用 PaperForge 的 `/api/auth/register`、`/api/auth/login` 获取 Bearer Token；若网站已有账号体系，先做映射或透传（PaperForge 的任务/订单/自建库按用户隔离，不能匿名调用）。
2. 上传论文并获取报价：`POST /api/check/upload`（SDK：`uploadCheck`），把返回的 `taskId`、`orderNo`、`quote`、`wordCount` 展示给用户确认。
3. 发起支付：`POST /api/orders/{orderNo}/pay`（SDK：`payOrder(orderNo, 'wechat' | 'alipay')`），展示返回的 `payUrl` / `qrText`，轮询 `GET /api/orders/{orderNo}` 或 `GET /api/check/{taskId}/report`。
   - **本地/演示（Mock 网关）**：调用 `POST /api/orders/{orderNo}/mock-pay`（SDK：`mockPay`），或让用户打开 `/pay/mock/{orderNo}` 演示收银台。
   - **真实支付**：用户付款后由微信/支付宝/易支付回调 `POST /api/payments/{provider}/notify` 由 PaperForge 验签入账；网站不要伪造支付成功。
4. 等待检测完成：`GET /api/check/{taskId}/report`，直到 `reportStatus` 为 `completed`（或 `failed` / `expired`）；SDK 用 `waitForReport(taskId)`。
5. 展示与下载报告：`GET /api/check/{taskId}/report` 的 `report` 为完整结构；下载走 `GET /api/check/{taskId}/report/download?format=html|md|pdf|docx|json`（SDK：`downloadReport(taskId, fmt)`）。`docx` 可直接给学生存档/打印。
6. 我的记录与清理：`GET /api/tasks`、`GET /api/orders`、`DELETE /api/check/{taskId}`；隐私说明展示 `GET /api/privacy` 或直接链到 `/#/privacy`。
7. 自建库/班级互查（可选）：`POST /api/libraries` 创建 → `POST /api/library/{id}/import` 导入往届文档（管理员也可从后台“自建库 → 管理文档”进入导入）→ 批量互查 `POST /api/library/check`（`mode=vertical|horizontal`）→ 报告访问方式同上。
8. 辅助改写/排版（可选）：改写 `POST /api/rewrite`（先下单支付，402 带 `orderNo` 再提交）与 `POST /api/rewrite/docx`；排版 `GET /api/format/profiles`、`POST /api/format/profile/parse`、`POST /api/format`（`dryRun=true` 预检，否则返回 `.docx`）。

## 3. 前端 TypeScript / JavaScript 示例

把 [`sdk/paperforge-api.js`](../sdk/paperforge-api.js) 与 [`sdk/paperforge-api.d.ts`](../sdk/paperforge-api.d.ts) 加入网站前端静态资源，或用同源 `<script src="/assets/js/paperforge-api.js">`：

```ts
import { PaperForgeClient, PaperForgeError, type ReportFormat } from './paperforge-api';

const pf = new PaperForgeClient({ baseUrl: location.origin }); // 同源反代

export async function runCheck(file: File, onPayUrl: (url: string) => void) {
  try {
    const up = await pf.uploadCheck(file, {
      checkTypes: ['paperpass', 'academic', 'aigc'],
      addToLibrary: false, // 默认不入库；用户主动勾选才传 true
      fileName: file.name,
    });
    if (up.requiresPayment && up.orderNo) {
      const pay = await pf.payOrder(up.orderNo, 'wechat'); // 或 'alipay'
      if (pay.payUrl) onPayUrl(pay.payUrl);                // 引导用户扫码/跳转
      // 演示环境可改为：await pf.mockPay(up.orderNo);
    }
    const payload = await pf.waitForReport(up.taskId, { intervalMs: 1500, timeoutMs: 180000 });
    if (payload.reportStatus !== 'completed') throw new Error(payload.message || '检测未完成');
    return payload; // payload.report / payload.summary
  } catch (e) {
    if (e instanceof PaperForgeError) {
      // 402 payment_required / 409 report_not_ready / 422 below_price_floor 等
      console.warn(e.status, e.code, e.message);
    }
    throw e;
  }
}

export async function downloadWord(taskId: string) {
  const fmt: ReportFormat = 'docx';
  return pf.downloadReport(taskId, fmt); // { blob, filename }
}
```

## 4. 后端服务端调用（Node.js）

```js
const { PaperForgeClient } = require('./sdk/paperforge-api.js');
const pf = new PaperForgeClient({ baseUrl: process.env.PAPERFORGE_BASE_URL, token: userToken });

// 生成“我的记录”页数据
const tasks = await pf.listTasks({ limit: 20 });
const report = await pf.getReport(tasks.items[0].id);
```

- 每个请求都要带**当前用户自己的** token；不要用管理员 token 代普通用户下单或读取报告（除非明确的管理后台场景）。
- 如果网站自己生成订单/支付跳转链接：`/pay/wechat/{orderNo}`、`/pay/alipay/{orderNo}` 会 302 到 `/#/pay/{orderNo}`。
- 支付回调地址填写：`https://your-site.example.com/api/payments/wechat/notify`（或 alipay/epay），由网关直接通知 PaperForge；需要公网可达且 HTTPS。

## 5. 常见坑与排查

| 现象 | 原因 / 处理 |
| --- | --- |
| 上传 400 `document_parse_error` | 文件不是真正的 docx/pdf、旧版 `.doc`、加密 PDF、扫描 PDF、超大/压缩炸弹 docx 或二进制伪装 txt；提示用户换文件 |
| 上传 413 `file_too_large` | 超过 `PAPERFORGE_MAX_UPLOAD_MB`（默认 30MB）；Nginx 的 `client_max_body_size` 也要同步放大到 35m |
| 下载 402 `payment_required` | 未支付完成；Mock 下需 `mockPay`/收银台确认，真实网关等待回调入账 |
| `payMethod` 报 400 | 只接受 `wechat` 或 `alipay`；Mock 演示用同一参数后再调用 `mock-pay` |
| 422 `below_price_floor` | 后台定价低于 1.40 元/千字限价，调高售价或限价参数 |
| 后台改价后前端价格没变 | 价格接口实时读库，清浏览器缓存后重试 `GET /api/pricing` |
| 报告下载 409 `report_not_ready` | 检测仍在排队/运行，继续轮询 `GET /api/check/{taskId}/report` |
| 跨域被拦 | 同源反代最稳；跨域需 `PAPERFORGE_CORS_ORIGINS`，下载文件名依赖 `Content-Disposition`（已 expose） |

## 6. 验收清单（接入网站后自测）

- [ ] 论文体检 2.0：未登录上传 `.docx` 返回四维报告、摘要/关键词、重复文献与图表标题检查；`format=md` 下载 Markdown、`format=docx` 下载可编辑 Word 报告，不产生任务/订单。
- [ ] 参考文献工坊：未登录 `POST /api/tools/references` 与 `/upload` 可整理文献、标记缺项/重复/编号问题，`format=docx` 下载 Word 清单，不产生任务/订单。
- [ ] 上传 `.docx`、`.pdf`、`.txt` 各 1 篇，能显示字数与预估金额（价格不低于 1.40 元/千字）。
- [ ] Mock 支付后报告可打开，HTML/MD/PDF/**Word**/JSON 五种格式均可下载。
- [ ] 未支付时只返回摘要、下载接口返回 402；越权访问他人 `taskId` 返回 404。
- [ ] 隐私页/`GET /api/privacy` 可访问，内容与实测一致；检测完成后原文不落盘、缓存按 TTL 清理。
- [ ] 自建库：导入 2 篇以上 → 纵向互查命中；同批多篇 → 横向互查返回相似对；普通检测默认不进库。
- [ ] 后台：改价低于限价被拒绝、退款可操作、投诉可处理、审计有记录。
- [ ] 网站域名 HTTPS 下无混合内容，移动端可完成上传与下载。