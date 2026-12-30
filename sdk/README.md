# PaperForge JavaScript SDK

零依赖 UMD 模块，浏览器与 Node.js（≥18，推荐 20/22）均可使用，覆盖全部公开、用户与管理接口。自带完整 TypeScript 类型声明（`paperforge-api.d.ts`）与 `package.json`（`npm test` 运行测试）。

## 引入

**浏览器（与工作台同源部署时）**

```html
<script src="/assets/js/paperforge-api.js"></script>
<script>
  const pf = new PaperForge.PaperForgeClient({ baseUrl: window.location.origin });
</script>
```

**Node.js（CommonJS）**

```js
const { PaperForgeClient, PaperForgeError, saveBlob } = require('./sdk/paperforge-api.js');
const fs = require('node:fs');

const pf = new PaperForgeClient({ baseUrl: 'http://127.0.0.1:8000' });
const { token } = await pf.login({ email: 'user@example.com', password: '********' });
```

**ESM 项目**：`import { createRequire } from 'node:module'; const require = createRequire(import.meta.url); const { PaperForgeClient } = require('./sdk/paperforge-api.js');`

**TypeScript**：把 `paperforge-api.js` 放在源码目录，并在导入路径旁放置 `paperforge-api.d.ts` 即可获得完整类型提示：

```ts
import { PaperForgeClient, PaperForgeError, type UploadCheckResponse, type ReportFormat } from './sdk/paperforge-api';

const pf = new PaperForgeClient({ baseUrl: 'https://paper.example.com' });
const preflight = await pf.preflight(file); // 免费论文体检，无需登录
const up: UploadCheckResponse = await pf.uploadCheck(file, { checkTypes: ['paperpass', 'aigc'] });
const fmt: ReportFormat = 'docx'; // html | md | pdf | docx | json
const res = await pf.downloadReport(up.taskId, fmt);
```

## 快速示例

```js
// 1) 价目与上传检测
const pricing = await pf.pricing();
const res = await pf.uploadCheck(fileBufferOrBlob, {
  checkTypes: ['paperpass', 'academic', 'aigc'],
  libraryId: 1,          // 仅选择 private 时需要
  addToLibrary: false,   // 默认不入库
  fileName: '我的论文.docx',
});

// 2) 支付（Mock 演示直接模拟；真实网关返回支付参数/二维码）
if (res.requiresPayment) {
  await pf.payOrder(res.orderNo, 'wechat');  // 仅 'wechat' / 'alipay'
  await pf.mockPay(res.orderNo);             // 仅 Mock 网关：模拟支付成功
}
// 真实支付：拿到 payUrl/qrText 后引导用户支付，再通过 waitForReport 轮询结果（回调由支付网关通知后端）

// 3) 轮询并下载报告（html | md | pdf | docx | json）
const payload = await pf.waitForReport(res.taskId, { intervalMs: 1500, timeoutMs: 180000 });
if (payload.reportStatus === 'completed') {
  const word = await pf.downloadReport(res.taskId, 'docx');  // 可编辑 Word 报告
  fs.writeFileSync(word.filename, Buffer.from(await word.blob.arrayBuffer()));
}
```

## 主要方法

| 分组 | 方法 |
| --- | --- |
| 公共/认证 | `health()` `privacyPolicy()` `pricing()` `preflight(file)` `preflightReportMarkdown(file)` `register()` `login()` `logout()` `me()` `setToken()` `isLoggedIn()` |
| 检测/报告 | `uploadCheck(file, opts)` `payCheckOrder(taskId, payMethod)` `getReport(taskId)` `downloadReport(taskId, fmt)`（`html`/`md`/`pdf`/`docx`/`json`） `waitForReport(taskId, opts)` `deleteTask(taskId)` `listTasks()` `listOrders()` `getOrder()` `payOrder()` `mockPay()` |
| 辅助改写 | `rewriteText({text, mode, orderNo?})` `rewriteDocx(file, {mode, orderNo?})`（返回 `{blob, filename, report}`，`report` 来自 `X-PaperForge-Rewrite-Report`） |
| 排版 | `listProfiles()` `parseRequirement(file)` `formatDocx(file, opts)`（返回 Word 文件） `formatDryRun(file, opts)`（返回预检报告 JSON） |
| 自建库 | `listLibraries()` `createLibrary()` `getLibrary()` `updateLibrary()` `deleteLibrary()` `importDocument()` `deleteDocument()` `listMembers()` `addMember()` `removeMember()` `batchCheck(libraryId, files, {mode, addToLibrary})` `buyPackage()` |
| 投诉 | `createComplaint({content, orderNo?, contact?})` |
| 管理后台 | `adminStats()` `adminGetPricing()` `adminUpdatePricing()` `adminListOrders()` `adminRefundOrder()` `adminListTasks()` `adminRetryTask()` `adminListProfiles()` `adminCreateProfile()` `adminUpdateProfile()` `adminDeleteProfile()` `adminGetUpstream()` `adminUpdateUpstream()` `adminTestUpstream()` `adminGetPrivacy()` `adminUpdatePrivacy()` `adminPurgePrivacy()` `adminListLibraries()` `adminListUsers()` `adminListComplaints()` `adminUpdateComplaint()` `adminListAudit()` |

## 错误处理

非 2xx 响应抛出 `PaperForgeError`：

```js
try {
  await pf.rewriteText({ text: '……', mode: 'balanced' });
} catch (err) {
  if (err instanceof PaperForgeError) {
    console.log(err.status, err.code, err.message); // 例如 402 payment_required
  }
}
```

## 自定义 fetch

Node 无全局 `fetch` 或需要代理/重试时通过 `fetchImpl` 注入：

```js
const pf = new PaperForgeClient({
  baseUrl: 'https://paper.example.com',
  fetchImpl: (url, init) => fetch(url, { ...init, signal: AbortSignal.timeout(30000) }),
});
```

## 测试

```bash
node --test sdk/paperforge-api.test.mjs
# 或在 sdk/ 目录：npm test
```

测试覆盖认证头、公开接口（论文体检 preflight）不携带令牌、错误映射、FormData 字段（`checkTypes`/`libraryId`/`addToLibrary`/`files`/`mode`/`profileJson`/`dryRun`）、轮询报告、报告下载（含 `docx`）文件名解析、Word 改写响应头解析与后台 multipart 提交。

网站接入的完整流程、Nginx 反向代理与前后端分工见 [`docs/INTEGRATION.md`](../docs/INTEGRATION.md)。