import { icon } from '../icons.js';
import { api, apiDownloadPostForm } from '../api.js';
import { isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigateLogin } from '../router.js';
import { esc, fmtBytes, fmtDate, toast, loadingBox, errorBox, footerHtml } from '../ui.js';

const METADATA_FIELDS = [
  { key: 'college', label: '学院', placeholder: '例如：数字商务学院' },
  { key: 'major', label: '专业', placeholder: '例如：计算机科学与技术' },
  { key: 'class', label: '班级', placeholder: '例如：2022 级计科 1 班' },
  { key: 'student_name', label: '姓名', placeholder: '学生姓名' },
  { key: 'student_id', label: '学号', placeholder: '学号' },
  { key: 'advisor', label: '指导教师', placeholder: '指导教师姓名' },
  { key: 'title', label: '论文题目', placeholder: '可选：用于封面与页眉识别' },
  { key: 'date', label: '日期 / 起止日期', placeholder: '例如：2026 年 5 月' },
];

function profileMetaChips(p) {
  if (!p) return '';
  const page = p.page || {};
  const styles = p.styles || {};
  const body = styles.body || {};
  const h1 = styles.heading1 || {};
  const fonts = p.fonts || {};
  return [
    ['页面', `${page.width_twips ? 'A4' : '自定义'} · ${page.margins || `边距 ${page.margin_top_cm ?? '—'}/${page.margin_bottom_cm ?? '—'}/${page.margin_left_cm ?? '—'}/${page.margin_right_cm ?? '—'} cm`}`],
    ['行距', `${page.line_spacing ?? '—'} 倍${page.duplex ? ' · 双面' : ''}`],
    ['正文', `${body.font || fonts.body_east || '—'} ${body.size_pt || '—'}pt${body.first_line_chars ? ` · 缩进 ${body.first_line_chars} 字符` : ''}`],
    ['一级标题', `${h1.font || fonts.heading_east || '—'} ${h1.size_pt || '—'}pt${h1.align ? ` · ${h1.align === 'center' ? '居中' : h1.align === 'left' ? '左对齐' : h1.align}` : ''}`],
    ['西文字体', fonts.latin || body.latin || '—'],
    ['封面字段', (p.cover?.fields || []).join(' / ') || '—'],
  ].map(([k, v]) => `<span class="meta-chip"><b>${esc(k)}</b> ${esc(v)}</span>`).join('');
}

function clampPct(v, min, max, fallback) {
  const n = Number(v);
  if (!Number.isFinite(n)) return fallback;
  return Math.max(min, Math.min(max, n));
}

function paperDiagram(p) {
  const page = p?.page || {};
  const top = clampPct(Number(page.margin_top_cm || 2.54) / 29.7 * 100, 4, 32, 9);
  const bottom = clampPct(Number(page.margin_bottom_cm || 2.54) / 29.7 * 100, 4, 32, 9);
  const left = clampPct(Number(page.margin_left_cm || 3.0) / 21 * 100, 8, 30, 14);
  const right = clampPct(Number(page.margin_right_cm || 2.5) / 21 * 100, 8, 30, 12);
  return `<div class="paper-diagram" aria-hidden="true">
    <div class="pd-margin" style="top:${top}%;bottom:${bottom}%;left:${left}%;right:${right}%"></div>
    <div class="pd-line title" style="top:${Math.max(top + 5, 14)}%;left:${left + 8}%;right:${right + 8}%"></div>
    ${[0, 1, 2, 3, 4, 5].map((i) => `<div class="pd-line" style="top:${Math.max(top + 14, 24) + i * 8}%;left:${left}%;right:${i === 5 ? right + 18 : right}%"></div>`).join('')}
    <span class="pd-label" style="top:2px;left:50%;transform:translateX(-50%)">页眉</span>
    <span class="pd-label" style="bottom:2px;left:50%;transform:translateX(-50%)">页码</span>
  </div>`;
}

