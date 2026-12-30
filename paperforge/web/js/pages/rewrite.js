import { icon } from '../icons.js';
import { api, apiDownloadPostForm } from '../api.js';
import { getState, isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin, parseLocation } from '../router.js';
import { esc, fmtMoney, fmtBytes, toast, loadingBox, copyText, footerHtml } from '../ui.js';

const MODES = [
  { key: 'light', label: '轻度润色', desc: '仅替换高频模板化表达，改动最小，尽量保留原句式', cls: 'bg-teal' },
  { key: 'balanced', label: '均衡改写', desc: '模板表达替换 + 标点/长句优化 + 语态转换，推荐', cls: 'bg-blue' },
  { key: 'deep', label: '深度润色', desc: '进一步调整连接方式与语态，改动更明显，请逐句核对原意', cls: 'bg-violet' },
];

function pendingDocxStore() {
  if (!window.__pfPendingDocx) window.__pfPendingDocx = new Map();
  return window.__pfPendingDocx;
}

function textPendingKey(orderNo) { return `pf_rewrite_text_${orderNo}`; }

function saveTextPending(orderNo, text, mode) {
  try { sessionStorage.setItem(textPendingKey(orderNo), JSON.stringify({ text, mode, savedAt: Date.now() })); } catch { /* ignore */ }
}
function readTextPending(orderNo) {
  try {
    const raw = sessionStorage.getItem(textPendingKey(orderNo));
    return raw ? JSON.parse(raw) : null;
  } catch { return null; }
}
function clearTextPending(orderNo) {
  try { sessionStorage.removeItem(textPendingKey(orderNo)); } catch { /* ignore */ }
}

