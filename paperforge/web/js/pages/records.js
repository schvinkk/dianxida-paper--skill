import { icon } from '../icons.js';
import { api } from '../api.js';
import { isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin, parseLocation } from '../router.js';
import {
  esc, fmtMoney, fmtDate, CHECK_SHORT, taskStatusBadge, orderStatusBadge,
  purposeLabel, toast, confirmDialog, openModal, loadingBox, errorBox, emptyState,
} from '../ui.js';

function orderTarget(o) {
  if (o.purpose === 'rewrite') return `/rewrite?orderNo=${encodeURIComponent(o.orderNo)}`;
  if (o.purpose === 'class_package') return o.meta?.libraryId ? `/library/${o.meta.libraryId}` : '/libraries';
  if (o.taskId) return `/report/${o.taskId}`;
  return null;
}

function showOrderDetail(o) {
  const items = o.items || [];
  const meta = o.meta || {};
  const html = `
    <div class="kv-list">
      <div class="kv-row"><span class="k">订单号</span><span class="v mono">${esc(o.orderNo)}</span></div>
      <div class="kv-row"><span class="k">用途</span><span class="v">${esc(o.purposeLabel || purposeLabel(o.purpose))}</span></div>
      <div class="kv-row"><span class="k">状态</span><span class="v">${orderStatusBadge(o.status)}</span></div>
      <div class="kv-row"><span class="k">金额</span><span class="v"><b>${fmtMoney(o.amountCents)}</b>${o.refundedCents ? `（已退 ${fmtMoney(o.refundedCents)}）` : ''}</span></div>
      <div class="kv-row"><span class="k">支付方式</span><span class="v">${esc(o.payMethod || '—')} · ${esc(o.gateway || '—')}</span></div>
      <div class="kv-row"><span class="k">创建时间</span><span class="v">${fmtDate(o.createdAt)}</span></div>
      <div class="kv-row"><span class="k">支付时间</span><span class="v">${fmtDate(o.paidAt)}</span></div>
      <div class="kv-row"><span class="k">说明</span><span class="v">${esc(o.description || '—')}</span></div>
      ${o.refundReason ? `<div class="kv-row"><span class="k">退款原因</span><span class="v">${esc(o.refundReason)}</span></div>` : ''}
    </div>
    ${items.length ? `<div class="subhead" style="margin-top:16px">计费明细</div><div class="table-wrap"><table class="table">
      <thead><tr><th>项目</th><th>计价</th><th style="text-align:right">金额</th></tr></thead>
      <tbody>${items.map((it) => `<tr><td>${esc(it.label || it.key)}</td><td class="muted small">${it.unit === 'per_document' ? `按篇 × ${esc(it.billedUnits || 1)}` : it.unit === 'package' ? '班级套餐' : `按千字 · ${esc(it.billedUnits || 0)} 字`}${it.rawAmountCents !== it.amountCents ? `（原价 ${fmtMoney(it.rawAmountCents)}）` : ''}</td><td style="text-align:right"><b>${fmtMoney(it.amountCents)}</b></td></tr>`).join('')}</tbody>
    </table></div>` : ''}
    ${Object.keys(meta).length ? `<details class="details-box" style="margin-top:14px"><summary>${icon('globe')}扩展信息（meta）</summary><pre class="json-pre">${esc(JSON.stringify(meta, null, 2))}</pre></details>` : ''}
  `;
  const target = orderTarget(o);
  const actions = [{ label: '关闭', cls: 'btn-ghost', onClick: () => {} }];
  if (o.status === 'pending') actions.unshift({ label: '去支付', cls: 'btn-primary', onClick: () => navigate(`/pay/${encodeURIComponent(o.orderNo)}`) });
  else if (target) actions.unshift({ label: o.purpose === 'rewrite' ? '继续改写' : o.purpose === 'class_package' ? '去自建库' : '查看报告', cls: 'btn-primary', onClick: () => navigate(target) });
  openModal({ title: `订单详情 · ${o.orderNo}`, html, wide: true, actions });
}

