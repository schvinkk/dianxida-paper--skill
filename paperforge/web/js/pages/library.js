import { icon } from '../icons.js';
import { api } from '../api.js';
import { getState, isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin } from '../router.js';
import {
  esc, fmtDate, fmtMoney, fmtBytes, toast, confirmDialog, loadingBox, errorBox, emptyState, footerHtml,
} from '../ui.js';
import { SCOPE_LABELS, ROLE_LABELS, scopeBadge, roleBadge } from './libraries.js';

const ALLOWED_EXT = ['docx', 'pdf', 'txt', 'md', 'markdown'];
const MAX_MB = 30;

function validateFile(f) {
  const ext = (f.name.split('.').pop() || '').toLowerCase();
  if (!ALLOWED_EXT.includes(ext)) return `不支持的文件类型：${f.name}（仅支持 .docx/.pdf/.txt/.md）`;
  if (f.size > MAX_MB * 1024 * 1024) return `文件超过 ${MAX_MB} MB 上限：${f.name}`;
  if (f.size === 0) return `文件为空：${f.name}`;
  return '';
}

export async function renderLibrary(app, libraryId, initialTab = '') {
  document.title = '自建库 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin(`/library/${libraryId}`); return; }
  const state = getState();
  const main = mountShell(app, { active: 'library', title: '自建库', subtitle: '' });
  main.innerHTML = loadingBox('正在加载自建库…');

  let detail = null;
  let tab = ['docs', 'batch', 'members', 'package', 'settings'].includes(initialTab) ? initialTab : 'docs';
  let batchMode = 'horizontal';
  let batchFiles = [];
  let notice = null;
  let busy = false;

  const load = async () => {
    detail = await api.get(`/api/libraries/${encodeURIComponent(libraryId)}`);
    const nameEl = main.closest('.shell')?.querySelector('.topbar-title span');
    const crumbEl = main.closest('.shell')?.querySelector('.topbar-title .crumb');
    if (nameEl) nameEl.textContent = '自建库';
    if (crumbEl) crumbEl.textContent = `/ ${detail.library.name}`;
  };

  const reload = async () => { await load(); draw(); };

  const draw = () => {
    const lib = detail.library;
    const docs = detail.documents || [];
    const members = detail.members || [];
    const canManage = Boolean(detail.canManage);
    const canDelete = ['owner', 'admin'].includes(lib.role || lib.library?.role);
    const currentRole = lib.role || detail.role;
    const credits = Number(lib.checkCredits ?? 0);
    const banner = notice ? `<div class="banner ${notice.type === 'error' ? 'banner-danger' : notice.type === 'success' ? 'banner-success' : 'banner-info'} mb-16">${icon(notice.type === 'error' ? 'alert' : 'check')}<div>${esc(notice.message)}</div></div>` : '';
    notice = null;

    main.innerHTML = `
      <div class="between mb-16">
        <a class="btn btn-ghost btn-sm" href="#/libraries">${icon('arrowLeft')}返回自建库列表</a>
        <div class="row-wrap" style="gap:8px">
          <button class="btn btn-ghost btn-sm" id="lib-detail-refresh">${icon('refresh')}刷新</button>
        </div>
      </div>
      ${banner}
      <section class="card mb-16">
        <div class="card-body">
          <div class="between" style="align-items:flex-start;flex-wrap:wrap;gap:12px">
            <div class="row" style="gap:12px;min-width:0">
              <div class="feature-icon bg-violet" style="margin:0;width:46px;height:46px">${icon('library')}</div>
              <div style="min-width:0">
                <h2 style="margin:0;font-size:21px">${esc(lib.name)}</h2>
                <div class="row-wrap" style="gap:6px;margin-top:6px">${scopeBadge(lib.scope)}${roleBadge(currentRole)}<span class="meta-chip">${icon('clock')}更新于 ${fmtDate(lib.updatedAt)}</span></div>
                ${lib.description ? `<p class="muted" style="margin:8px 0 0;font-size:13px">${esc(lib.description)}</p>` : ''}
              </div>
            </div>
            <div class="lib-stats lib-hero-stats" style="margin:0;min-width:300px;flex:1;max-width:460px">
              <div><b>${docs.length}</b><span>库内文档</span></div>
              <div><b>${members.length}</b><span>成员</span></div>
              <div><b style="color:${credits > 0 ? 'var(--ok)' : 'inherit'}">${credits}</b><span>套餐剩余次数</span></div>
              <div><b>v${esc(lib.version ?? 1)}</b><span>库版本</span></div>
            </div>
          </div>
        </div>
      </section>

      <div class="tabs mb-16" id="lib-tabs">
        <button class="tab ${tab === 'docs' ? 'active' : ''}" data-ltab="docs">${icon('fileText')}库内文档 <span class="count">${docs.length}</span></button>
        <button class="tab ${tab === 'batch' ? 'active' : ''}" data-ltab="batch">${icon('layers')}批量互查</button>
        <button class="tab ${tab === 'members' ? 'active' : ''}" data-ltab="members">${icon('users')}成员管理 <span class="count">${members.length}</span></button>
        <button class="tab ${tab === 'package' ? 'active' : ''}" data-ltab="package">${icon('creditCard')}班级套餐</button>
        <button class="tab ${tab === 'settings' ? 'active' : ''}" data-ltab="settings">${icon('settings')}设置</button>
      </div>
      <div id="lib-tab-body"></div>
      ${footerHtml()}
    `;

    main.querySelectorAll('[data-ltab]').forEach((b) => b.addEventListener('click', () => {
      tab = b.dataset.ltab;
      try { history.replaceState(null, '', `#/library/${libraryId}?tab=${tab}`); } catch { /* ignore */ }
      draw();
    }));
    main.querySelector('#lib-detail-refresh').addEventListener('click', async (e) => {
      const b = e.currentTarget; b.disabled = true; b.innerHTML = '<span class="spinner"></span>刷新中…';
      try { await reload(); toast('已刷新', 'success'); } catch (err) { toast(err.message || '刷新失败', 'error'); b.disabled = false; draw(); }
    });

    const body = main.querySelector('#lib-tab-body');
    if (tab === 'docs') drawDocs(body, docs, canManage);
    else if (tab === 'batch') drawBatch(body);
    else if (tab === 'members') drawMembers(body, members, canManage);
    else if (tab === 'package') drawPackage(body, lib, canManage);
    else if (tab === 'settings') drawSettings(body, lib, canManage);
  };

  // ---------------- 文档 ----------------
  const drawDocs = (body, docs, canManage) => {
    const uid = state.user?.id;
    body.innerHTML = `
      <section class="card mb-16">
        <div class="card-head"><div><h3>导入文档到自建库</h3><div class="hint">支持 .docx / .pdf / .txt / .md，可一次选择多个文件依次导入；重复文档会自动跳过（按内容去重）</div></div></div>
        <div class="card-body">
          <div class="dropzone" id="doc-dropzone" tabindex="0" role="button">
            <input type="file" id="doc-files" accept=".docx,.pdf,.txt,.md,.markdown" multiple aria-label="选择要入库的文档">
            <div class="dz-icon">${icon('upload')}</div>
            <div class="dz-title">拖拽或点击选择文档（可多选）</div>
            <div class="dz-sub">入库后文档全文仅用于本库互查，文档列表不会返回全文内容</div>
          </div>
          <div id="doc-upload-status" class="mt-12"></div>
        </div>
      </section>
      <section class="card">
        <div class="card-head"><div><h3>库内文档</h3><div class="hint">共 ${docs.length} 篇 · 默认不保存检测原文，只有主动导入或勾选入库的文档才会出现在这里</div></div></div>
        <div class="card-body">
          ${docs.length ? `<div class="table-wrap"><table class="table">
            <thead><tr><th>#</th><th>文档标题</th><th>来源</th><th>字符数</th><th>上传者</th><th>入库时间</th><th style="text-align:right">操作</th></tr></thead>
            <tbody>${docs.map((d, i) => {
              const canRemove = canManage || d.createdBy === uid;
              const src = d.source === 'check_optin' ? '检测时主动勾选入库' : d.source === 'admin' ? '管理员导入' : '手动导入';
              return `<tr>
                <td class="muted">${i + 1}</td>
                <td><div class="cell-main">${icon('fileText')}<div><div class="cell-title">${esc(d.title || '未命名文档')}</div><div class="cell-sub mono">#${esc(d.id)}</div></div></div></td>
                <td><span class="tag tag-blue">${esc(src)}</span></td>
                <td class="muted">${esc(d.charCount ?? 0)}</td>
                <td class="muted small">${d.createdBy === uid ? '我' : `用户 #${esc(d.createdBy ?? '—')}`}</td>
                <td class="muted small">${fmtDate(d.createdAt)}</td>
                <td style="text-align:right">${canRemove ? `<button class="btn btn-danger-soft btn-sm" data-del-doc="${esc(d.id)}" data-doc-title="${esc(d.title || '')}">${icon('trash')}移除</button>` : '<span class="muted small">—</span>'}</td>
              </tr>`;
            }).join('')}</tbody>
          </table></div>` : emptyState('库内还没有文档', '导入往届论文、班级论文或参考文档，作为自建库互查的比对基线。也可以直接使用“批量互查”中的纵向查重（空库时相似度为 0 并给出说明）。')}
        </div>
      </section>`;

    const dz = body.querySelector('#doc-dropzone');
    const input = body.querySelector('#doc-files');
    const status = body.querySelector('#doc-upload-status');
    const handleFiles = async (fileList) => {
      if (busy) return;
      const files = Array.from(fileList || []);
      if (!files.length) return;
      busy = true;
      const results = [];
      status.innerHTML = `<div class="upload-progress" id="doc-progress"></div>`;
      const prog = status.querySelector('#doc-progress');
      for (let i = 0; i < files.length; i += 1) {
        const f = files[i];
        const bad = validateFile(f);
        if (bad) { results.push({ name: f.name, ok: false, error: bad }); continue; }
        prog.innerHTML = `<div class="upload-item uploading">${icon('fileText')}<span class="name">${esc(f.name)}</span><span class="state"><span class="spinner"></span>解析并入库（${i + 1}/${files.length}）…</span></div>`;
        try {
          const fd = new FormData();
          fd.append('file', f, f.name);
          const res = await api.postForm(`/api/library/${encodeURIComponent(libraryId)}/import`, fd);
          results.push({ name: f.name, ok: true, created: res.created, title: res.document?.title });
        } catch (err) {
          results.push({ name: f.name, ok: false, error: err.message || '导入失败' });
        }
      }
      busy = false;
      const okCount = results.filter((r) => r.ok && r.created).length;
      const dupCount = results.filter((r) => r.ok && !r.created).length;
      const failCount = results.filter((r) => !r.ok).length;
      status.innerHTML = `<div class="upload-results">
        ${results.map((r) => `<div class="upload-item ${r.ok ? (r.created ? 'ok' : 'skip') : 'fail'}">
          ${icon(r.ok ? (r.created ? 'check' : 'info') : 'alert')}<span class="name">${esc(r.name)}${r.title ? ` → ${esc(r.title)}` : ''}</span>
          <span class="state">${r.ok ? (r.created ? '已入库' : '内容重复，已跳过') : esc(r.error)}</span>
        </div>`).join('')}
      </div>`;
      if (okCount || dupCount || failCount) toast(`导入完成：新增 ${okCount} 篇，重复跳过 ${dupCount} 篇，失败 ${failCount} 篇`, failCount ? 'info' : 'success');
      if (okCount || dupCount) {
        try { await load(); notice = { type: failCount ? 'info' : 'success', message: `本次导入：新增 ${okCount} 篇，重复跳过 ${dupCount} 篇${failCount ? `，失败 ${failCount} 篇` : ''}。` }; draw(); } catch { /* ignore */ }
      }
    };
    input.addEventListener('change', () => { handleFiles(input.files); input.value = ''; });
    ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('dragover'); }));
    ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('dragover'); }));
    dz.addEventListener('drop', (e) => handleFiles(e.dataTransfer?.files));
    dz.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });

    body.querySelectorAll('[data-del-doc]').forEach((b) => b.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: '移除库内文档？', message: `将「${b.dataset.docTitle || '该文档'}」从自建库中移除，后续互查不再与它比对，操作不可恢复。`, confirmText: '确认移除', danger: true });
      if (!ok) return;
      b.disabled = true;
      try { await api.del(`/api/library/${encodeURIComponent(libraryId)}/documents/${encodeURIComponent(b.dataset.delDoc)}`); toast('文档已移除', 'success'); notice = { type: 'success', message: '文档已从自建库移除。' }; await reload(); }
      catch (err) { toast(err.message || '移除失败', 'error'); b.disabled = false; }
    }));
  };

  // ---------------- 批量互查 ----------------
  const drawBatch = (body) => {
    const lib = detail.library;
    const credits = Number(lib.checkCredits ?? 0);
    const unitPrice = state.pricing?.items?.find((i) => i.key === 'private')?.unitPriceCents ?? 0;
    const allowAdd = state.privacy?.allowUserAddToLibrary !== false;
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>上传论文进行批量互查</h3><div class="hint">单次最多 50 篇，每篇不超过 ${MAX_MB} MB；支持 .docx / .pdf / .txt / .md</div></div></div>
          <div class="card-body">
            <div class="field-label mb-12">互查模式</div>
            <div class="row-wrap mb-16" id="batch-modes" style="gap:10px">
              <label class="plan-item ${batchMode === 'horizontal' ? 'selected' : ''}" data-mode="horizontal" style="flex:1;min-width:220px">
                <input type="radio" name="batchMode" value="horizontal" ${batchMode === 'horizontal' ? 'checked' : ''}>
                <span class="plan-check">${icon('check')}</span>
                <span class="plan-body"><span class="plan-title">横向互查（同学互查）</span><span class="plan-desc">多篇论文两两比对，至少 2 篇；适合班级内部排查异常相似。</span></span>
              </label>
              <label class="plan-item ${batchMode === 'vertical' ? 'selected' : ''}" data-mode="vertical" style="flex:1;min-width:220px">
                <input type="radio" name="batchMode" value="vertical" ${batchMode === 'vertical' ? 'checked' : ''}>
                <span class="plan-check">${icon('check')}</span>
                <span class="plan-body"><span class="plan-title">纵向查重（对照自建库）</span><span class="plan-desc">1 篇起，逐篇与本库「${esc(lib.name)}」已入库的 ${detail.documents.length} 篇文档比对。</span></span>
              </label>
            </div>
            <div class="dropzone" id="batch-dropzone" tabindex="0" role="button">
              <input type="file" id="batch-files" accept=".docx,.pdf,.txt,.md,.markdown" multiple aria-label="选择批量互查文档">
              <div class="dz-icon">${icon('upload')}</div>
              <div class="dz-title">拖拽或点击选择多篇论文</div>
              <div class="dz-sub">可一次多选，最多 50 篇；文件仅在内存中解析，检测完成后立即清除</div>
            </div>
            <div id="batch-file-list" class="mt-12"></div>
            <div class="mt-12">
              <label class="checkbox-line">
                <input type="checkbox" id="batch-add" ${allowAdd ? '' : 'disabled'}>
                <span>互查完成后将本次上传的文档主动加入本自建库（默认<b>不入库</b>；仅勾选后保存全文供后续互查）</span>
              </label>
              ${!allowAdd ? '<div class="tiny mt-4">管理员已关闭用户主动入库开关，当前不可勾选。</div>' : ''}
            </div>
            <div id="batch-quote" class="mt-16"></div>
            <div id="batch-error" class="form-error hidden mt-12"></div>
            <button class="btn btn-primary btn-lg btn-block mt-16" id="batch-submit">${icon('layers')}开始批量互查</button>
          </div>
        </section>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">计费说明</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">按篇单价</span><span class="v">${fmtMoney(unitPrice)} / 篇</span></div>
              <div class="kv-row"><span class="k">当前套餐剩余次数</span><span class="v"><b style="color:${credits > 0 ? 'var(--ok)' : 'inherit'}">${credits}</b> 次</span></div>
            </div>
            <div class="tiny mt-12">当剩余次数 ≥ 本次文档数时，系统<b>自动使用套餐次数抵扣</b>（0 元）；次数不足时本次按篇付费，剩余次数保留。检测失败会自动按规则退款或退回次数。</div>
          </section>
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('shield')} 隐私与入库</h3>
            <div class="tiny mt-8" style="line-height:1.8">检测文本仅内存解析并放入 TTL 临时缓存，完成后立即清除；报告仅保存指标摘要与命中片段。勾选“主动入库”才会保存全文，入库前将按内容哈希去重。</div>
          </section>
        </aside>
      </div>`;

    const dz = body.querySelector('#batch-dropzone');
    const input = body.querySelector('#batch-files');
    const listEl = body.querySelector('#batch-file-list');
    const quoteEl = body.querySelector('#batch-quote');
    const submitBtn = body.querySelector('#batch-submit');
    const errEl = body.querySelector('#batch-error');
    const addCheckbox = body.querySelector('#batch-add');

    const addFiles = (fileList) => {
      errEl.classList.add('hidden');
      const errors = [];
      for (const f of Array.from(fileList || [])) {
        const bad = validateFile(f);
        if (bad) { errors.push(bad); continue; }
        if (batchFiles.some((x) => x.name === f.name && x.size === f.size && x.lastModified === f.lastModified)) continue;
        if (batchFiles.length >= 50) { errors.push('单次最多 50 篇文档，超出部分已忽略'); break; }
        batchFiles.push(f);
      }
      if (errors.length) { errEl.textContent = errors.join('；'); errEl.classList.remove('hidden'); }
      updateView();
    };

    const updateView = () => {
      const n = batchFiles.length;
      const enough = credits >= n && n > 0;
      const totalBytes = batchFiles.reduce((s, f) => s + f.size, 0);
      listEl.innerHTML = n ? `<div class="file-list-head between"><span class="small muted">已选 ${n} 篇 · 共 ${fmtBytes(totalBytes)}</span><button class="btn btn-ghost btn-sm" id="batch-clear">${icon('trash')}清空</button></div>
        <div class="upload-results">${batchFiles.map((f, i) => `<div class="upload-item"><span class="idx">${i + 1}</span><span class="name">${esc(f.name)}</span><span class="state">${fmtBytes(f.size)}</span><button class="icon-btn" data-remove-file="${i}" aria-label="移除">${icon('x')}</button></div>`).join('')}</div>`
        : `<div class="form-tip">${batchMode === 'horizontal' ? '横向互查至少需要选择 2 篇论文。' : '纵向查重至少需要选择 1 篇论文；库内当前有 ' + detail.documents.length + ' 篇文档可参与比对。'}</div>`;
      listEl.querySelector('#batch-clear')?.addEventListener('click', () => { batchFiles = []; updateView(); });
      listEl.querySelectorAll('[data-remove-file]').forEach((b) => b.addEventListener('click', () => { batchFiles.splice(Number(b.dataset.removeFile), 1); updateView(); }));

      if (!n) quoteEl.innerHTML = '';
      else if (enough && batchMode) {
        quoteEl.innerHTML = `<div class="card" style="background:#f3fbf7;box-shadow:none;border-color:#bfe8d4"><div class="card-body" style="padding:14px 15px">
          <div class="between"><b>使用班级套餐次数抵扣</b><b style="color:var(--ok);font-size:20px">0 元</b></div>
          <div class="small muted mt-4">本次 ${n} 篇将消耗 ${n} 次互查额度，剩余 ${credits - n} 次；无需支付直接开始检测。</div>
        </div></div>`;
      } else {
        const total = n * unitPrice;
        quoteEl.innerHTML = `<div class="card" style="background:#fafbff;box-shadow:none"><div class="card-body" style="padding:14px 15px">
          <div class="between small mb-4"><span class="muted">按篇计费 · ${n} 篇 × ${fmtMoney(unitPrice)}/篇</span><span>${fmtMoney(total)}</span></div>
          <div class="between" style="border-top:1px dashed var(--line);padding-top:8px;margin-top:8px"><b>预估合计</b><b class="pay-amount" style="font-size:21px">${fmtMoney(total)}</b></div>
          ${credits > 0 ? `<div class="tiny mt-8">当前套餐剩余 ${credits} 次，不足本次 ${n} 篇，本次按篇付费并保留剩余 ${credits} 次。</div>` : `<div class="tiny mt-8">提交后按实际解析字数/篇数生成精确订单，检测失败自动退回。</div>`}
        </div></div>`;
      }
      const needsMore = batchMode === 'horizontal' && n < 2;
      submitBtn.disabled = busy || n === 0 || needsMore;
      submitBtn.innerHTML = needsMore && n === 1 ? `${icon('alert')}横向互查至少需要 2 篇` : (n ? `${icon('layers')}${enough ? '使用套餐次数开始互查' : `支付并开始互查（${n} 篇）`}` : `${icon('layers')}开始批量互查`);
    };

    body.querySelectorAll('#batch-modes .plan-item').forEach((label) => {
      const radio = label.querySelector('input');
      label.addEventListener('click', (e) => {
        if (e.target !== radio) { e.preventDefault(); radio.checked = true; }
        batchMode = radio.value;
        body.querySelectorAll('#batch-modes .plan-item').forEach((x) => x.classList.toggle('selected', x.dataset.mode === batchMode));
        updateView();
      });
    });
    input.addEventListener('change', () => { addFiles(input.files); input.value = ''; });
    ['dragenter', 'dragover'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add('dragover'); }));
    ['dragleave', 'drop'].forEach((ev) => dz.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.remove('dragover'); }));
    dz.addEventListener('drop', (e) => addFiles(e.dataTransfer?.files));
    dz.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });

    submitBtn.addEventListener('click', async () => {
      errEl.classList.add('hidden');
      const n = batchFiles.length;
      if (!n) return;
      if (batchMode === 'horizontal' && n < 2) { errEl.textContent = '横向互查至少需要 2 篇文档'; errEl.classList.remove('hidden'); return; }
      const fd = new FormData();
      batchFiles.forEach((f) => fd.append('files', f, f.name));
      fd.append('mode', batchMode);
      fd.append('libraryId', String(libraryId));
      if (addCheckbox?.checked) fd.append('addToLibrary', 'true');
      busy = true;
      submitBtn.disabled = true;
      submitBtn.innerHTML = '<span class="spinner"></span>正在解析文档并生成任务…';
      try {
        const res = await api.postForm('/api/library/check', fd);
        try {
          sessionStorage.setItem(`pf_batch_${res.orderNo || res.taskId}`, JSON.stringify({ count: n, mode: batchMode, quote: res.quote, wordCount: res.wordCount, creditsUsed: res.creditsUsed }));
        } catch { /* ignore */ }
        toast(res.creditsUsed ? `已使用套餐次数 ${n} 次，开始互查` : (res.requiresPayment ? '文档已解析，正在进入支付' : '开始互查'), 'success');
        if (res.requiresPayment && res.orderNo) navigate(`/pay/${encodeURIComponent(res.orderNo)}`);
        else navigate(`/report/${res.taskId}`);
      } catch (err) {
        busy = false;
        errEl.textContent = err.message || '提交失败，请稍后重试';
        errEl.classList.remove('hidden');
        updateView();
      }
    });
    updateView();
  };

  // ---------------- 成员 ----------------
  const drawMembers = (body, members, canManage) => {
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>库成员</h3><div class="hint">所有者可管理成员与删除自建库；管理员可管理文档、成员与购买套餐；成员可上传文档、发起互查</div></div></div>
          <div class="card-body">
            <div class="table-wrap"><table class="table">
              <thead><tr><th>成员</th><th>邮箱</th><th>角色</th><th>加入时间</th><th style="text-align:right">操作</th></tr></thead>
              <tbody>${members.map((m) => `<tr>
                <td><div class="cell-main"><span class="avatar">${esc((m.name || m.email || 'U').slice(0, 1).toUpperCase())}</span><div><div class="cell-title">${esc(m.name || '未填写昵称')}${m.userId === state.user?.id ? ' <span class="tag tag-teal">我</span>' : ''}</div></div></div></td>
                <td class="small">${esc(m.email)}</td>
                <td>${roleBadge(m.role)}</td>
                <td class="muted small">${fmtDate(m.createdAt)}</td>
                <td style="text-align:right">${canManage && m.role !== 'owner' ? `<button class="btn btn-danger-soft btn-sm" data-remove-member="${esc(m.userId)}" data-member-name="${esc(m.name || m.email)}">${icon('trash')}移除</button>` : '<span class="muted small">—</span>'}</td>
              </tr>`).join('')}</tbody>
            </table></div>
          </div>
        </section>
        <aside class="stack">
          ${canManage ? `<section class="card card-pad">
            <h3 style="font-size:15px">添加成员</h3>
            <form id="member-add-form" class="stack mt-12">
              <div class="field"><label for="member-email">成员邮箱</label><input class="input" id="member-email" type="email" placeholder="对方注册 PaperForge 的邮箱" required></div>
              <div class="field"><label for="member-role">角色</label><select class="select" id="member-role"><option value="member">成员（上传/互查）</option><option value="manager">管理员（可管理文档和成员）</option></select></div>
              <div id="member-error" class="form-error hidden"></div>
              <button class="btn btn-primary" type="submit">${icon('plus')}添加成员</button>
            </form>
            <div class="tiny mt-12">对方需要先注册 PaperForge 账号。若对方已在库中，此操作会更新其角色。</div>
          </section>` : `<section class="card card-pad"><h3 style="font-size:15px">${icon('lock')} 成员管理</h3><div class="tiny mt-8">仅自建库所有者、管理员或平台管理员可以添加/移除成员。</div></section>`}
          <section class="card card-pad">
            <h3 style="font-size:15px">权限说明</h3>
            <div class="kv-list mt-8">
              <div class="kv-row"><span class="k">所有者</span><span class="v">全部权限</span></div>
              <div class="kv-row"><span class="k">管理员</span><span class="v">文档 / 成员 / 套餐</span></div>
              <div class="kv-row"><span class="k">成员</span><span class="v">上传文档 / 发起互查</span></div>
            </div>
            <div class="tiny mt-12">成员可删除自己上传的文档；管理者可删除任意库内文档。</div>
          </section>
        </aside>
      </div>`;

    body.querySelectorAll('[data-remove-member]').forEach((b) => b.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: '移除库成员？', message: `将「${b.dataset.memberName}」移出本自建库，对方将无法再查看或参与本库互查。`, confirmText: '确认移除', danger: true });
      if (!ok) return;
      b.disabled = true;
      try { await api.del(`/api/library/${encodeURIComponent(libraryId)}/members/${encodeURIComponent(b.dataset.removeMember)}`); toast('成员已移除', 'success'); notice = { type: 'success', message: '成员已移除。' }; await reload(); }
      catch (err) { toast(err.message || '移除失败', 'error'); b.disabled = false; }
    }));
    const form = body.querySelector('#member-add-form');
    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const errEl = body.querySelector('#member-error');
      errEl.classList.add('hidden');
      const email = body.querySelector('#member-email').value.trim();
      const role = body.querySelector('#member-role').value;
      if (!email) return;
      const btn = form.querySelector('button[type="submit"]');
      btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>添加中…';
      try {
        const res = await api.post(`/api/library/${encodeURIComponent(libraryId)}/members`, { email, role });
        toast(`已添加成员：${res.member?.name || res.member?.email || email}`, 'success');
        notice = { type: 'success', message: `成员 ${res.member?.name || email} 已加入自建库（角色：${ROLE_LABELS[role] || role}）。` };
        await reload();
      } catch (err) {
        errEl.textContent = err.message || '添加失败'; errEl.classList.remove('hidden');
        btn.disabled = false; btn.innerHTML = orig;
      }
    });
  };

  // ---------------- 班级套餐 ----------------
  const drawPackage = (body, lib, canManage) => {
    const credits = Number(lib.checkCredits ?? 0);
    const priceYuan = state.pricing?.classPackagePriceYuan || '150.00';
    const priceCents = state.pricing?.classPackagePriceCents ?? 15000;
    const packageCredits = Number(state.pricing?.classPackageCredits || 50);
    const unitPrice = state.pricing?.items?.find((i) => i.key === 'private')?.unitPriceCents ?? 0;
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>班级套餐</h3><div class="hint">一次购买，全班共享互查次数；按篇抵扣，失败自动退回次数</div></div></div>
          <div class="card-body">
            <div class="package-hero">
              <div>
                <div class="small" style="opacity:.9">当前剩余互查额度</div>
                <div class="package-credits">${credits}<span>次</span></div>
                <div class="small" style="opacity:.9">按当前按篇单价 ${fmtMoney(unitPrice)}/篇 折算，价值约 ${fmtMoney(credits * unitPrice)}</div>
              </div>
              <div class="package-price"><span>套餐价</span><strong>¥${esc(priceYuan)}</strong><span>含 ${packageCredits} 次互查</span></div>
            </div>
            <div class="grid grid-2 mt-16">
              <div class="card" style="box-shadow:none;background:#fafbff"><div class="card-body" style="padding:14px 16px">
                <b>单篇购买</b><div class="small muted mt-4">${fmtMoney(unitPrice)} / 篇，按实际篇数付费，适合零散检测。</div>
              </div></div>
              <div class="card" style="box-shadow:none;background:#f6f4ff;border-color:#d9d2ff"><div class="card-body" style="padding:14px 16px">
                <b>班级套餐（推荐）</b><div class="small muted mt-4">¥${esc(priceYuan)} / ${packageCredits} 次，折合约 ${fmtMoney(Math.round(priceCents / packageCredits))}/次，适合班级统一互查。</div>
              </div></div>
            </div>
            <div class="banner banner-gray mt-16">${icon('info')}<div>额度归属于本自建库（「${esc(lib.name)}」），所有成员发起批量互查时，只要额度足够本次文档数就会自动抵扣。若库被删除，剩余次数将一并失效。</div></div>
            ${canManage ? `<div class="row-wrap mt-16">
              <button class="btn btn-primary btn-lg" id="buy-package-btn">${icon('creditCard')}购买班级套餐 ¥${esc(priceYuan)}（${packageCredits} 次）</button>
            </div>
            <div class="tiny mt-8">支付成功后额度自动到账；可在“我的记录 / 订单记录”查看订单与申请退款。</div>` : `<div class="banner banner-warn mt-16">${icon('lock')}<div>仅自建库所有者、管理员或平台管理员可以购买套餐；你可以联系库管理员充值额度。</div></div>`}
          </div>
        </section>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">套餐使用规则</h3>
            <ul class="tips-list mt-8">
              <li>${icon('check')}<span>批量互查（横向/纵向）均可使用套餐次数抵扣。</span></li>
              <li>${icon('check')}<span>本次文档数 ≤ 剩余次数时自动抵扣，每篇扣 1 次。</span></li>
              <li>${icon('check')}<span>剩余次数不足时本次按篇计费，剩余次数继续保留。</span></li>
              <li>${icon('check')}<span>检测失败或临时文本过期，已扣次数自动退回。</span></li>
              <li>${icon('check')}<span>套餐额度仅用于本自建库，不可提现或跨库转移。</span></li>
            </ul>
          </section>
        </aside>
      </div>`;

    body.querySelector('#buy-package-btn')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      if (btn.disabled) return;
      btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>正在创建套餐订单…';
      try {
        const res = await api.post(`/api/library/${encodeURIComponent(libraryId)}/package`, {});
        if (res.requiresPayment && res.orderNo) {
          toast('订单已创建，请完成支付', 'success');
          navigate(`/pay/${encodeURIComponent(res.orderNo)}`);
        } else {
          toast('套餐已生效，额度已到账', 'success');
          notice = { type: 'success', message: `班级套餐已生效，${packageCredits} 次互查额度已到账。` };
          await reload();
        }
      } catch (err) { toast(err.message || '创建订单失败', 'error'); btn.disabled = false; btn.innerHTML = orig; }
    });
  };

  // ---------------- 设置 ----------------
  const drawSettings = (body, lib, canManage) => {
    const canDelete = ['owner', 'admin'].includes(lib.role);
    body.innerHTML = `
      <div class="split">
        <section class="card">
          <div class="card-head"><div><h3>自建库信息</h3><div class="hint">${canManage ? '可修改自建库名称、类型与说明' : '仅库所有者/管理员可修改'}</div></div></div>
          <div class="card-body">
            <form id="lib-settings-form" class="stack">
              <div class="field"><label for="set-name">自建库名称</label><input class="input" id="set-name" maxlength="80" value="${esc(lib.name)}" ${canManage ? '' : 'disabled'}></div>
              <div class="field"><label for="set-scope">库类型</label><select class="select" id="set-scope" ${canManage ? '' : 'disabled'}>
                ${Object.entries(SCOPE_LABELS).map(([k, v]) => `<option value="${k}" ${lib.scope === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}
              </select></div>
              <div class="field"><label for="set-desc">说明</label><textarea class="textarea" id="set-desc" maxlength="500" ${canManage ? '' : 'disabled'}>${esc(lib.description || '')}</textarea></div>
              ${canManage ? `<div><button class="btn btn-primary" type="submit" id="set-save">${icon('check')}保存修改</button></div>` : ''}
            </form>
            <div class="kv-list mt-16">
              <div class="kv-row"><span class="k">自建库编号</span><span class="v mono">#${esc(lib.id)}</span></div>
              <div class="kv-row"><span class="k">我的角色</span><span class="v">${roleBadge(lib.role)}</span></div>
              <div class="kv-row"><span class="k">库版本</span><span class="v">v${esc(lib.version ?? 1)}</span></div>
              <div class="kv-row"><span class="k">创建时间</span><span class="v">${fmtDate(lib.createdAt)}</span></div>
            </div>
          </div>
        </section>
        <aside class="stack">
          <section class="card card-pad">
            <h3 style="font-size:15px">${icon('shield')} 数据与隐私</h3>
            <div class="tiny mt-8" style="line-height:1.8">自建库仅保存主动上传/主动勾选入库的文档全文，用于库内互查；文档列表只返回元数据，不返回全文。删除库内文档或删除整个自建库后，对应全文会一并删除且不可恢复。</div>
          </section>
          ${canDelete ? `<section class="card card-pad" style="border-color:#f2c9c4">
            <h3 style="font-size:15px;color:var(--danger)">危险操作</h3>
            <div class="tiny mt-8" style="line-height:1.8">删除自建库将永久移除库内所有文档、成员关系与剩余套餐互查次数，且不可恢复。</div>
            <button class="btn btn-danger-soft mt-12" id="lib-delete-btn">${icon('trash')}删除自建库</button>
          </section>` : ''}
        </aside>
      </div>`;

    const form = body.querySelector('#lib-settings-form');
    form?.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (!canManage) return;
      const name = body.querySelector('#set-name').value.trim();
      const scope = body.querySelector('#set-scope').value;
      const description = body.querySelector('#set-desc').value.trim();
      if (!name) { toast('自建库名称不能为空', 'error'); return; }
      const btn = body.querySelector('#set-save');
      btn.disabled = true; const orig = btn.innerHTML; btn.innerHTML = '<span class="spinner"></span>保存中…';
      try {
        await api.patch(`/api/libraries/${encodeURIComponent(libraryId)}`, { name, scope, description });
        toast('自建库信息已保存', 'success');
        notice = { type: 'success', message: '自建库信息已保存。' };
        await reload();
      } catch (err) { toast(err.message || '保存失败', 'error'); btn.disabled = false; btn.innerHTML = orig; }
    });
    body.querySelector('#lib-delete-btn')?.addEventListener('click', async () => {
      const ok = await confirmDialog({ title: `删除自建库「${lib.name}」？`, message: '库内所有文档、成员关系与剩余互查次数将一并删除且不可恢复；历史检测报告不受影响。', confirmText: '确认永久删除', danger: true });
      if (!ok) return;
      const btn = body.querySelector('#lib-delete-btn'); btn.disabled = true; btn.innerHTML = '<span class="spinner"></span>正在删除…';
      try { await api.del(`/api/libraries/${encodeURIComponent(libraryId)}`); toast('自建库已删除', 'success'); navigate('/libraries'); }
      catch (err) { toast(err.message || '删除失败', 'error'); btn.disabled = false; btn.innerHTML = `${icon('trash')}删除自建库`; }
    });
  };

  try { await load(); draw(); }
  catch (err) {
    if (err?.status === 403 || err?.status === 404) {
      main.innerHTML = errorBox(err.message || '自建库不存在或你没有访问权限', null) + `<div class="mt-16" style="text-align:center"><a class="btn btn-primary" href="#/libraries">返回自建库列表</a></div>`;
    } else {
      main.innerHTML = errorBox(err.message || '加载失败', 'lib-detail-retry');
      main.querySelector('#lib-detail-retry')?.addEventListener('click', () => renderLibrary(app, libraryId, tab));
    }
  }
}