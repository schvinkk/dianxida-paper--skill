import { icon } from '../icons.js';
import { api } from '../api.js';
import { getState, isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigateLogin } from '../router.js';
import { esc, fmtDate, toast, loadingBox, errorBox, footerHtml } from '../ui.js';

const PROCESSOR_MODE = { mock: '演示模式（不发送到外部）', http: '真实上游 API', epay: '在线网关', wechat: '微信支付 V3', alipay: '支付宝' };

export async function renderPrivacy(app) {
  document.title = '隐私与数据处理说明 · PaperForge 论文工坊';
  const main = mountShell(app, { active: 'privacy', title: '隐私与数据处理', subtitle: '透明披露 · 合规使用' });
  main.innerHTML = loadingBox('正在加载隐私说明…');
  let data = null;
  try {
    data = await api.get('/api/privacy', { auth: false });
  } catch (err) {
    // 若公共接口异常，回退使用 store 中已缓存的数据
    data = getState().privacy || null;
  }
  if (!data) {
    main.innerHTML = errorBox('隐私说明暂时无法加载，请稍后重试', 'privacy-retry');
    main.querySelector('#privacy-retry')?.addEventListener('click', () => renderPrivacy(app));
    return;
  }
  const state = getState();
  const processors = data.dataProcessors || [];
  const commitments = data.commitments || [];
  const rights = data.userRights || [];
  const ttl = data.textTtlSeconds ?? 300;
  const retention = data.reportRetentionDays ?? 180;

  main.innerHTML = `
    <section class="hero" style="padding:30px 34px">
      <div class="hero-grid" style="grid-template-columns:1.5fr .9fr;gap:24px">
        <div>
          <div class="hero-eyebrow"><span class="dot"></span>PaperForge 论文工坊 · 隐私与数据处理说明</div>
          <h1 style="font-size:26px">你的论文原文，<em>只做检测，不做留存</em></h1>
          <p class="lead" style="font-size:14px">我们按“最小必要”原则设计数据处理链路：免费论文体检与检测的原始文件都仅内存解析、不落盘，主站数据库不保存论文全文，临时文本自动过期清理，检测报告仅保存摘要与命中片段摘录。</p>
          <div class="hero-pills">
            <span class="hero-pill">${icon('shield')}原文不落盘</span>
            <span class="hero-pill">${icon('clock')}临时文本 TTL ${esc(ttl)} 秒</span>
            <span class="hero-pill">${icon('trash')}可随时删除记录</span>
            <span class="hero-pill">${icon('lock')}不接知网</span>
          </div>
        </div>
        <div class="hero-side">
          <h4>${icon('info')}生效信息</h4>
          <div class="hero-stat"><span>产品</span><strong>${esc(data.product || 'PaperForge 论文工坊')}</strong></div>
          <div class="hero-stat"><span>更新时间</span><strong>${esc(fmtDate(data.effectiveAt) || '—')}</strong></div>
          <div class="hero-stat"><span>临时文本 TTL</span><strong>${esc(ttl)} 秒</strong></div>
          <div class="hero-stat"><span>主动入库开关</span><strong>${data.allowUserAddToLibrary === false ? '已关闭' : '用户可自主勾选'}</strong></div>
          <div class="hero-stat"><span>报告保留</span><strong>${esc(retention)} 天</strong></div>
        </div>
      </div>
    </section>

    <div class="split">
      <div class="stack">
        <section class="card">
          <div class="card-head"><div><h3>${icon('shield')} 我们的核心承诺</h3><div class="hint">以下内容与平台实际配置同步披露</div></div></div>
          <div class="card-body">
            <ul class="privacy-list">${commitments.map((c, i) => `<li><span class="num">${i + 1}</span><div>${esc(c)}</div></li>`).join('')}</ul>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><div><h3>${icon('globe')} 数据委托处理与第三方披露</h3><div class="hint">检测功能可能需要将必要信息发送至以下处理方，我们不做与检测无关的用途</div></div></div>
          <div class="card-body">
            <div class="grid grid-2">
              ${processors.map((p) => {
                const policy = /^https?:\/\//i.test(p.policyUrl || '') ? p.policyUrl : '';
                const modeLabel = PROCESSOR_MODE[p.mode] || p.mode || '';
                const enabled = p.enabled !== false;
                return `<div class="processor-card">
                  <div class="between" style="align-items:flex-start">
                    <b>${esc(p.name)}</b>
                    <span class="tag ${enabled ? (p.mode === 'mock' ? 'tag-amber' : 'tag-blue') : 'tag-muted'}">${enabled ? esc(modeLabel || '已启用') : '未启用'}</span>
                  </div>
                  <p>${esc(p.purpose || '')}</p>
                  ${policy ? `<a class="small" href="${esc(policy)}" target="_blank" rel="noopener noreferrer">查看处理方规则 / 官网 ↗</a>` : ''}
                </div>`;
              }).join('')}
            </div>
            <div class="banner banner-gray mt-16">${icon('alert')}<div><b>关于 PaperPass 公共库：</b>平台不接入知网。PaperPass 属于第三方公共库检测服务，其实际留存与处理规则以其官方协议为准；当平台处于“演示模式”时，仅使用本地合成语料演示，不向外部发送任何文本。</div></div>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><div><h3>${icon('clock')} 数据存储与保留期限</h3></div></div>
          <div class="card-body">
            <div class="kv-list">
              <div class="kv-row"><span class="k">原始上传文件（Word / PDF / TXT）</span><span class="v"><b>仅在服务器内存解析，不写入磁盘</b></span></div>
              <div class="kv-row"><span class="k">免费论文体检文件（/preflight）</span><span class="v"><b>仅在服务器内存解析</b>；不建任务、不建订单、不写入任何数据库表</span></div>
              <div class="kv-row"><span class="k">待检测文本临时缓存</span><span class="v">进程内存 TTL 缓存，默认 <b>${esc(ttl)} 秒</b>；检测成功立即清除；服务重启即清空，未支付订单自动取消并退款（如有）</span></div>
              <div class="kv-row"><span class="k">主站数据库</span><span class="v">仅保存脱敏文件名、字数、指标摘要、命中片段摘录、订单与审计记录；<b>不保存论文原文与完整检测文本副本</b></span></div>
              <div class="kv-row"><span class="k">检测报告</span><span class="v">在“我的记录”中保留，默认报告保留期 ${esc(retention)} 天；用户可随时手动删除</span></div>
              <div class="kv-row"><span class="k">自建库文档</span><span class="v">默认<b>不入库</b>；仅用户主动上传或检查时主动勾选入库的文档才保存全文并用于库内互查，库成员均可申请移除</span></div>
              <div class="kv-row"><span class="k">运行日志</span><span class="v">脱敏处理，不记录论文正文与完整文件名（仅记录如“我的***.docx”的脱敏文件名）</span></div>
            </div>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><div><h3>${icon('check')} 你的权利</h3></div></div>
          <div class="card-body">
            <ul class="privacy-list rights">${rights.map((r, i) => `<li><span class="num">${i + 1}</span><div>${esc(r)}</div></li>`).join('')}</ul>
            <div class="row-wrap mt-16">
              <a class="btn btn-soft" href="#/records">${icon('fileCheck')}管理我的检测记录</a>
              <a class="btn btn-ghost" href="#/libraries">${icon('library')}管理我的自建库</a>
            </div>
          </div>
        </section>

        <section class="card">
          <div class="card-head"><div><h3>${icon('info')} 使用边界与免责声明</h3></div></div>
          <div class="card-body">
            <ul class="tips-list">
              <li>${icon('alert')}<span>本平台是论文写作自检与排版辅助工具，检测结果（包括 PaperPass 公共库代理、公开学术源预检、自建库互查、AIGC 预检）仅供提交前参考，<b>不构成学校或任何第三方的官方检测结论</b>。</span></li>
              <li>${icon('alert')}<span>平台<b>不接入知网</b>，不承诺“包过”、不承诺“保证降重”、不承诺“保证降低 AIGC 检测比例”。</span></li>
              <li>${icon('alert')}<span>辅助改写只优化表达，不改变事实与引用；请逐句核对数字、引用标注、专有名词与结论准确性，由使用者对最终文本负责。</span></li>
              <li>${icon('alert')}<span>请勿上传包含国家秘密、商业秘密或他人隐私且未获授权的材料；上传即表示你确认拥有合法处理权限。</span></li>
            </ul>
          </div>
        </section>

        <section class="card" id="complaint-card">
          <div class="card-head"><div><h3>${icon('bell')} 投诉与反馈</h3><div class="hint">${esc(data.complaintsContact || '站内“投诉与反馈”入口或管理员邮箱')}</div></div></div>
          <div class="card-body">
            ${isLoggedIn() ? `<form id="complaint-form" class="stack">
              <div class="field"><label for="complaint-order">关联订单号（可选）</label><input class="input" id="complaint-order" placeholder="如 PF2026..." maxlength="40"></div>
              <div class="field"><label for="complaint-content">问题描述或投诉内容</label><textarea class="textarea" id="complaint-content" maxlength="2000" placeholder="请描述遇到的问题、涉及页面或订单、期望处理方式（5–2000 字）" required></textarea></div>
              <div id="complaint-error" class="form-error hidden"></div>
              <div><button class="btn btn-primary" type="submit" id="complaint-submit">${icon('send')}提交反馈</button></div>
              <div class="tiny">提交后管理员会在后台“投诉与反馈”中看到并标记处理；涉及退款请同时说明订单号。</div>
            </form>` : `<div class="banner banner-info">${icon('lock')}<div style="flex:1">登录后可在本页直接提交投诉或反馈，并关联对应订单。</div><button class="btn btn-primary btn-sm" id="privacy-login">${icon('arrowRight')}去登录</button></div>`}
          </div>
        </section>
      </div>

      <aside class="stack">
        <section class="card card-pad">
          <h3 style="font-size:15px">${icon('layers')} 数据处理链路一览</h3>
          <div class="flow-mini mt-12">
            <div><span>1</span><b>上传论文</b><small>仅内存解析，不落盘</small></div>
            <div><span>2</span><b>临时缓存</b><small>TTL ${esc(ttl)} 秒，检测后即清</small></div>
            <div><span>3</span><b>检测/排版</b><small>必要时仅向已披露处理方发送必要信息</small></div>
            <div><span>4</span><b>生成报告</b><small>只保存摘要与命中片段</small></div>
            <div><span>5</span><b>用户删除</b><small>随时可删，不可恢复</small></div>
          </div>
        </section>
        <section class="card card-pad">
          <h3 style="font-size:15px">${icon('lock')} 安全措施</h3>
          <ul class="tips-list mt-8">
            <li>${icon('check')}<span>口令使用 PBKDF2 加盐哈希存储，登录接口限流保护。</span></li>
            <li>${icon('check')}<span>上游 Token 与支付密钥加密存储，后台仅展示掩码。</span></li>
            <li>${icon('check')}<span>支付回调强制验签、金额校验与幂等处理。</span></li>
            <li>${icon('check')}<span>关键管理操作写入审计日志，敏感字段脱敏。</span></li>
          </ul>
        </section>
        <section class="card card-pad">
          <h3 style="font-size:15px">相关入口</h3>
          <div class="stack mt-8" style="gap:8px">
            <a class="alert-row" href="/api/docs" target="_blank" rel="noopener" style="color:inherit">${icon('globe')}<div style="flex:1"><b style="font-size:13px">OpenAPI 接口文档</b></div>${icon('external')}</a>
            <a class="alert-row" href="#/records" style="color:inherit">${icon('fileCheck')}<div style="flex:1"><b style="font-size:13px">我的检测记录</b></div>${icon('chevronRight')}</a>
            <a class="alert-row" href="#/home" style="color:inherit">${icon('home')}<div style="flex:1"><b style="font-size:13px">返回检测工作台</b></div>${icon('chevronRight')}</a>
          </div>
          <div class="tiny mt-12">支付网关：${state.paymentGateway === 'mock' ? '演示支付模式（Mock）' : esc(state.paymentGateway || '—')} · 服务版本 ${esc(state.health?.version || '1.3.0')}</div>
        </section>
      </aside>
    </div>
    ${footerHtml()}
  `;

  main.querySelector('#privacy-login')?.addEventListener('click', () => navigateLogin('/privacy'));
  const form = main.querySelector('#complaint-form');
  form?.addEventListener('submit', async (e) => {
    e.preventDefault();
    const errEl = main.querySelector('#complaint-error');
    errEl.classList.add('hidden');
    const content = main.querySelector('#complaint-content').value.trim();
    const orderNo = main.querySelector('#complaint-order').value.trim();
    if (content.length < 5) { errEl.textContent = '请至少填写 5 个字符的问题描述'; errEl.classList.remove('hidden'); return; }
    const btn = main.querySelector('#complaint-submit');
    btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>提交中…';
    try {
      const body = { content };
      if (orderNo) body.orderNo = orderNo;
      await api.post('/api/complaints', body);
      main.querySelector('#complaint-content').value = '';
      main.querySelector('#complaint-order').value = '';
      toast('反馈已提交，管理员会尽快处理', 'success');
      btn.disabled = false; btn.innerHTML = orig;
    } catch (err) {
      errEl.textContent = err.message || '提交失败'; errEl.classList.remove('hidden');
      btn.disabled = false; btn.innerHTML = orig;
    }
  });
}