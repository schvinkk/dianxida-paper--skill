import { icon } from './icons.js';

export function esc(v) {
  if (v === null || v === undefined) return '';
  return String(v)
    .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&#39;');
}

export function fmtMoney(cents) {
  const v = Number(cents || 0) / 100;
  return `¥${v.toFixed(2)}`;
}

export function fmtYuan(cents) {
  return (Number(cents || 0) / 100).toFixed(2);
}

export function fmtDate(value, withTime = true) {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return esc(value);
  const p = (n) => String(n).padStart(2, '0');
  const base = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
  return withTime ? `${base} ${p(d.getHours())}:${p(d.getMinutes())}` : base;
}

export function fmtBytes(n) {
  const v = Number(n || 0);
  if (v < 1024) return `${v} B`;
  if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
  return `${(v / 1024 / 1024).toFixed(2)} MB`;
}

export function fmtPercent(v, digits = 1) {
  if (v === null || v === undefined || Number.isNaN(Number(v))) return '—';
  return `${Number(v).toFixed(digits)}%`;
}

export function levelClass(level) {
  if (level === 'high') return 'high';
  if (level === 'medium') return 'mid';
  return 'low';
}

export function riskColor(level) {
  return level === 'high' ? 'var(--danger)' : level === 'medium' ? '#e19916' : 'var(--ok)';
}

export const CHECK_LABELS = {
  paperpass: 'PaperPass 公共库',
  academic: '公开学术源预检',
  private: '自建库互查',
  aigc: 'AIGC 预检',
};

export const CHECK_SHORT = {
  paperpass: 'PaperPass',
  academic: '公开学术源',
  private: '自建库',
  aigc: 'AIGC',
};

const TASK_STATUS = {
  pending_payment: ['待支付', 'badge-warn'],
  queued: ['排队中', 'badge-info'],
  running: ['检测中', 'badge-info'],
  completed: ['已完成', 'badge-ok'],
  failed: ['失败', 'badge-danger'],
  expired: ['已过期', 'badge-muted'],
  cancelled: ['已取消', 'badge-muted'],
};

export function taskStatusBadge(status) {
  const [label, cls] = TASK_STATUS[status] || [status || '未知', 'badge-muted'];
  return `<span class="badge ${cls}"><span class="bdot"></span>${esc(label)}</span>`;
}

const ORDER_STATUS = {
  pending: ['待支付', 'badge-warn'],
  paid: ['已支付', 'badge-ok'],
  partially_refunded: ['部分退款', 'badge-teal'],
  refunded: ['已退款', 'badge-violet'],
  cancelled: ['已取消', 'badge-muted'],
  failed: ['失败', 'badge-danger'],
};

export function orderStatusBadge(status) {
  const [label, cls] = ORDER_STATUS[status] || [status || '未知', 'badge-muted'];
  return `<span class="badge ${cls}"><span class="bdot"></span>${esc(label)}</span>`;
}

export const PURPOSE_LABELS = {
  check: '论文检测',
  library_batch: '自建库批量互查',
  rewrite: '辅助改写',
  class_package: '班级套餐',
};

export function purposeLabel(p) {
  return PURPOSE_LABELS[p] || p || '订单';
}

export function reportStatusText(payload) {
  const map = {
    unpaid: '待支付',
    pending_payment: '待支付',
    queued: '排队中',
    running: '检测中',
    completed: '已完成',
    failed: '检测失败',
    expired: '临时文本已过期',
    unavailable: '记录不可用',
  };
  return map[payload?.reportStatus] || payload?.reportStatus || '未知';
}

/** 安全高亮：先转义再插入 <mark> */
export function highlightExcerpt(text, start, end) {
  const raw = String(text || '');
  const s = Math.max(0, Math.min(Number(start || 0), raw.length));
  const e = Math.max(s, Math.min(Number(end || raw.length || 0), raw.length));
  return `${esc(raw.slice(0, s))}<mark>${esc(raw.slice(s, e))}</mark>${esc(raw.slice(e))}`;
}

