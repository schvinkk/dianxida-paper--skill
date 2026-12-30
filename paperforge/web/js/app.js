import { parseLocation, onRouteChange, navigate, navigateLogin } from './router.js';
import { loadPublicData, loadMe, isLoggedIn, getState, logout } from './store.js';
import { esc } from './ui.js';
import { renderLogin } from './pages/login.js';
import { renderHome } from './pages/home.js';
import { renderPreflight } from './pages/preflight.js';
import { renderRefs } from './pages/refs.js';
import { renderPay } from './pages/pay.js';
import { renderReport } from './pages/report.js';
import { renderRecords } from './pages/records.js';
import { renderLibraries } from './pages/libraries.js';
import { renderLibrary } from './pages/library.js';
import { renderRewrite } from './pages/rewrite.js';
import { renderFormat } from './pages/format.js';
import { renderPrivacy } from './pages/privacy.js';
import { renderAdmin } from './pages/admin.js';

const AUTH_ROUTES = new Set(['records', 'libraries', 'library', 'rewrite', 'format', 'admin', 'pay', 'report']);
const app = document.getElementById('app');
let renderSeq = 0;
let started = false;

function cleanupPage() {
  try { window.__pfPageCleanup?.(); } catch { /* ignore */ }
  window.__pfPageCleanup = null;
}

function fatalHtml(err) {
  return `<div class="boot-screen">
    <div class="boot-mark" style="background:linear-gradient(135deg,#e5484d,#b42318)">!</div>
    <h2 style="margin:12px 0 6px;font-size:20px">页面加载出现异常</h2>
    <p style="max-width:520px;color:#5b6b8c;font-size:13px;line-height:1.7">${esc(err?.message || String(err))}</p>
    <div class="row-wrap mt-12" style="justify-content:center">
      <button class="btn btn-primary" id="fatal-reload">重新加载</button>
      <a class="btn btn-ghost" href="#/home">返回首页</a>
    </div>
  </div>`;
}

async function renderRoute() {
  const seq = ++renderSeq;
  cleanupPage();
  const loc = parseLocation();
  const name = loc.name || 'home';
  const sub = loc.sub ? decodeURIComponent(loc.sub) : '';
  const rest = (loc.rest || []).map((s) => decodeURIComponent(s));

  // 每次路由切换同步公共数据（价格 / 隐私 / 健康状态）与登录态（无效 token 自动清理）
  await loadPublicData();
  // 刷新页面后内存里的 state.user 为空，必须凭 token 重新拉取用户，否则受保护路由会被误判未登录
  await loadMe(true);
  if (seq !== renderSeq) return;

  if (AUTH_ROUTES.has(name) && !isLoggedIn()) {
    navigateLogin(loc.path + (location.hash.includes('?') ? `?${location.hash.split('?')[1]}` : ''));
    return;
  }

  switch (name) {
    case 'login': return renderLogin(app);
    case 'home': return renderHome(app);
    case 'preflight': return renderPreflight(app);
    case 'refs': return renderRefs(app);
    case 'pay': {
      if (!sub) { navigate('/records', { replace: true }); return; }
      return renderPay(app, sub);
    }
    case 'report': {
      if (!sub) { navigate('/records', { replace: true }); return; }
      return renderReport(app, sub);
    }
    case 'records': return renderRecords(app);
    case 'libraries': return renderLibraries(app);
    case 'library': {
      if (!sub) { navigate('/libraries', { replace: true }); return; }
      return renderLibrary(app, sub, loc.query.get('tab') || '');
    }
    case 'rewrite': return renderRewrite(app);
    case 'format': return renderFormat(app);
    case 'privacy': return renderPrivacy(app);
    case 'admin': return renderAdmin(app);
    default: {
      // 未知路由：显示 404 并提供返回入口，而不是静默空白
      document.title = '页面不存在 · PaperForge 论文工坊';
      app.innerHTML = `<div class="boot-screen">
        <div class="boot-mark">404</div>
        <h2 style="margin:12px 0 6px;font-size:20px">页面不存在</h2>
        <p style="max-width:460px;color:#5b6b8c;font-size:13px">链接可能已失效或输入有误。你可以返回检测工作台继续使用。</p>
        <div class="row-wrap mt-12" style="justify-content:center">
          <a class="btn btn-primary" href="#/home">返回检测工作台</a>
          <a class="btn btn-ghost" href="#/privacy">查看隐私说明</a>
        </div>
      </div>`;
      return undefined;
    }
  }
}

function safeRenderRoute() {
  renderRoute().catch((err) => {
    console.error('[PaperForge] 页面渲染失败:', err);
    cleanupPage();
    app.innerHTML = fatalHtml(err);
    const btn = document.getElementById('fatal-reload');
    if (btn) btn.addEventListener('click', () => renderRoute().catch(() => { location.reload(); }));
  });
}

window.addEventListener('pf:unauthorized', () => {
  logout();
  const name = parseLocation().name;
  if (AUTH_ROUTES.has(name)) {
    navigateLogin();
  } else {
    safeRenderRoute();
  }
});

if (!started) {
  started = true;
  onRouteChange(safeRenderRoute);
  safeRenderRoute();
}

// 暴露只读调试入口（不暴露任何密钥）
window.__paperforge = {
  getState,
  rerender: safeRenderRoute,
};