import { icon } from '../icons.js';
import { api, apiDownloadPostForm } from '../api.js';
import { mountShell } from '../layout.js';
import { esc, footerHtml, toast, copyText } from '../ui.js';

const ALLOWED_EXT = ['docx', 'pdf', 'txt', 'md', 'markdown'];
const MAX_MB = 30;
const SAMPLE = `[1] 张伟, 刘洋. 数字经济背景下县域电商发展路径研究[J]. 商业经济研究, 2023, 42(8): 112-115.
[2] 王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96.
[3] 李华, 陈静. 数字素养与农户电商参与行为[J]. 中国农村经济, 2022, 38(3): 45-58.
[3] 李华, 陈静. 数字素养与农户电商参与行为[J]. 中国农村经济, 2022, 38(3): 45-58.
4. 周敏. 乡村振兴视域下农村电商高质量发展研究[D]. 昆明: 云南大学, 2022.
[7] 刘芳. 农村电子商务供应链优化研究[M]. 北京: 科学出版社, 2020.
[8] 国家统计局. 统计公报. https://www.stats.gov.cn/`;

const TYPE_GUIDE = [
  ['J', '期刊文章'], ['M', '图书 / 专著'], ['D', '学位论文'], ['C', '会议论文'],
  ['N', '报纸文章'], ['R', '报告'], ['EB/OL', '电子资源'], ['S', '标准 / 专利'],
];

