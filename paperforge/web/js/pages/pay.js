import { icon } from '../icons.js';
import { api, ApiError } from '../api.js';
import { getState, isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin } from '../router.js';
import { esc, fmtMoney, fmtDate, orderStatusBadge, purposeLabel, toast, footerHtml, copyText, loadingBox, errorBox } from '../ui.js';

function paymentTarget(order) {
  if (order.purpose === 'rewrite') return `/rewrite?orderNo=${encodeURIComponent(order.orderNo || '')}`;
  if (order.purpose === 'class_package') {
    const lid = order.meta?.libraryId;
    return lid ? `/library/${lid}` : '/libraries';
  }
  const tid = order.task?.id || order.taskId || order.meta?.taskId;
  if (tid) return `/report/${tid}`;
  return '/records';
}

export async function renderPay(app, orderNo) {
  document.title = '订单支付 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin(`/pay/${orderNo}`); return; }
  const state = getState();
  const main = mountShell(app, { active: 'pay', title: '订单支付', subtitle: orderNo });
  main.innerHTML = `<div class="pay-card" id="pay-root">${loadingBox('正在加载订单信息…')}</div>`;
  const root = main.querySelector('#pay-root');
  let alive = true;
  let pollTimer = null;
  window.__pfPageCleanup = () => { alive = false; if (pollTimer) clearTimeout(pollTimer); };

  const loadOrder = async () => {
    const res = await api.get(`/api/orders/${encodeURIComponent(orderNo)}`);
    return { order: res.order, task: res.task };
  };

  const render = (order, task, payResult = null, notice = '') => {
    window.__pfPageCleanup = () => { alive = false; if (pollTimer) clearTimeout(pollTimer); };
    const items = order.items || [];
    const status = order.status;
    const isPending = status === 'pending';
    const isPaid = ['paid', 'partially_refunded', 'refunded'].includes(status);
    const mock = state.paymentGateway === 'mock';
    const meta = order.meta || {};
    const qrText = payResult?.qrText || meta.qrText || '';
    const payUrl = payResult?.payUrl || meta.payUrl || '';
    const savedMethod = payResult?.payMethod || meta.payMethod || 'wechat';
    const externalUrl = /^https?:\/\//i.test(payUrl) ? payUrl : '';
    const payMethodOptions = [
      { key: 'wechat', label: '微信支付', sub: '推荐 · 微信扫码 / 手机支付', icon: 'qr', cls: 'bg-green', color: '#0d9f6e' },
      { key: 'alipay', label: '支付宝', sub: '电脑网站支付', icon: 'creditCard', cls: 'bg-blue', color: '#1677ff' },
    ];

    root.innerHTML = `
      <div class="between mb-16">
        <a class="btn btn-ghost btn-sm" href="#/records">${icon('arrowLeft')}返回我的记录</a>
        <div class="small muted">订单号：<span class="mono">${esc(order.orderNo)}</span></div>
      </div>
      <section class="card">
        <div class="card-head">
          <div><h3>${esc(purposeLabel(order.purpose))}订单</h3><div class="hint">${esc(order.description || '')}</div></div>
          ${orderStatusBadge(status)}
        </div>
        <div class="card-body">
          ${notice ? `<div class="banner ${status === 'cancelled' ? 'banner-warn' : 'banner-info'} mb-16">${icon(status === 'cancelled' ? 'alert' : 'check')}<div>${esc(notice)}</div></div>` : ''}
          <div class="between" style="align-items:flex-end;gap:16px">
            <div>
              <div class="small muted">应付金额</div>
              <div class="pay-amount">${fmtMoney(order.amountCents)}</div>
              ${order.refundedCents > 0 ? `<div class="small mt-4" style="color:var(--ok)">已退款 ${fmtMoney(order.refundedCents)}${order.refundReason ? ` · ${esc(order.refundReason)}` : ''}</div>` : ''}
            </div>
            <div style="text-align:right" class="small muted">
              <div>创建时间：${fmtDate(order.createdAt)}</div>
              ${order.paidAt ? `<div>支付时间：${fmtDate(order.paidAt)}</div>` : ''}
              ${task ? `<div>检测文件：${esc(task.fileName || '—')} · ${esc(task.wordCount || 0)} 字</div>` : ''}
            </div>
          </div>

          ${items.length ? `<div class="table-wrap mt-16"><table class="table">
            <thead><tr><th>计费项</th><th>计价方式</th><th style="text-align:right">金额</th></tr></thead>
            <tbody>${items.map((it) => `<tr>
              <td>${esc(it.label || it.key)}</td>
              <td class="muted small">${it.unit === 'per_document' ? `${esc(it.billedUnits || 1)} 篇 × ${fmtMoney(it.unitPriceCents)}/篇` : it.unit === 'package' ? '班级套餐（50 次互查额度）' : `${esc(it.billedUnits || 0)} 字 × ${fmtMoney(it.unitPriceCents)}/千字`}${it.rawAmountCents !== it.amountCents ? ` · 折后 ${fmtMoney(it.amountCents)}` : ''}</td>
              <td style="text-align:right;font-weight:600">${fmtMoney(it.amountCents)}</td>
            </tr>`).join('')}</tbody>
          </table></div>` : ''}
          ${items.length && items.reduce((s, i) => s + (i.rawAmountCents || 0), 0) !== items.reduce((s, i) => s + (i.amountCents || 0), 0) ? `<div class="tiny mt-8" style="text-align:right">已包含组合折扣 · 失败项按折后金额自动退款</div>` : ''}

          <div class="mt-24" id="pay-action-area"></div>
        </div>
      </section>
      <div class="site-footer" style="border:0;margin-top:16px">
        <div class="row" style="gap:8px">${icon('shield')}支付由平台配置的支付网关处理；失败项与未完成检测自动按项退款</div>
        <a href="#/privacy">隐私与数据处理说明</a>
      </div>`;

    const actionArea = root.querySelector('#pay-action-area');

    if (isPending) {
      if (mock) {
        actionArea.innerHTML = `
          <div class="banner banner-warn mb-16">${icon('alert')}<div><b>演示支付模式（Mock）：</b>当前未接入真实收款通道，点击“模拟支付成功”不会产生真实扣款；支付回调仍需通过 HMAC 验签，流程与正式环境一致。</div></div>
          <div class="row-wrap">
            <button class="btn btn-primary btn-lg" id="pay-mock-btn">${icon('creditCard')}模拟支付成功 ${fmtMoney(order.amountCents)}</button>
            <a class="btn btn-ghost" href="/pay/mock/${encodeURIComponent(order.orderNo)}" target="_blank" rel="noopener">${icon('external')}打开演示收银台</a>
          </div>
          <div class="small muted mt-12">正式上线请在管理后台配置微信支付 V3 / 支付宝 / 易支付网关，并关闭演示模式。</div>`;
        actionArea.querySelector('#pay-mock-btn').addEventListener('click', async (e) => {
          const btn = e.currentTarget;
          btn.disabled = true;
          const orig = btn.innerHTML;
          btn.innerHTML = '<span class="spinner"></span>正在确认支付…';
          try {
            await api.post(`/api/orders/${encodeURIComponent(order.orderNo)}/mock-pay`, {});
            toast('支付成功', 'success');
            await onPaid(order);
          } catch (err) {
            toast(err.message || '支付失败', 'error');
            btn.disabled = false; btn.innerHTML = orig;
          }
        });
      } else {
        let method = savedMethod === 'alipay' ? 'alipay' : 'wechat';
        actionArea.innerHTML = `
          <div class="field-label mb-12">选择支付方式</div>
          <div class="pay-methods" id="pay-methods">
            ${payMethodOptions.map((m) => `<label class="pay-method ${method === m.key ? 'selected' : ''}" data-method="${m.key}">
              <input type="radio" name="payMethod" value="${m.key}" ${method === m.key ? 'checked' : ''}>
              <span class="pm-icon ${m.cls}" style="color:${m.color}">${icon(m.icon)}</span>
              <span style="flex:1"><strong>${m.label}</strong><span>${m.sub}</span></span>
              <span class="plan-check" style="margin-top:0">${icon('check')}</span>
            </label>`).join('')}
          </div>
          <div class="row-wrap mt-16">
            <button class="btn btn-primary btn-lg" id="pay-create-btn">${icon('arrowRight')}${payResult ? '重新获取支付信息' : '生成支付信息'}</button>
            ${payResult ? `<a class="btn btn-ghost" href="#/pay/${encodeURIComponent(order.orderNo)}">${icon('refresh')}刷新订单</a>` : ''}
          </div>
          <div id="pay-result-area" class="mt-16"></div>`;
        actionArea.querySelectorAll('.pay-method').forEach((label) => {
          const input = label.querySelector('input');
          input.addEventListener('change', () => {
            method = input.value;
            actionArea.querySelectorAll('.pay-method').forEach((x) => x.classList.toggle('selected', x.dataset.method === method));
          });
          label.addEventListener('click', (e) => { if (e.target !== input) { e.preventDefault(); input.checked = true; input.dispatchEvent(new Event('change', { bubbles: true })); } });
        });
        const renderPayResult = (res) => {
          const area = actionArea.querySelector('#pay-result-area');
          const result = res || { payUrl, qrText, payMethod: savedMethod, gateway: order.gateway };
          if (!result || (!result.payUrl && !result.qrText)) { area.innerHTML = '<div class="form-tip">正在等待支付信息…</div>'; return; }
          const ext = /^https?:\/\//i.test(result.payUrl || '') ? result.payUrl : '';
          area.innerHTML = `<div class="pay-result-box">
            <div class="strong mb-8">${result.gateway === 'wechat' || result.payMethod === 'wechat' ? '微信支付' : result.gateway === 'alipay' ? '支付宝' : esc(result.gateway || '在线支付')}</div>
            ${ext ? `<div class="mb-12"><a class="btn btn-primary" href="${esc(ext)}" target="_blank" rel="noopener">${icon('external')}前往支付页面</a></div><div class="small muted">在新页面完成支付后，本页会自动检测支付结果。</div>` : ''}
            ${result.qrText ? `<div class="small muted mb-8">请在微信中打开/扫描以下支付链接完成付款：</div><div class="qr-fallback">${esc(result.qrText)}</div>
              <div class="row-wrap mt-12" style="justify-content:center"><button class="btn btn-ghost btn-sm" id="copy-pay-code">${icon('copy')}复制支付链接</button><a class="btn btn-ghost btn-sm" href="${esc(result.qrText)}">${icon('external')}尝试直接打开</a></div>` : ''}
            ${result.payUrl && !ext && !result.qrText ? `<div class="small muted">支付地址：${esc(result.payUrl)}</div>` : ''}
            <div class="row-wrap mt-16" style="justify-content:center"><button class="btn btn-soft" id="pay-refresh-btn">${icon('refresh')}我已完成支付，刷新状态</button></div>
            <div class="tiny mt-8">系统每 2.5 秒自动查询支付结果；请勿重复创建订单或重复支付。</div>
          </div>`;
          area.querySelector('#copy-pay-code')?.addEventListener('click', () => copyText(result.qrText, '支付链接已复制'));
          area.querySelector('#pay-refresh-btn')?.addEventListener('click', async () => {
            const latest = await loadOrder();
            if (latest.order.status !== 'pending') onPaid(latest.order);
            else toast('暂未查询到支付成功，请稍候再试', 'info');
          });
        };
        if (qrText || externalUrl) renderPayResult({ payUrl, qrText, payMethod: savedMethod, gateway: order.gateway });
        else actionArea.querySelector('#pay-result-area').innerHTML = '';
        actionArea.querySelector('#pay-create-btn').addEventListener('click', async (e) => {
          const btn = e.currentTarget;
          btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>正在创建支付…';
          try {
            const res = await api.post(`/api/orders/${encodeURIComponent(order.orderNo)}/pay`, { payMethod: method });
            renderPayResult(res);
            toast('支付信息已生成', 'success');
            startPolling();
          } catch (err) {
            toast(err.message || '创建支付失败', 'error');
          } finally {
            btn.disabled = false; btn.innerHTML = orig;
          }
        });
      }
    } else if (isPaid) {
      actionArea.innerHTML = `
        <div class="banner banner-success mb-16">${icon('check')}<div><b>该订单已支付</b>${order.status === 'partially_refunded' ? '，失败项已自动退款。' : order.status === 'refunded' ? '，款项已按规则退款。' : '。'}</div></div>
        <div class="row-wrap">
          <a class="btn btn-primary btn-lg" href="#${paymentTarget(order)}">${icon('arrowRight')}${order.purpose === 'rewrite' ? '继续辅助改写' : order.purpose === 'class_package' ? '返回自建库查看额度' : '查看检测报告'}</a>
          <a class="btn btn-ghost" href="#/records">${icon('fileCheck')}我的记录</a>
        </div>`;
    } else {
      const cancelled = status === 'cancelled';
      actionArea.innerHTML = `
        <div class="banner ${cancelled ? 'banner-warn' : 'banner-info'} mb-16">${icon('alert')}<div><b>${cancelled ? '订单已取消' : '订单已关闭'}</b>${cancelled ? '未支付的临时文本超过有效期或服务已重启，请返回工作台重新上传论文。' : '当前订单不可继续支付，请重新下单。'}</div></div>
        <a class="btn btn-primary" href="#/home">${icon('upload')}重新上传论文</a>`;
    }
  };

  const startPolling = () => {
    if (pollTimer) clearTimeout(pollTimer);
    const tick = async () => {
      if (!alive || !document.getElementById('pay-root')) return;
      try {
        const latest = await loadOrder();
        if (!alive) return;
        if (latest.order.status !== 'pending') {
          if (['paid', 'partially_refunded', 'refunded'].includes(latest.order.status)) { await onPaid(latest.order); return; }
          render(latest.order, latest.task, null, '订单状态已更新');
          return;
        }
      } catch { /* 网络抖动忽略，继续轮询 */ }
      if (alive) pollTimer = setTimeout(tick, 2500);
    };
    pollTimer = setTimeout(tick, 2500);
  };

  const onPaid = async (order) => {
    // 重新拉取订单以获取最新 taskId / 状态
    try {
      const latest = await loadOrder();
      render(latest.order, latest.task, null, '支付成功，正在进入下一步…');
      if (order.purpose === 'class_package') {
        toast('班级套餐已生效，互查额度已到账', 'success');
        setTimeout(() => { if (alive) navigate(paymentTarget(latest.order)); }, 450);
      } else if (order.purpose === 'rewrite') {
        toast('支付成功，正在返回辅助改写', 'success');
        setTimeout(() => { if (alive) navigate(paymentTarget(latest.order)); }, 350);
      } else {
        toast('支付成功，开始检测', 'success');
        setTimeout(() => { if (alive) navigate(paymentTarget(latest.order)); }, 350);
      }
    } catch {
      navigate(paymentTarget(order));
    }
  };

  try {
    const { order, task } = await loadOrder();
    render(order, task);
    if (order.status === 'pending' && state.paymentGateway !== 'mock' && (order.meta?.payUrl || order.meta?.qrText)) startPolling();
  } catch (err) {
    root.innerHTML = errorBox(err.message || '订单加载失败', 'pay-retry');
    root.querySelector('#pay-retry')?.addEventListener('click', () => renderPay(app, orderNo));
    if (err instanceof ApiError && err.status === 404) {
      root.innerHTML += `<div class="mt-16" style="text-align:center"><a class="btn btn-ghost" href="#/records">返回我的记录</a></div>`;
    }
  }
}