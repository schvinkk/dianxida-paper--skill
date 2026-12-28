# PaperForge JavaScript SDK

零依赖 UMD 模块，浏览器与 Node.js（≥18，推荐 20/22）均可使用，覆盖全部公开、用户与管理接口。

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
  await pf.payOrder(res.orderNo, 'mock');   // 或 'wechat' / 'alipay' / 'epay'
  await pf.mockPay(res.orderNo);            // 仅 Mock 网关
}

// 3) 轮询并下载报告
const payload = await pf.waitForReport(res.taskId, { intervalMs: 1500, timeoutMs: 180000 });
if (payload.reportStatus === 'completed') {
  const pdf = await pf.downloadReport(res.taskId, 'pdf');  // html | md | pdf | json
  fs.writeFileSync(pdf.filename, Buffer.from(await pdf.blob.arrayBuffer()));
}
```

## 主要方法

| 分组 | 方法 |
| --- | --- |
| 公共/认证 | `health()` `privacyPolicy()` `pricing()` `register()` `login()` `logout()` `me()` `setToken()` `isLoggedIn()` |
| 检测/报告 | `uploadCheck(file, opts)` `payCheckOrder(taskId, payMethod)` `getReport(taskId)` `downloadReport(taskId, fmt)` `waitForReport(taskId, opts)` `deleteTask(taskId)` `listTasks()` `listOrders()` `getOrder()` `payOrder()` `mockPay()` |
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
```

测试覆盖认证头、公开接口不携带令牌、错误映射、FormData 字段（`checkTypes`/`libraryId`/`addToLibrary`/`files`/`mode`/`profileJson`/`dryRun`）、轮询报告、报告下载文件名解析、Word 改写响应头解析与后台 multipart 提交。