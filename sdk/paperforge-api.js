/*!
 * PaperForge 论文工坊 JavaScript SDK v1.3.0
 * 支持浏览器（window.PaperForge.PaperForgeClient）与 Node.js（require('./paperforge-api.js')）。
 * 零依赖，基于原生 fetch / FormData / Blob。
 */
(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.PaperForge = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const VERSION = '2.0.0';

  class PaperForgeError extends Error {
    constructor(message, { status = 0, code = '', detail = '', payload = null, url = '' } = {}) {
      super(message || '请求失败');
      this.name = 'PaperForgeError';
      this.status = status;
      this.code = code;
      this.detail = detail;
      this.payload = payload;
      this.url = url;
    }
  }

  function isFormLike(value) {
    return typeof FormData !== 'undefined' && value instanceof FormData;
  }

  function appendForm(form, data) {
    if (!data) return form;
    Object.keys(data).forEach((key) => {
      const value = data[key];
      if (value === undefined || value === null) return;
      if (Array.isArray(value)) {
        value.forEach((item) => appendForm(form, { [key]: item }));
        return;
      }
      if (typeof Blob !== 'undefined' && value instanceof Blob) {
        if (value.name) form.append(key, value, value.name);
        else form.append(key, value);
        return;
      }
      if (typeof value === 'boolean') form.append(key, value ? 'true' : 'false');
      else if (typeof value === 'object') form.append(key, JSON.stringify(value));
      else form.append(key, String(value));
    });
    return form;
  }

  function buildQuery(query) {
    if (!query) return '';
    const params = [];
    Object.keys(query).forEach((key) => {
      const value = query[key];
      if (value === undefined || value === null || value === '') return;
      if (Array.isArray(value)) value.forEach((v) => params.push([key, String(v)]));
      else params.push([key, String(value)]);
    });
    if (!params.length) return '';
    const usp = new URLSearchParams();
    params.forEach(([k, v]) => usp.append(k, v));
    return '?' + usp.toString();
  }

  function filenameFromDisposition(header, fallback) {
    if (!header) return fallback;
    const star = /filename\*=UTF-8''([^;]+)/i.exec(header);
    if (star) {
      try { return decodeURIComponent(star[1]); } catch (e) { /* ignore */ }
    }
    const plain = /filename="?([^";]+)"?/i.exec(header);
    return plain ? plain[1] : fallback;
  }

  class PaperForgeClient {
    /**
     * @param {object} options
     * @param {string} [options.baseUrl] 例如 https://paper.example.com 或 http://127.0.0.1:8000
     * @param {string} [options.token] 登录后获得的 Bearer Token
     * @param {Function} [options.fetchImpl] 自定义 fetch（测试/Node 代理）
     * @param {object} [options.headers] 额外请求头
     */
    constructor({ baseUrl = '', token = '', fetchImpl = null, headers = {} } = {}) {
      this.baseUrl = String(baseUrl || '').replace(/\/+$/, '');
      this.token = token || '';
      this.fetchImpl = fetchImpl || (typeof fetch !== 'undefined' ? fetch.bind(typeof globalThis !== 'undefined' ? globalThis : window) : null);
      this.extraHeaders = Object.assign({}, headers);
      if (!this.fetchImpl) throw new Error('当前环境没有 fetch，请通过 fetchImpl 注入');
    }

    setToken(token) { this.token = token || ''; return this; }
    getToken() { return this.token; }
    isLoggedIn() { return Boolean(this.token); }

    _url(path, query) {
      const p = String(path || '');
      const full = /^https?:\/\//i.test(p) ? p : this.baseUrl + (p.startsWith('/') ? p : '/' + p);
      return full + buildQuery(query);
    }

    async request(method, path, options = {}) {
      const {
        query = null,
        json = undefined,
        form = undefined,
        auth = true,
        headers: perHeaders = {},
        raw = false,
        fallbackFilename = 'download.bin',
      } = options;
      const headers = Object.assign({ Accept: raw ? '*/*' : 'application/json' }, this.extraHeaders, perHeaders);
      if (auth && this.token) headers.Authorization = 'Bearer ' + this.token;
      let body;
      if (json !== undefined) {
        headers['Content-Type'] = 'application/json';
        body = JSON.stringify(json);
      } else if (form !== undefined) {
        if (isFormLike(form)) body = form;
        else body = appendForm(new FormData(), form);
        delete headers['Content-Type'];
        delete headers['content-type'];
      }
      const url = this._url(path, query);
      let resp;
      try {
        resp = await this.fetchImpl(url, { method: String(method || 'GET').toUpperCase(), headers, body });
      } catch (err) {
        throw new PaperForgeError('网络请求失败：' + (err && err.message ? err.message : '无法连接服务'), { status: 0, code: 'network_error', url });
      }
      if (raw) {
        if (!resp.ok) {
          let payload = null;
          try { payload = await resp.json(); } catch (e) { /* ignore */ }
          throw new PaperForgeError((payload && (payload.detail || payload.message)) || ('请求失败（HTTP ' + resp.status + '）'), {
            status: resp.status, code: (payload && payload.code) || '', detail: (payload && payload.detail) || '', payload, url,
          });
        }
        const blob = await resp.blob();
        const disp = resp.headers && resp.headers.get ? resp.headers.get('content-disposition') : '';
        return {
          blob,
          filename: filenameFromDisposition(disp, fallbackFilename),
          contentType: (resp.headers && resp.headers.get && resp.headers.get('content-type')) || '',
          headers: resp.headers,
          status: resp.status,
        };
      }
      let payload = null;
      const text = await resp.text();
      if (text) {
        try { payload = JSON.parse(text); } catch (e) { payload = text; }
      }
      if (!resp.ok) {
        let detail = '';
        let code = '';
        if (payload && typeof payload === 'object') {
          detail = payload.detail || payload.message || payload.error || '';
          if (Array.isArray(detail)) detail = detail.map((d) => (d && d.msg) || String(d)).join('；');
          code = payload.code || '';
        } else if (typeof payload === 'string') {
          detail = payload;
        }
        throw new PaperForgeError(detail || ('请求失败（HTTP ' + resp.status + '）'), { status: resp.status, code, detail, payload, url });
      }
      return payload;
    }

    get(path, query = null, opts = {}) { return this.request('GET', path, Object.assign({ query }, opts)); }
    post(path, json = {}, opts = {}) { return this.request('POST', path, Object.assign({ json }, opts)); }
    put(path, json = {}, opts = {}) { return this.request('PUT', path, Object.assign({ json }, opts)); }
    patch(path, json = {}, opts = {}) { return this.request('PATCH', path, Object.assign({ json }, opts)); }
    del(path, opts = {}) { return this.request('DELETE', path, opts); }

    // ---------------- 公共与认证 ----------------
    health() { return this.request('GET', '/api/health', { auth: false }); }
    privacyPolicy() { return this.request('GET', '/api/privacy', { auth: false }); }
    pricing() { return this.request('GET', '/api/pricing', { auth: false }); }

    async register({ email, password, name = '' }) {
      const res = await this.request('POST', '/api/auth/register', { auth: false, json: { email, password, name } });
      if (res && res.token) this.token = res.token;
      return res;
    }

    async login({ email, password }) {
      const res = await this.request('POST', '/api/auth/login', { auth: false, json: { email, password } });
      if (res && res.token) this.token = res.token;
      return res;
    }

    logout() { this.token = ''; }
    me() { return this.get('/api/auth/me'); }

    // ---------------- 查重检测 ----------------
    /**
     * 上传论文并创建检测任务。
     * @param {File|Blob} file 论文文件（.docx/.pdf/.txt/.md）
     * @param {object} [options]
     * @param {string[]} [options.checkTypes=['paperpass','academic','aigc']]
     * @param {number|string} [options.libraryId] 选择 private 时必填
     * @param {boolean} [options.addToLibrary=false] 主动勾选入库
     * @param {string} [options.fileName]
     */
    uploadCheck(file, { checkTypes = ['paperpass', 'academic', 'aigc'], libraryId = '', addToLibrary = false, fileName = '' } = {}) {
      const form = new FormData();
      if (fileName) form.append('file', file, fileName);
      else form.append('file', file, (file && file.name) || 'paper.docx');
      form.append('checkTypes', Array.isArray(checkTypes) ? checkTypes.join(',') : String(checkTypes || ''));
      if (libraryId !== '' && libraryId !== null && libraryId !== undefined) form.append('libraryId', String(libraryId));
      if (addToLibrary) form.append('addToLibrary', 'true');
      return this.request('POST', '/api/check/upload', { form });
    }

    /** 兼容别名：按检测项列表创建任务 */
    createCheck(file, options = {}) { return this.uploadCheck(file, options); }

    /**
     * 免费论文体检：结构与引用规范预检（公开接口，无需登录，仅内存解析不入库）。
     * @param {File|Blob} file 论文文件（.docx/.pdf/.txt/.md）
     * @param {object} [options]
     * @param {string} [options.fileName]
     * @returns {Promise<object>} 体检 JSON 报告（含 markdown 字段）
     */
    preflight(file, { fileName = '' } = {}) {
      const form = new FormData();
      if (fileName) form.append('file', file, fileName);
      else form.append('file', file, (file && file.name) || 'paper.docx');
      return this.request('POST', '/api/preflight/upload', { form, auth: false });
    }

    /** 免费论文体检：直接下载 Markdown 体检报告（Blob） */
    preflightReportMarkdown(file, { fileName = '' } = {}) {
      const form = new FormData();
      if (fileName) form.append('file', file, fileName);
      else form.append('file', file, (file && file.name) || 'paper.docx');
      form.append('format', 'md');
      return this.request('POST', '/api/preflight/upload', { form, auth: false, raw: true, fallbackFilename: 'paperforge-preflight.md' });
    }

    /** 免费论文体检：下载可编辑的 Word (.docx) 体检报告（公开接口，Blob） */
    preflightReportDocx(file, { fileName = '' } = {}) {
      const form = new FormData();
      if (fileName) form.append('file', file, fileName);
      else form.append('file', file, (file && file.name) || 'paper.docx');
      form.append('format', 'docx');
      return this.request('POST', '/api/preflight/upload', { form, auth: false, raw: true, fallbackFilename: 'paperforge-preflight-report.docx' });
    }

    /**
     * 参考文献工坊：粘贴文献文本，输出 GB/T 7714 常见规范化结果（公开接口，仅内存）。
     * @param {string} text 参考文献文本（每行一条，或带 [n] 编号）
     * @param {object} [options]
     * @param {'json'|'md'|'docx'} [options.format='json'] json 返回结构化结果；md/docx 返回 BinaryResponse
     */
    formatReferences(text, { format = 'json' } = {}) {
      const fmt = String(format || 'json').toLowerCase();
      const raw = fmt !== 'json';
      const fallback = fmt === 'docx' ? 'paperforge-references.docx' : fmt === 'md' ? 'paperforge-references.md' : 'paperforge-references.txt';
      return this.request('POST', '/api/tools/references', {
        json: { text, format: fmt }, auth: false, raw, fallbackFilename: fallback,
      });
    }

    /**
     * 参考文献工坊：上传论文或文献文件，自动抽取“参考文献”章节并整理（公开接口，仅内存）。
     * @param {File|Blob} file
     * @param {object} [options]
     * @param {'json'|'md'|'docx'} [options.format='json']
     * @param {string} [options.fileName]
     */
    referencesFromFile(file, { format = 'json', fileName = '' } = {}) {
      const fmt = String(format || 'json').toLowerCase();
      const form = new FormData();
      if (fileName) form.append('file', file, fileName);
      else form.append('file', file, (file && file.name) || 'paper.docx');
      form.append('format', fmt);
      const raw = fmt !== 'json';
      const fallback = fmt === 'docx' ? 'paperforge-references.docx' : fmt === 'md' ? 'paperforge-references.md' : 'paperforge-references.txt';
      return this.request('POST', '/api/tools/references/upload', {
        form, auth: false, raw, fallbackFilename: fallback,
      });
    }

    payCheckOrder(taskId, payMethod) {
      const body = payMethod ? { payMethod } : {};
      return this.post(`/api/check/${encodeURIComponent(taskId)}/pay`, body);
    }

    getReport(taskId) { return this.get(`/api/check/${encodeURIComponent(taskId)}/report`); }

    async downloadReport(taskId, format = 'html') {
      const ext = String(format || 'html').toLowerCase();
      const fallback = `paperforge-report-${String(taskId).slice(0, 8)}.${ext}`;
      return this.request('GET', `/api/check/${encodeURIComponent(taskId)}/report/download`, { query: { format: ext }, raw: true, fallbackFilename: fallback });
    }

    deleteTask(taskId) { return this.del(`/api/check/${encodeURIComponent(taskId)}`); }

    listTasks({ limit = 50, status = '' } = {}) { return this.get('/api/tasks', { limit, status }); }
    listOrders({ limit = 50 } = {}) { return this.get('/api/orders', { limit }); }
    getOrder(orderNo) { return this.get(`/api/orders/${encodeURIComponent(orderNo)}`); }
    payOrder(orderNo, payMethod) {
      const body = payMethod ? { payMethod } : {};
      return this.post(`/api/orders/${encodeURIComponent(orderNo)}/pay`, body);
    }
    mockPay(orderNo) { return this.post(`/api/orders/${encodeURIComponent(orderNo)}/mock-pay`, {}); }

    /**
     * 轮询等待检测报告完成。
     * @returns {Promise<object>} getReport 的最终载荷
     */
    async waitForReport(taskId, { intervalMs = 1500, timeoutMs = 180000, onProgress = null } = {}) {
      const start = Date.now();
      for (;;) {
        const payload = await this.getReport(taskId);
        const status = payload && (payload.reportStatus || (payload.task && payload.task.status));
        if (onProgress) { try { onProgress(payload, status); } catch (e) { /* ignore */ } }
        if (status === 'completed' || status === 'failed' || status === 'expired' || status === 'cancelled') return payload;
        if (Date.now() - start > timeoutMs) throw new PaperForgeError('等待检测结果超时，请稍后在“我的记录”中查看', { code: 'timeout' });
        await new Promise((resolve) => setTimeout(resolve, intervalMs));
      }
    }

    // ---------------- 辅助改写 ----------------
    rewriteText({ text, mode = 'balanced', orderNo = '' }) {
      const payload = { text, mode };
      if (orderNo) payload.orderNo = orderNo;
      return this.post('/api/rewrite', payload);
    }

    async rewriteDocx(file, { mode = 'balanced', orderNo = '', fileName = '' } = {}) {
      const form = new FormData();
      form.append('file', file, fileName || (file && file.name) || 'paper.docx');
      form.append('mode', mode);
      if (orderNo) form.append('orderNo', orderNo);
      const res = await this.request('POST', '/api/rewrite/docx', { form, raw: true, fallbackFilename: 'paperforge-rewritten.docx' });
      const header = res.headers && res.headers.get ? res.headers.get('X-PaperForge-Rewrite-Report') : '';
      let report = null;
      if (header) {
        try { report = JSON.parse(decodeURIComponent(header)); } catch (e) { /* ignore */ }
      }
      res.report = report;
      return res;
    }

    // ---------------- 学校规则排版 ----------------
    listProfiles() { return this.get('/api/format/profiles'); }

    parseRequirement(file, fileName = '') {
      const form = new FormData();
      form.append('requirementFile', file, fileName || (file && file.name) || 'requirement.docx');
      return this.request('POST', '/api/format/profile/parse', { form });
    }

    /**
     * 论文排版：dryRun=true 返回预检报告 JSON；否则返回 Word Blob。
     * @param {File|Blob} file
     * @param {object} [options]
     */
    formatDocx(file, { profileId = 'generic', profile = null, metadata = null, options = null, dryRun = false, fileName = '' } = {}) {
      const form = new FormData();
      form.append('file', file, fileName || (file && file.name) || 'thesis.docx');
      if (profile) form.append('profileJson', JSON.stringify(profile));
      else if (profileId) form.append('profileId', String(profileId));
      if (metadata) form.append('metadata', JSON.stringify(metadata));
      if (options) form.append('options', JSON.stringify(options));
      if (dryRun) form.append('dryRun', 'true');
      const fallback = 'paperforge-' + String((file && file.name) || 'thesis.docx').replace(/\.docx$/i, '') + '-排版.docx';
      return this.request('POST', '/api/format', { form, raw: true, fallbackFilename: fallback });
    }

    formatDryRun(file, options = {}) {
      const form = new FormData();
      form.append('file', file, (file && file.name) || 'thesis.docx');
      if (options.profile) form.append('profileJson', JSON.stringify(options.profile));
      else form.append('profileId', String(options.profileId || 'generic'));
      if (options.metadata) form.append('metadata', JSON.stringify(options.metadata));
      if (options.options) form.append('options', JSON.stringify(options.options));
      form.append('dryRun', 'true');
      return this.request('POST', '/api/format', { form });
    }

    // ---------------- 自建库 ----------------
    listLibraries() { return this.get('/api/libraries'); }
    createLibrary({ name, description = '', scope = 'class' }) { return this.post('/api/libraries', { name, description, scope }); }
    getLibrary(libraryId) { return this.get(`/api/libraries/${encodeURIComponent(libraryId)}`); }
    updateLibrary(libraryId, patch) { return this.patch(`/api/libraries/${encodeURIComponent(libraryId)}`, patch); }
    deleteLibrary(libraryId) { return this.del(`/api/libraries/${encodeURIComponent(libraryId)}`); }

    importDocument(libraryId, file, fileName = '') {
      const form = new FormData();
      form.append('file', file, fileName || (file && file.name) || 'document.txt');
      return this.request('POST', `/api/library/${encodeURIComponent(libraryId)}/import`, { form });
    }

    deleteDocument(libraryId, documentId) {
      return this.del(`/api/library/${encodeURIComponent(libraryId)}/documents/${encodeURIComponent(documentId)}`);
    }

    listMembers(libraryId) { return this.get(`/api/library/${encodeURIComponent(libraryId)}/members`); }
    addMember(libraryId, { email, role = 'member' }) { return this.post(`/api/library/${encodeURIComponent(libraryId)}/members`, { email, role }); }
    removeMember(libraryId, memberUserId) {
      return this.del(`/api/library/${encodeURIComponent(libraryId)}/members/${encodeURIComponent(memberUserId)}`);
    }

    /**
     * 自建库批量互查。
     * @param {number|string} libraryId
     * @param {Array<File|Blob>} files
     * @param {{mode?: 'vertical'|'horizontal', addToLibrary?: boolean}} [options]
     */
    batchCheck(libraryId, files, { mode = 'horizontal', addToLibrary = false } = {}) {
      const form = new FormData();
      (files || []).forEach((file, idx) => {
        const name = (file && file.name) || `document-${idx + 1}.docx`;
        form.append('files', file, name);
      });
      form.append('mode', mode);
      form.append('libraryId', String(libraryId));
      if (addToLibrary) form.append('addToLibrary', 'true');
      return this.request('POST', '/api/library/check', { form });
    }

    buyPackage(libraryId) { return this.post(`/api/library/${encodeURIComponent(libraryId)}/package`, {}); }

    // ---------------- 投诉 / 反馈 ----------------
    createComplaint({ content, orderNo = '', contact = '' }) {
      const body = { content };
      if (orderNo) body.orderNo = orderNo;
      if (contact) body.contact = contact;
      return this.post('/api/complaints', body);
    }

    // ---------------- 管理后台 ----------------
    adminStats() { return this.get('/api/admin/stats'); }
    adminGetPricing() { return this.get('/api/admin/pricing'); }
    adminUpdatePricing(payload) { return this.put('/api/admin/pricing', payload); }
    adminListOrders(query = {}) { return this.get('/api/admin/orders', query); }
    adminRefundOrder(orderNo, { amountCents, reason = '' }) {
      const body = { reason };
      if (amountCents !== undefined && amountCents !== null) body.amountCents = amountCents;
      return this.post(`/api/admin/orders/${encodeURIComponent(orderNo)}/refund`, body);
    }
    adminListTasks(query = {}) { return this.get('/api/admin/tasks', query); }
    adminRetryTask(taskId) { return this.post(`/api/admin/tasks/${encodeURIComponent(taskId)}/retry`, {}); }
    adminListProfiles() { return this.get('/api/admin/profiles'); }

    /**
     * 新建学校排版规则（multipart/form-data）。
     * 可提供 profile（对象）或 requirementFile（学校要求 Word 文件）。
     */
    adminCreateProfile({ name, school = '', description = '', isPublic = false, profile = null, requirementFile = null }) {
      const form = new FormData();
      form.append('name', name || '');
      form.append('school', school || '');
      form.append('description', description || '');
      form.append('isPublic', isPublic ? 'true' : 'false');
      if (requirementFile) form.append('requirementFile', requirementFile, requirementFile.name || 'requirement.docx');
      else if (profile) form.append('profileJson', JSON.stringify(profile));
      return this.request('POST', '/api/admin/profiles', { form });
    }

    adminUpdateProfile(profileId, { name, school = '', description = '', isPublic = false, profile }) {
      return this.put(`/api/admin/profiles/${encodeURIComponent(profileId)}`, { name, school, description, isPublic: Boolean(isPublic), profile });
    }
    adminDeleteProfile(profileId) { return this.del(`/api/admin/profiles/${encodeURIComponent(profileId)}`); }
    adminGetUpstream() { return this.get('/api/admin/upstream'); }
    adminUpdateUpstream(payload) { return this.put('/api/admin/upstream', payload); }
    adminTestUpstream() { return this.post('/api/admin/upstream/test', {}); }
    adminGetPrivacy() { return this.get('/api/admin/privacy'); }
    adminUpdatePrivacy({ textTtlSeconds, reportRetentionDays, allowUserAddToLibrary }) {
      return this.put('/api/admin/privacy', { textTtlSeconds, reportRetentionDays, allowUserAddToLibrary });
    }
    adminPurgePrivacy() { return this.post('/api/admin/privacy/purge', {}); }
    adminListLibraries() { return this.get('/api/admin/libraries'); }
    adminListUsers(limit = 200) { return this.get('/api/admin/users', { limit }); }
    adminListComplaints(query = {}) { return this.get('/api/admin/complaints', query); }
    adminUpdateComplaint(complaintId, status = 'resolved') {
      return this.patch(`/api/admin/complaints/${encodeURIComponent(complaintId)}`, { status });
    }
    adminListAudit(limit = 150) { return this.get('/api/admin/audit', { limit }); }
  }

  function saveBlob(blob, filename) {
    if (typeof document === 'undefined' || typeof URL === 'undefined') throw new Error('saveBlob 仅适用于浏览器环境');
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename || 'download.bin';
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  return { VERSION, PaperForgeClient, PaperForgeError, appendForm, saveBlob };
});