export function toast(message, type = 'info', timeout = 3600) {
  const root = document.getElementById('toast-root');
  if (!root) return;
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  const ic = type === 'success' ? 'check' : type === 'error' ? 'alert' : type === 'warn' ? 'alert' : 'info';
  el.innerHTML = `${icon(ic)}<div>${esc(message)}</div>`;
  root.appendChild(el);
  setTimeout(() => {
    el.style.transition = 'opacity .2s, transform .2s';
    el.style.opacity = '0';
    el.style.transform = 'translateY(6px)';
    setTimeout(() => el.remove(), 220);
  }, timeout);
  return el;
}

let activeModalCleanup = null;

export function closeModal() {
  const cleanup = activeModalCleanup;
  activeModalCleanup = null;
  if (cleanup) {
    try { cleanup(); } catch (err) { console.error('[PaperForge] modal cleanup failed:', err); }
  }
  const root = document.getElementById('modal-root');
  if (root) root.innerHTML = '';
  document.body.style.overflow = '';
}

/**
 * openModal({ title, html, wide, actions:[{label,cls,onClick(close, ctx),close=true}], onMount, onDismiss })
 * onClick 第一个参数为 close() 函数；返回 false 或 close:false 时保持弹窗打开。
 */
export function openModal({ title = '', html = '', wide = false, actions = [], onMount = null, onDismiss = null, dismissible = true }) {
  closeModal();
  const root = document.getElementById('modal-root');
  if (!root) return null;
  root.innerHTML = `
    <div class="modal-mask" data-mask="1">
      <div class="modal ${wide ? 'wide' : ''}" role="dialog" aria-modal="true">
        <div class="modal-head">
          <h3>${esc(title)}</h3>
          <button class="icon-btn" data-modal-close aria-label="关闭">${icon('x')}</button>
        </div>
        <div class="modal-body">${html}</div>
        ${actions.length ? `<div class="modal-foot">${actions.map((a, i) => `<button class="btn ${a.cls || 'btn-ghost'}" data-modal-action="${i}">${a.icon ? icon(a.icon) : ''}${esc(a.label)}</button>`).join('')}</div>` : ''}
      </div>
    </div>`;
  document.body.style.overflow = 'hidden';
  const mask = root.querySelector('.modal-mask');
  const modalEl = root.querySelector('.modal');
  let closed = false;
  const dismiss = () => {
    if (closed) return;
    closed = true;
    closeModal();
    if (onDismiss) {
      try { onDismiss(); } catch (err) { console.error('[PaperForge] modal onDismiss failed:', err); }
    }
  };
  const close = () => { if (!closed) { closed = true; closeModal(); } };
  const onKey = (e) => { if (e.key === 'Escape' && dismissible) dismiss(); };
  document.addEventListener('keydown', onKey);
  activeModalCleanup = () => { document.removeEventListener('keydown', onKey); };
  root.querySelectorAll('[data-modal-close]').forEach((b) => b.addEventListener('click', dismiss));
  if (dismissible) {
    mask.addEventListener('click', (e) => { if (e.target === mask) dismiss(); });
  }
  actions.forEach((a, i) => {
    const btn = root.querySelector(`[data-modal-action="${i}"]`);
    if (!btn) return;
    btn.addEventListener('click', async () => {
      if (btn.dataset.busy === '1') return;
      btn.dataset.busy = '1';
      btn.disabled = true;
      let keep;
      try {
        if (a.onClick) keep = await a.onClick(close, { modal: modalEl, button: btn });
      } catch (err) {
        console.error('[PaperForge] modal action failed:', err);
        toast(err?.message || '操作失败，请重试', 'error');
        keep = false;
      } finally {
        btn.disabled = false;
        delete btn.dataset.busy;
      }
      if (keep === false || a.close === false) return;
      if (a.close !== false) close();
    });
  });
  if (onMount) onMount(modalEl);
  return modalEl;
}

