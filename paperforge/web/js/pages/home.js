import { icon } from '../icons.js';
import { api } from '../api.js';
import { getState, isLoggedIn, paperpassIsMock } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin } from '../router.js';
import { esc, fmtMoney, fmtBytes, toast, footerHtml, CHECK_LABELS } from '../ui.js';

const CHECK_TYPES = [
  { key: 'paperpass', title: 'PaperPass 公共库', desc: '公共库相似度与片段定位；按千字计费，演示/正式模式以后台配置为准。', tag: '公共库', icon: 'globe', cls: 'bg-blue' },
  { key: 'academic', title: '公开学术源预检', desc: 'OpenAlex / Crossref / Semantic Scholar 题录与摘要比对，快速发现潜在重复。', tag: '零上传全文', icon: 'book', cls: 'bg-teal' },
  { key: 'private', title: '自建库互查', desc: '上传论文与往届库、班级库比对；空库也可纵向互查，按篇计费。', tag: '按篇计费', icon: 'library', cls: 'bg-violet' },
  { key: 'aigc', title: 'AIGC 预检', desc: '本地可解释启发式 + 可选外部接口，给出风险段落与改写建议，不承诺任何第三方结论。', tag: '写作自检', icon: 'sparkles', cls: 'bg-amber' },
];

const ALLOWED_EXT = ['docx', 'pdf', 'txt', 'md', 'markdown'];
const MAX_MB = 30;

