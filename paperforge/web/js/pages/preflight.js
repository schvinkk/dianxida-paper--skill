import { icon } from '../icons.js';
import { api, apiDownloadPostForm } from '../api.js';
import { mountShell } from '../layout.js';
import { esc, footerHtml, toast } from '../ui.js';

const ALLOWED_EXT = ['docx', 'pdf', 'txt', 'md', 'markdown'];
const MAX_MB = 30;

const CHECK_ITEMS = [
  ['bookOpen', '章节结构', '识别摘要、关键词、绪论、文献综述、研究方法、结果、讨论、结论、参考文献等章节是否齐全，并估算各章篇幅。'],
  ['quote', '引用与文献', '核对 [n] 与（作者，年份）引用标注，检查正文引用与参考文献表是否一一对应，提示 GB/T 7714 常见格式缺项。'],
  ['edit', '行文规范', '查看段落/句长分布、长句占比、章节标题数量与重复段落，给出可操作的精简建议。'],
  ['clipboardCheck', '学术规范', '检查“此处填写 / 待补充 / TODO / XXX”等未完成占位符、空括号与重复粘贴内容。'],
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
      main.querySelector('#pf-download-md')?.addEventListener('click', async (event) => {
        const btn = event.currentTarget;
        if (!file) { toast('请重新上传文件后再下载报告', 'warn'); return; }
        btn.disabled = true;
        const old = btn.innerHTML;
        btn.innerHTML = `<span class="spinner"></span>正在生成报告…`;
        try {
          const fd = new FormData();
          fd.append('file', file, file.name);
          fd.append('format', 'md');
          const res = await apiDownloadPostForm('/api/preflight/upload', fd, 'paperforge-preflight.md');
          toast(`已下载体检报告：${res.name}`, 'success');
        } catch (err) {
          toast(err.message || '报告下载失败', 'error');
        } finally {
          btn.disabled = false; btn.innerHTML = old;
        }
      });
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
      <div class="pf-kicker"><span class="pf-kicker-dot"></span>免费 · 免登录 · 不保存原文</div>
      <h1>先做一次<em>论文体检</em>，<br>再决定下一步改什么。</h1>
      <p class="pf-lead">上传你的论文，30 秒内得到结构、引用、行文与学术规范四张体检单。完全免费，原文只在服务器内存中解析，不写入数据库、不需要注册；体检结果会给出按优先级排序的修改清单。</p>
      <div class="pf-intro-tags">
        <span class="pf-tag">${icon('shield')}不落盘</span>
        <span class="pf-tag">${icon('clock')}约 10–30 秒</span>
        <span class="pf-tag">${icon('check')}免登录</span>
        <span class="pf-tag">${icon('fileText')}支持 Word / PDF / TXT / MD</span>
      </div>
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
        <div class="pf-privacy-note">${icon('shield')}<span>原文只在内存中解析并分析，不写入数据库、不进入日志；体检结果包含脱敏后的文件名（如“我的***.docx”）。</span></div>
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
    <div class="row-wrap">
      <button class="btn btn-ghost btn-sm" type="button" id="pf-copy-md">${icon('copy')}复制报告</button>
      <button class="btn btn-ghost btn-sm" type="button" id="pf-download-md">${icon('download')}下载 Markdown 报告</button>
      <button class="btn btn-ghost btn-sm" type="button" id="pf-again">${icon('refresh')}重新体检</button>
      <a class="btn btn-primary btn-sm" href="#/home">${icon('fileCheck')}去四维检测</a>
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
          <span class="tag ${(ci.issues || []).some(i => i.severity === 'high') ? 'tag-red' : (ci.issues || []).length ? 'tag-amber' : 'tag-green'}">${esc(ci.score)}/${esc(ci.max)} 分</span>
        </div>
        <div class="card-body">
          <div class="pf-mini-stats">
            <div><strong>${esc(ci.referenceCount || 0)}</strong><span>参考文献条目</span></div>
            <div><strong>${esc(ci.inTextCitationCount || 0)}</strong><span>正文引用标注</span></div>
            <div><strong>${esc(ci.withTypeMarker || 0)}/${esc(ci.referenceCount || 0)}</strong><span>含文献类型标识</span></div>
            <div><strong>${esc(ci.withYear || 0)}/${esc(ci.referenceCount || 0)}</strong><span>含出版年份</span></div>
          </div>
          ${(ci.issues || []).length ? `<div class="pf-issue-list">
            ${ci.issues.map((it) => `<div class="pf-issue pf-sev-${esc(it.severity)}">
              <span class="pf-issue-dot"></span><div><b>${esc(it.message)}</b>${it.sample ? `<small>示例：${esc(it.sample)}</small>` : ''}</div>
            </div>`).join('')}
          </div>` : '<div class="pf-empty-ok">' + icon('check') + '<span>未发现明显的引用与文献表对应问题。仍建议人工核对学校格式要求。</span></div>'}
          ${(ci.missingReferences || []).length ? `<div class="pf-num-chips"><span>正文引用但文献表缺失：</span>${ci.missingReferences.map(n => `<code>[${esc(n)}]</code>`).join('')}</div>` : ''}
          ${(ci.unusedReferences || []).length ? `<div class="pf-num-chips"><span>文献表列出但疑似未引用：</span>${ci.unusedReferences.map(n => `<code>[${esc(n)}]</code>`).join('')}</div>` : ''}
          ${(ci.entriesPreview || []).length ? `<details class="details-box"><summary>${icon('list')}查看识别到的前 ${ci.entriesPreview.length} 条参考文献</summary><div class="pf-entry-list">${ci.entriesPreview.map(e => `<div>${esc(e)}</div>`).join('')}</div></details>` : ''}
        </div>
      </section>
    </div>

    <div class="stack">
      <section class="card">
        <div class="card-head">
          <div><h3>${icon('edit')}行文规范</h3><div class="hint">段落与句子长度、章节标题、重复段落</div></div>
          <span class="tag ${(wr.issues || []).some(i => i.severity === 'high') ? 'tag-red' : (wr.issues || []).some(i => i.severity === 'medium') ? 'tag-amber' : 'tag-green'}">${esc(wr.score)}/${esc(wr.max)} 分</span>
        </div>
        <div class="card-body">
          <div class="pf-highlight-chips">
            ${(wr.highlights || []).map((h) => `<div class="pf-highlight"><span>${esc(h.label)}</span><b>${esc(h.value)}</b></div>`).join('')}
          </div>
          ${(wr.issues || []).length ? `<div class="pf-issue-list">
            ${wr.issues.map((it) => `<div class="pf-issue pf-sev-${esc(it.severity)}"><span class="pf-issue-dot"></span><div><b>${esc(it.message)}</b>${it.sample ? `<small>示例：${esc(it.sample)}</small>` : ''}</div></div>`).join('')}
          </div>` : '<div class="pf-empty-ok">' + icon('check') + '<span>段落长度与句子节奏未发现明显问题。</span></div>'}
        </div>
      </section>

      <section class="card">
        <div class="card-head">
          <div><h3>${icon('clipboardCheck')}学术规范</h3><div class="hint">占位符、空括号、重复粘贴与标题线索</div></div>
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
        </div>
      </section>

      <section class="pf-next-card">
        <div class="pf-next-title">${icon('sparkles')}下一步建议</div>
        <p>把体检里的高优先级问题改完后，再上传定稿做正式查重 / 排版 / 改写。体检本身免费，不创建检测订单，也不会自动扣费。</p>
        <div class="row-wrap">
          <a class="btn btn-primary btn-sm" href="#/format">${icon('layout')}学校规则排版</a>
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
