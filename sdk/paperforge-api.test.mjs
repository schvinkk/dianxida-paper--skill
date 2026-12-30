import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { PaperForgeClient, PaperForgeError, VERSION } = require('./paperforge-api.js');

function makeMockFetch(handler) {
  const calls = [];
  const fn = async (url, init = {}) => {
    const call = { url: String(url), method: init.method || 'GET', headers: init.headers || {}, body: init.body };
    calls.push(call);
    const out = await handler(call, calls.length - 1);
    const status = out.status || 200;
    const headers = new Headers(out.headers || {});
    if (out.json !== undefined) {
      headers.set('content-type', 'application/json; charset=utf-8');
      return new Response(JSON.stringify(out.json), { status, headers });
    }
    return new Response(out.body !== undefined ? out.body : '', { status, headers });
  };
  return { fn, calls };
}

test('SDK 基础请求、认证头与错误映射', async () => {
  assert.equal(VERSION, '2.0.0');
  const { fn, calls } = makeMockFetch(async (call) => {
    if (call.url.endsWith('/api/auth/login')) return { json: { token: 'tok-123', user: { id: 1, email: 'a@b.c' } } };
    if (call.url.endsWith('/api/pricing')) return { json: { items: [] } };
    if (call.url.endsWith('/api/rewrite')) return { status: 402, json: { detail: '请先支付', code: 'payment_required' } };
    return { json: {} };
  });
  const client = new PaperForgeClient({ baseUrl: 'http://example.test/', fetchImpl: fn });
  const res = await client.login({ email: 'a@b.c', password: 'pw' });
  assert.equal(res.token, 'tok-123');
  assert.equal(client.isLoggedIn(), true);
  await client.me();
  assert.equal(calls[1].headers.Authorization, 'Bearer tok-123');
  await client.pricing();
  assert.equal(calls[2].headers.Authorization, undefined, '公开接口不应带 token');
  await assert.rejects(
    () => client.rewriteText({ text: '测试', mode: 'light' }),
    (err) => err instanceof PaperForgeError && err.status === 402 && err.code === 'payment_required' && err.message === '请先支付',
  );
});

