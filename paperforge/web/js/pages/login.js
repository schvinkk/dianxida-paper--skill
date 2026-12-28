import { icon } from '../icons.js';
import { login, register, isLoggedIn } from '../store.js';
import { consumeLoginNext, navigate, parseLocation } from '../router.js';
import { esc, toast } from '../ui.js';

export async function renderLogin(app) {
  if (isLoggedIn()) {
    const next = consumeLoginNext() || '/home';
    navigate(next, { replace: true });
    return;
  }
  const route = parseLocation();
  const nextFromQuery = route.query.get('next') || '';
  if (nextFromQuery) {
    try { sessionStorage.setItem('pf_login_next', nextFromQuery); } catch { /* ignore */ }
  }
  let mode = route.query.get('mode') === 'register' ? 'register' : 'login';

  const render = () => {
    document.title = `${mode === 'login' ? '登录' : '注册'} · PaperForge 论文工坊`;
    app.innerHTML = `<div class="auth-page">
      <aside class="auth-aside">
        <a class="brand" href="#/home" style="color:#fff">
          <span class="brand-mark">PF</span>
          <span class="brand-text"><strong>PaperForge</strong><span style="color:#93a5d7">论文工坊</span></span>
        </a>
        <div>
          <h1>论文合规与效率，<br>一次做对。</h1>
          <p>从学校规则排版到四维查重预检、自建库纵横互查、AIGC 预检与辅助改写，覆盖毕业论文交付前的每一个关键环节。</p>
          <div class="auth-points">
            <div class="auth-point">${icon('shield')}原文件与检测文本仅内存解析，不落盘存储</div>
            <div class="auth-point">${icon('layers')}PaperPass 公共库 · 公开学术源 · 自建库 · AIGC 四维预检</div>
            <div class="auth-point">${icon('layout')}内置滇西应用技术大学等学校排版规则，可上传要求文档自动解析</div>
            <div class="auth-point">${icon('library')}班级自建库纵横互查，支持套餐次数与失败自动退款</div>
          </div>
        </div>
        <div class="small" style="color:#8fa4d8;position:relative;z-index:1">学术诚信工具 · 检测结果仅供写作自检，不替代学校官方结论</div>
      </aside>
      <main class="auth-main">
        <div class="auth-card">
          <a class="auth-back" href="#/home">${icon('arrowLeft')}返回工作台</a>
          <h2>${mode === 'login' ? '欢迎回来' : '创建 PaperForge 账号'}</h2>
          <p class="sub">${mode === 'login' ? '登录后管理检测记录、自建库与排版任务' : '注册后即可上传论文获取检测报价与报告'}</p>
          <form id="auth-form" class="stack" novalidate>
            <div id="auth-error" class="form-error hidden"></div>
            ${mode === 'register' ? `<div class="field">
              <label for="auth-name">昵称</label>
              <input class="input" id="auth-name" name="name" autocomplete="nickname" placeholder="例如：张同学" maxlength="60">
            </div>` : ''}
            <div class="field">
              <label for="auth-email">邮箱</label>
              <input class="input" id="auth-email" name="email" type="email" autocomplete="email" placeholder="name@example.com" required>
            </div>
            <div class="field">
              <label for="auth-password">密码</label>
              <input class="input" id="auth-password" name="password" type="password" autocomplete="${mode === 'login' ? 'current-password' : 'new-password'}" placeholder="${mode === 'login' ? '请输入密码' : '至少 8 位，包含字母与数字'}" required>
              ${mode === 'register' ? '<span class="help">至少 8 位，建议同时包含大小写字母、数字与符号</span>' : ''}
            </div>
            ${mode === 'register' ? `<div class="field">
              <label for="auth-password2">确认密码</label>
              <input class="input" id="auth-password2" type="password" autocomplete="new-password" placeholder="再次输入密码" required>
            </div>` : ''}
            <button class="btn btn-primary btn-lg btn-block" id="auth-submit" type="submit">${icon(mode === 'login' ? 'arrowRight' : 'check')}${mode === 'login' ? '登录' : '注册并进入'}</button>
          </form>
          <div class="auth-switch">
            ${mode === 'login' ? '还没有账号？' : '已有账号？'}
            <button id="auth-switch-btn" type="button">${mode === 'login' ? '立即注册' : '去登录'}</button>
          </div>
          <p class="tiny mt-16" style="text-align:center;line-height:1.7">登录即表示你已阅读并同意 <a href="#/privacy">隐私与数据处理说明</a><br>检测工具不承诺降重、降 AIGC 率或通过任何官方审核</p>
        </div>
      </main>
    </div>`;

    const form = app.querySelector('#auth-form');
    const errBox = app.querySelector('#auth-error');
    const showErr = (msg) => { errBox.textContent = msg; errBox.classList.remove('hidden'); };
    app.querySelector('#auth-switch-btn')?.addEventListener('click', () => {
      mode = mode === 'login' ? 'register' : 'login';
      render();
    });
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      errBox.classList.add('hidden');
      const email = app.querySelector('#auth-email').value.trim();
      const password = app.querySelector('#auth-password').value;
      const name = app.querySelector('#auth-name')?.value.trim() || '';
      const pw2 = app.querySelector('#auth-password2')?.value;
      if (!email || !password) return showErr('请填写邮箱和密码');
      if (mode === 'register') {
        if (password.length < 8) return showErr('密码至少需要 8 位');
        if (password !== pw2) return showErr('两次输入的密码不一致');
      }
      const btn = app.querySelector('#auth-submit');
      btn.disabled = true;
      const orig = btn.innerHTML;
      btn.innerHTML = '<span class="spinner"></span>请稍候…';
      try {
        if (mode === 'login') await login(email, password);
        else await register({ email, password, name });
        toast(mode === 'login' ? '登录成功' : '注册成功，欢迎使用 PaperForge', 'success');
        const next = consumeLoginNext() || '/home';
        navigate(next.startsWith('/') ? next : '/home', { replace: true });
      } catch (err) {
        showErr(err.message || '操作失败，请稍后重试');
        btn.disabled = false;
        btn.innerHTML = orig;
      }
    });
  };
  render();
}