export async function renderRefs(app) {
  document.title = '参考文献工坊 · PaperForge 论文工坊';
  const main = mountShell(app, { active: 'refs', title: '参考文献工坊', subtitle: 'GB/T 7714 常见格式整理 · 免费' });
  let mode = 'text';
  let text = '';
  let file = null;
  let loading = false;
  let report = null;
  let errorMsg = '';
  let source = null;
  let onlyIssues = false;

  const draw = () => {
    main.innerHTML = report ? resultHtml(report, source, onlyIssues) : introHtml({ mode, text, file, loading, errorMsg });
    bind();
  };

  const bind = () => {
    if (report) {
      main.querySelector('#rf-again')?.addEventListener('click', () => {
        report = null; errorMsg = ''; loading = false; onlyIssues = false; draw();
        window.scrollTo({ top: 0, behavior: 'smooth' });
      });
      const bindDownload = (selector, fmt, fallback, label) => {
        main.querySelector(selector)?.addEventListener('click', async (event) => {
          const btn = event.currentTarget;
          if (!source) { toast('请重新整理后再下载', 'warn'); return; }
          btn.disabled = true;
          const old = btn.innerHTML;
          btn.innerHTML = `<span class="spinner"></span>正在生成${label}…`;
          try {
            const fd = new FormData();
            if (source.mode === 'file' && source.file) fd.append('file', source.file, source.file.name);
            else fd.append('text', source.text || '');
            fd.append('format', fmt);
            const res = await apiDownloadPostForm('/api/tools/references/upload', fd, fallback);
            toast(`已下载：${res.name}`, 'success');
          } catch (err) {
            toast(err.message || '下载失败', 'error');
          } finally {
            btn.disabled = false; btn.innerHTML = old;
          }
        });
      };
      bindDownload('#rf-download-docx', 'docx', 'paperforge-references.docx', ' Word 文档');
      bindDownload('#rf-download-md', 'md', 'paperforge-references.md', ' Markdown 清单');
      main.querySelector('#rf-copy-all')?.addEventListener('click', () => copyText(report.formattedText || '', '已复制规范化后的参考文献'));
      main.querySelectorAll('[data-copy-entry]').forEach((btn) => {
        btn.addEventListener('click', () => {
          const idx = Number(btn.dataset.copyEntry);
          const e = (report.entries || []).find((x) => x.index === idx);
          if (e) copyText(`[${e.number}] ${e.normalized}`, '已复制这条参考文献');
        });
      });
      main.querySelectorAll('[data-rf-filter]').forEach((btn) => {
        btn.addEventListener('click', () => { onlyIssues = btn.dataset.rfFilter === 'issues'; draw(); });
      });
      return;
    }

    main.querySelectorAll('[data-rf-tab]').forEach((btn) => {
      btn.addEventListener('click', () => {
        if (mode === btn.dataset.rfTab) return;
        mode = btn.dataset.rfTab; errorMsg = ''; draw();
      });
    });

    const errBox = main.querySelector('#rf-error');
    const showErr = (m) => {
      errorMsg = m || '';
      if (!errBox) return;
      errBox.textContent = errorMsg;
      errBox.classList.toggle('hidden', !errorMsg);
    };

    const ta = main.querySelector('#rf-text');
    const counter = main.querySelector('#rf-count');
    const updateCount = () => {
      if (counter && ta) counter.textContent = `${ta.value.length} 字符 · 约 ${ta.value.split(/\\n/).filter((x) => x.trim()).length} 条`;
    };
    ta?.addEventListener('input', () => { text = ta.value; updateCount(); });
    main.querySelector('#rf-sample')?.addEventListener('click', () => {
      text = SAMPLE;
      if (ta) ta.value = text;
      updateCount(); showErr('');
      toast('已载入示例参考文献，点击“开始整理”查看效果', 'info');
    });
    main.querySelector('#rf-clear')?.addEventListener('click', () => {
      text = ''; if (ta) ta.value = ''; updateCount(); showErr(''); ta?.focus();
    });
    updateCount();

    const dropzone = main.querySelector('#rf-dropzone');
    const input = main.querySelector('#rf-file');
    const acceptFile = (f) => {
      showErr('');
      if (!f) return;
      const ext = (f.name.split('.').pop() || '').toLowerCase();
      if (!ALLOWED_EXT.includes(ext)) { showErr('仅支持 .docx / .pdf / .txt / .md；旧版 .doc 请先另存为 .docx。'); return; }
      if (f.size > MAX_MB * 1024 * 1024) { showErr(`文件超过 ${MAX_MB} MB 上限，请压缩或拆分后再上传。`); return; }
      if (!f.size) { showErr('这个文件是空的，请重新选择。'); return; }
      file = f;
      draw();
    };
    input?.addEventListener('change', () => acceptFile(input.files?.[0]));
    main.querySelector('#rf-remove-file')?.addEventListener('click', () => { file = null; showErr(''); draw(); });
    dropzone?.addEventListener('dragover', (e) => { e.preventDefault(); dropzone.classList.add('dragover'); });
    dropzone?.addEventListener('dragleave', () => dropzone.classList.remove('dragover'));
    dropzone?.addEventListener('drop', (e) => {
      e.preventDefault(); dropzone.classList.remove('dragover');
      acceptFile(e.dataTransfer?.files?.[0]);
    });

    const submit = async () => {
      if (loading) return;
      if (mode === 'text') {
        if (!text.trim()) { showErr('请先粘贴参考文献，每行一条；也可以点“载入示例”看看效果。'); return; }
      } else if (!file) {
        showErr('请先选择论文或参考文献文件（.docx / .pdf / .txt / .md）。'); return;
      }
      loading = true; errorMsg = '';
      draw();
      try {
        let res;
        if (mode === 'text') {
          res = await api.post('/api/tools/references', { text, format: 'json' }, { auth: false });
          source = { mode: 'text', text };
        } else {
          const fd = new FormData();
          fd.append('file', file, file.name);
          fd.append('format', 'json');
          res = await api.postForm('/api/tools/references/upload', fd, { auth: false });
          source = { mode: 'file', file };
        }
        report = res;
        loading = false;
        draw();
        window.scrollTo({ top: 0, behavior: 'smooth' });
        const s = report.stats || {};
        toast(`整理完成：共 ${s.total || 0} 条，疑似重复 ${s.duplicateCount || 0} 条`, 'success');
      } catch (err) {
        loading = false;
        errorMsg = err.message || '整理失败，请稍后重试';
        draw();
      }
    };
    main.querySelector('#rf-submit')?.addEventListener('click', submit);
  };

  draw();
}

