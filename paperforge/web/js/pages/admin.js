import { icon } from '../icons.js';
import { api } from '../api.js';
import { getState, isAdmin, isLoggedIn, loadPublicData } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin, parseLocation } from '../router.js';
import {
  esc, fmtMoney, fmtDate, fmtBytes, taskStatusBadge, orderStatusBadge, purposeLabel,
  toast, openModal, confirmDialog, loadingBox, errorBox, emptyState, footerHtml,
} from '../ui.js';

const TABS = [
  { key: 'overview', label: '运营总览', icon: 'chart' },
  { key: 'pricing', label: '价格与限价', icon: 'money' },
  { key: 'orders', label: '订单与退款', icon: 'creditCard' },
  { key: 'tasks', label: '检测任务', icon: 'layers' },
  { key: 'profiles', label: '排版规则', icon: 'layout' },
  { key: 'upstream', label: '上游配置', icon: 'globe' },
  { key: 'privacy', label: '隐私开关', icon: 'shield' },
  { key: 'support', label: '投诉与支持', icon: 'inbox' },
];
const VALID_TABS = TABS.map((t) => t.key);

const PRICING_FIELDS = [
  { key: 'paperpass_per_1000_cents', label: 'PaperPass 公共库', unit: '元 / 千字', hint: '售价不得低于上游限价；不足千字向上取整', step: '0.01' },
  { key: 'paperpass_floor_cents', label: 'PaperPass 上游成本限价', unit: '元 / 千字', hint: '默认 1.40 元/千字；售价低于此值将被阻止下单并触发后台提醒', step: '0.01' },
  { key: 'academic_per_1000_cents', label: '公开学术源预检', unit: '元 / 千字', hint: 'OpenAlex / Crossref / Semantic Scholar 题录与摘要比对', step: '0.01' },
  { key: 'private_per_item_cents', label: '自建库互查', unit: '元 / 篇', hint: '按篇计费，批量互查每篇 1 次；班级套餐次数优先抵扣', step: '0.01' },
  { key: 'aigc_per_1000_cents', label: 'AIGC 预检', unit: '元 / 千字', hint: '本地启发式 + 可选外部服务', step: '0.01' },
  { key: 'rewrite_per_1000_cents', label: '辅助改写', unit: '元 / 千字', hint: '按非空白字符数计费', step: '0.01' },
  { key: 'combo_discount_percent', label: '组合折扣', unit: '%', hint: '同时选择 3 项及以上检测时生效，最高 50%', step: '1', percent: true },
  { key: 'class_package_price_cents', label: '班级套餐价格', unit: '元 / 50 次互查', hint: '自建库班级套餐总价（含 50 次批量互查抵扣）', step: '0.01' },
];

function centsToYuanInput(v, percent) {
  if (percent) return String(Number(v ?? 0));
  return (Number(v ?? 0) / 100).toFixed(2);
}

function summaryLine(meta) {
  try { const s = JSON.stringify(meta ?? {}); return s.length > 90 ? `${s.slice(0, 90)}…` : s; } catch { return '—'; }
}

