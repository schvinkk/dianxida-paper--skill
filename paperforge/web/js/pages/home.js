import { icon } from '../icons.js';
import { api } from '../api.js';
import { getState, isLoggedIn, paperpassIsMock } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin } from '../router.js';
import { esc, fmtMoney, fmtBytes, toast, footerHtml, CHECK_LABELS } from '../ui.js';

const CHECK_TYPES = [
  {
    key: 'paperpass', title: 'PaperPass 公共库', tag: '高级版', icon: 'globe', cls: 'bg-blue',
    desc: '接入 PaperPass 公共库做相似度比对与片段定位；按千字计费，仅高级版可选。',
  },
  {
    key: 'academic', title: '公开学术源预检', tag: '标准版', icon: 'book', cls: 'bg-teal',
    desc: '并发比对 OpenAlex / Crossref / Semantic Scholar 的题录与摘要，快速发现潜在重复。',
  },
  {
    key: 'private', title: '自建库互查', tag: '标准版', icon: 'library', cls: 'bg-violet',
    desc: '与往届库、班级库或课题组库比对；空库也可纵向互查，按篇计费，支持班级套餐。',
  },
  {
    key: 'aigc', title: 'AIGC 预检', tag: '标准版', icon: 'sparkles', cls: 'bg-amber',
    desc: '可解释的本地写作风格启发式，定位模板化段落并给出改写建议，不冒充第三方结论。',
  },
];
const STANDARD_KEYS = ['academic', 'private', 'aigc'];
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
    const unit = pricing.items.find((i) => i.key === t)?.unitPriceCents || 0;
    if (t === 'private') items.push({ key: t, raw: unit, unit, perDoc: true });
    else items.push({ key: t, raw: Math.ceil(wc * unit / 1000), unit });
  }
  const subtotal = items.reduce((s, i) => s + i.raw, 0);
  const discountPct = types.length >= (pricing.comboMinItems || 3) ? Number(pricing.comboDiscountPercent || 0) : 0;
  const discount = Math.floor(subtotal * discountPct / 100);
  return { items, subtotal, discountPct, discount, total: subtotal - discount, wordCount: wc };
}

function unitLabel(item) {
  if (!item) return '';
  if (item.unit === 'per_document') return `${fmtMoney(item.unitPriceCents)}/篇`;
  return `${fmtMoney(item.unitPriceCents)}/千字`;
}