function profilePreviewHtml(p, extra = {}) {
  if (!p) return `<div class="empty-inline">请选择一个排版规则，右侧会显示页面与字体预览。</div>`;
  const page = p.page || {};
  const styles = p.styles || {};
  const body = styles.body || {};
  const h1 = styles.heading1 || {};
  const fonts = p.fonts || {};
  const parsed = Boolean(extra.parsed);
  const title = extra.parsed ? '要求文档解析规则' : (p.name || '未命名规则');
  const source = extra.parsed ? `来源：${extra.sourceName || '学校要求.docx'}` : (p.school || (p.isBuiltin ? '系统内置规则' : '自定义规则'));
  return `<div class="rule-sheet">
    <div class="rule-sheet-head">
      <div>
        <div class="rs-kicker">${parsed ? 'PARSED REQUIREMENT' : 'RULE PREVIEW'}</div>
        <h3>${esc(title)}</h3>
        <div class="tiny">${esc(source)}${p.description ? ` · ${esc(p.description)}` : ''}</div>
      </div>
      <span class="tag ${parsed ? 'tag-amber' : p.isBuiltin ? 'tag-teal' : 'tag-violet'}">${parsed ? '要求文档' : p.isBuiltin ? '内置规则' : '自定义'}</span>
    </div>
    <div class="rule-sheet-body">
      <div class="rule-visual">
        ${paperDiagram(p)}
        <div class="rule-specs">
          <div class="rule-spec"><span>纸张</span><b>${page.width_twips ? 'A4' : '自定义'}${page.duplex ? ' · 双面' : ' · 单面'}</b></div>
          <div class="rule-spec"><span>页边距</span><b>上 ${page.margin_top_cm ?? '—'} / 下 ${page.margin_bottom_cm ?? '—'}<br>左 ${page.margin_left_cm ?? '—'} / 右 ${page.margin_right_cm ?? '—'} cm</b></div>
          <div class="rule-spec"><span>行距</span><b>${page.line_spacing ?? '—'} 倍</b></div>
          <div class="rule-spec"><span>正文</span><b>${body.font || fonts.body_east || '—'} ${body.size_pt || '—'}pt</b></div>
          <div class="rule-spec"><span>一级标题</span><b>${h1.font || fonts.heading_east || '—'} ${h1.size_pt || '—'}pt${h1.align === 'center' ? ' · 居中' : h1.align === 'left' ? ' · 左对齐' : ''}</b></div>
          <div class="rule-spec"><span>首行缩进</span><b>${body.first_line_chars ? `${body.first_line_chars} 字符` : '—'}</b></div>
        </div>
      </div>
      <div class="specimen">
        <div class="sp-title">第一章 绪论</div>
        <div class="sp-body">排版只调整页面、字体、字号、行距、分节、页眉页码与目录域，不改动论文的文字内容。生成后会逐段校验原文指纹，确认内容完整保留。</div>
        <div class="sp-note">版式预览 · 实际效果以生成的 Word 文档为准</div>
      </div>
    </div>
  </div>`;
}

function checksHtml(checks) {
  if (!Array.isArray(checks) || !checks.length) return '';
  return `<div class="check-list">${checks.map((c) => `<div class="check-item ${c.passed ? 'ok' : 'bad'}">
    <span class="check-ic">${icon(c.passed ? 'check' : 'x')}</span>
    <div><div class="check-label">${esc(c.label || c.id || '校验项')}</div><div class="check-detail">${esc(c.detail || '')}</div></div>
  </div>`).join('')}</div>`;
}

