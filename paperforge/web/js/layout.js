import { icon } from './icons.js';
import { getState, isAdmin, isLoggedIn, logout } from './store.js';
import { navigate, navigateLogin } from './router.js';
import { esc, toast } from './ui.js';

const NAV = [
  { group: '工作台', items: [
    { key: 'preflight', label: '论文体检', href: '#/preflight', icon: 'clipboardCheck', badge: '免费' },
    { key: 'home', label: '检测工作台', href: '#/home', icon: 'home' },
    { key: 'records', label: '我的记录', href: '#/records', icon: 'fileCheck' },
  ]},
  { group: '写作与格式', items: [
    { key: 'refs', label: '参考文献工坊', href: '#/refs', icon: 'quote', badge: '免费' },
    { key: 'format', label: '学校规则排版', href: '#/format', icon: 'layout' },
    { key: 'rewrite', label: '辅助改写', href: '#/rewrite', icon: 'edit' },
    { key: 'libraries', label: '自建库互查', href: '#/libraries', icon: 'library' },
  ]},
  { group: '平台', items: [
    { key: 'admin', label: '管理后台', href: '#/admin', icon: 'settings', adminOnly: true },
  ]},
  { group: '帮助与合规', items: [
    { key: 'privacy', label: '隐私与数据处理', href: '#/privacy', icon: 'shield' },
  ]},
];

function isActive(active, key) {
  return active === key
    || (active === 'library' && key === 'libraries')
    || (active === 'report' && key === 'records')
    || (active === 'pay' && key === 'records');
}

export function sidebarHtml(active) {
  const state = getState();
  const groups = NAV.map((g) => {
    const items = g.items.filter((it) => !it.adminOnly || isAdmin());
    if (!items.length) return '';
    return `<div class="nav-group">
      <div class="nav-label">${esc(g.group)}</div>
      ${items.map((it) => `<a class="nav-item ${isActive(active, it.key) ? 'active' : ''}" href="${it.href}">
        ${icon(it.icon)}<span>${esc(it.label)}</span>${it.badge ? `<span class="nav-badge nav-badge-free">${esc(it.badge)}</span>` : it.key === 'admin' ? '<span class="nav-badge">Admin</span>' : ''}
      </a>`).join('')}
    </div>`;
  }).join('');
  return `<a class="brand" href="#/home">
      <span class="brand-mark">PF</span>
      <span class="brand-text"><strong>PaperForge</strong><span>论文工坊</span></span>
    </a>
    <a class="side-cta" href="#/home">${icon('upload')}新建一次检测</a>
    ${groups}
    <div class="sidebar-footer">
      <div class="side-trust-card">${icon('shield')}<div><b style="color:var(--ink-2)">原文不落盘</b><br>上传文件仅内存解析，不接知网，检测失败自动退款。</div></div>
      <div class="sidebar-meta"><span>v${esc(state.health?.version || '2.0.0')}</span><span>${state.paymentGateway === 'mock' ? '演示支付模式' : '正式支付已接入'}</span></div>
      <a href="/api/docs" target="_blank" rel="noopener">OpenAPI 接口文档 ↗</a>
    </div>`;
}

export function mountShell(app, { active = 'home', title = '', subtitle = '', showFooter = true } = {}) {
  const state = getState();
  const user = state.user;
  const mobileActive = (key) => isActive(active, key) ? 'active' : '';
  app.innerHTML = `<div class="shell" id="shell">
    <aside class="sidebar" id="sidebar">${sidebarHtml(active)}</aside>
    <div class="nav-mask" id="nav-mask"></div>
    <div class="main-wrap">
      <header class="topbar">
        <button class="menu-btn" id="menu-btn" aria-label="打开导航">${icon('menu')}</button>
        <div class="topbar-title"><span>${esc(title || 'PaperForge 论文工坊')}</span>${subtitle ? `<span class="crumb">/ ${esc(subtitle)}</span>` : ''}</div>
        <div class="topbar-spacer"></div>
        <div class="topbar-actions">
          <span class="topbar-date hide-sm">${icon('shield')}仅做提交前自查</span>
          ${user ? `<button class="user-chip" id="user-chip" aria-label="账号菜单">
              <span class="avatar">${esc((user.name || user.email || 'U').slice(0, 1).toUpperCase())}</span>
              <span style="text-align:left;display:flex;flex-direction:column;line-height:1.25"><span class="u-name">${esc(user.name || user.email)}</span><span class="u-role">${isAdmin() ? '平台管理员' : '已登录'}</span></span>
            </button>` : `<button class="btn btn-primary btn-sm" id="login-btn">${icon('lock')}登录 / 注册</button>`}
        </div>
      </header>
      <main class="content" id="main-content"></main>
    </div>
    <nav class="mobile-tabbar" aria-label="快捷导航">
      <a class="${mobileActive('preflight')}" href="#/preflight">${icon('clipboardCheck')}<span>体检</span></a>
      <a class="${mobileActive('home')}" href="#/home">${icon('home')}<span>检测</span></a>
      <a class="${mobileActive('format')}" href="#/format">${icon('layout')}<span>排版</span></a>
      <a class="${mobileActive('refs')}" href="#/refs">${icon('quote')}<span>文献</span></a>
      <a class="${mobileActive('rewrite')}" href="#/rewrite">${icon('edit')}<span>改写</span></a>
      <a class="${mobileActive('records')}" href="#/records">${icon('fileCheck')}<span>记录</span></a>
    </nav>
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