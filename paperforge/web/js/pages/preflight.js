import { icon } from '../icons.js';
import { api, apiDownloadPostForm } from '../api.js';
import { mountShell } from '../layout.js';
import { esc, footerHtml, toast } from '../ui.js';

const ALLOWED_EXT = ['docx', 'pdf', 'txt', 'md', 'markdown'];
const MAX_MB = 30;

const CHECK_ITEMS = [
  ['bookOpen', '章节结构与摘要', '模糊识别“实证结果与分析”“结论与政策建议”等常见标题写法；检查必需章节、摘要篇幅、关键词数量与中英文摘要配套。'],
  ['quote', '引用与文献', '核对 [n] 与（作者，年份）标注，发现未引用文献、缺失条目、体例混用、重复文献、编号跳号与首次引用顺序。'],
  ['edit', '行文与表达', '查看段落/句长、标题层级与重复段落，并提示口语化、空泛套话、绝对化表述，给出可操作的修改建议。'],
  ['clipboardCheck', '学术规范与图表', '检查占位符、空括号与重复粘贴；核对“表1 名称 / 图1 名称”标题与正文引用是否一致、是否重复或跳号。'],
];

const GRADE_TONE = (score) => score >= 85 ? 'good' : score >= 70 ? 'mid' : score >= 55 ? 'warn' : 'bad';