async function countTextWords(file) {
  if (file.size > 2.5 * 1024 * 1024) return null;
  const buf = await file.arrayBuffer();
  let text = new TextDecoder('utf-8').decode(buf);
  if ((text.match(/\uFFFD/g) || []).length > text.length * 0.02) {
    try { text = new TextDecoder('gb18030').decode(buf); } catch { /* keep utf-8 */ }
  }
  const zh = (text.match(/[\u4e00-\u9fff]/g) || []).length;
  const en = (text.match(/[A-Za-z0-9]+(?:['’-][A-Za-z0-9]+)*/g) || []).length;
  return zh + en;
}

function estimateQuote(pricing, types, wordCount) {
  if (!pricing || !types.length) return null;
  if (wordCount === null || wordCount === undefined) return { unknownWords: true, types: types.length };
  const wc = Math.max(1, wordCount);
  const items = [];
  for (const t of types) {
    if (t === 'paperpass') {
      const unit = pricing.items.find((i) => i.key === 'paperpass')?.unitPriceCents || 0;
      items.push({ key: t, raw: Math.ceil(wc * unit / 1000), unit });
    } else if (t === 'academic') {
      const unit = pricing.items.find((i) => i.key === 'academic')?.unitPriceCents || 0;
      items.push({ key: t, raw: Math.ceil(wc * unit / 1000), unit });
    } else if (t === 'aigc') {
      const unit = pricing.items.find((i) => i.key === 'aigc')?.unitPriceCents || 0;
      items.push({ key: t, raw: Math.ceil(wc * unit / 1000), unit });
    } else if (t === 'private') {
      const unit = pricing.items.find((i) => i.key === 'private')?.unitPriceCents || 0;
      items.push({ key: t, raw: unit, unit });
    }
  }
  const subtotal = items.reduce((s, i) => s + i.raw, 0);
  const discountPct = types.length >= (pricing.comboMinItems || 3) ? Number(pricing.comboDiscountPercent || 0) : 0;
  const discount = Math.floor(subtotal * discountPct / 100);
  return { items, subtotal, discountPct, discount, total: subtotal - discount, wordCount: wc };
}

export async function renderHome(app) {
  document.title = '检测工作台 · PaperForge 论文工坊';
  const main = mountShell(app, { active: 'home', title: '检测工作台', subtitle: '论文四维预检' });
  const state = getState();
  const pricing = state.pricing;
  const privacy = state.privacy;
  const mockPP = paperpassIsMock();
  const selected = new Set(['paperpass', 'academic', 'aigc']);
  let file = null;
  let textWords = null;
  let libraries = [];
  let recentTasks = [];
  if (isLoggedIn()) {
    const [libRes, taskRes] = await Promise.allSettled([api.get('/api/libraries'), api.get('/api/tasks?limit=3')]);
    if (libRes.status === 'fulfilled') libraries = libRes.value.items || [];
    if (taskRes.status === 'fulfilled') recentTasks = taskRes.value.items || [];
  }

  const unitOf = (key) => pricing?.items?.find((i) => i.key === key);
  const allowAdd = privacy?.allowUserAddToLibrary !== false && libraries.length > 0;

  main.innerHTML = `
    <section class="hero">
      <div class="hero-grid">
        <div>
          <div class="hero-eyebrow"><span class="dot"></span>论文合规工作台 · 四维检测 + 排版 + 改写</div>
          <h1>论文交付前，<em>把所有风险一次看清</em></h1>
          <p class="lead">上传论文即可完成公共库代理、公开学术源预检、自建库纵横互查、AIGC 预检与学校规则排版。原文仅内存解析、不落盘，检测未完成自动退款。</p>
          <div class="hero-pills">
            <span class="hero-pill">${icon('shield')}原文不落盘</span>
            <span class="hero-pill">${icon('layers')}四维交叉验证</span>
            <span class="hero-pill">${icon('creditCard')}失败项自动退款</span>
            <span class="hero-pill">${icon('layout')}学校规则排版</span>
          </div>
        </div>
        <div class="hero-side">
          <h4>${icon('zap')}当前平台状态</h4>
          <div class="hero-stat"><span>PaperPass 上游</span><strong>${mockPP ? '<span style="color:#ffd27a">演示模式</span>' : '真实 API'}</strong></div>
          <div class="hero-stat"><span>公开学术源</span><strong>三源并发</strong></div>
          <div class="hero-stat"><span>支付网关</span><strong>${state.paymentGateway === 'mock' ? '演示支付' : esc(state.paymentGateway)}</strong></div>
          <div class="hero-stat"><span>临时文本 TTL</span><strong>${esc(privacy?.textTtlSeconds ?? 300)} 秒</strong></div>
          <div class="hero-stat"><span>隐私承诺</span><strong><span class="ok-dot">●</span> 不落盘 / 不接知网</strong></div>
        </div>
      </div>
    </section>

    <div class="split">
      <section class="card" id="upload-card">
        <div class="card-head">
          <div><h3>上传论文并发起检测</h3><div class="hint">支持 .docx / .pdf / .txt / .md，单文件上限 ${MAX_MB} MB</div></div>
          <span class="tag tag-blue">${icon('lock')} 仅内存解析</span>
        </div>
        <div class="card-body">
          <div id="home-error" class="form-error hidden mb-12"></div>
          <div class="dropzone" id="home-dropzone" tabindex="0" role="button" aria-label="选择论文文件">
            <input type="file" id="home-file" accept=".docx,.pdf,.txt,.md,.markdown" aria-label="选择论文文件">
            <div class="dz-icon">${icon('upload')}</div>
            <div class="dz-title">拖拽论文到这里，或点击选择文件</div>
            <div class="dz-sub">支持 Word（.docx）、PDF、TXT、Markdown · 扫描件 PDF 无法识别文字</div>
          </div>
          <div id="home-selected"></div>

          <div class="mt-16">
            <div class="field-label mb-12">选择检测方案 <span class="tiny" style="font-weight:500">（可多选，选满 3 项享 ${esc(pricing?.comboDiscountPercent ?? 10)}% 组合折扣）</span></div>
            <div class="plan-list" id="home-plans">
              ${CHECK_TYPES.map((c) => {
                const u = unitOf(c.key);
                const unitText = u ? (u.unit === 'per_document' ? `${fmtMoney(u.unitPriceCents)}/篇` : `${fmtMoney(u.unitPriceCents)}/千字`) : '';
                const isMock = c.key === 'paperpass' && mockPP;
                return `<label class="plan-item ${selected.has(c.key) ? 'selected' : ''}" data-plan="${c.key}">
                  <input type="checkbox" ${selected.has(c.key) ? 'checked' : ''}>
                  <span class="plan-check">${icon('check')}</span>
                  <span class="plan-body">
                    <span class="plan-title">${esc(c.title)} ${isMock ? '<span class="tag tag-amber">演示模式</span>' : ''}</span>
                    <span class="plan-desc">${esc(c.desc)}</span>
                  </span>
                  <span class="plan-price">${esc(unitText)}</span>
                </label>`;
              }).join('')}
            </div>
          </div>

          <div id="home-private-box" class="mt-12 ${selected.has('private') ? '' : 'hidden'}">
            <div class="field">
              <label for="home-library">参与比对的自建库</label>
              ${libraries.length ? `<select class="select" id="home-library">
                <option value="">请选择自建库…</option>
                ${libraries.map((l) => `<option value="${l.id}">${esc(l.name)} · ${esc(l.documentCount)} 篇 · ${esc(l.role === 'owner' ? '我创建的' : '成员')}</option>`).join('')}
              </select>` : `<div class="form-tip warn">你还未加入任何自建库。请先前往 <a href="#/libraries">自建库互查</a> 创建或加入班级库。</div>`}
            </div>
          </div>

          <div id="home-add-box" class="mt-12">
            <label class="checkbox-line">
              <input type="checkbox" id="home-add-lib" ${allowAdd ? '' : 'disabled'}>
              <span>检测完成后将本次论文主动加入自建库（默认<b>不入库</b>；仅勾选后保存全文并参与后续互查）</span>
            </label>
            <div id="home-add-select-wrap" class="mt-8 hidden">
              <select class="select" id="home-add-library">
                ${libraries.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}
              </select>
            </div>
            ${!allowAdd ? `<div class="tiny mt-4">${privacy?.allowUserAddToLibrary === false ? '管理员已关闭用户主动入库开关，当前不可勾选。' : '加入自建库后可使用该功能。'}</div>` : ''}
          </div>

          <div id="home-estimate" class="mt-16"></div>
          ${mockPP ? `<div class="banner banner-warn mt-12">${icon('alert')}<div><b>演示模式提示：</b>当前 PaperPass 公共库为本地合成语料演示模式，仅用于验证上传→支付→报告全流程，不代表 PaperPass 真实检测结果；正式结果请在管理后台配置上游凭据后切换。</div></div>` : ''}
          <div class="banner banner-gray mt-12">${icon('shield')}<div>原始文件与检测文本仅在内存中解析并放入 TTL 临时缓存，不落盘；检测完成后缓存立即清除，数据库仅保存脱敏文件名、字数、指标摘要与命中片段摘录。</div></div>
          <button class="btn btn-primary btn-lg btn-block mt-16" id="home-submit">${icon('upload')}开始检测并获取报价</button>
          <div class="tiny mt-8" style="text-align:center">未登录时点击将先跳转登录 · 提交后按实际字数精确计价</div>
        </div>
      </section>

      <aside class="stack">
        <section class="card card-pad">
          <div class="row mb-12"><div class="feature-icon bg-violet" style="margin:0">${icon('sparkles')}</div><div><h3 style="font-size:15px">一站式论文工具</h3><div class="tiny">检测之外，还有排版与表达优化</div></div></div>
          <div class="stack" style="gap:9px">
            <a class="alert-row" href="#/format" style="color:inherit">${icon('layout')}<div style="flex:1"><b style="font-size:13px">学校规则排版</b><div class="tiny">滇西大规则内置，支持上传要求 Word 自动解析</div></div>${icon('chevronRight')}</a>
            <a class="alert-row" href="#/rewrite" style="color:inherit">${icon('edit')}<div style="flex:1"><b style="font-size:13px">辅助改写</b><div class="tiny">文本与 Word 文档改写，保护数字与引用标注</div></div>${icon('chevronRight')}</a>
            <a class="alert-row" href="#/libraries" style="color:inherit">${icon('library')}<div style="flex:1"><b style="font-size:13px">自建库纵横互查</b><div class="tiny">往届库比对、班级批量互查、套餐次数</div></div>${icon('chevronRight')}</a>
          </div>
        </section>
        <section class="card card-pad">
          <div class="flex between mb-12"><h3 style="font-size:15px">价目速览</h3><a class="small" href="#/privacy">隐私说明 →</a></div>
          <div class="kv-list">
            ${(pricing?.items || []).map((i) => `<div class="kv-row"><span class="k">${esc(i.label)}</span><span class="v">${esc(i.unitPriceYuan)} 元/${i.unit === 'per_document' ? '篇' : '千字'}</span></div>`).join('')}
            <div class="kv-row"><span class="k">组合折扣</span><span class="v">3 项及以上 ${esc(pricing?.comboDiscountPercent ?? 10)}% 折扣</span></div>
            <div class="kv-row"><span class="k">班级套餐</span><span class="v">${esc(pricing?.classPackagePriceYuan || '150.00')} 元 / ${esc(pricing?.classPackageCredits || 50)} 次互查</span></div>
          </div>
          <div class="tiny mt-12">检测未完成或失败项按项自动退款；PaperPass 售价不低于上游限价，平台不接入知网。</div>
        </section>
        ${recentTasks.length ? `<section class="card card-pad">
          <div class="between mb-12"><h3 style="font-size:15px">最近检测</h3><a class="small" href="#/records">全部记录 →</a></div>
          <div class="stack" style="gap:8px">
            ${recentTasks.map((t) => `<a href="#/report/${esc(t.id)}" class="alert-row" style="color:inherit">
              ${icon(t.kind === 'library_batch' ? 'layers' : 'fileText')}
              <div style="flex:1;min-width:0"><div style="font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(t.fileName || (t.kind === 'library_batch' ? '批量互查' : '检测记录'))}</div><div class="tiny">${esc(t.wordCount || 0)} 字 · ${esc(t.mode || '')}</div></div>
              ${icon('chevronRight')}
            </a>`).join('')}
          </div>
        </section>` : ''}
      </aside>
    </div>

    <section class="grid grid-4 mt-24">
      ${[
        ['fileCheck', 'bg-blue', '四维检测矩阵', '公共库代理 + 公开学术源 + 自建库纵横 + AIGC 预检，多角度交叉验证论文风险。'],
        ['layout', 'bg-violet', '学校规则排版', '内置滇西大等学校规则，自动分节、页眉页脚、目录域、三线表，内容完整性可校验。'],
        ['edit', 'bg-teal', '辅助改写', '针对 AI 模板化表达与重复句式做可解释改写，保护数字、引用与专有名词。'],
        ['shield', 'bg-green', '合规与隐私优先', '不落盘、可删除、默认不入库、披露上游处理规则，不接知网，不承诺包过。'],
      ].map(([ic, cls, t, d]) => `<div class="feature-card"><div class="feature-icon ${cls}">${icon(ic)}</div><h3>${t}</h3><p>${d}</p></div>`).join('')}
    </section>
    ${footerHtml()}
  `;

  const errBox = main.querySelector('#home-error');
  const showErr = (m) => { errBox.textContent = m; errBox.classList.remove('hidden'); errBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); };
  const hideErr = () => errBox.classList.add('hidden');
  const dropzone = main.querySelector('#home-dropzone');
  const fileInput = main.querySelector('#home-file');
  const selectedBox = main.querySelector('#home-selected');
  const estimateBox = main.querySelector('#home-estimate');
  const submitBtn = main.querySelector('#home-submit');
  const privateBox = main.querySelector('#home-private-box');
  const addCheckbox = main.querySelector('#home-add-lib');
  const addSelectWrap = main.querySelector('#home-add-select-wrap');

  const updateEstimate = () => {
    const types = [...selected];
    let html = '';
    const est = estimateQuote(pricing, types, textWords);
    if (!types.length) {
      html = `<div class="form-tip warn">请至少选择一种检测类型。</div>`;
    } else if (!est) {
      html = `<div class="form-tip">上传文件后将按实际字数精确报价；选满 3 项自动享组合折扣。</div>`;
    } else if (est.unknownWords) {
      html = `<div class="form-tip">已选 ${est.types} 项，上传后将按实际字数与所选项目精确报价${est.types >= 3 ? '，享组合折扣' : ''}。</div>`;
    } else {
      html = `<div class="card" style="background:#fafbff;box-shadow:none"><div class="card-body" style="padding:14px 15px">
        <div class="between mb-8"><b style="font-size:13px">按当前文本预估（${esc(est.wordCount)} 字）</b><span class="tag tag-blue">提交后以服务器精确报价为准</span></div>
        ${est.items.map((it) => `<div class="between small" style="margin-bottom:3px"><span class="muted">${esc(CHECK_LABELS[it.key])}</span><span>${fmtMoney(it.raw)}</span></div>`).join('')}
        ${est.discountPct ? `<div class="between small" style="color:var(--ok)"><span>组合折扣（${est.discountPct}%）</span><span>-${fmtMoney(est.discount)}</span></div>` : ''}
        <div class="between" style="border-top:1px dashed var(--line);padding-top:8px;margin-top:8px"><b>预估合计</b><b class="pay-amount" style="font-size:21px">${fmtMoney(est.total)}</b></div>
      </div></div>`;
    }
    estimateBox.innerHTML = html;
  };

  const renderSelected = () => {
    if (!file) { selectedBox.innerHTML = ''; return; }
    selectedBox.innerHTML = `<div class="selected-file">
      <div class="file-ic">${icon('fileText')}</div>
      <div class="file-meta"><div class="file-name">${esc(file.name)}</div><div class="file-size">${fmtBytes(file.size)} · ${textWords !== null ? `约 ${textWords} 字` : '提交后由服务器解析字数'}</div></div>
      <button class="icon-btn" id="home-file-remove" aria-label="移除文件">${icon('x')}</button>
    </div>`;
    selectedBox.querySelector('#home-file-remove').addEventListener('click', () => {
      file = null; textWords = null; fileInput.value = ''; renderSelected(); updateEstimate();
    });
  };

  const acceptFile = async (f) => {
    hideErr();
    if (!f) return;
    const ext = (f.name.split('.').pop() || '').toLowerCase();
    if (!ALLOWED_EXT.includes(ext)) return showErr('仅支持 .docx / .pdf / .txt / .md 文件；旧版 .doc 请先另存为 .docx');
    if (f.size > MAX_MB * 1024 * 1024) return showErr(`文件大小超过 ${MAX_MB} MB 上限`);
    if (f.size === 0) return showErr('文件为空，请重新选择');
    file = f;
    textWords = null;
    if (ext === 'txt' || ext === 'md' || ext === 'markdown') {
      try { textWords = await countTextWords(f); } catch { textWords = null; }
    }
    renderSelected();
    updateEstimate();
  };

  fileInput.addEventListener('change', () => acceptFile(fileInput.files?.[0]));
  ['dragenter', 'dragover'].forEach((ev) => dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.add('dragover'); }));
  ['dragleave', 'drop'].forEach((ev) => dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.remove('dragover'); }));
  dropzone.addEventListener('drop', (e) => { const f = e.dataTransfer?.files?.[0]; if (f) acceptFile(f); });
  dropzone.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); } });

  main.querySelectorAll('.plan-item').forEach((label) => {
    const key = label.dataset.plan;
    const input = label.querySelector('input');
    const sync = () => {
      if (input.checked) selected.add(key); else selected.delete(key);
      label.classList.toggle('selected', input.checked);
      privateBox.classList.toggle('hidden', !selected.has('private'));
      updateEstimate();
    };
    input.addEventListener('change', sync);
    label.addEventListener('click', (e) => {
      if (e.target === input) return;
      e.preventDefault();
      input.checked = !input.checked;
      sync();
    });
  });
  addCheckbox?.addEventListener('change', () => {
    addSelectWrap.classList.toggle('hidden', !addCheckbox.checked);
  });
  updateEstimate();

  submitBtn.addEventListener('click', async () => {
    hideErr();
    if (!isLoggedIn()) { navigateLogin('/home'); return; }
    if (!file) return showErr('请先选择需要检测的论文文件');
    if (!selected.size) return showErr('请至少选择一种检测类型');
    const types = [...selected];
    const libSelect = main.querySelector('#home-library');
    let libraryId = libSelect?.value || '';
    if (types.includes('private') && !libraryId) return showErr('已选择“自建库互查”，请选择参与比对的自建库，或先创建自建库');
    const addToLibrary = Boolean(addCheckbox?.checked);
    if (addToLibrary) {
      libraryId = libSelect?.value || main.querySelector('#home-add-library')?.value || '';
      if (!libraryId) return showErr('勾选“主动加入自建库”后，请选择目标自建库');
    }
    const fd = new FormData();
    fd.append('file', file, file.name);
    fd.append('checkTypes', types.join(','));
    if (libraryId) fd.append('libraryId', libraryId);
    if (addToLibrary) fd.append('addToLibrary', 'true');
    submitBtn.disabled = true;
    const orig = submitBtn.innerHTML;
    submitBtn.innerHTML = '<span class="spinner"></span>解析文件并计算报价…';
    try {
      const res = await api.postForm('/api/check/upload', fd);
      try {
        sessionStorage.setItem(`pf_upload_${res.orderNo || res.taskId}`, JSON.stringify({
          fileName: res.maskedFileName, wordCount: res.wordCount, quote: res.quote, checkTypes: types,
        }));
      } catch { /* ignore */ }
      toast('文件已解析，正在进入支付/检测流程', 'success');
      if (res.requiresPayment && res.orderNo) navigate(`/pay/${res.orderNo}`);
      else navigate(`/report/${res.taskId}`);
    } catch (err) {
      showErr(err.message || '上传失败，请稍后重试');
      if (err.code === 'file_too_large' || err.code === 'empty_document' || err.code === 'document_parse_error') {
        // 保留表单，便于用户更换文件
      }
      submitBtn.disabled = false;
      submitBtn.innerHTML = orig;
    }
  });
}