export async function renderRewrite(app) {
  document.title = '辅助改写 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin('/rewrite'); return; }
  const state = getState();
  const route = parseLocation();
  const queryOrderNo = (route.query.get('orderNo') || '').trim();
  const main = mountShell(app, { active: 'rewrite', title: '辅助改写', subtitle: '文本 / Word 论文润色' });

  const unit = state.pricing?.items?.find((i) => i.key === 'rewrite')?.unitPriceCents ?? 0;
  let tab = route.query.get('tab') === 'docx' ? 'docx' : 'text';
  let mode = 'balanced';
  let text = '';
  let docxFile = null;
  let busy = false;
  let activeOrderNo = queryOrderNo || '';
  let orderInfo = null;
  let textResult = null;
  let docxResult = null;
  let restoreNotice = '';

  // 恢复待支付/已支付上下文
  if (queryOrderNo) {
    try {
      const res = await api.get(`/api/orders/${encodeURIComponent(queryOrderNo)}`);
      orderInfo = res.order;
      const pendingText = readTextPending(queryOrderNo);
      const pendingDocx = pendingDocxStore().get(queryOrderNo);
      if (pendingText || (orderInfo.meta?.mode && !pendingDocx && orderInfo.meta?.wordCount && orderInfo.description?.includes('模式'))) {
        if (pendingText) { tab = 'text'; text = pendingText.text || ''; mode = pendingText.mode || mode; }
      }
      if (pendingDocx) { tab = 'docx'; docxFile = pendingDocx.file; mode = pendingDocx.mode || mode; }
      if (orderInfo.status === 'pending') {
        restoreNotice = `订单 ${queryOrderNo} 尚未支付，支付完成后会自动回到本页恢复待改写内容。`;
      } else if (orderInfo.status === 'paid' && orderInfo.consumedAt) {
        restoreNotice = '该改写订单已使用过，如需继续改写请重新提交并创建新订单。';
        activeOrderNo = '';
      } else if (orderInfo.status !== 'paid') {
        restoreNotice = `订单状态为「${orderInfo.status === 'cancelled' ? '已取消' : orderInfo.status === 'refunded' ? '已退款' : orderInfo.status}」，无法继续使用。`;
        activeOrderNo = '';
      }
    } catch (err) {
      restoreNotice = `订单信息读取失败：${err.message || '订单不存在'}`;
      activeOrderNo = '';
    }
  }

  const draw = () => {
    const chars = text.replace(/\s/g, '').length;
    const estCents = chars ? Math.ceil(chars * unit / 1000) : 0;
    const activePending = activeOrderNo && orderInfo && orderInfo.status === 'pending';
    main.innerHTML = `
      <header class="page-head" style="margin-bottom:16px">
        <div>
          <div class="section-eyebrow">辅助改写 · 只改表达，不改原意</div>
          <h1 style="margin-top:8px">换一种说法，把意思说清楚。</h1>
          <div class="sub">针对模板化表达、重复句式与生硬衔接做可解释润色，自动保护数字、单位、引用标注、引号内容与专有名词；支持粘贴文本或上传 Word 文档。</div>
        </div>
        <div class="page-actions">
          <span class="promise-chip">${icon('lock')}原文本不保存</span>
          <span class="promise-chip">${icon('fileText')}Word 按段保留格式</span>
        </div>
      </header>
      ${restoreNotice ? `<div class="banner ${activePending ? 'banner-warn' : 'banner-info'} mb-16">${icon(activePending ? 'creditCard' : 'info')}<div style="flex:1">${esc(restoreNotice)}</div>${activePending ? `<a class="btn btn-primary btn-sm" href="#/pay/${encodeURIComponent(activeOrderNo)}">${icon('arrowRight')}去支付</a>` : ''}</div>` : ''}
      ${activeOrderNo && orderInfo && orderInfo.status === 'paid' && !orderInfo.consumedAt ? `<div class="banner banner-success mb-16">${icon('check')}<div>订单 <span class="mono">${esc(activeOrderNo)}</span> 已支付，可继续完成本次改写（请使用与下单时相同的原文与模式）。</div></div>` : ''}
      <div class="tabs mb-16" id="rw-tabs">
        <button class="tab ${tab === 'text' ? 'active' : ''}" data-rtab="text">${icon('edit')}文本改写</button>
        <button class="tab ${tab === 'docx' ? 'active' : ''}" data-rtab="docx">${icon('fileText')}Word 文档改写</button>
      </div>
      <div id="rw-body"></div>
      ${footerHtml()}
    `;
    main.querySelectorAll('[data-rtab]').forEach((b) => b.addEventListener('click', () => {
      if (busy) return;
      tab = b.dataset.rtab;
      draw();
    }));
    const body = main.querySelector('#rw-body');
    if (tab === 'text') drawText(body, estCents, chars);
    else drawDocx(body);
  };

  const modeCardsHtml = (name) => `<div class="row-wrap" id="${name}-modes" style="gap:10px">
    ${MODES.map((m) => `<label class="plan-item ${mode === m.key ? 'selected' : ''}" data-mode="${m.key}" style="flex:1;min-width:200px">
      <input type="radio" name="${name}-mode" value="${m.key}" ${mode === m.key ? 'checked' : ''}>
      <span class="plan-check">${icon('check')}</span>
      <span class="plan-body"><span class="plan-title">${esc(m.label)}</span><span class="plan-desc">${esc(m.desc)}</span></span>
    </label>`).join('')}
  </div>`;

  const bindModeCards = (body, name) => {
    body.querySelectorAll(`#${name}-modes .plan-item`).forEach((label) => {
      const radio = label.querySelector('input');
      label.addEventListener('click', (e) => {
        if (e.target !== radio) { e.preventDefault(); radio.checked = true; }
        mode = radio.value;
        body.querySelectorAll(`#${name}-modes .plan-item`).forEach((x) => x.classList.toggle('selected', x.dataset.mode === mode));
        if (name === 'rwtext') updateTextEstimate();
      });
    });
  };

  let updateTextEstimate = () => {};

  // ---------------- 文本改写 ----------------
  const drawText = (body, estCents, chars) => {
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>粘贴需要润色的论文段落</h3><div class="hint">单次最多 60000 个字符；自动保护数字、引用标注 [1]、引号内容与常见专有名词</div></div></div>
          <div class="card-body">
            <div id="rw-text-notice"></div>
            <textarea class="textarea" id="rw-text" style="min-height:240px;line-height:1.8" maxlength="60000" placeholder="把需要改写的段落粘贴到这里……&#10;&#10;例如：随着信息技术的不断发展，高校教学管理面临着新的机遇与挑战。本文旨在探讨……">${esc(text)}</textarea>
            <div class="between mt-8">
              <span class="tiny" id="rw-char-count">${chars} 个非空白字符（约 ${chars} 字）</span>
              ${text ? `<button class="btn btn-ghost btn-sm" id="rw-clear">${icon('x')}清空</button>` : ''}
            </div>
            <div class="field-label mt-16 mb-12">选择改写强度</div>
            ${modeCardsHtml('rwtext')}
            <div id="rw-estimate" class="mt-16"></div>
            <div id="rw-error" class="form-error hidden mt-12"></div>
            <button class="btn btn-primary btn-lg btn-block mt-16" id="rw-text-submit">${icon('wand')}开始辅助改写</button>
          </div>
        </section>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('shield')} 改写原则与边界</h3>
            <ul class="tips-list mt-8">
              <li>${icon('check')}<span>只改表达方式，不改事实、观点、数据与结论。</span></li>
              <li>${icon('check')}<span>自动保护引用标注、数字、百分比、英文缩写与引号内容。</span></li>
              <li>${icon('check')}<span>简单句与无法无损改写的内容会原样保留，并在变更记录中说明。</span></li>
              <li>${icon('alert')}<span>不承诺“保证降重”或“保证降低 AI 率”，结果需你逐句核对。</span></li>
            </ul>
          </section>
          <section class="card card-pad">
            <h3 style="font-size:15px">计费</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">改写单价</span><span class="v">${fmtMoney(unit)} / 千字</span></div>
              <div class="kv-row"><span class="k">当前预估</span><span class="v"><b id="rw-est-text">${chars ? fmtMoney(estCents) : '—'}</b></span></div>
            </div>
            <div class="tiny mt-12">按非空白字符数向上取整计费；同一订单仅可使用一次，改写失败不消耗订单。</div>
          </section>
        </aside>
      </div>
      <div id="rw-text-result" class="mt-16"></div>`;

    const ta = body.querySelector('#rw-text');
    const countEl = body.querySelector('#rw-char-count');
    const errEl = body.querySelector('#rw-error');
    const estBox = body.querySelector('#rw-estimate');
    const estText = body.querySelector('#rw-est-text');
    const submitBtn = body.querySelector('#rw-text-submit');

    const refresh = () => {
      const c = ta.value.replace(/\s/g, '').length;
      countEl.textContent = `${c} 个非空白字符（约 ${c} 字）`;
      const cents = c ? Math.ceil(c * unit / 1000) : 0;
      if (estText) estText.textContent = c ? fmtMoney(cents) : '—';
      if (activeOrderNo && orderInfo?.status === 'paid' && !orderInfo.consumedAt) {
        estBox.innerHTML = `<div class="banner banner-info">${icon('check')}<div>使用已支付订单 <span class="mono">${esc(activeOrderNo)}</span> 完成本次改写，无需再次付款（原文与模式需与下单时一致）。</div></div>`;
        submitBtn.innerHTML = `${icon('wand')}使用已支付订单完成改写`;
      } else {
        estBox.innerHTML = c ? `<div class="card" style="background:#fafbff;box-shadow:none"><div class="card-body" style="padding:14px 15px">
          <div class="between" style="margin-bottom:6px"><span class="small muted">${c} 字 × ${fmtMoney(unit)}/千字</span><span class="small">${fmtMoney(cents)}</span></div>
          <div class="between"><b>预估费用</b><b class="pay-amount" style="font-size:21px">${fmtMoney(cents)}</b></div>
          <div class="tiny mt-8">提交后按实际字符数精确计价；0 元时直接改写，无需支付。</div>
        </div></div>` : '';
        submitBtn.innerHTML = `${icon('wand')}${c ? `开始辅助改写（约 ${fmtMoney(cents)}）` : '开始辅助改写'}`;
      }
    };
    updateTextEstimate = () => {
      if (!ta?.isConnected) return;
      text = ta.value;
      refresh();
    };
    ta.addEventListener('input', () => { text = ta.value; refresh(); });
    body.querySelector('#rw-clear')?.addEventListener('click', (e) => {
      text = ''; ta.value = ''; errEl.classList.add('hidden');
      body.querySelector('#rw-text-result').innerHTML = '';
      e.currentTarget.remove();
      refresh();
    });
    bindModeCards(body, 'rwtext');
    refresh();
    if (textResult) renderTextResult(body.querySelector('#rw-text-result'), textResult);

    submitBtn.addEventListener('click', async () => {
      if (busy) return;
      errEl.classList.add('hidden');
      const t = ta.value;
      if (!t.trim()) { errEl.textContent = '请先粘贴需要改写的文本'; errEl.classList.remove('hidden'); return; }
      if (t.replace(/\s/g, '').length === 0) { errEl.textContent = '文本内容为空'; errEl.classList.remove('hidden'); return; }
      busy = true;
      submitBtn.disabled = true;
      const orig = submitBtn.innerHTML;
      submitBtn.innerHTML = '<span class="spinner"></span>正在改写，请稍候…';
      try {
        const payload = { text: t, mode };
        if (activeOrderNo && orderInfo?.status === 'paid' && !orderInfo.consumedAt) payload.orderNo = activeOrderNo;
        const res = await api.post('/api/rewrite', payload);
        textResult = res;
        text = t;
        activeOrderNo = '';
        orderInfo = null;
        restoreNotice = '';
        busy = false;
        toast('辅助改写完成，请逐句核对结果', 'success');
        draw();
        const resultEl = main.querySelector('#rw-text-result');
        resultEl?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      } catch (err) {
        busy = false;
        if (err.status === 402 && err.code === 'payment_required' && err.payload?.orderNo) {
          const orderNo = err.payload.orderNo;
          saveTextPending(orderNo, t, mode);
          toast('文本已暂存，请完成支付后继续改写', 'info');
          navigate(`/pay/${encodeURIComponent(orderNo)}`);
          return;
        }
        if (['rewrite_mismatch', 'order_consumed', 'order_not_usable'].includes(err.code)) {
          activeOrderNo = '';
          orderInfo = null;
          try { history.replaceState(null, '', '#/rewrite'); } catch { /* ignore */ }
          restoreNotice = `${err.message || '订单不可用'}（已切换为新订单模式）`;
          busy = false;
          draw();
          main.querySelector('#rw-error')?.classList.remove('hidden');
          const e2 = main.querySelector('#rw-error'); if (e2) { e2.textContent = err.message || '订单不可用，请重新提交'; }
          return;
        }
        errEl.textContent = err.message || '改写失败，请稍后重试';
        errEl.classList.remove('hidden');
        submitBtn.disabled = false;
        submitBtn.innerHTML = orig;
      }
    });
  };

  const renderTextResult = (container, res) => {
    if (!container || !res) return;
    const heur = res.heuristics || {};
    const stats = res.stats || {};
    const changes = Array.isArray(res.changes) ? res.changes : [];
    const disclaimers = Array.isArray(res.disclaimers) ? res.disclaimers : [];
    container.innerHTML = `
      <section class="card">
        <div class="card-head">
          <div><h3>${icon('sparkles')} 改写结果</h3><div class="hint">引擎：${esc(res.engineLabel || res.engine || '本地规则改写')} · 模式：${esc(MODES.find((m) => m.key === res.mode)?.label || res.mode || '')}</div></div>
          <div class="row-wrap" style="gap:6px">
            <span class="tag ${res.changed ? 'tag-teal' : 'tag-amber'}">${res.changed ? `已修改 ${esc(res.changesCount ?? 0)} 处` : '未产生改动'}</span>
            ${res.paid ? `<span class="tag tag-blue">${res.chargedCents ? `已支付 ${fmtMoney(res.chargedCents)}` : '免费'}</span>` : ''}
          </div>
        </div>
        <div class="card-body">
          ${res.warning ? `<div class="banner banner-warn mb-12">${icon('alert')}<div>${esc(res.warning)}</div></div>` : ''}
          ${!res.changed ? `<div class="banner banner-info mb-12">${icon('info')}<div>当前文本未匹配到可安全替换的模板化表达，可尝试提高改写强度，或手动润色。你的订单未被消耗（如已支付）。</div></div>` : ''}
          <div class="metric-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
            <div class="metric-card low"><div class="metric-head"><span>字符变化</span></div><div class="metric-value" style="font-size:20px">${esc(stats.charsBefore ?? '—')} → ${esc(stats.charsAfter ?? '—')}</div><div class="metric-sub">段落 ${esc(stats.paragraphsBefore ?? '—')} → ${esc(stats.paragraphsAfter ?? '—')}</div></div>
            <div class="metric-card low"><div class="metric-head"><span>改动段落</span></div><div class="metric-value" style="font-size:20px">${esc(res.changedParagraphs ?? 0)}</div><div class="metric-sub">共 ${esc(res.changesCount ?? 0)} 处替换</div></div>
            <div class="metric-card mid"><div class="metric-head"><span>模板化启发式（前）</span></div><div class="metric-value" style="font-size:20px">${esc(heur.aigcBefore ?? '—')}</div><div class="metric-sub">仅供参考</div></div>
            <div class="metric-card low"><div class="metric-head"><span>模板化启发式（后）</span></div><div class="metric-value" style="font-size:20px">${esc(heur.aigcAfter ?? '—')}</div><div class="metric-sub">${esc(heur.note || '不代表第三方结论')}</div></div>
          </div>
          <div class="subhead">改写后文本</div>
          <textarea class="textarea rw-result-text" id="rw-result-text" style="min-height:220px;line-height:1.85">${esc(res.rewrittenText || '')}</textarea>
          <div class="row-wrap mt-12">
            <button class="btn btn-primary" id="rw-copy">${icon('copy')}复制结果</button>
            <button class="btn btn-ghost" id="rw-download-txt">${icon('download')}下载 TXT</button>
            <button class="btn btn-ghost" id="rw-use-as-input">${icon('refresh')}以结果继续改写</button>
          </div>
          ${changes.length ? `<details class="details-box mt-16" open><summary>${icon('list')}变更明细（${changes.length} 处）</summary>
            <div class="table-wrap"><table class="table"><thead><tr><th>类型</th><th>原文</th><th>改写后</th><th>原因</th></tr></thead>
            <tbody>${changes.map((c) => `<tr><td><span class="tag tag-blue">${esc(c.type || '改写')}</span></td><td>${esc(c.original || '')}</td><td>${esc(c.replacement || '')}</td><td class="muted small">${esc(c.reason || '')}</td></tr>`).join('')}</tbody></table></div>
          </details>` : ''}
          ${disclaimers.length ? `<div class="disclaimer-box mt-16">${icon('shield')}<div>${disclaimers.map((d) => `<div>· ${esc(d)}</div>`).join('')}</div></div>` : ''}
        </div>
      </section>`;

    const resultTa = container.querySelector('#rw-result-text');
    container.querySelector('#rw-copy')?.addEventListener('click', () => copyText(resultTa.value, '改写结果已复制'));
    container.querySelector('#rw-download-txt')?.addEventListener('click', () => {
      const blob = new Blob([`\uFEFF${resultTa.value}`], { type: 'text/plain;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = `paperforge-rewrite-${res.orderNo || Date.now()}.txt`;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    });
    container.querySelector('#rw-use-as-input')?.addEventListener('click', () => {
      text = resultTa.value;
      textResult = null;
      draw();
      main.querySelector('#rw-text')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  };

  // ---------------- Word 改写 ----------------
  const drawDocx = (body) => {
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>上传 Word 论文（.docx）</h3><div class="hint">保持标题、图表、公式、参考文献与格式不变，只改写普通正文段落；单次最多约 60000 字符</div></div></div>
          <div class="card-body">
            <div class="dropzone" id="rw-docx-dropzone" tabindex="0" role="button">
              <input type="file" id="rw-docx-file" accept=".docx" aria-label="选择 Word 文档">
              <div class="dz-icon">${icon('upload')}</div>
              <div class="dz-title">拖拽 .docx 文件到这里，或点击选择</div>
              <div class="dz-sub">仅支持 .docx（旧版 .doc 请先另存为 .docx）；输出改写后的 Word 文件并附改写报告</div>
            </div>
            <div id="rw-docx-selected" class="mt-12"></div>
            <div class="field-label mt-16 mb-12">选择改写强度</div>
            ${modeCardsHtml('rwdocx')}
            <div class="mt-16" id="rw-docx-notice"></div>
            <div id="rw-docx-error" class="form-error hidden mt-12"></div>
            <button class="btn btn-primary btn-lg btn-block mt-16" id="rw-docx-submit">${icon('wand')}上传并改写 Word 文档</button>
          </div>
        </section>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('fileText')} Word 改写规则</h3>
            <ul class="tips-list mt-8">
              <li>${icon('check')}<span>自动识别并跳过标题、图表题注、表格、公式与参考文献段落。</span></li>
              <li>${icon('check')}<span>只替换普通正文中的模板化表达，保留原有段落与字符格式。</span></li>
              <li>${icon('check')}<span>订单与文件内容哈希绑定；支付后需重新选择<b>同一个文件</b>继续（刷新页面会丢失本地文件）。</span></li>
              <li>${icon('alert')}<span>改写结果需逐句核对；不承诺降重/降 AI 率。</span></li>
            </ul>
          </section>
          <section class="card card-pad">
            <h3 style="font-size:15px">计费</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">改写单价</span><span class="v">${fmtMoney(unit)} / 千字</span></div>
              <div class="kv-row"><span class="k">计费依据</span><span class="v">服务器解析全文后精确计算</span></div>
            </div>
            <div class="tiny mt-12">与文本改写共用单价；按全文解析字符数计费，失败不消耗订单。</div>
          </section>
        </aside>
      </div>
      <div id="rw-docx-result" class="mt-16"></div>`;

    const dz = body.querySelector('#rw-docx-dropzone');
    const input = body.querySelector('#rw-docx-file');
    const selectedEl = body.querySelector('#rw-docx-selected');
    const errEl = body.querySelector('#rw-docx-error');
    const submitBtn = body.querySelector('#rw-docx-submit');
    const noticeEl = body.querySelector('#rw-docx-notice');
    const resultBox = body.querySelector('#rw-docx-result');

    const updateSelected = () => {
      if (docxFile) {
        selectedEl.innerHTML = `<div class="selected-file">
          <div class="file-ic">${icon('fileText')}</div>
          <div class="file-meta"><div class="file-name">${esc(docxFile.name)}</div><div class="file-size">${fmtBytes(docxFile.size)} · Word 文档</div></div>
          <button class="icon-btn" id="rw-docx-remove" aria-label="移除文件">${icon('x')}</button>
        </div>`;
        selectedEl.querySelector('#rw-docx-remove').addEventListener('click', () => { docxFile = null; input.value = ''; updateSelected(); });
      } else selectedEl.innerHTML = '';
      const paidReady = activeOrderNo && orderInfo?.status === 'paid' && !orderInfo.consumedAt;
      noticeEl.innerHTML = paidReady ? `<div class="banner banner-info">${icon('check')}<div>使用已支付订单 <span class="mono">${esc(activeOrderNo)}</span> 继续改写：请选择与下单时相同的 .docx 文件与改写强度。</div></div>` : '';
      submitBtn.innerHTML = paidReady ? `${icon('wand')}使用已支付订单改写 Word${docxFile ? `（${esc(docxFile.name)}）` : ''}` : `${icon('wand')}上传并改写 Word 文档`;
    };
    const acceptFile = (f) => {
      errEl.classList.add('hidden');
      if (!f) return;
      if (!f.name.toLowerCase().endsWith('.docx')) { errEl.textContent = '仅支持 .docx 格式，旧版 .doc 请先另存为 .docx'; errEl.classList.remove('hidden'); return; }
      if (f.size === 0) { errEl.textContent = '文件为空，请重新选择'; errEl.classList.remove('hidden'); return; }
      docxFile = f;
      updateSelected();
    };
    input.addEventListener('change', () => acceptFile(input.files?.[0]));
    ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('dragover'); }));
    ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('dragover'); }));
    dz.addEventListener('drop', (e) => acceptFile(e.dataTransfer?.files?.[0]));
    dz.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
    bindModeCards(body, 'rwdocx');
    updateSelected();
    if (docxResult) renderDocxResult(resultBox, docxResult);

    const submitDocx = async () => {
      if (busy) return;
      errEl.classList.add('hidden');
      if (!docxFile) { errEl.textContent = '请先选择需要改写的 .docx 文件'; errEl.classList.remove('hidden'); return; }
      busy = true;
      submitBtn.disabled = true;
      const orig = submitBtn.innerHTML;
      submitBtn.innerHTML = '<span class="spinner"></span>正在解析并改写 Word 文档，请稍候…';
      try {
        const fd = new FormData();
        fd.append('file', docxFile, docxFile.name);
        fd.append('mode', mode);
        if (activeOrderNo && orderInfo?.status === 'paid' && !orderInfo.consumedAt) fd.append('orderNo', activeOrderNo);
        const { headers, name } = await apiDownloadPostForm('/api/rewrite/docx', fd, `paperforge-rewritten-${docxFile.name}`);
        let report = null;
        const rawHeader = headers.get('X-PaperForge-Rewrite-Report');
        if (rawHeader) {
          try { report = JSON.parse(decodeURIComponent(rawHeader)); } catch { report = null; }
        }
        const usedOrder = activeOrderNo;
        pendingDocxStore().delete(usedOrder);
        docxResult = { fileName: name, report: report || {}, mode, usedOrder };
        activeOrderNo = '';
        orderInfo = null;
        restoreNotice = '';
        busy = false;
        toast('Word 改写完成，文件已开始下载', 'success');
        draw();
        main.querySelector('#rw-docx-result')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
      } catch (err) {
        busy = false;
        if (err.status === 402 && err.code === 'payment_required' && err.payload?.orderNo) {
          const orderNo = err.payload.orderNo;
          pendingDocxStore().set(orderNo, { file: docxFile, mode });
          toast('文档已暂存，请完成支付后继续改写（请勿关闭当前页面）', 'info');
          navigate(`/pay/${encodeURIComponent(orderNo)}`);
          return;
        }
        if (['rewrite_mismatch', 'order_consumed', 'order_not_usable'].includes(err.code)) {
          activeOrderNo = '';
          orderInfo = null;
          restoreNotice = `${err.message || '订单不可用'}（已切换为新订单模式）`;
          busy = false;
          draw();
          const e2 = main.querySelector('#rw-docx-error');
          if (e2) { e2.textContent = err.message || '订单不可用，请重新提交'; e2.classList.remove('hidden'); }
          return;
        }
        errEl.textContent = err.message || 'Word 改写失败，请稍后重试';
        errEl.classList.remove('hidden');
        submitBtn.disabled = false;
        submitBtn.innerHTML = orig;
      }
    };
    submitBtn.addEventListener('click', submitDocx);
  };

  const renderDocxResult = (container, res) => {
    if (!container || !res) return;
    const rep = res.report || {};
    container.innerHTML = `<section class="card">
      <div class="card-head">
        <div><h3>${icon('sparkles')} Word 改写结果</h3><div class="hint">文件：${esc(res.fileName)} · 模式：${esc(MODES.find((m) => m.key === (rep.mode || res.mode))?.label || rep.mode || res.mode || '')}</div></div>
        <div class="row-wrap" style="gap:6px">
          <span class="tag ${rep.changed ? 'tag-teal' : 'tag-amber'}">${rep.changed ? `已修改 ${esc(rep.changesCount ?? 0)} 处` : '未产生改动'}</span>
          ${rep.chargedCents ? `<span class="tag tag-blue">已支付 ${fmtMoney(rep.chargedCents)}</span>` : '<span class="tag tag-blue">免费</span>'}
          ${rep.fallback ? '<span class="tag tag-amber">已回退本地规则</span>' : ''}
        </div>
      </div>
      <div class="card-body">
        <div class="banner banner-success mb-12">${icon('download')}<div>改写后的 Word 文件已开始下载：<b>${esc(res.fileName)}</b>（若未自动下载，请检查浏览器下载权限后重新提交或使用 CLI）。</div></div>
        ${rep.warning ? `<div class="banner banner-warn mb-12">${icon('alert')}<div>${esc(rep.warning)}</div></div>` : ''}
        <div class="metric-grid" style="grid-template-columns:repeat(4,minmax(0,1fr))">
          <div class="metric-card low"><div class="metric-head"><span>处理字数</span></div><div class="metric-value" style="font-size:20px">${esc(rep.wordCount ?? '—')}</div><div class="metric-sub">解析全文字数</div></div>
          <div class="metric-card low"><div class="metric-head"><span>改动段落</span></div><div class="metric-value" style="font-size:20px">${esc(rep.changedParagraphs ?? 0)}</div><div class="metric-sub">仅普通正文段落</div></div>
          <div class="metric-card low"><div class="metric-head"><span>替换处数</span></div><div class="metric-value" style="font-size:20px">${esc(rep.changesCount ?? 0)}</div><div class="metric-sub">模板化表达替换</div></div>
          <div class="metric-card low"><div class="metric-head"><span>改写引擎</span></div><div class="metric-value" style="font-size:20px">${esc(rep.engine === 'llm' ? '大模型辅助' : '本地规则')}</div><div class="metric-sub">${rep.orderNo ? `订单 ${esc(rep.orderNo)}` : '0 元订单'}</div></div>
        </div>
        ${rep.warning ? '' : ''}
        ${(rep.disclaimers || []).length ? `<div class="disclaimer-box mt-16">${icon('shield')}<div>${rep.disclaimers.map((d) => `<div>· ${esc(d)}</div>`).join('')}</div></div>` : `<div class="disclaimer-box mt-16">${icon('shield')}<div>· 改写结果仅为辅助表达建议，请逐句核对事实、术语、引用与数字是否被正确保留。</div></div>`}
        <div class="tiny mt-12">标题、图表、公式、表格与参考文献段落保持原样。请在 Word/WPS 中打开改写文件复核后再使用。</div>
      </div>
    </section>`;
  };

  draw();

  // 已支付订单自动恢复待改写内容
  if (activeOrderNo && orderInfo && orderInfo.status === 'paid' && !orderInfo.consumedAt) {
    const pendingText = readTextPending(activeOrderNo);
    const pendingDocx = pendingDocxStore().get(activeOrderNo);
    if (tab === 'text' && pendingText && text) {
      setTimeout(() => main.querySelector('#rw-text-submit')?.click(), 150);
    } else if (tab === 'docx' && pendingDocx && docxFile) {
      setTimeout(() => main.querySelector('#rw-docx-submit')?.click(), 150);
    } else {
      main.querySelector('#rw-tab-body')?.scrollIntoView?.({ block: 'nearest' });
    }
  }
}