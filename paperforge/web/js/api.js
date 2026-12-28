// PaperForge API 客户端
const TOKEN_KEY = 'pf_token';

export function getToken() {
  try { return localStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; }
}
export function setToken(token) {
  try { token ? localStorage.setItem(TOKEN_KEY, token) : localStorage.removeItem(TOKEN_KEY); } catch { /* ignore */ }
}

export class ApiError extends Error {
  constructor(message, status = 0, code = '', payload = null) {
    super(message || '请求失败');
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.payload = payload || {};
  }
}

function buildQuery(params) {
  if (!params) return '';
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '') q.set(k, String(v));
  });
  const s = q.toString();
  return s ? `?${s}` : '';
}

function parseErrorPayload(data, fallback) {
  if (data && typeof data === 'object') {
    let detail = data.detail;
    if (Array.isArray(detail)) {
      return { message: detail.map((e) => e.msg || JSON.stringify(e)).join('；'), code: data.code || 'validation_error', payload: data };
    }
    if (typeof detail === 'string' && detail) return { message: detail, code: data.code || '', payload: data };
    if (data.message) return { message: String(data.message), code: data.code || '', payload: data };
  }
  return { message: fallback || '请求失败', code: '', payload: data || {} };
}

async function rawRequest(method, path, opts = {}) {
  const { json, formData, body, headers = {}, signal, auth = true, raw = false } = opts;
  const h = { ...headers };
  if (auth) {
    const token = getToken();
    if (token) h.Authorization = `Bearer ${token}`;
  }
  let payload;
  if (json !== undefined) {
    h['Content-Type'] = 'application/json';
    payload = JSON.stringify(json);
  } else if (formData !== undefined) {
    payload = formData;
  } else if (body !== undefined) {
    payload = body;
  }
  let resp;
  try {
    resp = await fetch(path, { method, headers: h, body: payload, signal });
  } catch (err) {
    if (err?.name === 'AbortError') throw err;
    throw new ApiError('网络连接失败，请检查服务是否正常运行', 0, 'network_error');
  }
  if (!resp.ok) {
    let data = null;
    const text = await resp.text().catch(() => '');
    try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
    const parsed = parseErrorPayload(data, `请求失败（HTTP ${resp.status}）`);
    const err = new ApiError(parsed.message, resp.status, parsed.code, parsed.payload);
    if (resp.status === 401 && auth && getToken()) {
      setToken('');
      window.dispatchEvent(new CustomEvent('pf:unauthorized', { detail: err }));
    }
    throw err;
  }
  if (raw) return resp;
  if (resp.status === 204) return null;
  const ct = resp.headers.get('content-type') || '';
  if (ct.includes('application/json')) return resp.json();
  return resp.text();
}

export const api = {
  get: (path, opts) => rawRequest('GET', path, opts),
  post: (path, json, opts = {}) => rawRequest('POST', path, { ...opts, json }),
  put: (path, json, opts = {}) => rawRequest('PUT', path, { ...opts, json }),
  patch: (path, json, opts = {}) => rawRequest('PATCH', path, { ...opts, json }),
  del: (path, opts = {}) => rawRequest('DELETE', path, opts),
  postForm: (path, formData, opts = {}) => rawRequest('POST', path, { ...opts, formData }),
  raw: rawRequest,
  query: buildQuery,
};

export async function apiDownload(path, fallbackName = 'download') {
  const resp = await rawRequest('GET', path, { raw: true });
  const blob = await resp.blob();
  const cd = resp.headers.get('content-disposition') || '';
  let name = fallbackName;
  const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
  if (star) {
    try { name = decodeURIComponent(star[1]); } catch { /* keep fallback */ }
  } else {
    const plain = cd.match(/filename="?([^";]+)"?/i);
    if (plain) name = plain[1];
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2500);
  return { blob, name, headers: resp.headers };
}

export async function apiDownloadPostForm(path, formData, fallbackName = 'download') {
  const resp = await rawRequest('POST', path, { raw: true, formData });
  const blob = await resp.blob();
  const cd = resp.headers.get('content-disposition') || '';
  let name = fallbackName;
  const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
  if (star) { try { name = decodeURIComponent(star[1]); } catch { /* ignore */ } }
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url; a.download = name;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2500);
  return { blob, name, headers: resp.headers };
}