function heroHtml() {
  return `
  <section class="rf-hero">
    <div class="rf-hero-copy">
      <div class="pf-kicker"><span class="pf-kicker-dot"></span>免费 · 免登录 · 仅内存处理</div>
      <h1>把参考文献<em>一次理整齐</em>，<br>再放回论文里。</h1>
      <p class="rf-lead">粘贴文献列表，或直接上传整篇论文，自动定位“参考文献”章节：统一 GB/T 7714 常见格式、补全文献类型标识、从 [1] 连续编号，并标出缺年份、缺出处与疑似重复。整理结果可以一键导出可编辑的 Word 文档。</p>
      <div class="pf-intro-tags">
        <span class="pf-tag">${icon('quote')}GB/T 7714 常见形式</span>
        <span class="pf-tag">${icon('fileText')}论文自动抽取文献</span>
        <span class="pf-tag">${icon('shield')}不落盘</span>
        <span class="pf-tag">${icon('download')}可导出 Word / Markdown / TXT</span>
      </div>
    </div>
    <div class="rf-hero-side">
      <div class="rf-beforeafter">
        <div class="rf-ba-label">整理前</div>
        <div class="rf-ba-old">王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96.</div>
        <div class="rf-ba-arrow">${icon('arrowRight')} 自动补全类型标识 [J]，重新编号</div>
        <div class="rf-ba-label ok">整理后</div>
        <div class="rf-ba-new"><span>[2]</span> 王明. 农村物流基础设施对农产品上行的影响<b>[J]</b>. 农业经济问题, 2021, 43(5): 88-96.</div>
      </div>
    </div>
  </section>`;
}

function introHtml({ mode, text, file, loading, errorMsg }) {
  const selected = file ? `<div class="selected-file">
      <div class="file-ic">${icon('fileText')}</div>
      <div class="file-meta"><div class="file-name">${esc(file.name)}</div><div class="file-size">${(file.size / 1024 / 1024).toFixed(2)} MB · 仅在内存中解析</div></div>
      <button class="icon-btn" type="button" id="rf-remove-file" aria-label="移除文件">${icon('x')}</button>
    </div>` : '';
  return `${heroHtml()}
  <div class="split rf-work">
    <section class="card rf-input-card">
      <div class="card-head">
        <div><h3>${icon('edit')}① 放入参考文献</h3><div class="hint">每行一条，带不带 [n] 编号都可以；也可上传整篇论文自动抽取文末参考文献</div></div>
        <span class="tag tag-green">${icon('lock')}仅内存解析</span>
      </div>
      <div class="card-body">
        <div class="rf-tabs" role="tablist" aria-label="输入方式">
          <button class="rf-tab ${mode === 'text' ? 'active' : ''}" type="button" role="tab" aria-selected="${mode === 'text'}" data-rf-tab="text">${icon('edit')}粘贴文本</button>
          <button class="rf-tab ${mode === 'file' ? 'active' : ''}" type="button" role="tab" aria-selected="${mode === 'file'}" data-rf-tab="file">${icon('upload')}上传论文 / 文件</button>
        </div>
        <div id="rf-error" class="form-error ${errorMsg ? '' : 'hidden'} mb-12" role="alert">${esc(errorMsg)}</div>
        ${mode === 'text' ? `
          <textarea class="textarea rf-textarea" id="rf-text" placeholder="把参考文献逐行粘贴在这里，例如：&#10;[1] 张伟, 刘洋. 数字经济背景下县域电商发展路径研究[J]. 商业经济研究, 2023, 42(8): 112-115.&#10;王明. 农村物流基础设施对农产品上行的影响. 农业经济问题, 2021, 43(5): 88-96." spellcheck="false">${esc(text)}</textarea>
          <div class="rf-text-foot">
            <span id="rf-count" class="hint">0 字符</span>
            <span class="row-wrap" style="gap:6px">
              <button class="btn btn-ghost btn-sm" type="button" id="rf-sample">${icon('sparkles')}载入示例</button>
              <button class="btn btn-ghost btn-sm" type="button" id="rf-clear">${icon('trash')}清空</button>
            </span>
          </div>` : `
          <div class="dropzone pf-dropzone" id="rf-dropzone" tabindex="0" role="button" aria-label="选择论文或参考文献文件">
            <input type="file" id="rf-file" accept=".docx,.pdf,.txt,.md,.markdown" aria-label="选择论文或参考文献文件">
            <div class="dz-icon">${icon('upload')}</div>
            <div class="dz-title">拖拽论文或文献列表到这里，或点击选择</div>
            <div class="dz-sub">含“参考文献”章节的论文会自动抽取文末文献；纯文献列表文件会整份整理。支持 .docx / .pdf / .txt / .md</div>
            <div class="format-row"><span>DOCX</span><span>PDF</span><span>TXT</span><span>MD</span></div>
          </div>
          ${selected}
          <div class="rf-limit-hint">${icon('info')}单文件上限 ${MAX_MB} MB；扫描件 PDF 无法识别文字，请先转为可复制文本或 .docx。</div>`}
        <button class="btn btn-primary btn-lg btn-block mt-16" id="rf-submit" type="button" ${loading ? 'disabled' : ''}>${loading ? '<span class="spinner"></span>正在整理参考文献…' : `${icon('wand')}开始整理参考文献`}</button>
        <div class="pf-privacy-note">${icon('shield')}<span>原文只在服务器内存中处理，不写入数据库、不进入日志、不创建账号或任务；整理结果中的文件名会脱敏显示。</span></div>
      </div>
    </section>

    <div class="stack">
      <section class="card">
        <div class="card-head"><div><h3>${icon('sparkles')}② 你会得到什么</h3><div class="hint">三步把杂乱的文献表变成可交稿格式</div></div></div>
        <div class="card-body">
          <div class="rf-steps">
            <div class="rf-step"><span class="rf-step-no">1</span><div><b>自动规范</b><p>统一“作者. 题名[类型]. 出处, 年份, 卷期: 页码.”的常见 GB/T 7714 写法，并从 [1] 连续重新编号。</p></div></div>
            <div class="rf-step"><span class="rf-step-no">2</span><div><b>逐条体检</b><p>标出推测补全的类型、缺少年份或出处、疑似重复、原文编号重复与跳号，提醒你逐条核对。</p></div></div>
            <div class="rf-step"><span class="rf-step-no">3</span><div><b>导出带走</b><p>复制全部、下载 TXT / Markdown，或下载一份可继续编辑、批注和打印的 Word 文献清单。</p></div></div>
          </div>
          <div class="rf-callout">${icon('quote')}<div><b>适合谁用？</b><span>第一次写论文、文献格式混乱、从不同数据库复制来的条目体例不统一，或者不知道学校要求的 [J]/[M]/[D] 该填哪个的同学。</span></div></div>
        </div>
      </section>
      <section class="card rf-tips-card">
        <div class="card-head"><div><h3>${icon('bookOpen')}GB/T 7714 类型速查</h3><div class="hint">工具会自动推断并标注，提交前请核对</div></div></div>
        <div class="card-body">
          <div class="rf-type-grid">
            ${TYPE_GUIDE.map(([code, label]) => `<div class="rf-type-item"><code>[${code}]</code><span>${label}</span></div>`).join('')}
          </div>
          <div class="rf-next-links">
            <a href="#/preflight">${icon('clipboardCheck')}去论文体检检查引用对应与漏引 ${icon('arrowRight')}</a>
            <a href="#/format">${icon('layout')}按学校规则排版全文 ${icon('arrowRight')}</a>
          </div>
        </div>
      </section>
    </div>
  </div>
  ${footerHtml()}`;
}

