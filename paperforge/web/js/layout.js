import { icon } from './icons.js';
import { getState, isAdmin, isLoggedIn, logout } from './store.js';
import { navigate, navigateLogin } from './router.js';
import { esc, toast } from './ui.js';

const NAV = [
  { group: '工作台', items: [
    { key: 'home', label: '检测工作台', href: '#/home', icon: 'home' },
    { key: 'records', label: '我的记录', href: '#/records', icon: 'fileCheck' },
  ]},
  { group: '学术工具', items: [
    { key: 'libraries', label: '自建库互查', href: '#/libraries', icon: 'library' },
    { key: 'rewrite', label: '辅助改写', href: '#/rewrite', icon: 'edit' },
    { key: 'format', label: '学校规则排版', href: '#/format', icon: 'layout' },
  ]},
  { group: '平台', items: [
    { key: 'admin', label: '管理后台', href: '#/admin', icon: 'settings', adminOnly: true },
  ]},
  { group: '帮助与合规', items: [
    { key: 'privacy', label: '隐私与数据处理', href: '#/privacy', icon: 'shield' },
  ]},
];

export function sidebarHtml(active) {
  const state = getState();
  const groups = NAV.map((g) => {
    const items = g.items.filter((it) => !it.adminOnly || isAdmin());
    if (!items.length) return '';
    return `<div class="nav-group">
      <div class="nav-label">${esc(g.group)}</div>
      ${items.map((it) => `<a class="nav-item ${active === it.key || (active === 'library' && it.key === 'libraries') || (active === 'report' && it.key === 'records') || (active === 'pay' && it.key === 'records') ? 'active' : ''}" href="${it.href}">
        ${icon(it.icon)}<span>${esc(it.label)}</span>${it.key === 'admin' ? '<span class="nav-badge">Admin</span>' : ''}
      </a>`).join('')}
    </div>`;
  }).join('');
  return `<a class="brand" href="#/home">
      <span class="brand-mark">PF</span>
      <span class="brand-text"><strong>PaperForge</strong><span>论文工坊</span></span>
    </a>
    ${groups}
    <div class="sidebar-footer">
      <div class="side-trust">${icon('shield')}原始上传文件仅内存解析，不落盘</div>
      <div>v${esc(state.health?.version || '1.1.0')} · ${state.paymentGateway === 'mock' ? '演示支付模式' : '正式支付已接入'}</div>
      <a href="/api/docs" target="_blank" rel="noopener">OpenAPI 接口文档 ↗</a>
    </div>`;
}

export function mountShell(app, { active = 'home', title = '', subtitle = '', showFooter = true } = {}) {
  const state = getState();
  const user = state.user;
  app.innerHTML = `<div class="shell" id="shell">
    <aside class="sidebar" id="sidebar">${sidebarHtml(active)}</aside>
    <div class="nav-mask" id="nav-mask"></div>
    <div class="main-wrap">
      <header class="topbar">
        <button class="menu-btn" id="menu-btn" aria-label="打开导航">${icon('menu')}</button>
        <div class="topbar-title"><span>${esc(title || 'PaperForge 论文工坊')}</span>${subtitle ? `<span class="crumb">/ ${esc(subtitle)}</span>` : ''}</div>
        <div class="topbar-spacer"></div>
        <div class="topbar-actions">
          <a class="btn btn-ghost btn-sm hide-sm" href="#/privacy">${icon('shield')}隐私承诺</a>
          ${user ? `<button class="user-chip" id="user-chip" aria-label="账号菜单">
              <span class="avatar">${esc((user.name || user.email || 'U').slice(0, 1).toUpperCase())}</span>
              <span style="text-align:left;display:flex;flex-direction:column;line-height:1.25"><span class="u-name">${esc(user.name || user.email)}</span><span class="u-role">${isAdmin() ? '平台管理员' : '已登录'}</span></span>
            </button>` : `<button class="btn btn-primary btn-sm" id="login-btn">${icon('lock')}登录 / 注册</button>`}
        </div>
      </header>
      <main class="content" id="main-content"></main>
    </div>
  </div>`;

  const shell = app.querySelector('#shell');
  const openNav = (open) => shell.classList.toggle('nav-open', open);
  app.querySelector('#menu-btn')?.addEventListener('click', () => openNav(true));
  app.querySelector('#nav-mask')?.addEventListener('click', () => openNav(false));
  app.querySelectorAll('.sidebar a').forEach((a) => a.addEventListener('click', () => openNav(false)));
  app.querySelector('#login-btn')?.addEventListener('click', () => navigateLogin());

  const chip = app.querySelector('#user-chip');
  if (chip && user) {
    chip.addEventListener('click', () => {
      const body = document.createElement('div');
      body.innerHTML = `<div class="kv-list">
        <div class="kv-row"><span class="k">姓名</span><span class="v">${esc(user.name || '—')}</span></div>
        <div class="kv-row"><span class="k">邮箱</span><span class="v">${esc(user.email)}</span></div>
        <div class="kv-row"><span class="k">角色</span><span class="v">${isAdmin() ? '平台管理员' : '普通用户'}</span></div>
        <div class="kv-row"><span class="k">支付网关</span><span class="v">${state.paymentGateway === 'mock' ? '演示支付（Mock）' : esc(state.paymentGateway)}</span></div>
      </div>`;
      import('./ui.js').then(({ openModal }) => {
        openModal({
          title: '账号',
          html: body.innerHTML,
          actions: [
            { label: '我的记录', cls: 'btn-ghost', onClick: () => navigate('/records') },
            isAdmin() ? { label: '管理后台', cls: 'btn-soft', onClick: () => navigate('/admin') } : null,
            { label: '退出登录', cls: 'btn-danger-soft', onClick: () => { logout(); toast('已退出登录', 'success'); navigate('/home'); } },
          ].filter(Boolean),
        });
      });
    });
  }

  return app.querySelector('#main-content');
}

export function requireAuthOrRedirect() {
  if (!isLoggedIn()) {
    navigateLogin();
    return false;
  }
  return true;
}