export async function renderAdmin(app) {
  document.title = '管理后台 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin('/admin'); return; }
  if (!isAdmin()) {
    const main = mountShell(app, { active: 'admin', title: '管理后台', subtitle: '需要管理员权限' });
    main.innerHTML = errorBox('当前账号没有管理员权限，仅平台管理员可访问后台。', null) + `<div class="mt-16" style="text-align:center"><a class="btn btn-primary" href="#/home">返回检测工作台</a></div>`;
    return;
  }
  const state = getState();
  const route = parseLocation();
  let tab = VALID_TABS.includes(route.sub) ? route.sub : 'overview';
  const main = mountShell(app, { active: 'admin', title: '管理后台', subtitle: '平台运营与合规配置' });
  let drawSeq = 0;

  const shellHtml = () => `
    <div class="between mb-16" style="align-items:flex-end;flex-wrap:wrap;gap:10px">
      <div>
        <div class="page-lead">运营、定价、上游、内容合规与用户支持统一管理入口。所有关键操作写入审计日志。</div>
        <div class="row-wrap mt-8" style="gap:6px">
          <span class="tag ${state.paymentGateway === 'mock' ? 'tag-amber' : 'tag-blue'}">支付网关：${esc(state.paymentGateway || '—')}</span>
          <span class="tag ${state.health?.database === 'ok' ? 'tag-teal' : 'tag-danger'}">数据库：${esc(state.health?.database || '—')}</span>
          <span class="tag tag-blue">版本 ${esc(state.health?.version || '1.0.0')}</span>
        </div>
      </div>
      <button class="btn btn-ghost btn-sm" id="adm-refresh">${icon('refresh')}刷新当前页</button>
    </div>
    <div class="tabs mb-16" id="adm-tabs" style="overflow-x:auto;flex-wrap:nowrap">
      ${TABS.map((t) => `<button class="tab ${tab === t.key ? 'active' : ''}" data-atab="${t.key}" style="white-space:nowrap">${icon(t.icon)}${esc(t.label)}</button>`).join('')}
    </div>
    <div id="adm-body">${loadingBox('正在加载…')}</div>
    ${footerHtml()}
  `;

  const switchTab = (next, { updateHash = true } = {}) => {
    if (!VALID_TABS.includes(next)) next = 'overview';
    tab = next;
    if (updateHash) { try { history.replaceState(null, '', `#/admin/${tab}`); } catch { /* ignore */ } }
    drawTabsOnly();
    loadTab();
  };

  const drawTabsOnly = () => {
    main.querySelectorAll('[data-atab]').forEach((b) => {
      b.classList.toggle('active', b.dataset.atab === tab);
    });
  };

  const bindTabs = () => {
    main.querySelectorAll('[data-atab]').forEach((b) => b.addEventListener('click', () => switchTab(b.dataset.atab)));
    main.querySelector('#adm-refresh')?.addEventListener('click', () => loadTab());
  };

  const loadTab = async () => {
    const seq = ++drawSeq;
    const body = main.querySelector('#adm-body');
    if (!body) return;
    body.innerHTML = loadingBox('正在加载…');
    const fn = { overview: renderOverview, pricing: renderPricing, orders: renderOrders, tasks: renderTasks, profiles: renderProfiles, upstream: renderUpstream, privacy: renderPrivacyTab, support: renderSupport }[tab];
    try {
      await fn(body, seq);
    } catch (err) {
      if (seq !== drawSeq) return;
      body.innerHTML = errorBox(err.message || '加载失败', 'adm-tab-retry');
      body.querySelector('#adm-tab-retry')?.addEventListener('click', () => loadTab());
    }
  };

  const guard = (seq) => seq === drawSeq;

  // ---------------- 总览 ----------------
  async function renderOverview(body, seq) {
    const stats = await api.get('/api/admin/stats');
    if (!guard(seq)) return;
    const alerts = stats.alerts || {};
    const orders = stats.orders || {};
    const tasks = stats.tasks || {};
    const privacy = stats.privacy || {};
    const taskBy = tasks.byStatus || {};
    const orderBy = orders.byStatus || {};
    const cards = [
      { label: '注册用户', value: stats.users ?? 0, sub: '全部账号', icon: 'users', cls: 'bg-blue' },
      { label: '检测任务', value: tasks.total ?? 0, sub: `进行中 ${(taskBy.queued || 0) + (taskBy.running || 0)} · 待支付 ${taskBy.pending_payment || 0}`, icon: 'layers', cls: 'bg-violet' },
      { label: '订单总数', value: orders.total ?? 0, sub: `待支付 ${orderBy.pending || 0} · 已支付 ${orderBy.paid || 0}`, icon: 'creditCard', cls: 'bg-teal' },
      { label: '净收入', value: fmtMoney(orders.netRevenueCents || 0), sub: `已收 ${fmtMoney(orders.grossPaidCents || 0)} · 已退 ${fmtMoney(orders.refundedCents || 0)}`, icon: 'money', cls: 'bg-green' },
      { label: '自建库 / 文档', value: `${stats.libraries?.count ?? 0} / ${stats.libraries?.documents ?? 0}`, sub: '自建库总数 / 入库文档', icon: 'library', cls: 'bg-violet' },
      { label: '未处理投诉', value: alerts.openComplaints ?? 0, sub: alerts.openComplaints ? '请到“投诉与支持”处理' : '暂无待处理', icon: 'bell', cls: 'bg-amber' },
    ];
    const alertItems = [];
    (alerts.priceFloorWarnings || []).forEach((w) => alertItems.push({ level: 'danger', text: w, icon: 'alert' }));
    if (alerts.paperpassMockMode) alertItems.push({ level: 'warn', text: 'PaperPass 上游当前为演示模式（Mock），检测报告不代表真实公共库结果；正式上线请在“上游配置”切换真实 API。', icon: 'globe' });
    if (alerts.paymentGateway === 'mock') alertItems.push({ level: 'warn', text: '支付网关当前为演示模式（Mock），点击支付不产生真实扣款；正式上线请配置微信支付 V3 / 支付宝 / 易支付。', icon: 'creditCard' });
    if ((alerts.openComplaints || 0) > 0) alertItems.push({ level: 'warn', text: `有 ${alerts.openComplaints} 条未处理投诉/反馈，请及时查看“投诉与支持”。`, icon: 'bell' });
    const recentComplaints = alerts.recentComplaints || [];
    body.innerHTML = `
      <div class="grid grid-3">${cards.map((c) => `<div class="stat-card">
        <div class="row" style="gap:10px"><div class="feature-icon ${c.cls}" style="margin:0;width:36px;height:36px">${icon(c.icon)}</div><div><div class="stat-label">${esc(c.label)}</div><div class="stat-value">${esc(c.value)}</div></div></div>
        <div class="stat-sub">${esc(c.sub)}</div>
      </div>`).join('')}</div>

      <div class="split mt-16">
        <div class="stack">
          <section class="card">
            <div class="card-head"><div><h3>${icon('bell')} 告警与提醒</h3><div class="hint">限价、上游模式、支付网关与投诉</div></div></div>
            <div class="card-body">
              ${alertItems.length ? `<div class="stack" style="gap:8px">${alertItems.map((a) => `<div class="alert-row ${a.level === 'danger' ? 'danger' : 'warn'}">${icon(a.icon)}<div style="flex:1">${esc(a.text)}</div></div>`).join('')}</div>` : `<div class="banner banner-success">${icon('check')}<div>当前没有限价或模式告警。</div></div>`}
              <div class="row-wrap mt-16">
                <button class="btn btn-soft btn-sm" data-goto="pricing">${icon('money')}检查价格</button>
                <button class="btn btn-soft btn-sm" data-goto="upstream">${icon('globe')}配置上游</button>
                <button class="btn btn-soft btn-sm" data-goto="support">${icon('inbox')}处理投诉</button>
              </div>
            </div>
          </section>
          <section class="card">
            <div class="card-head"><div><h3>${icon('layers')} 任务状态分布</h3></div></div>
            <div class="card-body">
              <div class="kv-list">
                ${Object.entries(taskBy).map(([k, v]) => `<div class="kv-row"><span class="k">${esc({ pending_payment: '待支付', queued: '排队中', running: '检测中', completed: '已完成', failed: '失败', expired: '已过期', cancelled: '已取消' }[k] || k)}</span><span class="v">${esc(v)}</span></div>`).join('') || '<div class="muted small">暂无任务数据</div>'}
              </div>
              <div class="subhead" style="margin-top:14px">订单状态分布</div>
              <div class="kv-list">
                ${Object.entries(orderBy).map(([k, v]) => `<div class="kv-row"><span class="k">${esc({ pending: '待支付', paid: '已支付', partially_refunded: '部分退款', refunded: '已退款', cancelled: '已取消', failed: '失败' }[k] || k)}</span><span class="v">${esc(v)}</span></div>`).join('') || '<div class="muted small">暂无订单数据</div>'}
              </div>
            </div>
          </section>
          <section class="card">
            <div class="card-head"><div><h3>${icon('bell')} 最近未处理投诉</h3></div><button class="btn btn-ghost btn-sm" data-goto="support">全部 →</button></div>
            <div class="card-body">
              ${recentComplaints.length ? `<div class="stack" style="gap:8px">${recentComplaints.map((c) => `<div class="alert-row">${icon('inbox')}<div style="flex:1;min-width:0"><div class="small" style="font-weight:600">${esc(c.contact || `用户 #${c.userId}`)}${c.orderNo ? ` · 订单 ${esc(c.orderNo)}` : ''} · ${fmtDate(c.createdAt)}</div><div class="small muted" style="margin-top:2px">${esc(c.content || '')}</div></div></div>`).join('')}</div>` : '<div class="muted small">暂无未处理投诉。</div>'}
            </div>
          </section>
        </div>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('shield')} 隐私与缓存状态</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">临时文本 TTL</span><span class="v">${esc(privacy.textTtlSeconds ?? '—')} 秒</span></div>
              <div class="kv-row"><span class="k">用户主动入库</span><span class="v">${privacy.allowUserAddToLibrary === false ? '已关闭' : '允许'}</span></div>
              <div class="kv-row"><span class="k">缓存活跃条目</span><span class="v">${esc(privacy.cache?.activeEntries ?? 0)}</span></div>
              <div class="kv-row"><span class="k">累计清理条目</span><span class="v">${esc(privacy.cache?.purgedTotal ?? 0)}</span></div>
            </div>
            <button class="btn btn-soft btn-sm mt-12" data-goto="privacy">${icon('settings')}隐私开关与清理</button>
          </section>
          <section class="card">
            <div class="card-head"><div><h3>${icon('list')} 最近审计日志</h3></div></div>
            <div class="card-body" style="padding:0">
              <div class="table-wrap"><table class="table">
                <thead><tr><th>操作</th><th>对象</th><th>时间</th></tr></thead>
                <tbody>${(stats.recentAudits || []).slice(0, 12).map((a) => `<tr><td><span class="tag tag-blue">${esc(a.action)}</span></td><td class="small muted">${esc(a.targetType || '—')} ${esc(a.targetId || '')}</td><td class="small muted">${fmtDate(a.createdAt)}</td></tr>`).join('') || '<tr><td colspan="3" class="muted small">暂无审计记录</td></tr>'}</tbody>
              </table></div>
            </div>
          </section>
          <section class="card card-pad">
            <h3 style="font-size:15px">快捷入口</h3>
            <div class="stack mt-8" style="gap:8px">
              <a class="alert-row" href="/api/docs" target="_blank" rel="noopener" style="color:inherit">${icon('globe')}<div style="flex:1"><b style="font-size:13px">OpenAPI 接口文档</b></div>${icon('external')}</a>
              <a class="alert-row" href="#/home" style="color:inherit">${icon('home')}<div style="flex:1"><b style="font-size:13px">返回检测工作台</b></div>${icon('chevronRight')}</a>
              <a class="alert-row" href="#/privacy" style="color:inherit">${icon('shield')}<div style="flex:1"><b style="font-size:13px">查看对外隐私承诺页</b></div>${icon('chevronRight')}</a>
            </div>
            <div class="tiny mt-12">统计生成时间：${fmtDate(stats.generatedAt)}</div>
          </section>
        </aside>
      </div>`;
    body.querySelectorAll('[data-goto]').forEach((b) => b.addEventListener('click', () => switchTab(b.dataset.goto)));
  }

  // ---------------- 价格 ----------------
  async function renderPricing(body, seq) {
    const p = await api.get('/api/admin/pricing');
    if (!guard(seq)) return;
    const floorOk = p.priceFloorSatisfied !== false;
    body.innerHTML = `
      <section class="card">
        <div class="card-head">
          <div><h3>定价与限价控制</h3><div class="hint">单位：人民币；保存后立即对新订单生效，已有订单按快照结算不受影响</div></div>
          <span class="badge ${floorOk ? 'badge-ok' : 'badge-danger'}"><span class="bdot"></span>${floorOk ? '限价校验通过' : 'PaperPass 售价低于限价'}</span>
        </div>
        <div class="card-body">
          <div id="adm-pricing-msg"></div>
          <div class="banner ${floorOk ? 'banner-gray' : 'banner-danger'} mb-16">${icon(floorOk ? 'shield' : 'alert')}<div><b>PaperPass 限价规则：</b>售价（${esc(p.display?.paperpassPer1000Yuan || '—')} 元/千字）不得低于上游成本限价（${esc(p.display?.paperpassFloorYuan || '—')} 元/千字）。前端与后端双重校验，低于限价时拒绝保存并阻止下单；后台总览会持续提醒。组合折扣最高 50%${p.combo_discount_percent >= 50 ? '，当前已接近/达到上限，请谨慎调整' : ''}。</div></div>
          <form id="adm-pricing-form">
            <div class="grid grid-2">
              ${PRICING_FIELDS.map((f) => `<div class="field">
                <label for="pr-f-${f.key}">${esc(f.label)} <span class="muted" style="font-weight:500">（${esc(f.unit)}）</span></label>
                <input class="input" id="pr-f-${f.key}" data-pf="${f.key}" data-percent="${f.percent ? '1' : ''}" type="number" min="0" step="${f.step}" value="${esc(centsToYuanInput(p[f.key], f.percent))}">
                <span class="help">${esc(f.hint || '')}</span>
              </div>`).join('')}
            </div>
            <div class="row-wrap mt-16">
              <button class="btn btn-primary btn-lg" type="submit" id="adm-pricing-save">${icon('check')}保存价格设置</button>
              <button class="btn btn-ghost" type="button" id="adm-pricing-reset">${icon('refresh')}重置为已保存值</button>
            </div>
            <div class="tiny mt-8">最近更新：${fmtDate(p.updatedAt) || '—'} · 操作人 ID：${esc(p.updatedBy ?? '—')}</div>
          </form>
        </div>
      </section>
      <section class="card mt-16">
        <div class="card-head"><div><h3>当前对外价目（元）</h3><div class="hint">与 /api/pricing 及工作台展示保持一致</div></div></div>
        <div class="card-body"><div class="kv-list">
          ${[['PaperPass 公共库', `${p.display?.paperpassPer1000Yuan} 元/千字`], ['公开学术源预检', `${p.display?.academicPer1000Yuan} 元/千字`], ['自建库互查', `${p.display?.privatePerItemYuan} 元/篇`], ['AIGC 预检', `${p.display?.aigcPer1000Yuan} 元/千字`], ['辅助改写', `${p.display?.rewritePer1000Yuan} 元/千字`], ['组合折扣', `${p.combo_discount_percent}%（3 项及以上）`], ['班级套餐', `${p.display?.classPackageYuan} 元 / 50 次互查`]].map(([k, v]) => `<div class="kv-row"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`).join('')}
        </div></div>
      </section>`;

    main.querySelector('#adm-pricing-reset')?.addEventListener('click', () => loadTab());
    main.querySelector('#adm-pricing-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = main.querySelector('#adm-pricing-msg');
      msg.innerHTML = '';
      const payload = {};
      let bad = '';
      PRICING_FIELDS.forEach((f) => {
        const raw = main.querySelector(`[data-pf="${f.key}"]`).value.trim();
        const num = Number(raw);
        if (raw === '' || Number.isNaN(num) || num < 0) { bad = `${f.label} 必须为非负数字`; return; }
        payload[f.key] = f.percent ? Math.round(num) : Math.round(num * 100);
      });
      if (bad) { msg.innerHTML = `<div class="form-error mb-12">${esc(bad)}</div>`; return; }
      const btn = main.querySelector('#adm-pricing-save');
      btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>保存中…';
      try {
        const updated = await api.put('/api/admin/pricing', payload);
        toast('价格已保存并立即生效', 'success');
        await loadPublicData().catch(() => {});
        if (!guard(seq)) return;
        await renderPricing(body, seq);
        main.querySelector('#adm-pricing-msg').innerHTML = `<div class="banner banner-success mb-16">${icon('check')}<div>价格已保存并立即生效（PaperPass 售价 ${esc(updated.display?.paperpassPer1000Yuan)} 元/千字，限价 ${esc(updated.display?.paperpassFloorYuan)} 元/千字）。</div></div>`;
      } catch (err) {
        msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>${esc(err.message || '保存失败')}</div></div>`;
        btn.disabled = false; btn.innerHTML = orig;
      }
    });
  }

  // ---------------- 订单 ----------------
  let orderStatus = '';
  let orderPurpose = '';
  async function renderOrders(body, seq) {
    const qs = api.query({ status: orderStatus, purpose: orderPurpose, limit: 200 });
    const res = await api.get(`/api/admin/orders${qs}`);
    if (!guard(seq)) return;
    const items = res.items || [];
    body.innerHTML = `
      <section class="card">
        <div class="card-head">
          <div><h3>订单管理（${items.length}）</h3><div class="hint">支持按状态/用途筛选、查看计费明细、发起全额或部分退款（退款调用对应支付网关并记审计）</div></div>
          <div class="row-wrap" style="gap:8px">
            <select class="select" id="adm-o-status" style="width:auto"><option value="">全部状态</option>${['pending', 'paid', 'partially_refunded', 'refunded', 'cancelled'].map((s) => `<option value="${s}" ${orderStatus === s ? 'selected' : ''}>${{ pending: '待支付', paid: '已支付', partially_refunded: '部分退款', refunded: '已退款', cancelled: '已取消' }[s]}</option>`).join('')}</select>
            <select class="select" id="adm-o-purpose" style="width:auto"><option value="">全部用途</option>${['check', 'library_batch', 'rewrite', 'class_package'].map((s) => `<option value="${s}" ${orderPurpose === s ? 'selected' : ''}>${purposeLabel(s)}</option>`).join('')}</select>
            <button class="btn btn-ghost btn-sm" id="adm-o-refresh">${icon('refresh')}刷新</button>
          </div>
        </div>
        <div class="card-body">
          ${items.length ? `<div class="table-wrap"><table class="table">
            <thead><tr><th>订单号</th><th>用户</th><th>用途 / 说明</th><th>金额</th><th>状态</th><th>网关</th><th>创建时间</th><th style="text-align:right">操作</th></tr></thead>
            <tbody>${items.map((o) => {
              const remaining = Math.max(0, (o.amountCents || 0) - (o.refundedCents || 0));
              const canRefund = remaining > 0 && ['paid', 'partially_refunded'].includes(o.status);
              return `<tr>
                <td><span class="mono small">${esc(o.orderNo)}</span></td>
                <td class="small">${esc(o.userEmail || '—')}<div class="cell-sub">${esc(o.userName || '')}</div></td>
                <td><div class="cell-title">${esc(o.purposeLabel || purposeLabel(o.purpose))}</div><div class="cell-sub">${esc(o.description || '—')}</div></td>
                <td><b>${fmtMoney(o.amountCents)}</b>${o.refundedCents ? `<div class="cell-sub" style="color:var(--ok)">已退 ${fmtMoney(o.refundedCents)}</div>` : ''}</td>
                <td>${orderStatusBadge(o.status)}</td>
                <td class="small muted">${esc(o.gateway || '—')}<div class="cell-sub">${esc(o.payMethod || '—')}</div></td>
                <td class="small muted">${fmtDate(o.createdAt)}</td>
                <td style="text-align:right"><div class="row-actions">
                  <button class="btn btn-ghost btn-sm" data-view-order="${esc(o.orderNo)}">${icon('eye')}详情</button>
                  ${canRefund ? `<button class="btn btn-danger-soft btn-sm" data-refund-order="${esc(o.orderNo)}">${icon('money')}退款</button>` : ''}
                </div></td>
              </tr>`;
            }).join('')}</tbody></table></div>` : emptyState('没有符合条件的订单', '调整筛选条件或等待用户下单。')}
        </div>
      </section>`;

    body.querySelector('#adm-o-status').addEventListener('change', (e) => { orderStatus = e.target.value; loadTab(); });
    body.querySelector('#adm-o-purpose').addEventListener('change', (e) => { orderPurpose = e.target.value; loadTab(); });
    body.querySelector('#adm-o-refresh').addEventListener('click', () => loadTab());
    const findOrder = (no) => items.find((x) => x.orderNo === no);
    body.querySelectorAll('[data-view-order]').forEach((b) => b.addEventListener('click', () => {
      const o = findOrder(b.dataset.viewOrder); if (!o) return;
      openModal({
        title: `订单详情 · ${o.orderNo}`, wide: true,
        html: `<div class="kv-list">
          <div class="kv-row"><span class="k">订单号</span><span class="v mono">${esc(o.orderNo)}</span></div>
          <div class="kv-row"><span class="k">用户</span><span class="v">${esc(o.userName || '—')} &lt;${esc(o.userEmail || '—')}&gt;</span></div>
          <div class="kv-row"><span class="k">用途</span><span class="v">${esc(o.purposeLabel || purposeLabel(o.purpose))}</span></div>
          <div class="kv-row"><span class="k">状态</span><span class="v">${orderStatusBadge(o.status)}</span></div>
          <div class="kv-row"><span class="k">金额 / 已退</span><span class="v"><b>${fmtMoney(o.amountCents)}</b> / ${fmtMoney(o.refundedCents || 0)}</span></div>
          <div class="kv-row"><span class="k">网关 / 方式</span><span class="v">${esc(o.gateway || '—')} / ${esc(o.payMethod || '—')}</span></div>
          <div class="kv-row"><span class="k">关联任务</span><span class="v">${o.taskId ? `<a href="#/report/${esc(o.taskId)}">${esc(o.taskId)}</a>` : '—'}</span></div>
          <div class="kv-row"><span class="k">创建 / 支付时间</span><span class="v">${fmtDate(o.createdAt)} / ${fmtDate(o.paidAt) || '—'}</span></div>
          <div class="kv-row"><span class="k">退款原因</span><span class="v">${esc(o.refundReason || '—')}</span></div>
          <div class="kv-row"><span class="k">说明</span><span class="v">${esc(o.description || '—')}</span></div>
        </div>
        <div class="subhead" style="margin-top:14px">计费项</div>
        <pre class="json-pre">${esc(JSON.stringify(o.items || [], null, 2))}</pre>
        <div class="subhead" style="margin-top:14px">meta</div>
        <pre class="json-pre">${esc(JSON.stringify(o.meta || {}, null, 2))}</pre>`,
        actions: [{ label: '关闭', cls: 'btn-ghost', onClick: () => {} }],
      });
    }));
    body.querySelectorAll('[data-refund-order]').forEach((b) => b.addEventListener('click', () => {
      const o = findOrder(b.dataset.refundOrder); if (!o) return;
      const remaining = Math.max(0, (o.amountCents || 0) - (o.refundedCents || 0));
      openModal({
        title: `订单退款 · ${o.orderNo}`,
        html: `<div class="kv-list mb-12">
          <div class="kv-row"><span class="k">用户</span><span class="v">${esc(o.userEmail || '—')}</span></div>
          <div class="kv-row"><span class="k">订单金额</span><span class="v">${fmtMoney(o.amountCents)}</span></div>
          <div class="kv-row"><span class="k">已退款</span><span class="v">${fmtMoney(o.refundedCents || 0)}</span></div>
          <div class="kv-row"><span class="k">可退余额</span><span class="v"><b style="color:var(--danger)">${fmtMoney(remaining)}</b></span></div>
        </div>
        <div class="field"><label for="adm-refund-amount">退款金额（元）</label><input class="input" id="adm-refund-amount" type="number" min="0.01" step="0.01" max="${(remaining / 100).toFixed(2)}" value="${(remaining / 100).toFixed(2)}" placeholder="留空表示全额退款"></div>
        <div class="field mt-12"><label for="adm-refund-reason">退款原因</label><textarea class="textarea" id="adm-refund-reason" maxlength="200" placeholder="例如：检测失败未退款补偿、用户投诉协商退款"></textarea></div>
        <div class="banner banner-warn mt-12">${icon('alert')}<div>退款将调用订单原支付网关（演示模式为模拟退款）；提交后不可撤销，请核对金额。</div></div>
        <div id="adm-refund-error" class="form-error hidden mt-12"></div>`,
        actions: [
          { label: '取消', cls: 'btn-ghost', onClick: () => {} },
          { label: '确认退款', cls: 'btn-danger', onClick: async (close) => {
            const errEl = document.getElementById('adm-refund-error');
            errEl.classList.add('hidden');
            const raw = document.getElementById('adm-refund-amount').value.trim();
            let amountCents = null;
            if (raw !== '') {
              const num = Number(raw);
              if (Number.isNaN(num) || num <= 0) { errEl.textContent = '退款金额必须大于 0'; errEl.classList.remove('hidden'); return false; }
              if (num * 100 > remaining + 0.001) { errEl.textContent = `退款金额不得超过可退余额 ${fmtMoney(remaining)}`; errEl.classList.remove('hidden'); return false; }
              amountCents = Math.round(num * 100);
            }
            const reason = document.getElementById('adm-refund-reason').value.trim() || '管理员退款';
            try {
              await api.post(`/api/admin/orders/${encodeURIComponent(o.orderNo)}/refund`, { amountCents, reason });
              close();
              toast('退款已提交并处理', 'success');
              loadTab();
              return true;
            } catch (err) {
              errEl.textContent = err.message || '退款失败'; errEl.classList.remove('hidden'); return false;
            }
          }},
        ],
      });
    }));
  }

  // ---------------- 任务 ----------------
  let taskStatus = '';
  async function renderTasks(body, seq) {
    const res = await api.get(`/api/admin/tasks${api.query({ status: taskStatus, limit: 200 })}`);
    if (!guard(seq)) return;
    const items = res.items || [];
    body.innerHTML = `
      <section class="card">
        <div class="card-head">
          <div><h3>检测任务（${items.length}）</h3><div class="hint">全失败/过期任务在临时文本未过期时可重试；重试会沿用原订单与原文缓存重新检测</div></div>
          <div class="row-wrap" style="gap:8px">
            <select class="select" id="adm-t-status" style="width:auto"><option value="">全部状态</option>${['pending_payment', 'queued', 'running', 'completed', 'failed', 'expired'].map((s) => `<option value="${s}" ${taskStatus === s ? 'selected' : ''}>${{ pending_payment: '待支付', queued: '排队中', running: '检测中', completed: '已完成', failed: '失败', expired: '已过期' }[s]}</option>`).join('')}</select>
            <button class="btn btn-ghost btn-sm" id="adm-t-refresh">${icon('refresh')}刷新</button>
          </div>
        </div>
        <div class="card-body">
          ${items.length ? `<div class="table-wrap"><table class="table">
            <thead><tr><th>任务</th><th>用户</th><th>类型</th><th>规模</th><th>状态 / 错误</th><th>创建时间</th><th style="text-align:right">操作</th></tr></thead>
            <tbody>${items.map((t) => {
              const retryable = ['failed', 'expired'].includes(t.status);
              return `<tr>
                <td><div class="cell-title mono" style="font-size:11px">${esc(t.id)}</div><div class="cell-sub">${esc(t.fileName || '—')}</div></td>
                <td class="small">${esc(t.userEmail || '—')}<div class="cell-sub">${esc(t.userName || '')}</div></td>
                <td>${t.kind === 'library_batch' ? `<span class="tag tag-violet">批量${t.mode === 'horizontal' ? '横向' : '纵向'}</span>` : `<span class="tag tag-blue">预检</span><div class="cell-sub">${esc((t.checkTypes || []).map((k) => ({ paperpass: 'PP', academic: '学术', private: '自建', aigc: 'AIGC' }[k] || k)).join(' / '))}</div>`}</td>
                <td class="small muted">${t.kind === 'library_batch' ? `${esc(t.documentCount ?? 0)} 篇 · ${esc(t.wordCount ?? 0)} 字` : `${esc(t.wordCount ?? 0)} 字`}</td>
                <td>${taskStatusBadge(t.status)}${t.errorMessage ? `<div class="cell-sub" style="max-width:220px;white-space:normal;color:var(--danger)">${esc(t.errorMessage)}</div>` : ''}${t.kind === 'library_batch' && t.libraryId ? `<div class="cell-sub">库 #${esc(t.libraryId)}</div>` : ''}</td>
                <td class="small muted">${fmtDate(t.createdAt)}</td>
                <td style="text-align:right"><div class="row-actions">
                  <a class="btn btn-soft btn-sm" href="#/report/${esc(t.id)}">${icon('eye')}报告</a>
                  ${retryable ? `<button class="btn btn-primary btn-sm" data-retry-task="${esc(t.id)}">${icon('retry')}重试</button>` : ''}
                </div></td>
              </tr>`;
            }).join('')}</tbody></table></div>` : emptyState('没有符合条件的任务', '调整状态筛选或等待用户发起检测。')}
        </div>
      </section>`;

    body.querySelector('#adm-t-status').addEventListener('change', (e) => { taskStatus = e.target.value; loadTab(); });
    body.querySelector('#adm-t-refresh').addEventListener('click', () => loadTab());
    body.querySelectorAll('[data-retry-task]').forEach((b) => b.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: '重试该检测任务？', message: '将使用临时缓存中的原文重新排队检测。若临时文本已过期或服务重启过，重试会失败并提示原因；此时需让用户重新上传。', confirmText: '确认重试' });
      if (!ok) return;
      b.disabled = true; const orig = b.innerHTML; b.innerHTML = '<span class="spinner"></span>重试中…';
      try { await api.post(`/api/admin/tasks/${encodeURIComponent(b.dataset.retryTask)}/retry`, {}); toast('任务已重新排队', 'success'); loadTab(); }
      catch (err) { toast(err.message || '重试失败', 'error'); b.disabled = false; b.innerHTML = orig; }
    }));
  }

  // ---------------- 排版规则 ----------------
  async function renderProfiles(body, seq) {
    const res = await api.get('/api/admin/profiles');
    if (!guard(seq)) return;
    const items = res.items || [];
    body.innerHTML = `
      <div class="between mb-16">
        <div class="page-lead">共 ${items.length} 条排版规则。内置规则可覆盖参数但不可删除；自定义规则可公开给全部用户使用。</div>
        <div class="row-wrap" style="gap:8px">
          <button class="btn btn-ghost btn-sm" id="adm-p-refresh">${icon('refresh')}刷新</button>
          <button class="btn btn-primary" id="adm-p-new">${icon('plus')}新建规则</button>
        </div>
      </div>
      <div class="grid grid-2">
        ${items.map((p) => `<section class="card">
          <div class="card-body">
            <div class="between" style="align-items:flex-start">
              <div><h3 style="font-size:16px">${esc(p.name)}</h3><div class="row-wrap" style="gap:5px;margin-top:5px">
                ${p.isBuiltin ? `<span class="tag tag-blue">内置 · ${esc(p.builtinKey)}</span>` : '<span class="tag tag-violet">自定义</span>'}
                <span class="tag ${p.isPublic ? 'tag-teal' : 'tag-amber'}">${p.isPublic ? '公开' : '私有'}</span>
                ${p.school ? `<span class="meta-chip">${esc(p.school)}</span>` : ''}
                <span class="meta-chip">${esc(p.source || 'custom')}</span>
              </div></div>
              <span class="tiny muted">#${esc(p.id)}</span>
            </div>
            <p class="small muted" style="margin:8px 0">${esc(p.description || '暂无描述')}</p>
            <div class="tiny muted">更新于 ${fmtDate(p.updatedAt)}</div>
            <div class="row-wrap mt-12">
              <button class="btn btn-soft btn-sm" data-p-edit="${esc(p.id)}">${icon('edit')}编辑</button>
              <button class="btn btn-ghost btn-sm" data-p-json="${esc(p.id)}">${icon('globe')}查看 JSON</button>
              ${p.isBuiltin ? '' : `<button class="btn btn-danger-soft btn-sm" data-p-del="${esc(p.id)}" data-p-name="${esc(p.name)}">${icon('trash')}删除</button>`}
            </div>
          </div>
        </section>`).join('')}
      </div>`;

    const findP = (id) => items.find((x) => String(x.id) === String(id));
    const openCreate = () => {
      openModal({
        title: '新建排版规则', wide: true,
        html: `<form id="adm-p-create-form" class="stack">
          <div class="grid grid-2">
            <div class="field"><label for="np-name">规则名称</label><input class="input" id="np-name" placeholder="例如：XX 大学 2026 届本科毕业论文规范"></div>
            <div class="field"><label for="np-school">学校（可选）</label><input class="input" id="np-school" placeholder="学校名称"></div>
          </div>
          <div class="field"><label for="np-desc">说明（可选）</label><input class="input" id="np-desc" placeholder="规则来源、适用范围与核对提示"></div>
          <div class="field"><label>创建方式</label><div class="row-wrap">
            <label class="checkbox-line"><input type="radio" name="np-src" value="docx" checked><span>上传学校要求 Word（.docx）自动解析</span></label>
            <label class="checkbox-line"><input type="radio" name="np-src" value="json"><span>粘贴规则 JSON</span></label>
          </div></div>
          <div id="np-docx-box" class="field"><label for="np-file">学校要求文档（.docx）</label><input class="input" type="file" id="np-file" accept=".docx"></div>
          <div id="np-json-box" class="field hidden"><label for="np-json">规则 JSON</label><textarea class="textarea" id="np-json" style="min-height:160px;font-family:ui-monospace,monospace;font-size:12px" placeholder='{"page":{...},"fonts":{...},"styles":{...}}'></textarea></div>
          <label class="checkbox-line"><input type="checkbox" id="np-public" checked><span>公开给所有登录用户选择使用</span></label>
          <div id="np-error" class="form-error hidden"></div>
        </form>`,
        actions: [
          { label: '取消', cls: 'btn-ghost', onClick: () => {} },
          { label: '创建规则', cls: 'btn-primary', onClick: async (close) => {
            const errEl = document.getElementById('np-error');
            errEl.classList.add('hidden');
            const name = document.getElementById('np-name').value.trim();
            const school = document.getElementById('np-school').value.trim();
            const description = document.getElementById('np-desc').value.trim();
            const src = document.querySelector('input[name="np-src"]:checked')?.value || 'docx';
            const isPublic = document.getElementById('np-public').checked;
            if (!name) { errEl.textContent = '请填写规则名称'; errEl.classList.remove('hidden'); return false; }
            const fd = new FormData();
            fd.append('name', name); fd.append('school', school); fd.append('description', description); fd.append('isPublic', isPublic ? 'true' : 'false');
            if (src === 'docx') {
              const f = document.getElementById('np-file').files?.[0];
              if (!f) { errEl.textContent = '请选择学校要求文档（.docx）'; errEl.classList.remove('hidden'); return false; }
              fd.append('requirementFile', f, f.name);
            } else {
              const raw = document.getElementById('np-json').value.trim();
              if (!raw) { errEl.textContent = '请粘贴规则 JSON'; errEl.classList.remove('hidden'); return false; }
              try { JSON.parse(raw); } catch { errEl.textContent = '规则 JSON 格式不正确，请检查语法'; errEl.classList.remove('hidden'); return false; }
              fd.append('profileJson', raw);
            }
            try {
              const r = await api.postForm('/api/admin/profiles', fd);
              close(); toast(`规则「${r.profile?.name || name}」已创建`, 'success'); loadTab(); return true;
            } catch (err) { errEl.textContent = err.message || '创建失败'; errEl.classList.remove('hidden'); return false; }
          }},
        ],
        onMount: (modal) => {
          modal.querySelector('#adm-p-create-form')?.addEventListener('submit', (e) => {
            e.preventDefault();
            modal.querySelector('[data-modal-action="1"]')?.click();
          });
        },
      });
      const form = document.getElementById('adm-p-create-form');
      form.querySelectorAll('input[name="np-src"]').forEach((r) => r.addEventListener('change', () => {
        const docx = form.querySelector('input[name="np-src"]:checked').value === 'docx';
        form.querySelector('#np-docx-box').classList.toggle('hidden', !docx);
        form.querySelector('#np-json-box').classList.toggle('hidden', docx);
      }));
    };
    body.querySelector('#adm-p-new').addEventListener('click', openCreate);
    body.querySelector('#adm-p-refresh').addEventListener('click', () => loadTab());
    body.querySelectorAll('[data-p-json]').forEach((b) => b.addEventListener('click', () => {
      const p = findP(b.dataset.pJson); if (!p) return;
      openModal({ title: `规则 JSON · ${p.name}`, wide: true, html: `<pre class="json-pre" style="max-height:60vh">${esc(JSON.stringify(p.profile, null, 2))}</pre>`, actions: [{ label: '关闭', cls: 'btn-ghost', onClick: () => {} }] });
    }));
    body.querySelectorAll('[data-p-edit]').forEach((b) => b.addEventListener('click', () => {
      const p = findP(b.dataset.pEdit); if (!p) return;
      openModal({
        title: `编辑规则 · ${p.name}`, wide: true,
        html: `<div class="stack">
          <div class="grid grid-2">
            <div class="field"><label for="ep-name">规则名称</label><input class="input" id="ep-name" value="${esc(p.name)}"></div>
            <div class="field"><label for="ep-school">学校</label><input class="input" id="ep-school" value="${esc(p.school || '')}"></div>
          </div>
          <div class="field"><label for="ep-desc">说明</label><input class="input" id="ep-desc" value="${esc(p.description || '')}"></div>
          <label class="checkbox-line"><input type="checkbox" id="ep-public" ${p.isPublic ? 'checked' : ''}><span>公开给所有登录用户使用</span></label>
          <div class="field"><label for="ep-json">规则 JSON（可修改页面边距、字体字号、行距、样式等参数）</label><textarea class="textarea" id="ep-json" style="min-height:300px;font-family:ui-monospace,monospace;font-size:12px">${esc(JSON.stringify(p.profile, null, 2))}</textarea></div>
          <div id="ep-error" class="form-error hidden"></div>
        </div>`,
        actions: [
          { label: '取消', cls: 'btn-ghost', onClick: () => {} },
          { label: '保存修改', cls: 'btn-primary', onClick: async (close) => {
            const errEl = document.getElementById('ep-error'); errEl.classList.add('hidden');
            const name = document.getElementById('ep-name').value.trim();
            if (!name) { errEl.textContent = '规则名称不能为空'; errEl.classList.remove('hidden'); return false; }
            let profile;
            try { profile = JSON.parse(document.getElementById('ep-json').value); if (!profile || typeof profile !== 'object' || Array.isArray(profile)) throw new Error('not object'); }
            catch { errEl.textContent = '规则 JSON 格式不正确（必须为 JSON 对象）'; errEl.classList.remove('hidden'); return false; }
            try {
              await api.put(`/api/admin/profiles/${p.id}`, { name, school: document.getElementById('ep-school').value.trim(), description: document.getElementById('ep-desc').value.trim(), isPublic: document.getElementById('ep-public').checked, profile });
              close(); toast('规则已保存', 'success'); loadTab(); return true;
            } catch (err) { errEl.textContent = err.message || '保存失败'; errEl.classList.remove('hidden'); return false; }
          }},
        ],
      });
    }));
    body.querySelectorAll('[data-p-del]').forEach((b) => b.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: `删除规则「${b.dataset.pName}」？`, message: '删除后用户将无法再选择该规则进行排版；历史排版文件不受影响。此操作不可恢复。', confirmText: '确认删除', danger: true });
      if (!ok) return;
      b.disabled = true;
      try { await api.del(`/api/admin/profiles/${b.dataset.pDel}`); toast('规则已删除', 'success'); loadTab(); }
      catch (err) { toast(err.message || '删除失败', 'error'); b.disabled = false; }
    }));
  }

  // ---------------- 上游 ----------------
  async function renderUpstream(body, seq) {
    const u = await api.get('/api/admin/upstream');
    if (!guard(seq)) return;
    let testResult = null;
    const draw = () => {
      const isHttp = u.paperpassMode === 'http';
      body.innerHTML = `
        <div class="split">
          <section class="card">
            <div class="card-head">
              <div><h3>${icon('globe')} 上游服务配置</h3><div class="hint">PaperPass 公共库与外部 AIGC（可选）；密钥加密存储，页面仅显示掩码</div></div>
              <span class="badge ${isHttp ? 'badge-ok' : 'badge-warn'}"><span class="bdot"></span>${isHttp ? '真实 PaperPass 上游' : '演示模式（Mock）'}</span>
            </div>
            <div class="card-body">
              <div id="up-msg"></div>
              ${!isHttp ? `<div class="banner banner-warn mb-16">${icon('alert')}<div><b>当前为演示模式：</b>PaperPass 公共库使用本地合成语料模拟，报告不代表真实检测结果。填写上游地址与 Token 后可切换为真实 API。</div></div>` : `<div class="banner banner-success mb-16">${icon('check')}<div>当前已启用真实 PaperPass 上游，请定期通过右侧“测试连接”确认余额与接口可用性。</div></div>`}
              <form id="up-form" class="stack">
                <div class="field"><label for="up-mode">PaperPass 模式</label>
                  <select class="select" id="up-mode">
                    <option value="mock" ${u.paperpassMode === 'mock' ? 'selected' : ''}>演示模式（Mock，本地合成语料，不发送外部）</option>
                    <option value="http" ${u.paperpassMode === 'http' ? 'selected' : ''}>真实 PaperPass 上游 API（HTTP）</option>
                  </select>
                  <span class="help">禁止填写知网（CNKI）相关地址，后端会强制拦截。</span>
                </div>
                <div class="field"><label for="up-url">PaperPass 上游接口地址</label><input class="input" id="up-url" placeholder="https://api.example.com/v1" value="${esc(u.paperpassApiUrl || '')}" autocomplete="off"><span class="help">必须以 http:// 或 https:// 开头</span></div>
                <div class="field"><label for="up-token">PaperPass Token / API Key</label><input class="input" id="up-token" type="password" placeholder="${u.paperpassTokenConfigured ? `已配置：${esc(u.paperpassTokenMasked || '******')}（留空保持原值）` : '尚未配置 Token'}" autocomplete="new-password"><span class="help">留空表示保持原值，不会清空已保存的 Token</span>
                  ${u.paperpassTokenConfigured ? `<label class="checkbox-line mt-4"><input type="checkbox" id="up-clear-token"><span>清空已保存的 PaperPass Token</span></label>` : ''}
                </div>
                <div class="field"><label for="up-cb">PaperPass 回调签名密钥（可选）</label><input class="input" id="up-cb" type="password" placeholder="${u.paperpassCallbackSecretConfigured ? '已配置（留空保持原值）' : '未配置'}" autocomplete="new-password">
                  ${u.paperpassCallbackSecretConfigured ? `<label class="checkbox-line mt-4"><input type="checkbox" id="up-clear-cb"><span>清空已保存的回调密钥</span></label>` : ''}
                </div>
                <div class="divider"></div>
                <div class="field-label">外部 AIGC 参考服务（可选）</div>
                <label class="checkbox-line"><input type="checkbox" id="up-zk-enabled" ${u.zhuqueEnabled ? 'checked' : ''}><span>启用外部 AIGC 参考服务（未启用时使用本地可解释启发式，不向第三方发送文本）</span></label>
                <div class="field mt-12"><label for="up-zk-url">外部 AIGC 服务地址</label><input class="input" id="up-zk-url" placeholder="https://api.example.com/aigc" value="${esc(u.zhuqueApiUrl || '')}" autocomplete="off"></div>
                <div class="field"><label for="up-zk-key">外部 AIGC API Key</label><input class="input" id="up-zk-key" type="password" placeholder="${u.zhuqueApiKeyConfigured ? `已配置：${esc(u.zhuqueApiKeyMasked || '******')}（留空保持原值）` : '尚未配置 API Key'}" autocomplete="new-password">
                  ${u.zhuqueApiKeyConfigured ? `<label class="checkbox-line mt-4"><input type="checkbox" id="up-clear-zk"><span>清空已保存的 API Key</span></label>` : ''}
                </div>
                <div class="row-wrap mt-16">
                  <button class="btn btn-primary btn-lg" type="submit" id="up-save">${icon('check')}保存上游配置</button>
                  <button class="btn btn-soft btn-lg" type="button" id="up-test">${icon('zap')}测试 PaperPass 连接</button>
                </div>
                <div class="tiny">最近更新：${fmtDate(u.updatedAt) || '—'} · 操作人 ID：${esc(u.updatedBy ?? '—')}。${esc(u.note || '')}</div>
              </form>
            </div>
          </section>
          <aside class="stack">
            <section class="card card-pad">
              <h3 style="font-size:15px">${icon('zap')} 连接测试结果</h3>
              <div id="up-test-result" class="mt-12">${testResult ? `<div class="banner ${testResult.ok ? 'banner-success' : 'banner-danger'}">${icon(testResult.ok ? 'check' : 'alert')}<div style="flex:1"><b>${testResult.ok ? '连接成功' : '连接失败'}</b>${testResult.note ? `<div class="small mt-4">${esc(testResult.note)}</div>` : ''}${testResult.error ? `<div class="small mt-4">${esc(testResult.error)}</div>` : ''}${testResult.balance ? `<div class="small mt-4">余额：<b>${esc(testResult.balance.balance ?? '—')}</b> ${esc(testResult.balance.currency || '')}（${esc(testResult.balance.mode || '')}）</div>` : ''}${testResult.testedAt ? `<div class="tiny mt-4">${fmtDate(testResult.testedAt)}</div>` : ''}</div></div>` : '<div class="tiny muted">点击“测试 PaperPass 连接”检查上游可用性与账户余额。</div>'}</div>
            </section>
            <section class="card card-pad">
              <h3 style="font-size:15px">${icon('shield')} 安全与合规说明</h3>
              <ul class="tips-list mt-8">
                <li>${icon('check')}<span>Token / API Key 加密存储，读取接口只返回掩码。</span></li>
                <li>${icon('check')}<span>不接入知网，上游地址包含 cnki 会被后端拒绝。</span></li>
                <li>${icon('check')}<span>切换真实模式前必须同时配置地址与 Token。</span></li>
                <li>${icon('check')}<span>上游真实字段需与 PaperPass 官方文档对齐；如字段不同请通过环境变量 <span class="mono">PAPERFORGE_PAPERPASS_ENDPOINTS</span> 配置端点模板。</span></li>
              </ul>
            </section>
            <section class="card card-pad">
              <h3 style="font-size:15px">当前状态</h3>
              <div class="kv-list mt-8">
                <div class="kv-row"><span class="k">PaperPass 模式</span><span class="v">${esc(u.paperpassMode)}</span></div>
                <div class="kv-row"><span class="k">Token 已配置</span><span class="v">${u.paperpassTokenConfigured ? '是' : '否'}</span></div>
                <div class="kv-row"><span class="k">回调密钥已配置</span><span class="v">${u.paperpassCallbackSecretConfigured ? '是' : '否'}</span></div>
                <div class="kv-row"><span class="k">外部 AIGC</span><span class="v">${u.zhuqueEnabled ? '已启用' : '未启用（本地启发式）'}</span></div>
              </div>
            </section>
          </aside>
        </div>`;

      body.querySelector('#up-test').addEventListener('click', async (e) => {
        const btn = e.currentTarget; btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>测试中…';
        try {
          const r = await api.post('/api/admin/upstream/test', {});
          testResult = { ok: true, ...r };
          toast('PaperPass 连接测试成功', 'success');
        } catch (err) {
          testResult = { ok: false, error: err.message || '连接测试失败' };
          toast(err.message || '连接测试失败', 'error');
        }
        btn.disabled = false; btn.innerHTML = orig;
        const box = body.querySelector('#up-test-result');
        if (box) {
          box.innerHTML = `<div class="banner ${testResult.ok ? 'banner-success' : 'banner-danger'}">${icon(testResult.ok ? 'check' : 'alert')}<div style="flex:1"><b>${testResult.ok ? '连接成功' : '连接失败'}</b>${testResult.note ? `<div class="small mt-4">${esc(testResult.note)}</div>` : ''}${testResult.error ? `<div class="small mt-4">${esc(testResult.error)}</div>` : ''}${testResult.balance ? `<div class="small mt-4">余额：<b>${esc(testResult.balance.balance ?? '—')}</b> ${esc(testResult.balance.currency || '')}（${esc(testResult.balance.mode || '')}）</div>` : ''}${testResult.testedAt ? `<div class="tiny mt-4">${fmtDate(testResult.testedAt)}</div>` : ''}</div></div>`;
        }
      });

      body.querySelector('#up-form').addEventListener('submit', async (e) => {
        e.preventDefault();
        const msg = body.querySelector('#up-msg'); msg.innerHTML = '';
        const payload = {
          paperpassMode: body.querySelector('#up-mode').value,
          paperpassApiUrl: body.querySelector('#up-url').value.trim(),
          paperpassToken: body.querySelector('#up-token').value.trim(),
          paperpassCallbackSecret: body.querySelector('#up-cb').value.trim(),
          clearPaperpassToken: Boolean(body.querySelector('#up-clear-token')?.checked),
          clearPaperpassCallbackSecret: Boolean(body.querySelector('#up-clear-cb')?.checked),
          zhuqueEnabled: body.querySelector('#up-zk-enabled').checked,
          zhuqueApiUrl: body.querySelector('#up-zk-url').value.trim(),
          zhuqueApiKey: body.querySelector('#up-zk-key').value.trim(),
          clearZhuqueKey: Boolean(body.querySelector('#up-clear-zk')?.checked),
        };
        if (payload.paperpassMode === 'http') {
          if (!payload.paperpassApiUrl) { msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>切换到真实 PaperPass 模式前，请填写上游地址。</div></div>`; return; }
          if (!payload.paperpassToken && (!u.paperpassTokenConfigured || payload.clearPaperpassToken)) { msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>切换到真实 PaperPass 模式前，请配置 Token。</div></div>`; return; }
        }
        if (payload.zhuqueEnabled) {
          if (!payload.zhuqueApiUrl) { msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>启用外部 AIGC 前，请填写服务地址。</div></div>`; return; }
          if (!payload.zhuqueApiKey && (!u.zhuqueApiKeyConfigured || payload.clearZhuqueKey)) { msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>启用外部 AIGC 前，请填写 API Key。</div></div>`; return; }
        }
        const btn = body.querySelector('#up-save'); btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>保存中…';
        try {
          const updated = await api.put('/api/admin/upstream', payload);
          toast('上游配置已保存', 'success');
          await loadPublicData().catch(() => {});
          if (!guard(seq)) return;
          u.paperpassMode = updated.paperpassMode;
          u.paperpassApiUrl = updated.paperpassApiUrl;
          u.paperpassTokenConfigured = updated.paperpassTokenConfigured;
          u.paperpassTokenMasked = updated.paperpassTokenMasked;
          u.paperpassCallbackSecretConfigured = updated.paperpassCallbackSecretConfigured;
          u.zhuqueEnabled = updated.zhuqueEnabled;
          u.zhuqueApiUrl = updated.zhuqueApiUrl;
          u.zhuqueApiKeyConfigured = updated.zhuqueApiKeyConfigured;
          u.zhuqueApiKeyMasked = updated.zhuqueApiKeyMasked;
          u.updatedAt = updated.updatedAt;
          u.updatedBy = updated.updatedBy;
          draw();
          body.querySelector('#up-msg').innerHTML = `<div class="banner banner-success mb-16">${icon('check')}<div>上游配置已保存并立即生效。</div></div>`;
        } catch (err) {
          msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>${esc(err.message || '保存失败')}</div></div>`;
          btn.disabled = false; btn.innerHTML = orig;
        }
      });
    };
    draw();
  }

  // ---------------- 隐私开关 ----------------
  async function renderPrivacyTab(body, seq) {
    const p = await api.get('/api/admin/privacy');
    if (!guard(seq)) return;
    const cache = p.cache || {};
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>${icon('shield')} 隐私与数据保留开关</h3><div class="hint">修改后立即对外披露页与工作台生效</div></div></div>
          <div class="card-body">
            <div id="adm-priv-msg"></div>
            <form id="adm-priv-form" class="stack">
              <div class="field"><label for="pv-ttl">待检测文本临时缓存 TTL（秒）</label><input class="input" id="pv-ttl" type="number" min="1" max="3600" step="1" value="${esc(p.textTtlSeconds ?? 300)}"><span class="help">允许 1–3600 秒，推荐 300 秒。超时后未支付订单自动取消，临时文本自动清理；检测完成立即清除。</span></div>
              <div class="field"><label for="pv-retention">报告保留期（天）</label><input class="input" id="pv-retention" type="number" min="1" max="3650" step="1" value="${esc(p.reportRetentionDays ?? 180)}"><span class="help">用于后台维护任务清理过期报告数据；用户也可随时手动删除记录。</span></div>
              <label class="checkbox-line"><input type="checkbox" id="pv-allow" ${p.allowUserAddToLibrary ? 'checked' : ''}><span>允许用户在检测时主动勾选“将本次论文加入自建库”（默认不入库；关闭后普通用户不可勾选，管理员不受限）</span></label>
              <div class="row-wrap mt-16">
                <button class="btn btn-primary btn-lg" type="submit" id="adm-priv-save">${icon('check')}保存隐私设置</button>
                <button class="btn btn-soft btn-lg" type="button" id="adm-priv-purge">${icon('trash')}立即清理过期缓存与任务</button>
              </div>
              <div class="tiny">最近更新：${fmtDate(p.updatedAt) || '—'} · 操作人 ID：${esc(p.updatedBy ?? '—')}</div>
            </form>
          </div>
        </section>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('lock')} 存储保证（后端强制）</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">原始上传文件落盘</span><span class="v"><b style="color:var(--ok)">否</b></span></div>
              <div class="kv-row"><span class="k">数据库保存论文全文</span><span class="v"><b style="color:var(--ok)">否</b></span></div>
              <div class="kv-row"><span class="k">上传内容在内存解析</span><span class="v"><b style="color:var(--ok)">是</b></span></div>
              <div class="kv-row"><span class="k">临时文本位置</span><span class="v">${esc(p.storageGuarantees?.tempTextLocation || 'process-memory-ttl-cache')}</span></div>
            </div>
          </section>
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('layers')} 缓存实时状态</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">活跃临时条目</span><span class="v">${esc(cache.activeEntries ?? 0)}</span></div>
              <div class="kv-row"><span class="k">累计已清理条目</span><span class="v">${esc(cache.purgedTotal ?? 0)}</span></div>
            </div>
            <div class="tiny mt-12">手动清理会立即执行一次过期清理任务：取消超时未支付订单、清理过期任务与报告、清理过期临时缓存，并写入审计日志。</div>
          </section>
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('info')} 合规提示</h3>
            <div class="tiny mt-8" style="line-height:1.8">对外隐私页会自动读取此处设置并披露：TTL、报告保留天数、主动入库开关、第三方处理方（PaperPass 模式等）。请确保实际上游处理规则与隐私页披露一致；正式上线前请让法务/合规审核隐私声明与用户协议。</div>
          </section>
        </aside>
      </div>`;

    body.querySelector('#adm-priv-form').addEventListener('submit', async (e) => {
      e.preventDefault();
      const msg = body.querySelector('#adm-priv-msg'); msg.innerHTML = '';
      const ttl = Number(body.querySelector('#pv-ttl').value);
      const days = Number(body.querySelector('#pv-retention').value);
      if (!Number.isInteger(ttl) || ttl < 1 || ttl > 3600) { msg.innerHTML = `<div class="form-error mb-12">TTL 需为 1–3600 之间的整数（推荐 300 秒）</div>`; return; }
      if (!Number.isInteger(days) || days < 1 || days > 3650) { msg.innerHTML = `<div class="form-error mb-12">报告保留天数需为 1–3650 之间的整数</div>`; return; }
      const btn = body.querySelector('#adm-priv-save'); btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>保存中…';
      try {
        await api.put('/api/admin/privacy', { textTtlSeconds: ttl, reportRetentionDays: days, allowUserAddToLibrary: body.querySelector('#pv-allow').checked });
        toast('隐私设置已保存并生效', 'success');
        await loadPublicData().catch(() => {});
        if (!guard(seq)) return;
        await renderPrivacyTab(body, seq);
        body.querySelector('#adm-priv-msg').innerHTML = `<div class="banner banner-success mb-16">${icon('check')}<div>隐私设置已保存并立即生效，对外隐私页已同步更新。</div></div>`;
      } catch (err) {
        msg.innerHTML = `<div class="banner banner-danger mb-16">${icon('alert')}<div>${esc(err.message || '保存失败')}</div></div>`;
        btn.disabled = false; btn.innerHTML = orig;
      }
    });
    body.querySelector('#adm-priv-purge').addEventListener('click', async () => {
      const ok = await confirmDialog({ title: '立即清理过期数据？', message: '将清理已过期的临时文本缓存、超时未支付订单以及超过保留期的报告数据，并写入审计日志。此操作不可撤销。', confirmText: '确认清理' });
      if (!ok) return;
      const btn = body.querySelector('#adm-priv-purge'); btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>清理中…';
      try {
        const res = await api.post('/api/admin/privacy/purge', {});
        toast(`清理完成：清理临时缓存 ${res.purgedCacheEntries ?? 0} 条，过期待支付任务 ${res.expiredPendingTasks ?? 0} 个，回收排队任务 ${res.recoveredQueuedTasks ?? 0} 个`, 'success');
        await loadPublicData().catch(() => {});
        if (!guard(seq)) return;
        await renderPrivacyTab(body, seq);
        body.querySelector('#adm-priv-msg').innerHTML = `<div class="banner banner-success mb-16">${icon('check')}<div>已执行清理：${esc(JSON.stringify(res))}</div></div>`;
      } catch (err) {
        toast(err.message || '清理失败', 'error');
        btn.disabled = false; btn.innerHTML = orig;
      }
    });
  }

  // ---------------- 投诉与支持 ----------------
  let complaintStatus = '';
  let supportSection = 'complaints';
  async function renderSupport(body, seq) {
    const qs = api.query({ status: complaintStatus, limit: 200 });
    const [complaintsRes, libsRes, usersRes, auditRes] = await Promise.all([
      api.get(`/api/admin/complaints${qs}`),
      api.get('/api/admin/libraries'),
      api.get('/api/admin/users?limit=200'),
      api.get('/api/admin/audit?limit=150'),
    ]);
    if (!guard(seq)) return;
    const complaints = complaintsRes.items || [];
    const libs = libsRes.items || [];
    const users = usersRes.items || [];
    const audits = auditRes.items || [];
    const sec = [
      ['complaints', `投诉与反馈 ${complaints.length}`, 'inbox'],
      ['libraries', `自建库 ${libs.length}`, 'library'],
      ['users', `用户 ${users.length}`, 'users'],
      ['audit', `审计日志 ${audits.length}`, 'list'],
    ];
    body.innerHTML = `
      <div class="segmented mb-16" id="sup-tabs" style="flex-wrap:wrap">
        ${sec.map(([k, label, ic]) => `<button class="${supportSection === k ? 'active' : ''}" data-sup="${k}">${icon(ic)}${esc(label)}</button>`).join('')}
      </div>
      <div id="sup-body"></div>`;

    const drawSec = () => {
      const box = body.querySelector('#sup-body');
      body.querySelectorAll('[data-sup]').forEach((b) => b.classList.toggle('active', b.dataset.sup === supportSection));
      if (supportSection === 'complaints') {
        box.innerHTML = `<section class="card">
          <div class="card-head"><div><h3>投诉与反馈</h3><div class="hint">用户提交的投诉/退款诉求/问题反馈；处理完成后标记为已解决</div></div>
            <div class="row-wrap" style="gap:8px"><select class="select" id="sup-c-status" style="width:auto"><option value="">全部</option><option value="open" ${complaintStatus === 'open' ? 'selected' : ''}>未处理</option><option value="resolved" ${complaintStatus === 'resolved' ? 'selected' : ''}>已解决</option></select><button class="btn btn-ghost btn-sm" id="sup-refresh">${icon('refresh')}刷新</button></div>
          </div>
          <div class="card-body">${complaints.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>#</th><th>提交人</th><th>关联订单</th><th>内容</th><th>状态</th><th>时间</th><th style="text-align:right">操作</th></tr></thead><tbody>
            ${complaints.map((c) => `<tr>
              <td class="muted">${c.id}</td>
              <td class="small">${esc(c.contact || `用户 #${c.userId}`)}<div class="cell-sub">ID ${esc(c.userId ?? '—')}</div></td>
              <td class="small mono">${c.orderNo ? esc(c.orderNo) : '—'}</td>
              <td class="small" style="max-width:360px;white-space:pre-wrap">${esc(c.content || '')}</td>
              <td><span class="badge ${c.status === 'open' ? 'badge-warn' : 'badge-ok'}"><span class="bdot"></span>${c.status === 'open' ? '未处理' : '已解决'}</span></td>
              <td class="small muted">${fmtDate(c.createdAt)}${c.resolvedAt ? `<div class="cell-sub">解决于 ${fmtDate(c.resolvedAt)}</div>` : ''}</td>
              <td style="text-align:right">${c.status === 'open' ? `<button class="btn btn-primary btn-sm" data-resolve="${c.id}">${icon('check')}标记已解决</button>` : `<button class="btn btn-ghost btn-sm" data-reopen="${c.id}">${icon('refresh')}重新打开</button>`}</td>
            </tr>`).join('')}</tbody></table></div>` : emptyState('暂无投诉记录', complaintStatus ? '当前筛选条件下没有记录。' : '用户可在“隐私与数据处理”页提交投诉或反馈。')}</div>
        </section>`;
      } else if (supportSection === 'libraries') {
        box.innerHTML = `<section class="card">
          <div class="card-head"><div><h3>全部自建库（${libs.length}）</h3><div class="hint">平台管理员可查看所有自建库概况（不展示库内全文）；点击“管理文档”可代表管理员主动导入/移除文档、管理成员与套餐</div></div></div>
          <div class="card-body">${libs.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>#</th><th>名称</th><th>所有者</th><th>类型</th><th>文档</th><th>成员</th><th>剩余次数</th><th>创建时间</th><th style="text-align:right">操作</th></tr></thead><tbody>
            ${libs.map((l) => `<tr><td class="muted">${l.id}</td><td><b>${esc(l.name)}</b></td><td class="small">${esc(l.ownerName || '—')}<div class="cell-sub">${esc(l.ownerEmail || '')}</div></td><td><span class="tag tag-blue">${esc({ class: '班级库', department: '院系库', group: '小组/课题组', other: '其他' }[l.scope] || l.scope || '其他')}</span></td><td>${esc(l.documentCount ?? 0)}</td><td>${esc(l.memberCount ?? 0)}</td><td>${esc(l.checkCredits ?? 0)}</td><td class="small muted">${fmtDate(l.createdAt)}</td><td style="text-align:right"><a class="btn btn-ghost btn-sm" href="#/library/${esc(l.id)}">${icon('library')}管理文档</a></td></tr>`).join('')}</tbody></table></div>` : emptyState('暂无自建库', '用户在“自建库互查”中创建后显示在这里。')}</div>
        </section>`;
      } else if (supportSection === 'users') {
        box.innerHTML = `<section class="card">
          <div class="card-head"><div><h3>注册用户（${users.length}）</h3><div class="hint">最近 200 个注册账号；角色与启用状态</div></div></div>
          <div class="card-body">${users.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>#</th><th>邮箱</th><th>昵称</th><th>角色</th><th>状态</th><th>注册时间</th></tr></thead><tbody>
            ${users.map((u) => `<tr><td class="muted">${u.id}</td><td>${esc(u.email)}</td><td>${esc(u.name || '—')}</td><td><span class="badge ${u.role === 'admin' ? 'badge-violet' : 'badge-muted'}">${u.role === 'admin' ? '管理员' : '普通用户'}</span></td><td><span class="badge ${u.isActive ? 'badge-ok' : 'badge-danger'}">${u.isActive ? '正常' : '已停用'}</span></td><td class="small muted">${fmtDate(u.createdAt)}</td></tr>`).join('')}</tbody></table></div>` : emptyState('暂无用户', '')}</div>
        </section>`;
      } else {
        box.innerHTML = `<section class="card">
          <div class="card-head"><div><h3>审计日志（最近 ${audits.length} 条）</h3><div class="hint">记录登录、定价、上游、退款、重试、隐私设置、投诉处理等关键操作</div></div><button class="btn btn-ghost btn-sm" id="sup-refresh">${icon('refresh')}刷新</button></div>
          <div class="card-body">${audits.length ? `<div class="table-wrap"><table class="table"><thead><tr><th>时间</th><th>操作人</th><th>动作</th><th>对象</th><th>附加信息</th></tr></thead><tbody>
            ${audits.map((a) => `<tr><td class="small muted">${fmtDate(a.createdAt)}</td><td class="small">${a.actorId ? `#${a.actorId}` : '系统'}</td><td><span class="tag tag-blue">${esc(a.action)}</span></td><td class="small muted">${esc(a.targetType || '—')} ${esc(a.targetId || '')}</td><td class="small mono" style="max-width:360px;white-space:normal;word-break:break-all">${esc(summaryLine(a.meta))}</td></tr>`).join('')}</tbody></table></div>` : emptyState('暂无审计记录', '')}</div>
        </section>`;
      }
      box.querySelector('#sup-c-status')?.addEventListener('change', (e) => { complaintStatus = e.target.value; loadTab(); });
      box.querySelector('#sup-refresh')?.addEventListener('click', () => loadTab());
      box.querySelectorAll('[data-resolve]').forEach((b) => b.addEventListener('click', async () => {
        b.disabled = true;
        try { await api.patch(`/api/admin/complaints/${b.dataset.resolve}`, { status: 'resolved' }); toast('已标记为解决', 'success'); loadTab(); }
        catch (err) { toast(err.message || '操作失败', 'error'); b.disabled = false; }
      }));
      box.querySelectorAll('[data-reopen]').forEach((b) => b.addEventListener('click', async () => {
        b.disabled = true;
        try { await api.patch(`/api/admin/complaints/${b.dataset.reopen}`, { status: 'open' }); toast('已重新打开', 'success'); loadTab(); }
        catch (err) { toast(err.message || '操作失败', 'error'); b.disabled = false; }
      }));
    };
    body.querySelectorAll('[data-sup]').forEach((b) => b.addEventListener('click', () => { supportSection = b.dataset.sup; drawSec(); }));
    drawSec();
  }

  main.innerHTML = shellHtml();
  bindTabs();
  loadTab();
}