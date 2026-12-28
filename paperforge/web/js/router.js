// 哈希路由（无需服务端参与；/privacy 路径直接进入隐私说明）
export function parseLocation() {
  let raw = (location.hash || '').replace(/^#/, '');
  // 直接打开 /privacy 路径（无 hash 或仅 #/）时进入隐私说明；一旦用户点击站内 hash 链接，以 hash 路由为准。
  if ((!raw || raw === '/') && (location.pathname === '/privacy' || location.pathname === '/privacy/')) {
    return { name: 'privacy', sub: '', rest: [], params: {}, query: new URLSearchParams(), path: '/privacy' };
  }
  if (!raw || raw === '/') raw = '/home';
  const qIndex = raw.indexOf('?');
  const path = qIndex >= 0 ? raw.slice(0, qIndex) : raw;
  const query = new URLSearchParams(qIndex >= 0 ? raw.slice(qIndex + 1) : '');
  const clean = path.replace(/\/+$/, '') || '/home';
  const seg = clean.split('/').filter(Boolean);
  return { name: seg[0] || 'home', sub: seg[1] || '', rest: seg.slice(2), params: {}, query, path: clean };
}

export function navigate(path, { replace = false } = {}) {
  const target = path.startsWith('#') ? path : `#${path.startsWith('/') ? path : `/${path}`}`;
  if (replace) {
    location.replace(target);
  } else if (location.hash === target) {
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  } else {
    location.hash = target;
  }
}

export function navigateLogin(next = '') {
  const current = next || (location.pathname === '/privacy' ? '/home' : (location.hash.replace(/^#/, '') || '/home'));
  try { sessionStorage.setItem('pf_login_next', current); } catch { /* ignore */ }
  navigate(`/login?next=${encodeURIComponent(current)}`);
}

export function consumeLoginNext() {
  try {
    const raw = sessionStorage.getItem('pf_login_next');
    sessionStorage.removeItem('pf_login_next');
    return raw || '';
  } catch { return ''; }
}

export function onRouteChange(handler) {
  window.addEventListener('hashchange', handler);
  window.addEventListener('popstate', handler);
  return () => { window.removeEventListener('hashchange', handler); window.removeEventListener('popstate', handler); };
}