function reportHtml(report, extra = {}) {
  if (!report) return '';
  const passedAll = report.allPassed !== undefined ? report.allPassed : report.success !== false;
  const warnings = Array.isArray(report.warnings) ? report.warnings : [];
  const missing = Array.isArray(report.missingSections) ? report.missingSections : [];
  const counts = report.counts || {};
  const integrity = report.integrity || {};
  const sections = Array.isArray(report.sections) ? report.sections : [];
  const profileName = extra.profileName || (typeof report.profile === 'object' ? report.profile?.name : '') || report.profile || '—';
  const statBits = [
    ['一级标题', counts.heading1], ['二级标题', counts.heading2], ['三级标题', counts.heading3],
    ['表格', counts.tables], ['图片', counts.images], ['公式', counts.formulas], ['参考文献', counts.references],
    ['目录条目', report.tocEntryCount ?? counts.tocEntries],
  ].filter(([, v]) => v !== undefined && v !== null);
  return `<section class="report-shell mt-16">
    <header class="report-hero">
      <div class="report-hero-top">
        <div>
          <div class="report-kicker">排版校验报告 · 只调格式，不改正文</div>
          <h1 class="report-title">${icon('check')} 排版校验报告</h1>
          <div class="report-title-sub">规则：${esc(profileName)}${report.profile ? ` · 标识 ${esc(typeof report.profile === 'object' ? (report.profile.id || '—') : report.profile)}` : ''}</div>
        </div>
        <span class="badge ${passedAll ? 'badge-ok' : 'badge-warn'}"><span class="bdot"></span>${passedAll ? '全部校验通过' : '部分校验需关注'}</span>
      </div>
    </header>
    <div class="report-body">
      ${extra.fileName ? `<div class="banner banner-success mb-16">${icon('download')}<div>排版稿已生成并开始下载：<b>${esc(extra.fileName)}</b>${extra.autoDownloaded === false ? '（预检模式，未生成下载文件）' : '（若未自动下载，请检查浏览器下载权限）'}</div></div>` : ''}
      ${extra.autoDownloaded === false ? `<div class="banner banner-info mb-16">${icon('info')}<div>当前为<b>排版预检（dryRun）</b>结果：仅校验不改动原文件，确认无误后可点击“生成排版稿并下载”。</div></div>` : ''}
      ${statBits.length ? `<div class="metric-grid mb-16" style="grid-template-columns:repeat(4,minmax(0,1fr))">${statBits.map(([k, v]) => `<div class="metric-card low" style="padding:12px 14px"><div class="metric-head"><span>${esc(k)}</span></div><div class="metric-value" style="font-size:19px">${esc(v)}</div></div>`).join('')}</div>` : ''}
      ${checksHtml(report.checks)}
      ${sections.length ? `<details class="details-box mt-16"><summary>${icon('layers')}分节与页眉设置（${sections.length} 节）</summary><div class="table-wrap"><table class="table"><thead><tr><th>#</th><th>节</th><th>页眉</th><th>页码</th></tr></thead><tbody>${sections.map((s, i) => `<tr><td>${i + 1}</td><td>${esc(s.type || s.name || s.kind || '节')}</td><td class="small">${esc(s.header || s.headerText || '—')}</td><td class="small">${esc(s.footer || s.pageNumber || '—')}</td></tr>`).join('')}</tbody></table></div></details>` : ''}
      ${Object.keys(integrity).length ? `<div class="subhead">内容完整性校验</div><div class="kv-list">
        <div class="kv-row"><span class="k">原文文字内容保持</span><span class="v">${integrity.preserved ? '<span style="color:var(--ok);font-weight:700">是（逐段指纹校验通过）</span>' : '<span style="color:var(--danger);font-weight:700">否</span>'}</span></div>
        ${integrity.checkedOriginalParagraphs != null ? `<div class="kv-row"><span class="k">校验原始段落数</span><span class="v">${esc(integrity.checkedOriginalParagraphs)}</span></div>` : ''}
        ${integrity.checkedOutputParagraphs != null ? `<div class="kv-row"><span class="k">输出段落数</span><span class="v">${esc(integrity.checkedOutputParagraphs)}</span></div>` : ''}
        ${(integrity.filledMetadataFields || []).length ? `<div class="kv-row"><span class="k">封面自动填充字段</span><span class="v">${esc(integrity.filledMetadataFields.join('、'))}</span></div>` : ''}
        ${integrity.normalizedHeadingSpacing != null ? `<div class="kv-row"><span class="k">规范化标题字间距</span><span class="v">${esc(integrity.normalizedHeadingSpacing)} 处</span></div>` : ''}
        ${integrity.removedOldTocParagraphs != null ? `<div class="kv-row"><span class="k">移除旧目录段落</span><span class="v">${esc(integrity.removedOldTocParagraphs)} 段</span></div>` : ''}
      </div>` : ''}
      ${warnings.length ? `<div class="banner banner-warn mt-16">${icon('alert')}<div><b>提示（${warnings.length} 条）</b><ul style="margin:6px 0 0;padding-left:18px">${warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul></div></div>` : ''}
      ${missing.length ? `<div class="banner banner-warn mt-12">${icon('info')}<div>检测到可能缺少的论文章节：${esc(missing.join('、'))}。如你的论文格式确实不需要这些章节可忽略。</div></div>` : ''}
      <div class="banner banner-gray mt-16">${icon('info')}<div><b>重要：</b>目录页码需在 Word / WPS 中更新域：打开排版稿后按 <b>Ctrl+A</b> 全选，再按 <b>F9</b>（或右键“更新域”→“更新整个目录”），目录页码与页眉会自动刷新。${report.note ? `<div class="tiny mt-4">${esc(report.note)}</div>` : ''}</div></div>
    </div>
  </section>`;
}

export async function renderFormat(app) {
  document.title = '学校规则排版 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin('/format'); return; }
  const main = mountShell(app, { active: 'format', title: '学校规则排版', subtitle: '自动分节 · 页眉页码 · 目录域 · 三线表' });
  main.innerHTML = loadingBox('正在加载排版规则…');

  let profiles = [];
  let defaultKey = 'dxat';
  let selectedProfileValue = '';
  let parsedRequirement = null;
  let reqFile = null;
  let reqBusy = false;
  let docxFile = null;
  let busy = false;
  let lastReport = null;
  let lastExtra = {};
  let metaValues = {};
  let threeLine = true;

  try {
    const res = await api.get('/api/format/profiles');
    profiles = res.items || [];
    defaultKey = res.defaultProfileKey || 'dxat';
    const def = profiles.find((p) => p.builtinKey === defaultKey) || profiles.find((p) => p.builtinKey) || profiles[0];
    selectedProfileValue = def ? (def.builtinKey || String(def.id)) : defaultKey;
  } catch (err) {
    main.innerHTML = errorBox(err.message || '加载排版规则失败', 'fmt-retry');
    main.querySelector('#fmt-retry')?.addEventListener('click', () => renderFormat(app));
    return;
  }

  const getSelectedProfile = () => {
    const p = profiles.find((x) => (x.builtinKey || String(x.id)) === selectedProfileValue);
    return p || profiles[0] || null;
  };

  const draw = () => {
    const sel = getSelectedProfile();
    const previewProfile = parsedRequirement?.profile || sel;
    main.innerHTML = `
      <section class="format-head">
        <div>
          <div class="section-eyebrow">学校规则排版 · 论文格式自动化</div>
          <h1>排版交给规则，<br>内容由你掌控。</h1>
          <p>上传论文 Word，选择学校规则，自动完成页面、标题、页眉页码、分节、目录域与三线表；生成后逐段校验原文没有被改动。也可以直接上传学校的要求 Word，让系统解析成可用规则。</p>
          <div class="format-steps" aria-label="排版流程">
            <span class="format-step ${docxFile ? '' : 'active'}"><b>1</b>选规则</span>
            <span class="format-step-arrow">→</span>
            <span class="format-step ${docxFile ? 'active' : ''}"><b>2</b>传论文</span>
            <span class="format-step-arrow">→</span>
            <span class="format-step"><b>3</b>预检 / 生成 Word</span>
          </div>
        </div>
        <div class="row-wrap" style="gap:8px">
          <span class="promise-chip">${icon('lock')}原稿不落盘</span>
          <span class="promise-chip">${icon('check')}内容完整性校验</span>
          <span class="promise-chip">${icon('fileText')}导出可编辑 Word</span>
        </div>
      </section>

      <div class="format-grid">
        <section class="format-card">
          <div class="format-card-head">
            <div>
              <h2>开始一次学校规则排版</h2>
              <p>仅支持 .docx（旧版 .doc 请先另存为 .docx）；原论文仅在内存中处理，不保存到服务器。</p>
            </div>
            <span class="tag tag-teal">${icon('lock')}不落盘</span>
          </div>
          <div class="format-card-body">
            <div class="format-section">
              <div class="format-section-title">
                <span class="fs-num">1</span><h3>选择学校排版规则</h3>
                <span class="fs-note">共 ${profiles.length} 套可用规则</span>
              </div>
              <div class="format-rule-row">
                <select class="select" id="fmt-profile" aria-label="选择学校排版规则">
                  ${profiles.map((p) => {
                    const val = p.builtinKey || String(p.id);
                    return `<option value="${esc(val)}" ${selectedProfileValue === val ? 'selected' : ''}>${esc(p.name)}${p.school ? ` · ${esc(p.school)}` : ''}${p.isBuiltin ? '（内置）' : '（自定义）'}${!p.isPublic ? ' · 私有' : ''}</option>`;
                  }).join('')}
                </select>
              </div>
              ${sel ? `<div class="rule-meta-row">${profileMetaChips(sel)}</div>` : ''}

              ${parsedRequirement ? `<div class="banner banner-success mt-12">${icon('check')}<div style="flex:1"><b>当前使用已解析的要求文档规则：</b>${esc(parsedRequirement.fileName || '学校要求.docx')}（识别 ${esc(parsedRequirement.parsedCount ?? (parsedRequirement.evidence || []).length)} 条规则）。${parsedRequirement.note ? `<div class="tiny mt-4">${esc(parsedRequirement.note)}</div>` : ''}</div><button class="btn btn-ghost btn-sm" id="fmt-clear-parsed">改用上方规则</button></div>
                ${(parsedRequirement.evidence || []).length ? `<details class="details-box mt-8"><summary>${icon('list')}解析证据（${parsedRequirement.evidence.length} 条），逐条核对更放心</summary><div class="table-wrap"><table class="table"><thead><tr><th>规则目标</th><th>命中依据</th></tr></thead><tbody>${parsedRequirement.evidence.map((e) => `<tr><td class="small mono">${esc(e.target || '')}</td><td class="small">${esc(e.rule || '')}</td></tr>`).join('')}</tbody></table></div></details>` : ''}` : ''}

              <details class="rule-parse-box" id="fmt-req-box">
                <summary>${icon('upload')}没有现成规则？上传学校排版要求 Word，自动解析自定义规则（可选）</summary>
                <div class="rule-parse-row">
                  <input type="file" id="fmt-req-input" accept=".docx">
                  <button class="btn btn-soft btn-sm" id="fmt-req-pick">${icon('fileText')}${reqFile ? esc(reqFile.name) : '选择要求文档（.docx）'}</button>
                  <button class="btn btn-ghost btn-sm" id="fmt-req-parse" ${reqFile ? '' : 'disabled'}>${icon('sparkles')}解析要求文档</button>
                  <span class="tiny">只读内存，不保存文档</span>
                </div>
                <div class="tiny mt-8" style="line-height:1.75">自动识别页面边距、行距、正文字体字号、标题字体字号、对齐与缩进等常见要求，并给出“解析证据”供人工核对；未识别项保留通用默认值。解析结果仅本次使用。</div>
              </details>
            </div>

            <div class="format-section">
              <div class="format-section-title"><span class="fs-num">2</span><h3>上传论文 Word 文档</h3><span class="fs-note">自动识别封面、目录、标题、正文、参考文献</span></div>
              <div class="dropzone compact" id="fmt-dropzone" tabindex="0" role="button" aria-label="选择论文 Word 文档">
                <input type="file" id="fmt-file" accept=".docx" aria-label="选择论文 Word 文档">
                <div class="dz-icon">${icon('upload')}</div>
                <div class="dz-title">拖拽论文 .docx 到这里，或点击选择</div>
                <div class="dz-sub">支持 A4 学位论文 / 课程论文 / 毕业论文；扫描件或纯图片文档容易失败并会给出原因</div>
              </div>
              <div id="fmt-selected" class="mt-8"></div>
            </div>

            <div class="format-section format-metadata">
              <div class="format-section-title"><span class="fs-num">3</span><h3>封面 / 页眉信息（可选）</h3><span class="fs-note">已自动识别原文档中的字段，可在此补充或修正</span></div>
              <details open>
                <summary>${icon('edit')}展开填写学院、专业、姓名、学号、指导教师等信息</summary>
                <div class="grid grid-2 meta-grid" id="fmt-meta">
                  ${METADATA_FIELDS.map((f) => `<div class="field"><label for="fmt-${f.key}">${esc(f.label)}</label><input class="input" id="fmt-${f.key}" data-meta="${f.key}" value="${esc(metaValues[f.key] || '')}" placeholder="${esc(f.placeholder)}"></div>`).join('')}
                </div>
              </details>
            </div>

            <div class="format-section">
              <div class="format-section-title"><span class="fs-num">4</span><h3>排版选项与生成</h3><span class="fs-note">先预检、再下载，不满意可只改规则重试</span></div>
              <div class="format-options">
                <label class="checkbox-line"><input type="checkbox" id="fmt-three-line" ${threeLine ? 'checked' : ''}><span>将表格统一规范为学术<b>三线表</b>（仅调整边框样式，不改表格内容）</span></label>
              </div>
              <div id="fmt-error" class="form-error hidden mt-12"></div>
              <div class="format-actions">
                <button class="btn btn-primary btn-lg" id="fmt-submit">${icon('layout')}生成排版稿并下载 Word</button>
                <button class="btn btn-soft btn-lg" id="fmt-dryrun">${icon('search')}先做排版预检（不下载）</button>
              </div>
              <div class="format-privacy">排版只调整格式（页面、字体字号、行距、分节、页眉页码、目录域、表格边框），不改动论文文字内容，并在生成后逐段校验内容完整性。排版失败不收取任何费用。</div>
            </div>
          </div>
        </section>

        <aside class="rule-preview">
          <div id="fmt-rule-preview">
            ${profilePreviewHtml(previewProfile, parsedRequirement ? { parsed: true, sourceName: parsedRequirement.fileName } : {})}
          </div>
          <section class="rule-tips">
            <h4>${icon('layers')}这套规则会自动处理什么</h4>
            <div class="flow-checks">
              <div class="fc-row">${icon('check')}<span>A4 页面、页边距与双面打印配置</span></div>
              <div class="fc-row">${icon('check')}<span>封面 / 摘要 / 目录 / 正文 / 参考文献自动分节</span></div>
              <div class="fc-row">${icon('check')}<span>页眉随一级标题切换；封面无页码、前置罗马数字、正文阿拉伯数字从 1 开始</span></div>
              <div class="fc-row">${icon('check')}<span>域代码目录与 PAGEREF，支持 Word 中 Ctrl+A → F9 更新</span></div>
              <div class="fc-row">${icon('check')}<span>三线表、题注、公式段保护与内容指纹校验</span></div>
            </div>
          </section>
          <section class="rule-tips">
            <h4>${icon('alert')}提交前请留意</h4>
            <p>排版规则来自内置模板与要求文档启发式解析，正式提交前请对照学校最新官方模板核对。目录页码需要在 Word/WPS 中按 Ctrl+A → F9 更新域。扫描件、纯图片或结构异常文档可能排版失败并给出原因，不收取费用。</p>
          </section>
        </aside>
      </div>
      <div id="fmt-report">${reportHtml(lastReport, lastExtra)}</div>
      ${footerHtml()}
    `;

    const profileSelect = main.querySelector('#fmt-profile');
    profileSelect.addEventListener('change', () => { selectedProfileValue = profileSelect.value; lastReport = null; lastExtra = {}; draw(); });
    main.querySelector('#fmt-clear-parsed')?.addEventListener('click', () => { parsedRequirement = null; draw(); });
    main.querySelectorAll('[data-meta]').forEach((inp) => inp.addEventListener('input', () => { metaValues[inp.dataset.meta] = inp.value; }));
    const threeLineInput = main.querySelector('#fmt-three-line');
    threeLineInput.addEventListener('change', () => { threeLine = threeLineInput.checked; });

    const reqInput = main.querySelector('#fmt-req-input');
    const reqPick = main.querySelector('#fmt-req-pick');
    const reqParse = main.querySelector('#fmt-req-parse');
    reqPick.addEventListener('click', (e) => { e.preventDefault(); reqInput.click(); });
    reqInput.addEventListener('change', () => {
      const f = reqInput.files?.[0];
      if (f && !f.name.toLowerCase().endsWith('.docx')) { toast('学校要求文档仅支持 .docx 格式', 'error'); reqInput.value = ''; return; }
      reqFile = f || null;
      reqPick.innerHTML = `${icon('fileText')}${reqFile ? esc(reqFile.name) : '选择要求文档（.docx）'}`;
      reqParse.disabled = !reqFile;
    });
    reqParse.addEventListener('click', async (e) => {
      e.preventDefault();
      if (!reqFile || reqBusy) return;
      reqBusy = true;
      const orig = reqParse.innerHTML; reqParse.disabled = true; reqParse.innerHTML = '<span class="spinner dark"></span>解析中…';
      try {
        const fd = new FormData();
        fd.append('requirementFile', reqFile, reqFile.name);
        const res = await api.postForm('/api/format/profile/parse', fd);
        parsedRequirement = { ...res, fileName: reqFile.name };
        toast(`要求文档解析完成，识别 ${res.parsedCount ?? (res.evidence || []).length} 条规则`, 'success');
        reqBusy = false;
        draw();
      } catch (err) {
        toast(err.message || '解析失败', 'error');
        reqBusy = false; reqParse.disabled = false; reqParse.innerHTML = orig;
      }
    });

    const dz = main.querySelector('#fmt-dropzone');
    const fileInput = main.querySelector('#fmt-file');
    const selectedEl = main.querySelector('#fmt-selected');
    const errEl = main.querySelector('#fmt-error');
    const renderSelected = () => {
      if (!docxFile) { selectedEl.innerHTML = ''; return; }
      selectedEl.innerHTML = `<div class="selected-file compact">
        <div class="file-ic">${icon('fileText')}</div>
        <div class="file-meta"><div class="file-name">${esc(docxFile.name)}</div><div class="file-size">${fmtBytes(docxFile.size)} · Word 文档，已准备排版</div></div>
        <button class="icon-btn" id="fmt-remove" aria-label="移除文件">${icon('x')}</button>
      </div>`;
      selectedEl.querySelector('#fmt-remove').addEventListener('click', () => { docxFile = null; fileInput.value = ''; renderSelected(); });
    };
    const accept = (f) => {
      errEl.classList.add('hidden');
      if (!f) return;
      if (!f.name.toLowerCase().endsWith('.docx')) { errEl.textContent = '仅支持 .docx 格式；旧版 .doc 请先用 Word/WPS 另存为 .docx'; errEl.classList.remove('hidden'); return; }
      if (f.size === 0) { errEl.textContent = '文件为空，请重新选择'; errEl.classList.remove('hidden'); return; }
      docxFile = f; renderSelected();
    };
    fileInput.addEventListener('change', () => accept(fileInput.files?.[0]));
    ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('dragover'); }));
    ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('dragover'); }));
    dz.addEventListener('drop', (e) => accept(e.dataTransfer?.files?.[0]));
    dz.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fileInput.click(); } });
    renderSelected();

    const buildForm = (dryRun) => {
      if (!docxFile) { errEl.textContent = '请先上传需要排版的 .docx 论文文件（在左侧第 2 步）'; errEl.classList.remove('hidden'); errEl.scrollIntoView({ behavior: 'smooth', block: 'center' }); return null; }
      const fd = new FormData();
      fd.append('file', docxFile, docxFile.name);
      if (parsedRequirement?.profile) fd.append('profileJson', JSON.stringify(parsedRequirement.profile));
      else if (selectedProfileValue) fd.append('profileId', String(selectedProfileValue));
      const metadata = {};
      Object.entries(metaValues).forEach(([k, v]) => { const s = String(v || '').trim(); if (s) metadata[k] = s; });
      fd.append('metadata', JSON.stringify(metadata));
      fd.append('options', JSON.stringify({ three_line_tables: Boolean(threeLine) }));
      if (dryRun) fd.append('dryRun', 'true');
      return fd;
    };

    const runFormat = async (dryRun) => {
      if (busy) return;
      errEl.classList.add('hidden');
      const fd = buildForm(dryRun);
      if (!fd) return;
      const selected = getSelectedProfile();
      busy = true;
      const btn = main.querySelector(dryRun ? '#fmt-dryrun' : '#fmt-submit');
      const other = main.querySelector(dryRun ? '#fmt-submit' : '#fmt-dryrun');
      const orig = btn.innerHTML;
      if (other) other.disabled = true;
      btn.disabled = true;
      btn.innerHTML = `<span class="spinner"></span>${dryRun ? '正在排版预检…' : '正在排版并生成 Word…'}`;
      try {
        if (dryRun) {
          const res = await api.postForm('/api/format', fd);
          lastReport = res.report || null;
          lastExtra = { profileName: parsedRequirement ? (parsedRequirement.profile?.name || '要求文档解析规则') : selected?.name, autoDownloaded: false };
          toast('排版预检完成', 'success');
          busy = false;
          draw();
        } else {
          const { headers, name } = await apiDownloadPostForm('/api/format', fd, `paperforge-${docxFile.name.replace(/\.docx$/i, '')}-排版.docx`);
          let compact = null;
          const raw = headers.get('X-PaperForge-Report');
          if (raw) { try { compact = JSON.parse(decodeURIComponent(raw)); } catch { compact = null; } }
          lastReport = compact || { success: true, allPassed: true, checks: [], warnings: ['未能解析到完整校验报告，请打开文档人工复核'] };
          lastExtra = { fileName: name, profileName: parsedRequirement ? (parsedRequirement.profile?.name || '要求文档解析规则') : selected?.name };
          busy = false;
          toast('排版完成，Word 文件已开始下载', 'success');
          draw();
          main.querySelector('#fmt-report')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      } catch (err) {
        busy = false;
        errEl.textContent = err.message || (dryRun ? '排版预检失败' : '排版失败，请确认文档为有效的 .docx 论文');
        errEl.classList.remove('hidden');
        btn.disabled = false; btn.innerHTML = orig;
        if (other) other.disabled = false;
        errEl.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }
    };
    main.querySelector('#fmt-submit').addEventListener('click', () => runFormat(false));
    main.querySelector('#fmt-dryrun').addEventListener('click', () => runFormat(true));
  };

  draw();
}