export async function renderHome(app) {
  document.title = '检测工作台 · PaperForge 论文工坊';
  const main = mountShell(app, { active: 'home', title: '检测工作台', subtitle: '论文交付前自查' });
  const state = getState();
  const pricing = state.pricing;
  const privacy = state.privacy;
  const mockPP = paperpassIsMock();
  const tierCatalog = pricing?.tiers || {};
  const tierMeta = Array.isArray(tierCatalog.tiers) ? tierCatalog.tiers : [];
  const premiumTier = tierMeta.find((t) => t.key === 'premium');
  const premiumLive = Boolean(premiumTier?.live);
  const standardTier = tierMeta.find((t) => t.key === 'standard');
  let tier = 'standard';
  const selected = new Set(['academic', 'aigc']);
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
  const allowedForTier = (key) => tier === 'premium' ? true : STANDARD_KEYS.includes(key);
  const selectedSorted = () => CHECK_TYPES.map((c) => c.key).filter((k) => selected.has(k));
  const selectedForSubmit = () => selectedSorted().filter(allowedForTier);

  main.innerHTML = `
    <section class="workbench-head">
      <div>
        <div class="section-eyebrow">论文交付前 · 一站式自查</div>
        <h1>把论文交出去之前，<br>先在这里<em>过一遍</em>。</h1>
        <p class="lead">从上传到拿到可编辑的 Word 报告，只需三步。查重预检、AIGC 风格自检、自建库互查与学校规则排版在同一个工作台完成，每一步都告诉你为什么、怎么做。</p>
        <div class="head-cta-row">
          <a class="btn btn-accent" href="#/preflight">${icon('clipboardCheck')}先做一次免费论文体检</a>
          <span class="head-cta-note">不用登录 · 10–30 秒出体检单 · 原文不落盘</span>
        </div>
        <div class="head-promises">
          <span class="promise-chip">${icon('shield')}原文不落盘</span>
          <span class="promise-chip">${icon('layers')}四项交叉验证</span>
          <span class="promise-chip">${icon('creditCard')}失败项自动退款</span>
          <span class="promise-chip">${icon('fileText')}报告可导出 Word</span>
        </div>
      </div>
      <aside class="head-note" aria-label="使用流程">
        <div class="hn-title">${icon('list')}一次检测会经历什么</div>
        <div class="head-steps">
          <div><b>01</b><span>上传论文<br>原文件仅内存解析</span></div>
          <div><b>02</b><span>勾选方案<br>看清每一项费用</span></div>
          <div><b>03</b><span>获取报告<br>定位片段并导出</span></div>
        </div>
        <div class="hn-meta">
          <span>${icon('check')}当前：${state.paymentGateway === 'mock' ? '演示支付模式' : '正式支付'}</span>
          <span>${icon('check')}临时文本 TTL ${esc(privacy?.textTtlSeconds ?? 300)} 秒</span>
          <span>${icon('check')}${mockPP ? 'PaperPass 上游为演示模式' : 'PaperPass 上游已配置'}</span>
        </div>
      </aside>
    </section>

    <div class="workbench-grid">
      <section class="desk-card" id="upload-card">
        <div class="desk-card-head">
          <div>
            <h2>新建论文自查</h2>
            <p>按顺序完成 3 步即可提交。提交后服务器会解析全文并给出逐项精确报价，未支付不会开始检测。</p>
          </div>
          <span class="tag tag-teal">${icon('lock')}仅内存解析 · 不落盘</span>
        </div>
        <div class="desk-body">
          <div class="step-block">
            <div class="step-title">
              <span class="step-num">1</span>
              <h3>上传论文文件</h3>
              <span class="step-hint">支持 .docx / .pdf / .txt / .md，单文件 ≤ ${MAX_MB} MB</span>
            </div>
            <div id="home-error" class="form-error hidden mb-12"></div>
            <div class="dropzone" id="home-dropzone" tabindex="0" role="button" aria-label="选择论文文件">
              <input type="file" id="home-file" accept=".docx,.pdf,.txt,.md,.markdown" aria-label="选择论文文件">
              <div class="dz-icon">${icon('upload')}</div>
              <div class="dz-title">把论文拖到这里，或点击选择文件</div>
              <div class="dz-sub">Word / PDF 由服务器解析字数；TXT / Markdown 会在本地先预估字数与费用</div>
              <div class="format-row"><span>DOCX</span><span>PDF</span><span>TXT</span><span>MD</span></div>
            </div>
            <div id="home-selected"></div>
            <div class="fine-print mt-8">扫描件 PDF（纯图片）无法识别文字，请先转为可复制文本的 PDF 或 Word；旧版 .doc 请另存为 .docx。</div>
          </div>

          <div class="step-block">
            <div class="step-title">
              <span class="step-num">2</span>
              <h3>选择版本与检测项目</h3>
              <span class="step-hint">标准版立即可用；高级版需平台接通付费上游后开售</span>
            </div>
            <div class="tier-grid" id="home-tiers" role="radiogroup" aria-label="选择版本">
              <label class="tier-option ${tier === 'standard' ? 'selected' : ''}" data-tier="standard">
                <input type="radio" name="home-tier" value="standard" ${tier === 'standard' ? 'checked' : ''} style="position:absolute;opacity:0">
                <span class="tier-radio"></span>
                <span>
                  <span class="tier-name">${esc(standardTier?.label || '标准版')} <span class="tier-tag">推荐 · 立即可用</span></span>
                  <span class="tier-desc">${esc(standardTier?.desc || '公开学术源查重 + AIGC 预检 + 自建库互检 + 排版')}</span>
                </span>
              </label>
              <label class="tier-option ${tier === 'premium' ? 'selected' : ''} ${premiumLive ? '' : 'disabled'}" data-tier="premium">
                <input type="radio" name="home-tier" value="premium" ${tier === 'premium' ? 'checked' : ''} ${premiumLive ? '' : 'disabled'} style="position:absolute;opacity:0">
                <span class="tier-radio"></span>
                <span>
                  <span class="tier-name">${esc(premiumTier?.label || '高级版')} <span class="tier-tag">${premiumLive ? '已开售' : '预约中'}</span></span>
                  <span class="tier-desc">${premiumLive ? esc(premiumTier?.desc || '包含标准版全部能力，并开放 PaperPass 全库比对等付费上游。') : '包含标准版全部能力与 PaperPass 全库比对；平台接通上游后自动开放，当前可先用标准版。'}</span>
                </span>
              </label>
            </div>
            ${!premiumLive && mockPP ? `<div class="fine-print mb-12">${icon('info')} 当前 PaperPass 仅配置了演示上游，不能作为正式高级版售卖；如需演示完整付费流程，可由管理员在后台将 PaperPass 切换为 HTTP 上游。标准版检测流程不受影响。</div>` : ''}

            <div class="preset-row" id="home-presets">
              <span class="preset-label">快捷选择：</span>
              <button type="button" class="preset-chip" data-preset="academic,aigc">学术源 + AIGC</button>
              <button type="button" class="preset-chip" data-preset="academic">仅公开学术源</button>
              <button type="button" class="preset-chip" data-preset="academic,aigc,private">三重复核 · 享折扣</button>
              ${premiumLive ? `<button type="button" class="preset-chip" data-preset="paperpass,academic,aigc" data-requires="premium">PaperPass 联检</button>` : ''}
            </div>

            <div class="check-grid" id="home-plans">
              ${CHECK_TYPES.map((c) => {
                const u = unitOf(c.key);
                const isMock = c.key === 'paperpass' && mockPP;
                return `<label class="plan-item ${selected.has(c.key) ? 'selected' : ''}" data-plan="${c.key}">
                  <input type="checkbox" ${selected.has(c.key) ? 'checked' : ''}>
                  <span class="plan-check">${icon('check')}</span>
                  <span class="plan-body">
                    <span class="plan-title">${esc(c.title)} ${isMock ? '<span class="tag tag-amber">演示</span>' : ''}</span>
                    <span class="plan-desc">${esc(c.desc)}</span>
                    <span class="plan-lock-note hidden" data-lock-note></span>
                  </span>
                  <span class="plan-price">${u ? (u.unit === 'per_document' ? `${fmtMoney(u.unitPriceCents)}/篇` : `${fmtMoney(u.unitPriceCents)}/千字`) : ''}</span>
                </label>`;
              }).join('')}
            </div>

            <div id="home-private-box" class="private-extra ${selected.has('private') ? '' : 'hidden'}">
              <div class="field">
                <label for="home-library">参与比对的自建库</label>
                ${libraries.length ? `<select class="select" id="home-library">
                  <option value="">请选择自建库…</option>
                  ${libraries.map((l) => `<option value="${l.id}">${esc(l.name)} · ${esc(l.documentCount)} 篇 · ${esc(l.role === 'owner' ? '我创建的' : '成员')}</option>`).join('')}
                </select>` : `<div class="form-tip warn">你还没有加入任何自建库。请先前往 <a href="#/libraries">自建库互查</a> 创建或加入班级库，或取消勾选本项。</div>`}
              </div>
            </div>

            <div id="home-add-box" class="mt-12">
              <label class="opt-line">
                <input type="checkbox" id="home-add-lib" ${allowAdd ? '' : 'disabled'}>
                <span>检测完成后，把本次论文主动加入自建库参与后续互查 <span class="muted">（默认<b>不入库</b>；仅勾选后保存全文）</span></span>
              </label>
              <div id="home-add-select-wrap" class="mt-8 hidden">
                <select class="select" id="home-add-library">
                  ${libraries.map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join('')}
                </select>
              </div>
              ${!allowAdd ? `<div class="fine-print mt-4">${privacy?.allowUserAddToLibrary === false ? '管理员已关闭用户主动入库开关，当前不可勾选。' : '加入自建库后可勾选（默认不保存全文）。'}</div>` : ''}
            </div>
          </div>

          <div class="step-block">
            <div class="step-title">
              <span class="step-num">3</span>
              <h3>核对方案并提交</h3>
              <span class="step-hint">提交后按实际字数精确计价，待支付时可随时取消</span>
            </div>
            <div id="home-estimate" class="mb-12"></div>
            ${mockPP ? `<div class="banner banner-warn mb-12 ${selected.has('paperpass') ? '' : 'hidden'}" id="home-mock-warning">${icon('alert')}<div><b>演示模式提示：</b>当前 PaperPass 公共库使用本地合成语料，仅用于验证上传→支付→报告流程，不代表真实 PaperPass 结果。高级版仅在接入真实 HTTP 上游后开放。</div></div>` : ''}
            <div class="banner banner-gray">${icon('shield')}<div>原始文件与检测文本仅在内存中解析并放入 TTL 临时缓存，不落盘；检测完成或失败后立即清除。数据库只保存脱敏文件名、字数、指标摘要与命中片段摘录。</div></div>
            <div class="submit-row">
              <button class="btn btn-primary btn-lg btn-block" id="home-submit">${icon('upload')}提交并获取精确报价</button>
              <div class="submit-caption">未登录时点击将先跳转登录 · 选满 ${esc(pricing?.comboMinItems || 3)} 项自动享组合折扣 · 检测失败项按项退款</div>
            </div>
          </div>
        </div>
      </section>

      <aside class="rail">
        <section class="quote-card">
          <div class="quote-card-head">
            <h3>费用预估</h3>
            <span id="quote-tier-tag">${tier === 'premium' ? '高级版' : '标准版'}</span>
          </div>
          <div class="quote-body" id="quote-rail"></div>
        </section>

        <section class="rail-card">
          <h3>一站式论文工具</h3>
          <div class="tool-list">
            <a class="tool-row" href="#/preflight">
              <span class="tr-icon bg-teal">${icon('clipboardCheck')}</span>
              <span class="tr-body"><b>免费论文体检 <span class="tag tag-green">2.0</span></b><span>结构 / 引用 / 行文 / 规范自检，可下载可编辑 Word 报告</span></span>${icon('chevronRight')}
            </a>
            <a class="tool-row" href="#/refs">
              <span class="tr-icon bg-amber">${icon('quote')}</span>
              <span class="tr-body"><b>参考文献工坊 <span class="tag tag-green">免费</span></b><span>统一 GB/T 7714 常见格式，查重复、缺项与编号，可导出 Word</span></span>${icon('chevronRight')}
            </a>
            <a class="tool-row" href="#/format">
              <span class="tr-icon bg-teal">${icon('layout')}</span>
              <span class="tr-body"><b>学校规则排版</b><span>内置滇西大规则，可解析学校要求 Word</span></span>${icon('chevronRight')}
            </a>
            <a class="tool-row" href="#/rewrite">
              <span class="tr-icon bg-amber">${icon('edit')}</span>
              <span class="tr-body"><b>辅助改写</b><span>文本与 Word 润色，保护数字与引用标注</span></span>${icon('chevronRight')}
            </a>
            <a class="tool-row" href="#/libraries">
              <span class="tr-icon bg-violet">${icon('library')}</span>
              <span class="tr-body"><b>自建库纵横互查</b><span>往届库比对、班级批量互查与套餐</span></span>${icon('chevronRight')}
            </a>
          </div>
        </section>

        <section class="rail-card">
          <div class="between mb-8"><h3 style="margin:0">价目速览</h3><a class="small" href="#/privacy">隐私说明 →</a></div>
          <div class="price-list">
            ${(pricing?.items || []).filter((i) => i.key !== 'rewrite').map((i) => `<div class="price-row"><span>${esc(i.label)}</span><b>${esc(i.unitPriceYuan)} 元/${i.unit === 'per_document' ? '篇' : '千字'}</b></div>`).join('')}
            <div class="price-row"><span>组合折扣</span><b>${esc(pricing?.comboDiscountPercent ?? 10)}% · ${esc(pricing?.comboMinItems || 3)} 项起</b></div>
            <div class="price-row"><span>班级套餐</span><b>${esc(pricing?.classPackagePriceYuan || '150.00')} 元 / ${esc(pricing?.classPackageCredits || 50)} 次</b></div>
          </div>
          <div class="price-note">检测未完成或失败项按项自动退款；PaperPass 售价不低于上游限价，平台不接入知网。</div>
        </section>

        ${recentTasks.length ? `<section class="rail-card">
          <div class="between mb-8"><h3 style="margin:0">最近检测</h3><a class="small" href="#/records">全部记录 →</a></div>
          <div class="recent-list">
            ${recentTasks.map((t) => `<a href="#/report/${esc(t.id)}" class="recent-row">
              ${icon(t.kind === 'library_batch' ? 'layers' : 'fileText')}
              <span class="rr-body"><span class="rr-name">${esc(t.fileName || (t.kind === 'library_batch' ? '批量互查' : '检测记录'))}</span><span class="rr-meta">${esc(t.wordCount || 0)} 字 · ${esc(t.mode || '')}</span></span>
              ${icon('chevronRight')}
            </a>`).join('')}
          </div>
        </section>` : ''}
      </aside>
    </div>

    <div class="tools-strip">
      <a class="tool-tile tool-tile-preflight" href="#/preflight">
        <span class="tt-top"><span class="tt-icon bg-teal">${icon('clipboardCheck')}</span><span class="tt-index">00 / PREFLIGHT 2.0</span></span>
        <h3>免费论文体检 <span class="tag tag-green">免登录</span></h3>
        <p>上传论文 10–30 秒拿到四维体检单：章节与摘要关键词、引用对应、行文表达与图表规范，可下载可编辑 Word 报告。</p>
        <span class="tt-link">免费体检 ${icon('arrowRight')}</span>
      </a>
      <a class="tool-tile" href="#/refs">
        <span class="tt-top"><span class="tt-icon bg-amber">${icon('quote')}</span><span class="tt-index">01 / REFERENCES</span></span>
        <h3>参考文献工坊 <span class="tag tag-green">免登录</span></h3>
        <p>粘贴文献列表或上传论文，自动统一 GB/T 7714 常见格式、补全类型标识、查重复与缺项，导出可编辑 Word 文献清单。</p>
        <span class="tt-link">整理参考文献 ${icon('arrowRight')}</span>
      </a>
      <a class="tool-tile" href="#/format">
        <span class="tt-top"><span class="tt-icon bg-teal">${icon('layout')}</span><span class="tt-index">02 / FORMAT</span></span>
        <h3>学校规则排版</h3>
        <p>内置滇西应用技术大学等规则，自动分节、页眉页码、目录域、三线表，并逐段校验原文没有被改动。</p>
        <span class="tt-link">进入排版工作台 ${icon('arrowRight')}</span>
      </a>
      <a class="tool-tile" href="#/rewrite">
        <span class="tt-top"><span class="tt-icon bg-amber">${icon('edit')}</span><span class="tt-index">03 / REWRITE</span></span>
        <h3>辅助改写</h3>
        <p>针对模板化表达与重复句式做可解释润色，保护数字、单位、引用标注与公式；支持文本和 Word 文档。</p>
        <span class="tt-link">进入改写工作台 ${icon('arrowRight')}</span>
      </a>
      <a class="tool-tile" href="#/libraries">
        <span class="tt-top"><span class="tt-icon bg-violet">${icon('library')}</span><span class="tt-index">04 / LIBRARY</span></span>
        <h3>自建库纵横互查</h3>
        <p>建立班级库、往届库或课题组库；纵向逐篇比对、横向两两互查，命中片段精确到字符区间。</p>
        <span class="tt-link">进入自建库 ${icon('arrowRight')}</span>
      </a>
    </div>
    <div class="workbench-footnote">${icon('shield')}<div><b>使用边界：</b>PaperForge 是提交前的论文自查与格式辅助工具，报告不等同于学校或任何官方检测机构的结论，不承诺降低重复率 / AIGC 比例或通过审核，不接入知网。自建库仅保存你或成员主动入库的文档。</div></div>
    ${footerHtml()}
  `;

  const errBox = main.querySelector('#home-error');
  const showErr = (m) => { errBox.textContent = m; errBox.classList.remove('hidden'); errBox.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); };
  const hideErr = () => errBox.classList.add('hidden');
  const dropzone = main.querySelector('#home-dropzone');
  const fileInput = main.querySelector('#home-file');
  const selectedBox = main.querySelector('#home-selected');
  const estimateBox = main.querySelector('#home-estimate');
  const quoteRail = main.querySelector('#quote-rail');
  const quoteTierTag = main.querySelector('#quote-tier-tag');
  const submitBtn = main.querySelector('#home-submit');
  const privateBox = main.querySelector('#home-private-box');
  const addCheckbox = main.querySelector('#home-add-lib');
  const addSelectWrap = main.querySelector('#home-add-select-wrap');
  const planLabels = [...main.querySelectorAll('.plan-item')];
  const tierLabels = [...main.querySelectorAll('.tier-option')];

  const updateEstimate = () => {
    const types = selectedForSubmit();
    main.querySelector('#home-mock-warning')?.classList.toggle('hidden', !types.includes('paperpass'));
    const est = estimateQuote(pricing, types, textWords);
    if (!types.length) {
      estimateBox.innerHTML = `<div class="form-tip warn">请至少选择一种检测类型后再提交。</div>`;
    } else if (!est) {
      estimateBox.innerHTML = `<div class="form-tip">已选择 ${types.length} 项检测，上传文件后按实际字数精确计价${types.length >= (pricing?.comboMinItems || 3) ? '，并自动计算组合折扣' : ''}。</div>`;
    } else if (est.unknownWords) {
      estimateBox.innerHTML = `<div class="form-tip">已选择 ${types.length} 项检测，上传后按实际字数与所选项目精确报价${est.types >= 3 ? '，自动享组合折扣' : ''}。</div>`;
    } else {
      estimateBox.innerHTML = `<div class="card" style="background:var(--surface-2);box-shadow:none"><div class="card-body" style="padding:13px 15px">
        <div class="between mb-8"><b style="font-size:13px">按当前文本预估（${esc(est.wordCount)} 字）</b><span class="tag tag-teal">提交后以服务器精确报价为准</span></div>
        ${est.items.map((it) => `<div class="between small" style="margin-bottom:3px"><span class="muted">${esc(CHECK_LABELS[it.key])}</span><span>${fmtMoney(it.raw)}</span></div>`).join('')}
        ${est.discountPct ? `<div class="between small" style="color:var(--ok)"><span>组合折扣（${est.discountPct}%）</span><span>-${fmtMoney(est.discount)}</span></div>` : ''}
        <div class="between" style="border-top:1px dashed var(--line);padding-top:8px;margin-top:8px"><b>预估合计</b><b class="pay-amount" style="font-size:21px">${fmtMoney(est.total)}</b></div>
      </div></div>`;
    }
    renderRail(types, est);
  };

  const renderRail = (types, est) => {
    quoteTierTag.textContent = tier === 'premium' ? '高级版' : '标准版';
    if (!types.length) {
      quoteRail.innerHTML = `<div class="quote-empty">还没有选择检测项。<br>先在左侧勾选需要的检测，费用会在这里实时汇总。</div>`;
      return;
    }
    let lines = '';
    if (est && !est.unknownWords) {
      lines = est.items.map((it) => `<div class="quote-line"><span class="ql-name"><i class="ql-dot"></i><span>${esc(CHECK_LABELS[it.key])}<span class="ql-sub">${it.perDoc ? '按篇计费' : `${esc(est.wordCount)} 字 · ${fmtMoney(it.unit)}/千字`}</span></span></span><b>${fmtMoney(it.raw)}</b></div>`).join('');
      if (est.discountPct) lines += `<div class="quote-line discount"><span class="ql-name"><i class="ql-dot"></i><span>组合折扣 · 减 ${est.discountPct}%</span></span><b>-${fmtMoney(est.discount)}</b></div>`;
      quoteRail.innerHTML = `
        <div class="quote-lines">${lines}</div>
        <div class="quote-divider"></div>
        <div class="quote-total"><span>预估合计</span><strong>${fmtMoney(est.total)}</strong></div>
        <div class="quote-foot">按当前本地统计的 ${esc(est.wordCount)} 字估算；Word / PDF 上传后由服务器解析全文并给出精确报价。</div>`;
    } else {
      lines = types.map((k) => {
        const u = unitOf(k);
        return `<div class="quote-line"><span class="ql-name"><i class="ql-dot"></i><span>${esc(CHECK_LABELS[k])}<span class="ql-sub">${u?.unit === 'per_document' ? '按篇计费' : '按千字计费'}</span></span></span><b>${esc(unitLabel(u))}</b></div>`;
      }).join('');
      const combo = types.length >= (pricing?.comboMinItems || 3);
      quoteRail.innerHTML = `
        <div class="quote-lines">${lines}</div>
        <div class="quote-divider"></div>
        <div class="quote-total"><span>精确报价</span><strong style="font-size:20px">上传后计算</strong></div>
        <div class="quote-foot">${combo ? `已选满 ${esc(pricing?.comboMinItems || 3)} 项，提交时自动享 ${esc(pricing?.comboDiscountPercent ?? 10)}% 组合折扣。` : '上传文件后按实际字数计价；选满 3 项自动享组合折扣。'}<br>未支付不会开始检测，也不会产生费用。</div>`;
    }
  };

  const renderSelected = () => {
    if (!file) { selectedBox.innerHTML = ''; return; }
    selectedBox.innerHTML = `<div class="selected-file compact">
      <div class="file-ic">${icon('fileText')}</div>
      <div class="file-meta"><div class="file-name">${esc(file.name)}</div><div class="file-size">${fmtBytes(file.size)} · ${textWords !== null ? `约 ${textWords} 字（本地统计）` : '提交后由服务器解析字数'}</div></div>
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

  const syncPlans = () => {
    planLabels.forEach((label) => {
      const key = label.dataset.plan;
      const input = label.querySelector('input');
      const allowed = allowedForTier(key);
      const lockNote = label.querySelector('[data-lock-note]');
      if (!allowed) {
        selected.delete(key);
        input.checked = false;
        input.disabled = true;
        label.classList.add('locked', 'disabled');
        label.classList.remove('selected');
        if (lockNote) { lockNote.innerHTML = `${icon('lock')}高级版专享 · 接通上游后开售`; lockNote.classList.remove('hidden'); }
      } else {
        input.disabled = false;
        label.classList.remove('locked', 'disabled');
        input.checked = selected.has(key);
        label.classList.toggle('selected', input.checked);
        if (lockNote) { lockNote.classList.add('hidden'); lockNote.innerHTML = ''; }
      }
    });
    privateBox.classList.toggle('hidden', !selected.has('private'));
    estimateBox.innerHTML = '';
    updateEstimate();
  };

  const setTier = (next) => {
    if (next === 'premium' && !premiumLive) return;
    tier = next;
    tierLabels.forEach((label) => {
      const isThis = label.dataset.tier === tier;
      label.classList.toggle('selected', isThis);
      const input = label.querySelector('input');
      if (input) input.checked = isThis;
    });
    if (tier === 'premium') {
      selected.add('paperpass');
      if (!selected.size) { selected.add('academic'); selected.add('aigc'); }
    } else {
      selected.delete('paperpass');
      if (!selected.size) { selected.add('academic'); selected.add('aigc'); }
    }
    syncPlans();
  };

  fileInput.addEventListener('change', () => acceptFile(fileInput.files?.[0]));
  ['dragenter', 'dragover'].forEach((ev) => dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.add('dragover'); }));
  ['dragleave', 'drop'].forEach((ev) => dropzone.addEventListener(ev, (e) => { e.preventDefault(); dropzone.classList.remove('dragover'); }));
  dropzone.addEventListener('drop', (e) => { const f = e.dataTransfer?.files?.[0]; if (f) acceptFile(f); });
  dropzone.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); } });

  tierLabels.forEach((label) => {
    const input = label.querySelector('input');
    if (input?.disabled) return;
    label.addEventListener('click', (e) => { e.preventDefault(); setTier(label.dataset.tier); });
  });

  planLabels.forEach((label) => {
    const key = label.dataset.plan;
    const input = label.querySelector('input');
    label.addEventListener('click', (e) => {
      if (input.disabled) return;
      if (e.target !== input) { e.preventDefault(); input.checked = !input.checked; }
      if (input.checked) selected.add(key); else selected.delete(key);
      label.classList.toggle('selected', input.checked);
      privateBox.classList.toggle('hidden', !selected.has('private'));
      updateEstimate();
    });
  });

  main.querySelectorAll('#home-presets [data-preset]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const keys = btn.dataset.preset.split(',').filter(Boolean);
      if (btn.dataset.requires === 'premium' && premiumLive) setTier('premium');
      selected.clear();
      keys.forEach((k) => { if (allowedForTier(k)) selected.add(k); });
      syncPlans();
    });
  });

  addCheckbox?.addEventListener('change', () => {
    addSelectWrap.classList.toggle('hidden', !addCheckbox.checked);
  });

  syncPlans();

  submitBtn.addEventListener('click', async () => {
    hideErr();
    if (!isLoggedIn()) { navigateLogin('/home'); return; }
    if (!file) return showErr('请先选择需要检测的论文文件');
    const types = selectedForSubmit();
    if (!types.length) return showErr('请至少选择一种检测类型');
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
    fd.append('tier', tier);
    if (libraryId) fd.append('libraryId', libraryId);
    if (addToLibrary) fd.append('addToLibrary', 'true');
    submitBtn.disabled = true;
    const orig = submitBtn.innerHTML;
    submitBtn.innerHTML = '<span class="spinner"></span>解析文件并计算报价…';
    try {
      const res = await api.postForm('/api/check/upload', fd);
      try {
        sessionStorage.setItem(`pf_upload_${res.orderNo || res.taskId}`, JSON.stringify({
          fileName: res.maskedFileName, wordCount: res.wordCount, quote: res.quote, checkTypes: types, tier: res.tier || tier,
        }));
      } catch { /* ignore */ }
      toast('文件已解析，正在进入支付/检测流程', 'success');
      if (res.requiresPayment && res.orderNo) navigate(`/pay/${res.orderNo}`);
      else navigate(`/report/${res.taskId}`);
    } catch (err) {
      showErr(err.message || '上传失败，请稍后重试');
      submitBtn.disabled = false;
      submitBtn.innerHTML = orig;
    }
  });
}