function resultHtml(r, source, onlyIssues) {
  const s = r.stats || {};
  const entries = r.entries || [];
  const issues = r.issues || [];
  const shown = onlyIssues ? entries.filter((e) => (e.issues || []).length || e.duplicateOf) : entries;
  const flagCount = entries.filter((e) => (e.issues || []).length || e.duplicateOf).length;
  const sevLabel = { high: '优先核对', medium: '建议核对', low: '可选优化' };
  const sourceInfo = source?.mode === 'file' && r.source?.fileName ? `来自文件 ${r.source.fileName}` : '来自粘贴文本';
  const cleanFields = !s.missingYearCount && !s.missingAuthorCount && !s.missingTitleCount && !s.missingSourceCount;

  return `
  <div class="pf-result-head">
    <div>
      <div class="pf-kicker"><span class="pf-kicker-dot"></span>整理完成 · ${esc(sourceInfo)} · ${esc(r.engineVersion || 'references-1.0')}</div>
      <h1 class="pf-result-title">参考文献规范化清单</h1>
    </div>
    <div class="row-wrap">
      <button class="btn btn-primary btn-sm" type="button" id="rf-download-docx">${icon('fileText')}下载 Word 文档（可编辑）</button>
      <button class="btn btn-ghost btn-sm" type="button" id="rf-download-md">${icon('download')}Markdown</button>
      <button class="btn btn-ghost btn-sm" type="button" id="rf-copy-all">${icon('copy')}复制全部结果</button>
      <button class="btn btn-ghost btn-sm" type="button" id="rf-again">${icon('refresh')}重新整理</button>
    </div>
  </div>

  <section class="rf-stat-grid">
    <div class="rf-stat-card"><span class="rf-stat-label">${icon('list')}识别文献</span><strong>${esc(s.total || 0)}<small> 条</small></strong><span class="rf-stat-sub">${esc(sourceInfo)}</span></div>
    <div class="rf-stat-card"><span class="rf-stat-label">${icon('wand')}已规范化</span><strong>${esc(s.normalizedCount || 0)}<small> 条</small></strong><span class="rf-stat-sub">统一格式并从 [1] 重新编号</span></div>
    <div class="rf-stat-card ${(s.duplicateCount || 0) ? 'warn' : 'ok'}"><span class="rf-stat-label">${icon('layers')}疑似重复</span><strong>${esc(s.duplicateCount || 0)}<small> 条</small></strong><span class="rf-stat-sub">${(s.duplicateCount || 0) ? '请合并重复条目并同步正文编号' : '未发现重复文献'}</span></div>
    <div class="rf-stat-card ${s.typeInferredCount ? 'mid' : 'ok'}"><span class="rf-stat-label">${icon('quote')}自动补全类型</span><strong>${esc(s.typeInferredCount || 0)}<small> 条</small></strong><span class="rf-stat-sub">${s.typeInferredCount ? '按题名与出处推测，请人工核对' : '原文均带文献类型标识'}</span></div>
  </section>

  ${issues.length ? `<section class="card rf-issues-card">
    <div class="card-head">
      <div><h3>${icon('alert')}需要优先核对的问题</h3><div class="hint">这些问题可能是原文缺项、重复粘贴或编号不连续，修改后再替换回论文</div></div>
      <span class="tag tag-amber">${issues.length} 项</span>
    </div>
    <div class="card-body">
      <div class="pf-issue-list">
        ${issues.map((it) => `<div class="pf-issue pf-sev-${esc(it.severity || 'low')}">
          <span class="pf-issue-dot"></span>
          <div><b>${esc(it.message)}</b>${it.sample ? `<small>示例：${esc(it.sample)}</small>` : ''}<span class="rf-sev-text">${esc(sevLabel[it.severity] || it.severity || '')}</span></div>
        </div>`).join('')}
      </div>
    </div>
  </section>` : `<div class="banner banner-success rf-ok-banner">${icon('check')}<div>未发现重复文献或编号问题。仍请核对自动补全的文献类型与作者、出处字段是否与原文献一致。</div></div>`}

  <div class="pf-report-grid rf-result-grid">
    <div class="stack">
      <section class="card">
        <div class="card-head">
          <div><h3>${icon('list')}规范化结果</h3><div class="hint">可直接复制；带标签的条目建议逐条核对。Word 文档中可继续修改排版。</div></div>
          <div class="rf-filter-tabs">
            <button class="${!onlyIssues ? 'active' : ''}" type="button" data-rf-filter="all">全部 ${entries.length}</button>
            <button class="${onlyIssues ? 'active' : ''}" type="button" data-rf-filter="issues">仅看有提示 ${flagCount}</button>
          </div>
        </div>
        <div class="card-body">
          ${shown.length ? `<div class="rf-entry-list">
            ${shown.map((e) => {
              const issueCodes = new Set((e.issues || []).map((i) => i.code));
              const flags = [];
              if (e.typeInferred) flags.push(`<span class="tag tag-amber">已补全 ${esc(e.typeMarker)} · 请核对</span>`);
              if (e.duplicateOf) flags.push(`<span class="tag tag-red">疑似与第 ${esc(e.duplicateOf)} 条重复</span>`);
              if (issueCodes.has('missing_year')) flags.push('<span class="tag tag-amber">缺出版年份</span>');
              if (issueCodes.has('missing_author')) flags.push('<span class="tag tag-amber">缺作者</span>');
              if (issueCodes.has('missing_title')) flags.push('<span class="tag tag-amber">缺题名</span>');
              if (issueCodes.has('missing_source')) flags.push('<span class="tag tag-amber">缺出处</span>');
              if (!flags.length) flags.push('<span class="tag tag-green">格式完整</span>');
              const issueMsgs = (e.issues || []).filter((i) => !['type_inferred'].includes(i.code));
              return `<article class="rf-entry ${e.duplicateOf ? 'is-dup' : ''}">
                <div class="rf-entry-no">[${esc(e.number)}]</div>
                <div class="rf-entry-main">
                  <div class="rf-entry-text">${esc(e.normalized)}</div>
                  <div class="rf-entry-meta">
                    <span class="rf-type-badge">${esc(e.typeLabel || '文献')} ${esc(e.typeMarker || '')}</span>
                    ${flags.join('')}
                    <button class="rf-entry-copy" type="button" data-copy-entry="${esc(e.index)}" title="复制这一条">${icon('copy')}复制</button>
                  </div>
                  ${issueMsgs.length ? `<div class="rf-entry-issues">${issueMsgs.map((i) => `<span>${esc(i.message)}</span>`).join('')}</div>` : ''}
                </div>
              </article>`;
            }).join('')}
          </div>` : `<div class="empty-state">${icon('check')}<h3>没有带提示的条目</h3><p>所有条目均未发现缺项或重复，可切换到“全部”查看规范化结果。</p></div>`}
        </div>
      </section>
    </div>

    <div class="stack">
      <section class="card">
        <div class="card-head"><div><h3>${icon('shield')}字段完整度</h3><div class="hint">按识别到的作者、题名、年份与出处统计</div></div></div>
        <div class="card-body">
          ${cleanFields ? `<div class="pf-empty-ok">${icon('check')}<span>所有条目的作者、题名、年份与出处字段均已识别。仍建议逐条对照原文确认。</span></div>` : ''}
          <div class="rf-check-rows">
            <div class="${s.missingAuthorCount ? 'warn' : ''}"><span>缺作者</span><b>${esc(s.missingAuthorCount || 0)} 条</b></div>
            <div class="${s.missingTitleCount ? 'warn' : ''}"><span>缺题名</span><b>${esc(s.missingTitleCount || 0)} 条</b></div>
            <div class="${s.missingYearCount ? 'warn' : ''}"><span>缺出版年份</span><b>${esc(s.missingYearCount || 0)} 条</b></div>
            <div class="${s.missingSourceCount ? 'warn' : ''}"><span>缺出处 / 网址 / DOI</span><b>${esc(s.missingSourceCount || 0)} 条</b></div>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-head"><div><h3>${icon('target')}放回论文前，再做三件事</h3><div class="hint">编号、引用与排版要一起核对</div></div></div>
        <div class="card-body">
          <ol class="rf-next-steps">
            <li><b>同步正文 [n] 编号</b><span>整理后从 [1] 连续重新编号，若原文有编号，请同步替换正文中的 [n] 引用，避免错位。</span></li>
            <li><b>检查漏引和未引用</b><span>把整理后的文献表放回论文，再跑一次免费体检，确认没有“正文引用但文献表缺失”或“文献表列出但未引用”。</span></li>
            <li><b>按学校规范定稿</b><span>不同学校对作者缩写、标点、字号行距有差异，导出 Word 后按学校模板再检查一遍。</span></li>
          </ol>
          <div class="row-wrap mt-12">
            <a class="btn btn-primary btn-sm" href="#/preflight">${icon('clipboardCheck')}去论文体检</a>
            <a class="btn btn-ghost btn-sm" href="#/format">${icon('layout')}学校规则排版</a>
          </div>
        </div>
      </section>

      <section class="rf-tips-inline">
        <div class="rf-next-title">${icon('info')}类型标识小提示</div>
        <p>[J] 期刊文章、[M] 图书专著、[D] 学位论文、[C] 会议论文、[N] 报纸、[R] 报告、[S] 标准、[P] 专利、[EB/OL] 电子资源。工具按题名与出处自动推测，最终以学校规范和原文献为准。</p>
      </section>
    </div>
  </div>
  <div class="disclaimer-box">
    ${icon('shield')}
    <div><div class="disclaimer-title">整理说明</div>${esc(r.disclaimer || '')} · 引擎 ${esc(r.engineVersion || '')}</div>
  </div>
  ${footerHtml()}`;
}
