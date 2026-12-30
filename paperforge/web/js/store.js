import { api, getToken, setToken } from './api.js';

const state = {
  ready: false,
  user: null,
  permissions: { admin: false },
  paymentGateway: 'mock',
  mockPaymentEnabled: false,
  pricing: null,
  privacy: null,
  health: null,
  profiles: null,
};

export function getState() {
  return state;
}

export function isLoggedIn() {
  return Boolean(state.user && getToken());
}

export function isAdmin() {
  return Boolean(state.permissions?.admin);
}

export function emitAuth() {
  window.dispatchEvent(new CustomEvent('pf:auth'));
}

export async function loadPublicData() {
  const [pricing, privacy, health] = await Promise.allSettled([
    api.get('/api/pricing', { auth: false }),
    api.get('/api/privacy', { auth: false }),
    api.get('/api/health', { auth: false }),
  ]);
  if (pricing.status === 'fulfilled') state.pricing = pricing.value;
  if (privacy.status === 'fulfilled') state.privacy = privacy.value;
  if (health.status === 'fulfilled') state.health = health.value;
}

export async function refreshPrivacy() {
  try { state.privacy = await api.get('/api/privacy', { auth: false }); } catch { /* ignore */ }
}

export async function loadMe(force = false) {
  if (!getToken()) {
    state.user = null;
    state.permissions = { admin: false };
    return null;
  }
  if (state.user && !force) return state.user;
  try {
    const me = await api.get('/api/auth/me');
    state.user = me.user;
    state.permissions = me.permissions || { admin: me.user?.role === 'admin' };
    state.paymentGateway = me.paymentGateway || 'mock';
    state.mockPaymentEnabled = Boolean(me.mockPaymentEnabled);
    return state.user;
  } catch {
    setToken('');
    state.user = null;
    state.permissions = { admin: false };
    return null;
  }
}

export async function login(email, password) {
  const res = await api.post('/api/auth/login', { email, password }, { auth: false });
  setToken(res.token);
  state.user = res.user;
  state.permissions = { admin: res.user?.role === 'admin' };
  await loadMe(true);
  emitAuth();
  return res.user;
}

export async function register({ email, password, name }) {
  const res = await api.post('/api/auth/register', { email, password, name }, { auth: false });
  setToken(res.token);
  state.user = res.user;
  state.permissions = { admin: res.user?.role === 'admin' };
  await loadMe(true);
  emitAuth();
  return res.user;
}

export function logout() {
  setToken('');
  state.user = null;
  state.permissions = { admin: false };
  emitAuth();
}

export async function loadProfiles(force = false) {
  if (state.profiles && !force) return state.profiles;
  state.profiles = await api.get('/api/format/profiles');
  return state.profiles;
}

export function paperpassProcessor() {
  const list = state.privacy?.dataProcessors || [];
  return list.find((p) => (p.key || p.name || '').toLowerCase().includes('paperpass')) || null;
}

export function paperpassIsMock() {
  const p = paperpassProcessor();
  if (!p) return state.paymentGateway === 'mock';
  return p.mode === 'mock' || String(p.modeLabel || '').includes('演示');
}