export async function renderRecords(app) {
  document.title = '我的记录 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin('/records'); return; }
  const main = mountShell(app, { active: 'records', title: '我的记录', subtitle: '检测记录与订单' });
  const route = parseLocation();
  let tab = route.query.get('tab') === 'orders' ? 'orders' : 'tasks';
  let taskFilter = 'all';
  let orderFilter = 'all';
  let query = '';
  let tasks = [];
  let orders = [];
  let loaded = false;

  const loadData = async () => {
    const [t, o] = await Promise.all([api.get('/api/tasks'), api.get('/api/orders')]);
    tasks = t.items || [];
    orders = o.items || [];
    loaded = true;
  };

  const filteredTasks = () => tasks.filter((t) => {
    if (taskFilter !== 'all') {
      if (taskFilter === 'active' && !['queued', 'running'].includes(t.status)) return false;
      else if (taskFilter === 'pending' && t.status !== 'pending_payment') return false;
      else if (taskFilter === 'completed' && t.status !== 'completed') return false;
      else if (taskFilter === 'failed' && !['failed', 'expired'].includes(t.status)) return false;
    }
    if (query) {
      const q = query.toLowerCase();
      const hay = `${t.fileName || ''} ${t.id} ${(t.checkTypes || []).join(' ')}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const filteredOrders = () => orders.filter((o) => {
    if (orderFilter !== 'all') {
      if (['pending', 'paid', 'partially_refunded', 'refunded', 'cancelled'].includes(orderFilter)) {
        if (o.status !== orderFilter) return false;
      }
    }
    if (query) {
      const q = query.toLowerCase();
      const hay = `${o.orderNo} ${o.description || ''} ${o.purposeLabel || purposeLabel(o.purpose)}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  main.innerHTML = loadingBox('正在加载记录…');
  try { await loadData(); }
  catch (err) {
    main.innerHTML = errorBox(err.message || '加载失败', 'records-retry');
    main.querySelector('#records-retry')?.addEventListener('click', () => renderRecords(app));
    return;
  }

  const draw = () => {
    const ft = filteredTasks();
    const fo = filteredOrders();
    const activeCount = tasks.filter((t) => ['queued', 'running'].includes(t.status)).length;
    main.innerHTML = `
      <header class="page-head" style="margin-bottom:16px">
        <div>
          <div class="section-eyebrow">我的记录 · 检测与订单</div>
          <h1 style="margin-top:8px">每一次自查，都有据可查。</h1>
          <div class="sub">检测记录与订单均只保留业务摘要，不保存论文原文；删除记录后报告与命中片段不可恢复。</div>
        </div>
        <div class="page-actions">
          <button class="btn btn-ghost btn-sm" id="records-refresh">${icon('refresh')}刷新${activeCount ? `（${activeCount} 项进行中）` : ''}</button>
          <a class="btn btn-primary btn-sm" href="#/home">${icon('upload')}新建检测</a>
        </div>
      </header>

      <div class="tabs mb-16" id="records-tabs2">
        <button class="tab ${tab === 'tasks' ? 'active' : ''}" data-tab="tasks">${icon('fileCheck')}检测记录 <span class="count">${tasks.length}</span></button>
        <button class="tab ${tab === 'orders' ? 'active' : ''}" data-tab="orders">${icon('creditCard')}订单记录 <span class="count">${orders.length}</span></button>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="row-wrap" style="gap:8px;flex:1">
            <div class="search-box" style="min-width:220px;flex:1;max-width:340px">
              ${icon('search')}
              <input class="input" id="records-search" placeholder="${tab === 'tasks' ? '搜索文件名 / 任务编号 / 检测类型' : '搜索订单号 / 用途 / 说明'}" value="${esc(query)}">
            </div>
            ${tab === 'tasks' ? `<select class="select" id="records-filter" style="width:auto;min-width:140px">
              <option value="all">全部状态</option>
              <option value="pending" ${taskFilter === 'pending' ? 'selected' : ''}>待支付</option>
              <option value="active" ${taskFilter === 'active' ? 'selected' : ''}>排队/检测中</option>
              <option value="completed" ${taskFilter === 'completed' ? 'selected' : ''}>已完成</option>
              <option value="failed" ${taskFilter === 'failed' ? 'selected' : ''}>失败/已过期</option>
            </select>` : `<select class="select" id="records-filter" style="width:auto;min-width:140px">
              <option value="all">全部状态</option>
              <option value="pending" ${orderFilter === 'pending' ? 'selected' : ''}>待支付</option>
              <option value="paid" ${orderFilter === 'paid' ? 'selected' : ''}>已支付</option>
              <option value="partially_refunded" ${orderFilter === 'partially_refunded' ? 'selected' : ''}>部分退款</option>
              <option value="refunded" ${orderFilter === 'refunded' ? 'selected' : ''}>已退款</option>
              <option value="cancelled" ${orderFilter === 'cancelled' ? 'selected' : ''}>已取消</option>
            </select>`}
          </div>
        </div>
        <div class="card-body">
          ${tab === 'tasks' ? renderTasks(ft) : renderOrders(fo)}
        </div>
      </div>
      <div class="tiny mt-12">仅展示最近 100 条记录；原文不保存，检测完成后临时文本立即清除。删除记录后报告与片段不可恢复。</div>
    `;

    main.querySelectorAll('[data-tab]').forEach((b) => b.addEventListener('click', () => { tab = b.dataset.tab; draw(); }));
    main.querySelector('#records-search').addEventListener('input', (e) => {
      query = e.target.value.trim();
      const pos = e.target.selectionStart;
      draw();
      const inp = main.querySelector('#records-search');
      if (inp) { inp.focus(); try { inp.setSelectionRange(pos, pos); } catch { /* ignore */ } }
    });
    main.querySelector('#records-filter').addEventListener('change', (e) => {
      if (tab === 'tasks') taskFilter = e.target.value; else orderFilter = e.target.value;
      draw();
    });
    main.querySelector('#records-refresh').addEventListener('click', async (e) => {
      const btn = e.currentTarget; btn.disabled = true; btn.innerHTML = '<span class="spinner"></span>刷新中…';
      try { await loadData(); toast('已刷新', 'success'); draw(); }
      catch (err) { toast(err.message || '刷新失败', 'error'); btn.disabled = false; draw(); }
    });
    bindTaskActions(); bindOrderActions();
  };

  const renderTasks = (items) => {
    if (!items.length) return emptyState('还没有检测记录', tasks.length ? '当前筛选条件下没有匹配的检测记录。' : '上传论文开始第一次四维检测，支持 PaperPass 公共库、公开学术源、自建库与 AIGC 预检。', `<a class="btn btn-primary" href="#/home">${icon('upload')}上传论文</a>`);
    return `<div class="table-wrap"><table class="table">
      <thead><tr><th>检测任务</th><th>类型</th><th>字数/文档</th><th>状态</th><th>费用</th><th>创建时间</th><th style="text-align:right">操作</th></tr></thead>
      <tbody>${items.map((t) => {
        const order = t.order;
        const pending = t.status === 'pending_payment' && order && order.status === 'pending';
        const types = t.kind === 'library_batch'
          ? `<span class="tag tag-violet">${t.mode === 'horizontal' ? '横向互查' : '纵向查重'}</span>`
          : (t.checkTypes || []).map((k) => `<span class="tag tag-blue">${esc(CHECK_SHORT[k] || k)}</span>`).join(' ');
        return `<tr data-task="${esc(t.id)}">
          <td>
            <div class="cell-main">${icon(t.kind === 'library_batch' ? 'layers' : 'fileText')}<div><div class="cell-title">${esc(t.fileName || (t.kind === 'library_batch' ? '批量互查' : '论文检测'))}</div><div class="cell-sub mono">${esc(t.id)}</div></div></div>
          </td>
          <td><div class="row-wrap" style="gap:4px">${types}</div></td>
          <td class="muted small">${t.kind === 'library_batch' ? `${esc(t.documentCount ?? 0)} 篇` : `${esc(t.wordCount ?? 0)} 字`}</td>
          <td>${taskStatusBadge(t.status)}${t.summary?.overallLabel ? `<div class="cell-sub">${esc(t.summary.overallLabel)}</div>` : ''}</td>
          <td>${order ? `${fmtMoney(order.amountCents)}${order.refundedCents ? `<div class="cell-sub" style="color:var(--ok)">已退 ${fmtMoney(order.refundedCents)}</div>` : ''}` : '<span class="muted">套餐次数</span>'}</td>
          <td class="muted small">${fmtDate(t.createdAt)}</td>
          <td style="text-align:right"><div class="row-actions">
            ${pending ? `<a class="btn btn-primary btn-sm" href="#/pay/${encodeURIComponent(order.orderNo)}">${icon('creditCard')}去支付</a>` : ''}
            ${!pending ? `<a class="btn btn-soft btn-sm" href="#/report/${esc(t.id)}">${icon('eye')}查看</a>` : ''}
            ${order && !pending ? `<button class="btn btn-ghost btn-sm" data-order="${esc(order.orderNo)}">${icon('creditCard')}订单</button>` : ''}
            <button class="btn btn-danger-soft btn-sm" data-del-task="${esc(t.id)}" ${['queued', 'running'].includes(t.status) ? 'disabled title="检测进行中，完成后可删除"' : ''}>${icon('trash')}删除</button>
          </div></td>
        </tr>`;
      }).join('')}</tbody>
    </table></div>`;
  };

  const renderOrders = (items) => {
    if (!items.length) return emptyState('还没有订单', '完成一次检测或购买班级套餐后，订单会显示在这里。', `<a class="btn btn-primary" href="#/home">${icon('upload')}去检测</a>`);
    return `<div class="table-wrap"><table class="table">
      <thead><tr><th>订单号</th><th>用途 / 说明</th><th>金额</th><th>状态</th><th>支付方式</th><th>创建时间</th><th style="text-align:right">操作</th></tr></thead>
      <tbody>${items.map((o) => {
        const target = orderTarget(o);
        return `<tr>
          <td><span class="mono small">${esc(o.orderNo)}</span></td>
          <td><div class="cell-title">${esc(o.purposeLabel || purposeLabel(o.purpose))}</div><div class="cell-sub">${esc(o.description || '—')}</div></td>
          <td><b>${fmtMoney(o.amountCents)}</b>${o.refundedCents ? `<div class="cell-sub" style="color:var(--ok)">已退 ${fmtMoney(o.refundedCents)}</div>` : ''}</td>
          <td>${orderStatusBadge(o.status)}</td>
          <td class="muted small">${esc(o.payMethod || '—')}<br>${esc(o.gateway || '—')}</td>
          <td class="muted small">${fmtDate(o.createdAt)}</td>
          <td style="text-align:right"><div class="row-actions">
            ${o.status === 'pending' ? `<a class="btn btn-primary btn-sm" href="#/pay/${encodeURIComponent(o.orderNo)}">${icon('creditCard')}支付</a>` : ''}
            ${o.status !== 'pending' && target ? `<a class="btn btn-soft btn-sm" href="#${target}">${icon('eye')}查看</a>` : ''}
            <button class="btn btn-ghost btn-sm" data-order="${esc(o.orderNo)}">${icon('list')}详情</button>
          </div></td>
        </tr>`;
      }).join('')}</tbody>
    </table></div>`;
  };

  const bindTaskActions = () => {
    main.querySelectorAll('[data-order]').forEach((b) => b.addEventListener('click', () => {
      const o = orders.find((x) => x.orderNo === b.dataset.order);
      if (o) showOrderDetail(o);
    }));
    main.querySelectorAll('[data-del-task]').forEach((b) => b.addEventListener('click', async () => {
      const ok = await confirmDialog({
        title: '删除这条检测记录？',
        message: '删除后检测报告、命中片段与任务信息将不可恢复；已支付订单的财务字段会保留但不再关联报告。',
        confirmText: '确认删除',
        danger: true,
      });
      if (!ok) return;
      b.disabled = true;
      try {
        await api.del(`/api/check/${encodeURIComponent(b.dataset.delTask)}`);
        toast('检测记录已删除', 'success');
        await loadData(); draw();
      } catch (err) { toast(err.message || '删除失败', 'error'); b.disabled = false; }
    }));
  };

  const bindOrderActions = () => {
    main.querySelectorAll('[data-order]').forEach((b) => b.addEventListener('click', () => {
      const o = orders.find((x) => x.orderNo === b.dataset.order);
      if (o) showOrderDetail(o);
    }));
  };

  draw();
}