test('上传检测、轮询报告与下载报告', async () => {
  const { fn, calls } = makeMockFetch(async (call, idx) => {
    if (call.url.includes('/api/check/upload')) return { status: 201, json: { taskId: 'T1', orderNo: 'PF1', requiresPayment: true, quote: { totalCents: 300 } } };
    if (call.url.includes('format=docx')) {
      return { body: 'DOCXDATA', headers: { 'content-type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'content-disposition': "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.docx" } };
    }
    if (call.url.includes('/api/check/T1/report/download')) {
      return { body: 'PDFDATA', headers: { 'content-type': 'application/pdf', 'content-disposition': "attachment; filename*=UTF-8''%E6%8A%A5%E5%91%8A.pdf" } };
    }
    if (idx === 2) return { json: { reportStatus: 'running', report: null } };
    return { json: { reportStatus: 'completed', report: { summary: { overallLevel: 'low' } } } };
  });
  const client = new PaperForgeClient({ baseUrl: 'https://pf.example', token: 't', fetchImpl: fn });
  const file = new File(['论文正文'], '我的论文.txt', { type: 'text/plain' });
  const up = await client.uploadCheck(file, { checkTypes: ['paperpass', 'aigc', 'private'], libraryId: 7, addToLibrary: true });
  assert.equal(up.taskId, 'T1');
  const uploadCall = calls[0];
  assert.equal(uploadCall.method, 'POST');
  assert.ok(uploadCall.body instanceof FormData);
  assert.equal(uploadCall.body.get('checkTypes'), 'paperpass,aigc,private');
  assert.equal(uploadCall.body.get('libraryId'), '7');
  assert.equal(uploadCall.body.get('addToLibrary'), 'true');
  assert.ok(uploadCall.body.get('file'));
  const payload = await client.waitForReport('T1', { intervalMs: 5, timeoutMs: 1000 });
  assert.equal(payload.reportStatus, 'completed');
  const dl = await client.downloadReport('T1', 'pdf');
  assert.equal(await dl.blob.text(), 'PDFDATA');
  assert.equal(dl.filename, '报告.pdf');
  const dlDocx = await client.downloadReport('T1', 'docx');
  assert.equal(await dlDocx.blob.text(), 'DOCXDATA');
  assert.equal(dlDocx.filename, '报告.docx');
  assert.ok(calls.some((c) => c.url.includes('format=docx')), '应支持 docx 报告下载');
});

test('Word 改写解析报告响应头与 multipart 字段', async () => {
  const report = encodeURIComponent(JSON.stringify({ changedParagraphs: 2, changesCount: 3 }));
  const { fn, calls } = makeMockFetch(async () => ({
    body: 'DOCXBYTES',
    headers: { 'content-type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', 'x-paperforge-rewrite-report': report },
  }));
  const client = new PaperForgeClient({ baseUrl: 'http://x', token: 't', fetchImpl: fn });
  const file = new File([new Uint8Array([1, 2, 3])], '论文.docx');
  const res = await client.rewriteDocx(file, { mode: 'deep', orderNo: 'PF9' });
  assert.equal(res.filename, 'paperforge-rewritten.docx');
  assert.equal(res.report.changedParagraphs, 2);
  const body = calls[0].body;
  assert.equal(body.get('mode'), 'deep');
  assert.equal(body.get('orderNo'), 'PF9');
  assert.ok(body.get('file'));
});

test('自建库与后台接口路径/字段', async () => {
  const { fn, calls } = makeMockFetch(async (call) => {
    if (call.url.endsWith('/api/format')) return { json: { success: true, checks: [], allPassed: true } };
    if (call.url.endsWith('/api/admin/profiles')) return { status: 201, json: { id: 3 } };
    return { json: { items: [] } };
  });
  const client = new PaperForgeClient({ baseUrl: 'http://x', token: 't', fetchImpl: fn });
  const form = new FormData();
  form.append('file', new Blob(['abc']), 'a.txt');
  form.append('mode', 'vertical');
  form.append('libraryId', '5');
  await client.request('POST', '/api/library/check', { form });
  assert.equal(calls[0].body.get('mode'), 'vertical');
  const dry = await client.formatDryRun(new File(['x'], 't.docx'), { profileId: 'dxat' });
  assert.equal(dry.success, true);
  assert.equal(calls[1].body.get('dryRun'), 'true');
  await client.adminCreateProfile({ name: '某校规则', school: '某校', isPublic: true, profile: { name: '某校规则' } });
  const pbody = calls[2].body;
  assert.equal(pbody.get('isPublic'), 'true');
  assert.ok(pbody.get('profileJson'));
  await client.deleteTask('T/9');
  assert.ok(calls[3].url.endsWith('/api/check/T%2F9'));
  assert.equal(calls[3].method, 'DELETE');
});
test('免费论文体检：公开接口不带 token，支持 Markdown 报告', async () => {
  const { fn, calls } = makeMockFetch(async (call) => {
    if (call.url.endsWith('/api/preflight/upload')) {
      if (call.body instanceof FormData && call.body.get('format') === 'md') {
        return { body: '# 体检报告', headers: { 'content-type': 'text/markdown; charset=utf-8', 'content-disposition': 'attachment; filename="paperforge-preflight.md"' } };
      }
      return { json: { score: 86, grade: '规范良好', actions: [], markdown: '# 体检报告' } };
    }
    return { json: {} };
  });
  const client = new PaperForgeClient({ baseUrl: 'https://pf.example', token: 'secret', fetchImpl: fn });
  const file = new File(['摘要\n本文研究县域电商。'], '论文.txt', { type: 'text/plain' });
  const report = await client.preflight(file);
  assert.equal(report.score, 86);
  assert.equal(calls[0].headers.Authorization, undefined, '公开体检接口不应携带 token');
  assert.equal(calls[0].method, 'POST');
  assert.ok(calls[0].body instanceof FormData && calls[0].body.get('file'));
  const md = await client.preflightReportMarkdown(file);
  assert.equal(await md.blob.text(), '# 体检报告');
  assert.equal(md.filename, 'paperforge-preflight.md');
});

test('免费论文体检 Word 报告与参考文献工坊：公开接口、Blob 与结构化结果', async () => {
  const { fn, calls } = makeMockFetch(async (call) => {
    if (call.url.endsWith('/api/preflight/upload')) {
      return {
        body: 'PREFLIGHT-DOCX',
        headers: {
          'content-type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
          'content-disposition': 'attachment; filename="paperforge-preflight-report.docx"',
        },
      };
    }
    if (call.url.endsWith('/api/tools/references')) {
      const payload = JSON.parse(call.body);
      if (payload.format === 'docx' || payload.format === 'md') {
        return {
          body: payload.format === 'docx' ? 'REF-DOCX' : '# 参考文献清单',
          headers: {
            'content-type': payload.format === 'docx' ? 'application/vnd.openxmlformats-officedocument.wordprocessingml.document' : 'text/markdown; charset=utf-8',
            'content-disposition': `attachment; filename="paperforge-references.${payload.format}"`,
          },
        };
      }
      return { json: { stats: { total: 2 }, formattedText: '[1] 张三. 测试[J]. 2024.' } };
    }
    if (call.url.endsWith('/api/tools/references/upload')) {
      return { json: { stats: { total: 1 }, source: { mode: 'file' } } };
    }
    return { json: {} };
  });
  const client = new PaperForgeClient({ baseUrl: 'https://pf.example', token: 'secret', fetchImpl: fn });
  const file = new File(['摘要\n本文研究县域电商。'], '论文.txt', { type: 'text/plain' });

  const docx = await client.preflightReportDocx(file);
  assert.equal(await docx.blob.text(), 'PREFLIGHT-DOCX');
  assert.equal(docx.filename, 'paperforge-preflight-report.docx');
  assert.ok(calls[0].body instanceof FormData && calls[0].body.get('format') === 'docx');
  assert.equal(calls[0].headers.Authorization, undefined);

  const report = await client.formatReferences('[1] 张三. 测试. 2024.');
  assert.equal(report.stats.total, 2);
  assert.equal(calls[1].headers.Authorization, undefined);
  assert.deepEqual(JSON.parse(calls[1].body), { text: '[1] 张三. 测试. 2024.', format: 'json' });

  const refDocx = await client.formatReferences('[1] 张三. 测试. 2024.', { format: 'docx' });
  assert.equal(await refDocx.blob.text(), 'REF-DOCX');
  assert.equal(refDocx.filename, 'paperforge-references.docx');

  const refMd = await client.formatReferences('[1] 张三. 测试. 2024.', { format: 'md' });
  assert.equal(await refMd.blob.text(), '# 参考文献清单');
  assert.equal(refMd.filename, 'paperforge-references.md');

  const fromFile = await client.referencesFromFile(file);
  assert.equal(fromFile.stats.total, 1);
  const upCall = calls[4];
  assert.ok(upCall.body instanceof FormData && upCall.body.get('file') && upCall.body.get('format') === 'json');
});