export async function renderPreflight(app) {
  document.title = '论文体检 · PaperForge 论文工坊';
  const main = mountShell(app, { active: 'preflight', title: '论文体检', subtitle: '免费结构与规范预检' });
  let file = null;
  let loading = false;
  let report = null;
  let errorMsg = '';

  const render = () => {
    main.innerHTML = report ? resultHtml(report, file) : introHtml(loading, errorMsg, file);
    bind();
  };

  const bind = () => {
    if (report) {
      main.querySelector('#pf-again')?.addEventListener('click', () => {
        report = null; errorMsg = ''; loading = false; file = null; render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
      const bindDownload = (selector, fmt, fallback, label) => {
        main.querySelector(selector)?.addEventListener('click', async (event) => {
          const btn = event.currentTarget;
          if (!file) { toast('请重新上传文件后再下载报告', 'warn'); return; }
          btn.disabled = true;
          const old = btn.innerHTML;
          btn.innerHTML = `<span class="spinner"></span>正在生成${label}…`;
          try {
            const fd = new FormData();
            fd.append('file', file, file.name);
            fd.append('format', fmt);
            const res = await apiDownloadPostForm('/api/preflight/upload', fd, fallback);
            toast(`已下载体检报告：${res.name}`, 'success');
          } catch (err) {
            toast(err.message || '报告下载失败', 'error');
          } finally {
            btn.disabled = false; btn.innerHTML = old;
          }
        });
      };
      bindDownload('#pf-download-docx', 'docx', 'paperforge-preflight-report.docx', 'Word 报告');
      bindDownload('#pf-download-md', 'md', 'paperforge-preflight.md', ' Markdown 报告');
      main.querySelector('#pf-copy-md')?.addEventListener('click', async (event) => {
        const btn = event.currentTarget;
        try {
          await navigator.clipboard.writeText(report.markdown || '');
          toast('已复制 Markdown 体检报告', 'success');
        } catch {
          toast('浏览器未授权剪贴板，请改用下载报告', 'warn');
        }
      });
      return;
    }

    const dropzone = main.querySelector('#pf-dropzone');
    const input = main.querySelector('#pf-file');
    const errBox = main.querySelector('#pf-error');
    const goBtn = main.querySelector('#pf-submit');
    const clearBtn = main.querySelector('#pf-clear');

    const showErr = (msg) => {
      errorMsg = msg || '';
      if (!errBox) return;
      errBox.textContent = errorMsg;
      errBox.classList.toggle('hidden', !errorMsg);
    };

    const acceptFile = (f) => {
      showErr('');
      if (!f) return;
      const ext = (f.name.split('.').pop() || '').toLowerCase();
      if (!ALLOWED_EXT.includes(ext)) { showErr('仅支持 Word（.docx）、PDF、TXT、Markdown 文件；旧版 .doc 请先另存为 .docx。'); return; }
      if (f.size > MAX_MB * 1024 * 1024) { showErr(`文件超过 ${MAX_MB} MB 上限，请压缩或拆分后再上传。`); return; }
      if (!f.size) { showErr('这个文件是空的，请重新选择。'); return; }
      file = f;
      render();
    };

    input?.addEventListener('change', () => acceptFile(input.files?.[0]));
    clearBtn?.addEventListener('click', () => { file = null; errorMsg = ''; render(); });
    dropzone?.addEventListener('dragover', (e) => { e.preventDefault(); dropzone.classList.add('dragover'); });
    dropzone?.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
    dropzone?.addEventListener('drop', (e) => {
      e.preventDefault(); dropzone.classList.remove('dragover');
      acceptFile(e.dataTransfer?.files?.[0]);
    });

    const submit = async () => {
      if (loading) return;
      if (!file) { showErr('请先选择要体检的论文文件（.docx / .pdf / .txt / .md）。'); return; }
      loading = true;
      main.querySelector('#pf-submit').disabled = true;
      main.querySelector('#pf-submit').innerHTML = `<span class="spinner"></span>正在体检，请稍候…`;
      showErr('');
      try {
        const fd = new FormData();
        fd.append('file', file, file.name);
        const result = await api.postForm('/api/preflight/upload', fd, { auth: false });
        const prev = loadLastSnapshot();
        result._compare = compareSnapshots(prev, result);
        saveSnapshot(result);
        report = result;
        loading = false;
        render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
        toast(`体检完成：${report.score}/100（${report.grade}）`, 'success');
      } catch (err) {
        loading = false;
        render();
        errorMsg = err.message || '体检失败，请稍后重试';
        showErr(errorMsg);
        const btn = main.querySelector('#pf-submit');
        if (btn) btn.disabled = false;
      }
    };
    goBtn?.addEventListener('click', submit);
  };

  render();
}

function introHtml(loading, errorMsg, file) {
  const selected = file ? `<div class="selected-file">
      <div class="file-ic">${icon('fileText')}</div>
      <div class="file-meta"><div class="file-name">${esc(file.name)}</div><div class="file-size">${(file.size / 1024 / 1024).toFixed(2)} MB · 仅在内存中解析</div></div>
      <button class="icon-btn" type="button" id="pf-clear" aria-label="移除文件">${icon('x')}</button>
    </div>` : '';
  return `
  <section class="pf-intro">
    <div class="pf-intro-copy">
      <div class="pf-kicker"><span class="pf-kicker-dot"></span>体检 2.0 · 免费 · 免登录 · 不保存原文</div>
      <h1>先做一次<em>论文体检</em>，<br>再决定下一步改什么。</h1>
      <p class="pf-lead">上传你的论文，30 秒内得到结构、引用、行文与学术规范四张体检单，按优先级告诉你先改哪几处。体检 2.0 新增摘要与关键词、图表引用、口语化表达与参考文献核对，并可下载一份可直接批注修改的 Word 报告。</p>
      <div class="pf-intro-tags">
        <span class="pf-tag">${icon('shield')}不落盘</span>
        <span class="pf-tag">${icon('clock')}约 10–30 秒</span>
        <span class="pf-tag">${icon('check')}免登录</span>
        <span class="pf-tag">${icon('fileText')}可下载 Word 报告</span>
        <span class="pf-tag">${icon('quote')}参考文献工坊联动</span>
      </div>
      <a class="pf-to-check" href="#/refs">${icon('arrowRight')}去参考文献工坊整理文末文献</a>
      <a class="pf-to-check" href="#/home">${icon('arrowRight')}了解四维查重与 AIGC 预检</a>
    </div>
    <div class="pf-intro-side">
      <div class="pf-side-title">${icon('clipboardCheck')}体检会检查什么？</div>
      <div class="pf-side-list">
        ${CHECK_ITEMS.map(([ic, title, desc]) => `<div class="pf-side-item">
          <span class="pf-side-ic">${icon(ic)}</span>
          <div><b>${title}</b><p>${desc}</p></div>
        </div>`).join('')}
      </div>
    </div>
  </section>

  <div class="pf-upload-grid">
    <section class="card pf-upload-card">
      <div class="card-head">
        <div><h3>上传论文，开始免费体检</h3><div class="hint">支持 .docx / .pdf / .txt / .md，单文件上限 ${MAX_MB} MB；扫描件 PDF 无法识别文字</div></div>
        <span class="tag tag-green">${icon('lock')}仅内存解析</span>
      </div>
      <div class="card-body">
        <div id="pf-error" class="form-error ${errorMsg ? '' : 'hidden'} mb-12" role="alert">${esc(errorMsg)}</div>
        <div class="dropzone pf-dropzone" id="pf-dropzone" tabindex="0" role="button" aria-label="选择论文文件">
          <input type="file" id="pf-file" accept=".docx,.pdf,.txt,.md,.markdown" aria-label="选择论文文件">
          <div class="dz-icon">${icon('upload')}</div>
          <div class="dz-title">拖拽论文到这里，或点击选择文件</div>
          <div class="dz-sub">建议上传最终稿或接近定稿的版本，分析结果更贴合实际情况</div>
        </div>
        ${selected}
        <button class="btn btn-primary btn-lg btn-block mt-16" id="pf-submit" type="button" ${loading ? 'disabled' : ''}>${loading ? '<span class="spinner"></span>正在体检，请稍候…' : `${icon('clipboardCheck')}开始免费体检`}</button>
        <div class="pf-privacy-note">${icon('shield')}<span>原文只在内存中解析并分析，不写入数据库、不进入日志；体检结果包含脱敏后的文件名（如“我的***.docx”）。最近一次的分数与问题清单只保存在本机浏览器，方便修改后再体检时对比进步。</span></div>
      </div>
    </section>

    <section class="card pf-steps-card">
      <div class="card-head"><div><h3>体检之后怎么用</h3><div class="hint">从免费体检到正式查重、排版与改写，一步一步来</div></div></div>
      <div class="card-body">
        <ol class="pf-step-list">
          <li><span class="pf-step-no">1</span><div><b>先看体检报告</b><p>按优先修改清单补齐缺失章节、引用和占位内容。</p></div></li>
          <li><span class="pf-step-no">2</span><div><b>用学校规则排版</b><p>按学校要求统一字体字号、标题层级、页眉页脚与目录。</p></div></li>
          <li><span class="pf-step-no">3</span><div><b>需要时继续做四维检测</b><p>公共库代理、公开学术源、自建库互查与 AIGC 预检，按需选择，检测未完成按项退款。</p><a href="#/home" class="pf-inline-link">去检测工作台 ${icon('arrowRight')}</a></div></li>
        </ol>
        <div class="pf-steps-note">${icon('info')}论文体检是写作自检工具，不等同于学校审查或官方查重结论，所有结果请结合学校规范人工复核。</div>
      </div>
    </section>
  </div>
  ${footerHtml()}`;
}

function resultHtml(r, file) {
  const f = r.file || {};
  const st = r.structure || {};
  const ci = r.citations || {};
  const wr = r.writing || {};
  const co = r.compliance || {};
  const tone = GRADE_TONE(r.score || 0);
  const sevLabel = { high: '优先处理', medium: '建议处理', low: '可选优化' };
  const dimIcon = { structure: 'bookOpen', citations: 'quote', writing: 'edit', compliance: 'clipboardCheck' };

  return `
  <div class="pf-result-head no-print">
    <div>
      <div class="pf-kicker"><span class="pf-kicker-dot"></span>体检完成 · ${esc(f.format || 'document')} · 约 ${esc(f.wordCount || 0)} 字</div>
      <h1 class="pf-result-title">${esc(f.name || '论文体检报告')}</h1>
    </div>
    <div class="row-wrap pf-result-actions">
      <button class="btn btn-primary btn-sm" type="button" id="pf-download-docx">${icon('fileText')}下载 Word 报告（可编辑）</button>
      <button class="btn btn-ghost btn-sm" type="button" id="pf-download-md">${icon('download')}Markdown</button>
      <button class="btn btn-ghost btn-sm" type="button" id="pf-copy-md">${icon('copy')}复制报告</button>
      <button class="btn btn-ghost btn-sm" type="button" id="pf-again">${icon('refresh')}重新体检</button>
      <a class="btn btn-ghost btn-sm" href="#/home">${icon('fileCheck')}去四维检测</a>
    </div>
  </div>

  <section class="pf-score-panel pf-tone-${tone}">
    <div class="pf-score-main">
      <div class="pf-score-ring" style="--pct:${Math.max(0, Math.min(100, Number(r.score) || 0))}" role="img" aria-label="综合得分 ${esc(r.score)} 分">
        <div class="pf-score-inner">
          <strong>${esc(r.score)}</strong>
          <span>综合得分 / 100</span>
        </div>
      </div>
      <div class="pf-score-copy">
        <div class="pf-grade">${esc(r.grade || '')}</div>
        <h2>${esc(r.summary || '')}</h2>
        <div class="pf-meta-row">
          <span>${esc(f.name || '—')}</span><i>·</i>
          <span>${esc((f.paragraphCount || 0))} 段</span><i>·</i>
          <span>${st.headingCount || 0} 个章节标题</span>
          ${f.titleHint ? `<i>·</i><span title="${esc(f.titleHint)}">标题：${esc(String(f.titleHint).slice(0, 28))}</span>` : ''}
        </div>
      </div>
    </div>
    <div class="pf-dimension-grid">
      ${(r.dimensions || []).map((d) => {
        const pct = d.max ? Math.round(Number(d.score) / Number(d.max) * 100) : 0;
        const cls = pct >= 85 ? 'good' : pct >= 65 ? 'mid' : pct >= 45 ? 'warn' : 'bad';
        return `<div class="pf-dim-card">
          <div class="pf-dim-top"><span class="pf-dim-name">${icon(dimIcon[d.key] || 'chart')}${esc(d.label)}</span><b>${esc(d.score)}<small>/${esc(d.max)}</small></b></div>
          <div class="bar-track"><div class="bar-fill pf-bar-${cls}" style="width:${pct}%"></div></div>
          <div class="pf-dim-sum">${esc(d.summary || '')}</div>
        </div>`;
      }).join('')}
    </div>
  </section>
  ${compareHtml(r._compare)}

  <section class="card pf-actions-card">
    <div class="card-head">
      <div><h3>${icon('target')}优先修改清单</h3><div class="hint">按影响程度排序，建议从上往下逐条处理；完成后重新体检对比分数变化</div></div>
      <span class="tag tag-gray">${(r.actions || []).length} 条建议</span>
    </div>
    <div class="card-body">
      <div class="pf-action-list">
        ${(r.actions || []).map((a) => `<div class="pf-action pf-sev-${esc(a.severity)}">
          <span class="pf-action-no">${esc(a.priority)}</span>
          <div class="pf-action-main">
            <div class="pf-action-title"><b>${esc(a.title)}</b><span class="pf-sev-tag">${esc(sevLabel[a.severity] || a.severity)}</span></div>
            <p>${esc(a.detail)}</p>
          </div>
          ${a.ctaHref ? `<a class="btn btn-ghost btn-sm pf-action-cta" href="${esc(a.ctaHref)}">${esc(a.ctaLabel || '去看看')}${icon('arrowRight')}</a>` : ''}
        </div>`).join('')}
      </div>
    </div>
  </section>

  <div class="pf-report-grid">
    <div class="stack">
      <section class="card">
        <div class="card-head">
          <div><h3>${icon('bookOpen')}论文结构</h3><div class="hint">识别到 ${esc(st.presentCount || 0)}/${esc(st.expectedCount || 0)} 个常见章节，共 ${esc(st.headingCount || 0)} 个章节标题</div></div>
          <span class="tag ${st.missing?.some(m => m.required) ? 'tag-red' : st.missing?.length ? 'tag-amber' : 'tag-green'}">${st.missing?.filter(m => m.required).length ? `缺 ${st.missing.filter(m => m.required).length} 个必需章节` : st.missing?.length ? '必需章节齐全' : '结构完整'}</span>
        </div>
        <div class="card-body">
          <div class="pf-section-grid">
            ${(st.sections || []).map((sec) => `<div class="pf-section-item ${sec.found ? 'ok' : sec.required ? 'miss' : 'optional'}">
              <span class="pf-section-ic">${icon(sec.found ? 'check' : sec.required ? 'x' : 'info')}</span>
              <div class="pf-section-info">
                <div><b>${esc(sec.label)}</b>${sec.required ? '' : '<span class="pf-req-tag">建议</span>'}</div>
                <small>${sec.found ? `${esc(sec.heading || '已识别')} · 约 ${esc(sec.chars || 0)} 字` : sec.required ? '未识别到，建议补全' : '可选章节'}</small>
              </div>
            </div>`).join('')}
          </div>
          ${(st.abstract?.found || st.keywords?.found) ? `<div class="pf-struct-meta">
            ${st.abstract?.found ? `<div class="pf-struct-pill"><span>${icon('fileText')}摘要</span><b>${st.abstract.isEnglish ? `英文约 ${esc(st.abstract.words)} 词` : `约 ${esc(st.abstract.chars)} 字`}</b><small>${st.abstract.isEnglish ? (st.abstract.englishPresent ? '已配套' : '') : (st.abstract.englishPresent ? '英文摘要已配套' : '未识别到英文摘要')}</small></div>` : ''}
            ${st.keywords?.found ? `<div class="pf-struct-pill"><span>${icon('list')}关键词</span><b>${esc(st.keywords.count)} 个</b><small>${esc((st.keywords.items || []).slice(0, 5).join('；'))}</small></div>` : ''}
          </div>` : ''}
          ${(st.issues || []).length ? `<div class="pf-issue-list mt-12">
            ${st.issues.map((it) => `<div class="pf-issue pf-sev-${esc(it.severity)}"><span class="pf-issue-dot"></span><div><b>${esc(it.message)}</b></div></div>`).join('')}
          </div>` : ''}
          ${(st.missing || []).length ? `<div class="pf-missing-hints">
            ${st.missing.map((m) => `<div class="pf-missing-row ${m.required ? 'required' : ''}">${icon(m.required ? 'alert' : 'info')}<div><b>${esc(m.label)}（${m.required ? '必需' : '建议'}）</b><span>${esc(m.hint)}</span></div></div>`).join('')}
          </div>` : ''}
          ${(st.outline || []).length ? `<details class="details-box pf-outline-box">
            <summary>${icon('list')}查看识别的章节大纲（${st.outline.length} 条）</summary>
            <div class="pf-outline">
              ${st.outline.map((h) => `<div class="pf-outline-row" style="padding-left:${Math.min(3, Math.max(0, (h.level || 1) - 1)) * 16}px">
                <span class="pf-outline-lv">L${esc(h.level || 1)}</span><span class="pf-outline-title">${esc(h.title)}</span><span class="pf-outline-wc">${esc(h.wordCount || 0)} 字</span>
              </div>`).join('')}
            </div>
          </details>` : ''}
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div><h3>${icon('quote')}引用与参考文献</h3><div class="hint">${esc(ci.note || '基于编号与作者-年份引用的启发式检查')}</div></div>
          <div class="row-wrap" style="gap:6px">
            <span class="tag ${(ci.issues || []).some(i => i.severity === 'high') ? 'tag-red' : (ci.issues || []).length ? 'tag-amber' : 'tag-green'}">${esc(ci.score)}/${esc(ci.max)} 分</span>
            <a class="btn btn-ghost btn-sm" href="#/refs">${icon('wand')}参考文献工坊</a>
          </div>
        </div>
        <div class="card-body">
          <div class="pf-mini-stats">
            <div><strong>${esc(ci.referenceCount || 0)}</strong><span>参考文献条目</span></div>
            <div><strong>${esc(ci.inTextCitationCount || 0)}</strong><span>正文引用标注</span></div>
            <div><strong>${esc(ci.withTypeMarker || 0)}/${esc(ci.referenceCount || 0)}</strong><span>含文献类型标识</span></div>
            <div><strong>${esc(ci.withYear || 0)}/${esc(ci.referenceCount || 0)}</strong><span>含出版年份</span></div>
            ${(ci.duplicateReferenceCount || 0) > 0 ? `<div class="${ci.duplicateReferenceCount ? 'is-warn' : ''}"><strong>${esc(ci.duplicateReferenceCount)}</strong><span>疑似重复文献</span></div>` : ''}
            ${(ci.referenceNumberGaps || []).length ? `<div class="is-warn"><strong>${esc(ci.referenceNumberGaps.length)}</strong><span>编号跳号</span></div>` : ''}
          </div>
          ${(ci.issues || []).length ? `<div class="pf-issue-list">
            ${ci.issues.map((it) => `<div class="pf-issue pf-sev-${esc(it.severity)}">
              <span class="pf-issue-dot"></span><div><b>${esc(it.message)}</b>${it.sample ? `<small>示例：${esc(it.sample)}</small>` : ''}</div>
            </div>`).join('')}
          </div>` : '<div class="pf-empty-ok">' + icon('check') + '<span>未发现明显的引用与文献表对应问题。仍建议人工核对学校格式要求。</span></div>'}
          ${(ci.missingReferences || []).length ? `<div class="pf-num-chips"><span>正文引用但文献表缺失：</span>${ci.missingReferences.map(n => `<code>[${esc(n)}]</code>`).join('')}</div>` : ''}
          ${(ci.unusedReferences || []).length ? `<div class="pf-num-chips"><span>文献表列出但疑似未引用：</span>${ci.unusedReferences.map(n => `<code>[${esc(n)}]</code>`).join('')}</div>` : ''}
          ${(ci.unusedPreviews || []).length ? `<details class="details-box"><summary>${icon('eye')}查看疑似未引用文献预览（${ci.unusedPreviews.length} 条）</summary><div class="pf-entry-list">${ci.unusedPreviews.map(e => `<div><b>[${esc(e.number)}]</b> ${esc(e.text)}</div>`).join('')}</div></details>` : ''}
          ${(ci.entriesPreview || []).length ? `<details class="details-box"><summary>${icon('list')}查看识别到的前 ${ci.entriesPreview.length} 条参考文献</summary><div class="pf-entry-list">${ci.entriesPreview.map(e => `<div>${esc(e)}</div>`).join('')}</div></details>` : ''}
        </div>
      </section>
    </div>

    <div class="stack">
      <section class="card">
        <div class="card-head">
          <div><h3>${icon('edit')}行文规范</h3><div class="hint">段落与句长、口语化 / 套话 / 绝对化表达、重复段落</div></div>
          <span class="tag ${(wr.issues || []).some(i => i.severity === 'high') ? 'tag-red' : (wr.issues || []).some(i => i.severity === 'medium') ? 'tag-amber' : 'tag-green'}">${esc(wr.score)}/${esc(wr.max)} 分</span>
        </div>
        <div class="card-body">
          <div class="pf-highlight-chips">
            ${(wr.highlights || []).map((h) => `<div class="pf-highlight"><span>${esc(h.label)}</span><b>${esc(h.value)}</b></div>`).join('')}
          </div>
          ${(wr.styleHits || []).length ? `<div class="pf-style-hits">
            ${wr.styleHits.map((h) => `<span class="pf-style-hit pf-style-${esc(h.category)}"><b>${esc(h.label)}</b> ${esc(h.count)} 处 <small>${esc((h.keywords || []).join('、'))}</small></span>`).join('')}
          </div>` : ''}
          ${(wr.issues || []).length ? `<div class="pf-issue-list">
            ${wr.issues.map((it) => `<div class="pf-issue pf-sev-${esc(it.severity)}"><span class="pf-issue-dot"></span><div><b>${esc(it.message)}</b>${it.sample ? `<small>示例：${esc(it.sample)}</small>` : ''}</div></div>`).join('')}
          </div>` : '<div class="pf-empty-ok">' + icon('check') + '<span>段落长度、句子节奏与表达风格未发现明显问题。</span></div>'}
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div><h3>${icon('clipboardCheck')}学术规范</h3><div class="hint">占位符、空括号、重复粘贴、图表编号与正文引用</div></div>
          <span class="tag ${(co.checks || []).every(c => c.passed) ? 'tag-green' : 'tag-amber'}">${esc(co.score)}/${esc(co.max)} 分</span>
        </div>
        <div class="card-body">
          <div class="check-list">
            ${(co.checks || []).map((c) => `<div class="check-item ${c.passed ? 'ok' : 'bad'}">
              <span class="check-ic">${icon(c.passed ? 'check' : 'alert')}</span>
              <div><div class="check-label">${esc(c.label)}</div><div class="check-detail">${esc(c.detail)}</div></div>
            </div>`).join('')}
          </div>
          ${(co.placeholderHits || []).length ? `<div class="pf-placeholder-list">
            ${co.placeholderHits.map((h) => `<div><code>${esc(h.keyword)}</code><span>出现 ${esc(h.count)} 次</span><small>${esc(h.sample)}</small></div>`).join('')}
          </div>` : ''}
          ${(co.figuresTables?.captions || []).length ? `<details class="details-box" open><summary>${icon('list')}识别到的图表标题（${co.figuresTables.captions.length} 个）</summary>
            <div class="pf-caption-list">
              ${co.figuresTables.captions.map((c) => {
                const cited = (co.figuresTables.mentioned?.[c.kind] || []).includes(c.number);
                return `<div class="pf-caption-row"><b>${esc(c.label)}${esc(c.number)}</b><span>${esc(c.text)}</span><em class="${cited ? 'ok' : 'warn'}">${cited ? '正文已引用' : '正文未引用'}</em></div>`;
              }).join('')}
            </div>
          </details>` : ''}
        </div>
      </section>

      <section class="pf-next-card">
        <div class="pf-next-title">${icon('sparkles')}下一步建议</div>
        <p>把体检里的高优先级问题改完后，再上传定稿做正式查重 / 排版 / 改写。体检本身免费，不创建检测订单，也不会自动扣费。</p>
        <div class="row-wrap">
          <a class="btn btn-primary btn-sm" href="#/refs">${icon('quote')}参考文献工坊</a>
          <a class="btn btn-ghost btn-sm" href="#/format">${icon('layout')}学校规则排版</a>
          <a class="btn btn-ghost btn-sm" href="#/rewrite">${icon('edit')}辅助改写</a>
          <a class="btn btn-ghost btn-sm" href="#/home">${icon('fileCheck')}四维检测</a>
        </div>
      </section>
    </div>
  </div>

  <div class="disclaimer-box">
    ${icon('shield')}
    <div><div class="disclaimer-title">体检说明</div>${esc(r.disclaimer || '')} · 引擎 ${esc(r.engineVersion || '')}</div>
  </div>
  ${footerHtml()}`;
}


const LAST_KEY = 'pf_preflight_last_v2';

function loadLastSnapshot() {
  try {
    const raw = localStorage.getItem(LAST_KEY);
    if (!raw) return null;
    const snap = JSON.parse(raw);
    if (!snap || typeof snap.score !== 'number' || !Array.isArray(snap.issues)) return null;
    return snap;
  } catch {
    return null;
  }
}

function saveSnapshot(r) {
  try {
    const snap = {
      ts: Date.now(),
      score: Number(r.score) || 0,
      grade: r.grade || '',
      engine: r.engineVersion || '',
      dimensions: (r.dimensions || []).map((d) => ({ key: d.key, label: d.label, score: Number(d.score) || 0, max: Number(d.max) || 0 })),
      issues: (r.actions || []).map((a) => String(a.title || '')).filter(Boolean),
    };
    localStorage.setItem(LAST_KEY, JSON.stringify(snap));
  } catch {
    /* 浏览器禁用本地存储时静默跳过，不影响体检 */
  }
}

function compareSnapshots(prev, cur) {
  if (!prev) return null;
  const curIssues = (cur.actions || []).map((a) => String(a.title || '')).filter(Boolean);
  const before = new Set(prev.issues || []);
  const now = new Set(curIssues);
  const resolved = [...before].filter((x) => !now.has(x));
  const added = curIssues.filter((x) => !before.has(x));
  const prevDims = new Map((prev.dimensions || []).map((d) => [d.key, d]));
  const dims = (cur.dimensions || []).map((d) => {
    const old = prevDims.get(d.key);
    const delta = old ? Math.round((Number(d.score) - Number(old.score)) * 10) / 10 : null;
    return { label: d.label, delta };
  }).filter((d) => d.delta !== null);
  const score = Number(cur.score) || 0;
  const delta = Math.round((score - prev.score) * 10) / 10;
  return { prevScore: prev.score, prevTs: prev.ts, delta, dims, resolved, added };
}

function compareHtml(cmp) {
  if (!cmp) return '';
  const tone = cmp.delta > 0 ? 'up' : cmp.delta < 0 ? 'down' : 'flat';
  const deltaText = cmp.delta > 0 ? `+${cmp.delta}` : cmp.delta < 0 ? `${cmp.delta}` : '±0';
  const when = cmp.prevTs ? new Date(cmp.prevTs).toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' }) : '上次';
  const summary = cmp.delta > 0 ? '比上次有进步' : cmp.delta < 0 ? '比上次略低，建议先看新增问题' : '与上次持平';
  const listHtml = (items, cls, mark) => items.length
    ? `<ul class="pf-cmp-list ${cls}">${items.slice(0, 4).map((t) => `<li>${mark}${esc(t)}</li>`).join('')}${items.length > 4 ? `<li class="pf-cmp-more">还有 ${items.length - 4} 项…</li>` : ''}</ul>`
    : '';
  return `<section class="card pf-compare-card pf-cmp-${tone}">
    <div class="pf-cmp-head">
      <div class="pf-cmp-title">${icon('refresh')}与上次体检对比 <small>${esc(when)} · 仅保存在本机浏览器</small></div>
      <span class="pf-cmp-summary">${summary}</span>
    </div>
    <div class="pf-cmp-body">
      <div class="pf-cmp-score">
        <div class="pf-cmp-delta">${deltaText}<small>分</small></div>
        <div class="pf-cmp-from">上次 ${esc(cmp.prevScore)} 分 → 本次 ${esc(Number(cmp.prevScore) + Number(cmp.delta))} 分</div>
      </div>
      <div class="pf-cmp-mid">
        ${cmp.dims.length ? `<div class="pf-cmp-dims">${cmp.dims.map((d) => {
          const cls = d.delta > 0 ? 'up' : d.delta < 0 ? 'down' : 'flat';
          const txt = d.delta > 0 ? `+${d.delta}` : d.delta < 0 ? `${d.delta}` : '±0';
          return `<span class="pf-cmp-dim pf-dim-${cls}">${esc(d.label)} <b>${txt}</b></span>`;
        }).join('')}</div>` : ''}
      </div>
      <div class="pf-cmp-changes">
        ${cmp.resolved.length ? `<div><b class="pf-cmp-ok">${icon('check')}已解决 ${cmp.resolved.length} 项</b>${listHtml(cmp.resolved, 'ok', '')}</div>` : ''}
        ${cmp.added.length ? `<div><b class="pf-cmp-new">${icon('alert')}新增 ${cmp.added.length} 项</b>${listHtml(cmp.added, 'new', '')}</div>` : ''}
        ${!cmp.resolved.length && !cmp.added.length ? `<div class="pf-cmp-same">${icon('info')}问题清单与上次一致，继续按优先修改清单处理即可。</div>` : ''}
      </div>
    </div>
  </section>`;
}