/**
 * confirmDialog({ title, message, confirmLabel | confirmText, danger }) -> Promise<boolean>
 * 支持取消按钮、右上角关闭、点击遮罩与 Esc：统一 resolve(false)。
 */
export function confirmDialog({ title = '请确认', message = '', confirmLabel = '确认', confirmText = '', danger = false } = {}) {
  const label = confirmText || confirmLabel;
  return new Promise((resolve) => {
    let done = false;
    const finish = (v) => {
      if (done) return;
      done = true;
      closeModal();
      resolve(v);
    };
    openModal({
      title,
      html: `<p class="muted" style="line-height:1.75;white-space:pre-wrap">${esc(message)}</p>`,
      dismissible: true,
      actions: [
        { label: '取消', cls: 'btn-ghost', onClick: (close) => { finish(false); close(); return false; } },
        { label, cls: danger ? 'btn-danger' : 'btn-primary', onClick: (close) => { finish(true); close(); return false; } },
      ],
      onDismiss: () => finish(false),
    });
  });
}

export async function copyText(text, okMsg = '已复制') {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text; ta.style.position = 'fixed'; ta.style.opacity = '0';
      document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove();
    }
    toast(okMsg, 'success', 1800);
    return true;
  } catch {
    toast('复制失败，请手动选择复制', 'warn');
    return false;
  }
}

export function emptyState(iconOrOpts, title = '暂无内容', desc = '', actionHtml = '') {
  // 兼容两种调用方式：emptyState('标题','说明','按钮HTML') 或 emptyState({ iconName, title, desc, actionHtml })
  const opts = (iconOrOpts && typeof iconOrOpts === 'object')
    ? iconOrOpts
    : { iconName: 'inbox', title: iconOrOpts || title, desc: title, actionHtml: desc };
  const { iconName = 'inbox' } = opts;
  const t = opts.title ?? title;
  const d = opts.desc ?? desc;
  const a = opts.actionHtml ?? actionHtml;
  return `<div class="empty">
    <div class="em-icon">${icon(iconName)}</div>
    <h3>${esc(t)}</h3>
    ${d ? `<p class="small">${esc(d)}</p>` : ''}
    ${a ? `<div class="mt-12">${a}</div>` : ''}
  </div>`;
}

export function loadingBox(text = '加载中…') {
  return `<div class="loading-box"><span class="spinner dark lg"></span><div>${esc(text)}</div></div>`;
}

export function errorBox(message, retryId = '') {
  return `<div class="card card-pad"><div class="empty">
    <div class="em-icon" style="background:var(--danger-soft);color:var(--danger)">${icon('alert')}</div>
    <h3>加载失败</h3>
    <p class="small">${esc(message || '请稍后重试')}</p>
    ${retryId ? `<div class="mt-12"><button class="btn btn-ghost btn-sm" id="${retryId}">${icon('refresh')}重新加载</button></div>` : ''}
  </div></div>`;
}

export function footerHtml() {
  return `<footer class="site-footer">
    <div>© ${new Date().getFullYear()} PaperForge 论文工坊 · 学术合规与论文效率基础设施</div>
    <div class="row" style="gap:14px;flex-wrap:wrap">
      <a href="#/privacy">隐私与数据处理说明</a>
      <a href="/api/docs" target="_blank" rel="noopener">API 文档</a>
      <a href="#/home">回到工作台</a>
    </div>
  </footer>`;
}

export function fileIconSvg() {
  return icon('fileText');
}

export function scoreRing(value, label, color) {
  const pct = Math.max(0, Math.min(100, Number(value || 0)));
  return `<div class="score-ring" style="--pct:${pct};--ring-color:${color || 'var(--primary)'}"><div class="inner"><strong>${pct.toFixed(1)}</strong><span>${esc(label)}</span></div></div>`;
}

export function debounce(fn, ms = 250) {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
}

export function queryParams() {
  const hash = location.hash || '';
  const qIndex = hash.indexOf('?');
  const search = qIndex >= 0 ? hash.slice(qIndex + 1) : '';
  return new URLSearchParams(search);
}