import { icon } from '../icons.js';
import { api, apiDownload, ApiError } from '../api.js';
import { isLoggedIn } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin } from '../router.js';
import {
  esc, fmtMoney, fmtDate, CHECK_LABELS, CHECK_SHORT, levelClass, riskColor,
  taskStatusBadge, reportStatusText, highlightExcerpt, toast, confirmDialog,
  loadingBox, errorBox, copyText,
} from '../ui.js';

function safeHref(u) {
  return /^https?:\/\//i.test(String(u || '')) ? String(u) : '';
}

function scoreLevel(sim) {
  if (sim === null || sim === undefined) return 'unknown';
  return sim >= 40 ? 'high' : sim >= 15 ? 'medium' : 'low';
}

function metricCard(label, value, sub, level) {
  const cls = levelClass(level);
  return `<div class="metric-card ${cls}">
    <div class="metric-head"><span>${esc(label)}</span><span class="metric-dot"></span></div>
    <div class="metric-value">${esc(value)}</div>
    <div class="metric-sub">${esc(sub || '')}</div>
  </div>`;
}

function renderFragments(fragments) {
  if (!fragments || !fragments.length) return '<div class="empty-inline">未发现达到阈值的命中片段。</div>';
  return `<div class="fragment-list">${fragments.slice(0, 80).map((f, i) => {
    const title = f.sourceTitle || f.fromDocTitle || f.title || '命中片段';
    return `<div class="fragment">
      <div class="fragment-head">
        <span class="fragment-title"><span class="fragment-idx">#${i + 1}</span>${esc(title)}</span>
        <span class="fragment-chars">命中约 ${esc(f.matchedChars ?? '—')} 字${f.similarity != null ? ` · ${esc(f.similarity)}%` : ''}</span>
      </div>
      <div class="fragment-body">${highlightExcerpt(f.excerpt || '', f.matchStart, f.matchEnd)}</div>
    </div>`;
  }).join('')}</div>`;
}

function renderSources(sources) {
  if (!sources || !sources.length) return '';
  return `<div class="subhead">来源列表 <span class="count">${sources.length}</span></div>
    <div class="table-wrap"><table class="table">
      <thead><tr><th>来源</th><th>类型</th><th>相似度</th><th>命中字数</th></tr></thead>
      <tbody>${sources.slice(0, 80).map((s) => {
        const href = safeHref(s.url);
        const title = esc(s.title || '未命名来源');
        return `<tr>
          <td>${href ? `<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${title}</a>` : title}</td>
          <td class="muted">${esc(s.sourceType || '—')}</td>
          <td>${s.similarity != null ? `${esc(s.similarity)}%` : '—'}</td>
          <td>${esc(s.matchedChars ?? '—')}</td>
        </tr>`;
      }).join('')}</tbody>
    </table></div>`;
}

function similarityComponent(key, comp) {
  if (!comp || comp.status === 'not_selected') return '';
  const label = CHECK_LABELS[key] || key;
  if (comp.status === 'failed') {
    return `<section class="component-card">
      <div class="component-head"><h3>${esc(label)}</h3><span class="badge badge-danger"><span class="bdot"></span>未完成</span></div>
      <div class="banner banner-danger">${icon('alert')}<div>该检测项未完成：${esc(comp.error || '上游服务不可用')}。如已支付，对应费用将按失败项自动退回。</div></div>
    </section>`;
  }
  const sim = Number(comp.similarity || 0);
  const lvl = scoreLevel(sim);
  const bits = [];
  if (key === 'paperpass') {
    bits.push(`<span class="tag ${String(comp.providerMode || '').includes('mock') ? 'tag-amber' : 'tag-blue'}">${esc(comp.providerModeLabel || comp.provider || '—')}</span>`);
    if (comp.citationRate != null) bits.push(`<span class="meta-chip">引用率 ${esc(comp.citationRate)}%</span>`);
  }
  if (key === 'academic') bits.push(`<span class="meta-chip">比对记录 ${esc(comp.recordCount ?? 0)} 条 · 仅题录与摘要</span>`);
  if (key === 'private') bits.push(`<span class="meta-chip">库内文档 ${esc(comp.libraryDocCount ?? 0)} 篇${comp.libraryName ? ` · ${esc(comp.libraryName)}` : ''}</span>`);
  let providerStatuses = '';
  if (key === 'academic' && comp.providerStatuses && typeof comp.providerStatuses === 'object') {
    const entries = Object.entries(comp.providerStatuses);
    if (entries.length) {
      providerStatuses = `<div class="provider-status-list">${entries.map(([name, st]) => {
        const ok = st && (st.status === 'ok' || st.status === 'empty');
        const extra = ok ? `${esc(st.count ?? 0)} 条记录` : (st?.error ? `不可用：${esc(st.error)}` : '不可用');
        return `<span class="provider-pill ${ok ? 'ok' : 'bad'}">${icon(ok ? 'check' : 'alert')}${esc(name)} · ${extra}</span>`;
      }).join('')}</div>`;
    }
  }
  return `<section class="component-card">
    <div class="component-head">
      <div><h3>${esc(label)}</h3><div class="component-bits">${bits.join('')}</div></div>
      <span class="badge badge-${lvl === 'high' ? 'danger' : lvl === 'mid' ? 'warn' : 'ok'}">相似度 ${esc(sim.toFixed(1))}%</span>
    </div>
    ${comp.note ? `<p class="component-note">${esc(comp.note)}</p>` : ''}
    ${providerStatuses}
    ${renderSources(comp.sources)}
    <div class="subhead">命中片段 <span class="count">${(comp.fragments || []).length}</span></div>
    ${renderFragments(comp.fragments || [])}
    ${comp.disclaimer ? `<p class="component-disclaimer">${icon('info')}${esc(comp.disclaimer)}</p>` : ''}
  </section>`;
}

function aigcComponent(comp) {
  if (!comp || comp.status === 'not_selected') return '';
  if (comp.status === 'failed') {
    return `<section class="component-card">
      <div class="component-head"><h3>AIGC 预检</h3><span class="badge badge-danger"><span class="bdot"></span>未完成</span></div>
      <div class="banner banner-danger">${icon('alert')}<div>AIGC 预检未完成：${esc(comp.error || '服务异常')}。如已支付，对应费用将自动退回。</div></div>
    </section>`;
  }
  const band = comp.band || 'low';
  const score = Number(comp.score || 0);
  const signals = Array.isArray(comp.signals) ? comp.signals : [];
  const high = Array.isArray(comp.highRiskParagraphs) ? comp.highRiskParagraphs : [];
  const suggestions = Array.isArray(comp.suggestions) ? comp.suggestions : [];
  const m = comp.metrics && typeof comp.metrics === 'object' ? comp.metrics : {};
  const featureChips = [
    m.engineVersion ? `引擎 ${m.engineVersion}` : '',
    m.avgSentenceLength != null ? `平均句长 ${m.avgSentenceLength} 字` : '',
    m.burstiness != null ? `Burstiness ${m.burstiness}` : '',
    m.lexicalDiversity != null ? `词汇丰富度 ${m.lexicalDiversity}` : '',
    m.connectorCount != null ? `过渡词 ${m.connectorCount} 处` : '',
    m.evidenceHits != null ? `证据点 ${m.evidenceHits} 处` : '',
  ].filter(Boolean);
  return `<section class="component-card">
    <div class="component-head">
      <div><h3>AIGC 预检</h3><div class="component-bits"><span class="tag tag-violet">${esc(comp.providerLabel || comp.provider || '本地启发式')}</span>${comp.fallback ? '<span class="tag tag-amber">已回退本地启发式</span>' : ''}</div></div>
      <span class="badge badge-${band === 'high' ? 'danger' : band === 'medium' ? 'warn' : 'ok'}">疑似度 ${esc(score)} / 100 · ${esc(comp.bandLabel || '')}</span>
    </div>
    ${comp.summary ? `<p class="component-note">${esc(comp.summary)}</p>` : ''}
    ${comp.warning ? `<div class="banner banner-warn mb-12">${icon('alert')}<div>${esc(comp.warning)}</div></div>` : ''}
    ${featureChips.length ? `<div class="component-bits mb-12">${featureChips.map((c) => `<span class="meta-chip">${esc(c)}</span>`).join('')}</div>` : ''}
    ${signals.length ? `<div class="subhead">可解释信号</div>
      <div class="table-wrap"><table class="table"><thead><tr><th>信号</th><th>方向</th><th>分值</th><th>说明</th></tr></thead>
      <tbody>${signals.map((s) => `<tr><td>${esc(s.label || s.key || '—')}</td><td>${s.impact === 'up' ? '<span class="badge badge-warn">可能升高</span>' : '<span class="badge badge-ok">可能降低</span>'}</td><td>${esc(s.score ?? '—')}</td><td class="muted">${esc(s.description || '')}</td></tr>`).join('')}</tbody></table></div>` : ''}
    ${high.length ? `<div class="subhead">建议重点复核的段落 <span class="count">${high.length}</span></div>
      ${high.slice(0, 8).map((p, i) => `<div class="fragment">
        <div class="fragment-head"><span class="fragment-title"><span class="fragment-idx">#${i + 1}</span>段落疑似度 ${esc(p.score ?? '—')} <span class="badge badge-${p.risk === 'high' ? 'danger' : p.risk === 'medium' ? 'warn' : 'ok'}">${esc(p.risk || '')}</span></span></div>
        <div class="fragment-body">${esc(p.excerpt || '')}</div>
        ${(p.reasons || []).length ? `<div class="fragment-reason">${(p.reasons || []).slice(0, 4).map((r) => `<span>${esc(r)}</span>`).join('')}</div>` : ''}
      </div>`).join('')}` : ''}
    ${suggestions.length ? `<div class="subhead">辅助改写建议</div><ul class="tips-list">${suggestions.map((s) => `<li>${icon('sparkles')}<span>${esc(s)}</span></li>`).join('')}</ul>` : ''}
    <p class="component-disclaimer">${icon('info')}AIGC 预检为写作风格自检参考，不构成任何第三方检测结论，也不承诺降低任何平台的 AIGC 检测比例。</p>
  </section>`;
}

function renderCheckReport(report, summary) {
  const simCards = [];
  if (summary.paperpassSimilarity != null) simCards.push(metricCard('PaperPass 公共库', `${Number(summary.paperpassSimilarity).toFixed(1)}%`, '上游公共库相似度', scoreLevel(summary.paperpassSimilarity)));
  if (summary.academicSimilarity != null) simCards.push(metricCard('公开学术源', `${Number(summary.academicSimilarity).toFixed(1)}%`, '仅比对题录与摘要', scoreLevel(summary.academicSimilarity)));
  if (summary.privateSimilarity != null) simCards.push(metricCard('自建库互查', `${Number(summary.privateSimilarity).toFixed(1)}%`, '纵向库内比对', scoreLevel(summary.privateSimilarity)));
  if (summary.aigcScore != null) simCards.push(metricCard('AIGC 疑似度', `${Number(summary.aigcScore).toFixed(1)}`, summary.aigcBandLabel || '写作风格自检', summary.aigcBand === 'high' ? 'high' : summary.aigcBand === 'medium' ? 'medium' : 'low'));
  return `
    <div class="metric-grid">${simCards.join('')}
      <div class="metric-card ${levelClass(summary.overallLevel === 'unknown' ? 'low' : summary.overallLevel)} overall-metric">
        <div class="metric-head"><span>综合风险</span><span class="overall-badge badge-${summary.overallLevel === 'high' ? 'danger' : summary.overallLevel === 'medium' ? 'warn' : summary.overallLevel === 'unknown' ? 'muted' : 'ok'}">${esc(summary.overallLabel || '—')}</span></div>
        <div class="metric-value" style="font-size:20px">最高文本相似度 ${summary.maxSimilarity != null ? `${esc(summary.maxSimilarity)}%` : '—'}</div>
        <div class="metric-sub">共命中 ${esc(summary.sourcesCount ?? 0)} 个来源 / ${esc(summary.fragmentsCount ?? 0)} 个片段</div>
      </div>
    </div>
    ${(summary.failedComponents || []).length ? `<div class="banner banner-danger mb-16">${icon('alert')}<div>未完成检测项：${summary.failedComponents.map((k) => esc(CHECK_LABELS[k] || k)).join('、')}，详情见各检测项说明${summary.refundCents ? `；已自动退款 ${fmtMoney(summary.refundCents)}` : ''}。</div></div>` : ''}
    ${similarityComponent('paperpass', report.paperpass)}
    ${similarityComponent('academic', report.academic)}
    ${similarityComponent('private', report.private)}
    ${aigcComponent(report.aigc)}
  `;
}

function renderBatchReport(report, summary) {
  const mode = report.mode || summary.mode || 'vertical';
  const cards = [
    metricCard('最高相似度', `${Number(summary.maxSimilarity || 0).toFixed(1)}%`, summary.overallLabel || '', levelClass(summary.overallLevel || 'low')),
    metricCard('文档数量', String(summary.documentCount ?? (report.documents || []).length), mode === 'horizontal' ? '横向两两互查' : '纵向 vs 自建库', 'low'),
  ];
  if (mode === 'horizontal') {
    cards.push(metricCard('两两比对组数', String(summary.pairCount ?? 0), '至少疑似相似 / 全部组合', 'medium'));
    cards.push(metricCard('最高相似文档对', summary.maxPair || '未发现明显相似', '按双向最大相似度排序', summary.maxSimilarity >= 40 ? 'high' : 'low'));
  } else {
    cards.push(metricCard('命中库文档数', String(summary.matchedDocuments ?? 0), '至少存在一个命中片段', summary.matchedDocuments ? 'medium' : 'low'));
    cards.push(metricCard('目标自建库', report.libraryName || '—', `库 ID：${report.libraryId ?? '—'}`, 'low'));
  }

  let body = '';
  if (mode === 'horizontal') {
    const res = report.result || {};
    const byDoc = Array.isArray(res.byDoc) ? res.byDoc : [];
    const pairs = Array.isArray(res.pairs) ? res.pairs : [];
    body = `
      <section class="component-card">
        <div class="component-head"><h3>横向互查 · 文档总览</h3><span class="meta-chip">${esc(res.documentCount ?? byDoc.length)} 篇文档 / ${esc(res.pairCount ?? pairs.length)} 组比对</span></div>
        <div class="table-wrap"><table class="table">
          <thead><tr><th>#</th><th>文档</th><th>最高相似度</th><th>平均相似度</th><th>最高匹配对象</th><th>命中字符</th></tr></thead>
          <tbody>${byDoc.map((d, i) => `<tr>
            <td class="muted">${i + 1}</td>
            <td><b>${esc(d.title || d.docId || '未命名文档')}</b></td>
            <td><span class="badge badge-${Number(d.maxSimilarity || 0) >= 40 ? 'danger' : Number(d.maxSimilarity || 0) >= 15 ? 'warn' : 'ok'}">${Number(d.maxSimilarity || 0).toFixed(1)}%</span></td>
            <td>${Number(d.averageSimilarity || 0).toFixed(1)}%</td>
            <td class="muted">${esc(d.topMatchTitle || d.maxPartnerTitle || '—')}</td>
            <td class="muted">${esc(d.matchedChars ?? '—')}</td>
          </tr>`).join('')}</tbody>
        </table></div>
      </section>
      ${pairs.filter((p) => Number(p.similarity || 0) > 0 || (p.fragments || []).length).slice(0, 60).map((p, i) => `<section class="component-card">
        <div class="component-head">
          <div><h3>#${i + 1} ${esc(p.docATitle || p.docAId || '文档 A')} ↔ ${esc(p.docBTitle || p.docBId || '文档 B')}</h3>
          <div class="component-bits"><span class="meta-chip">命中约 ${esc(p.matchedChars ?? '—')} 字</span><span class="meta-chip">${(p.fragments || []).length} 个片段</span></div></div>
          <span class="badge badge-${Number(p.similarity || 0) >= 40 ? 'danger' : Number(p.similarity || 0) >= 15 ? 'warn' : 'ok'}">双向最大 ${Number(p.similarity || 0).toFixed(1)}%</span>
        </div>
        ${renderFragments(p.fragments || [])}
      </section>`).join('') || '<div class="empty-inline">未发现达到阈值的两两相似片段。</div>'}
    `;
  } else {
    const docs = Array.isArray(report.documents) ? report.documents : [];
    body = docs.map((d, i) => {
      const lib = d.library || {};
      const sim = Number(lib.similarity || 0);
      const lvl = scoreLevel(sim);
      return `<section class="component-card">
        <div class="component-head">
          <div><h3>#${i + 1} ${esc(d.title || d.docId || '未命名文档')}</h3>
          <div class="component-bits"><span class="meta-chip">${esc(d.wordCount ?? 0)} 字</span>${lib.note ? `<span class="meta-chip">${esc(lib.note)}</span>` : ''}</div></div>
          <span class="badge badge-${lvl === 'high' ? 'danger' : lvl === 'mid' ? 'warn' : 'ok'}">库内相似度 ${sim.toFixed(1)}%</span>
        </div>
        ${renderSources(lib.sources)}
        <div class="subhead">命中片段 <span class="count">${(lib.fragments || []).length}</span></div>
        ${renderFragments(lib.fragments || [])}
      </section>`;
    }).join('') || '<div class="empty-inline">没有可展示的文档结果。</div>';
  }
  return `<div class="metric-grid">${cards.join('')}</div>${body}`;
}

export async function renderReport(app, taskId) {
  document.title = '检测报告 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin(`/report/${taskId}`); return; }
  const main = mountShell(app, { active: 'report', title: '检测报告', subtitle: '' });
  main.innerHTML = loadingBox('正在加载报告…');
  let alive = true;
  let timer = null;
  window.__pfPageCleanup = () => { alive = false; if (timer) clearTimeout(timer); };

  const download = async (fmt) => {
    try { await apiDownload(`/api/check/${encodeURIComponent(taskId)}/report/download?format=${fmt}`, `paperforge-report-${taskId.slice(0, 8)}.${fmt}`); }
    catch (err) { toast(err.message || '下载失败', 'error'); }
  };

  const deleteRecord = async () => {
    const ok = await confirmDialog({
      title: '删除这条检测记录？',
      message: '删除后检测报告、命中片段与关联任务信息将不可恢复；已支付订单的财务字段仍会保留，但不再关联该报告。',
      confirmText: '确认删除',
      danger: true,
    });
    if (!ok) return;
    try {
      await api.del(`/api/check/${encodeURIComponent(taskId)}`);
      toast('检测记录已删除', 'success');
      navigate('/records');
    } catch (err) { toast(err.message || '删除失败', 'error'); }
  };

  const shellHeader = (payload) => {
    const kindLabel = payload.kind === 'library_batch' ? '自建库批量互查报告' : '论文检测报告';
    document.title = `${kindLabel} · PaperForge`;
    const titleEl = main.closest('.shell')?.querySelector('.topbar-title span');
    const crumbEl = main.closest('.shell')?.querySelector('.topbar-title .crumb');
    if (titleEl) titleEl.textContent = kindLabel;
    if (crumbEl) crumbEl.textContent = `/ ${payload.fileName || taskId}`;
  };

  const render = (payload) => {
    shellHeader(payload);
    const status = payload.reportStatus;
    const report = payload.report;
    const summary = payload.summary || {};
    const order = payload.order;
    const completed = status === 'completed';
    const kindLabel = payload.kind === 'library_batch' ? '自建库批量互查' : '论文预检';
    const ctLabels = (payload.checkTypes || []).map((k) => CHECK_SHORT[k] || k);
    const metaBits = [
      `<span class="meta-chip">${icon('fileText')}${esc(payload.fileName || '—')}</span>`,
      payload.kind === 'library_batch'
        ? `<span class="meta-chip">${icon('layers')}${esc(payload.documentCount ?? 0)} 篇文档 · ${payload.mode === 'horizontal' ? '横向互查' : '纵向查重'}</span>`
        : `<span class="meta-chip">${icon('list')}${esc(payload.wordCount ?? 0)} 字</span>${ctLabels.length ? `<span class="meta-chip">${icon('check')}${esc(ctLabels.join(' / '))}</span>` : ''}`,
      `<span class="meta-chip">${icon('clock')}${fmtDate(payload.createdAt)}</span>`,
      order ? `<span class="meta-chip">${icon('creditCard')}${esc(order.orderNo)} · ${fmtMoney(order.amountCents)}</span>` : '',
    ].filter(Boolean).join('');

    let statusBanner = '';
    if (status === 'unpaid') {
      statusBanner = `<div class="banner banner-warn">${icon('creditCard')}<div style="flex:1"><b>订单尚未支付</b>：支付完成后自动开始检测并解锁完整报告（${order ? fmtMoney(order.amountCents) : ''}）；临时检测文本超过有效期会自动取消订单。</div>
        ${order ? `<a class="btn btn-primary" href="#/pay/${encodeURIComponent(order.orderNo)}">${icon('arrowRight')}去支付</a>` : ''}</div>`;
    } else if (status === 'pending_payment') {
      statusBanner = `<div class="banner banner-warn">${icon('creditCard')}<div style="flex:1"><b>等待支付</b>：请完成支付后开始检测。</div>${order ? `<a class="btn btn-primary" href="#/pay/${encodeURIComponent(order.orderNo)}">${icon('arrowRight')}去支付</a>` : ''}</div>`;
    } else if (status === 'queued' || status === 'running') {
      statusBanner = `<div class="banner banner-info">${icon('refresh')}<div style="flex:1"><b>${status === 'queued' ? '排队等待检测…' : '检测进行中…'}</b> 页面每 2 秒自动刷新结果；请保持页面打开。${payload.message ? `<div class="tiny mt-4">${esc(payload.message)}</div>` : ''}</div></div>`;
    } else if (status === 'failed' || status === 'expired') {
      statusBanner = `<div class="banner banner-danger">${icon('alert')}<div style="flex:1"><b>${status === 'failed' ? '检测未完成' : '临时文本已过期'}</b>${payload.message ? `：${esc(payload.message)}` : ''}</div>
        <a class="btn btn-ghost btn-sm" href="#/home">${icon('upload')}重新上传</a></div>`;
    } else if (status === 'unavailable') {
      statusBanner = `<div class="banner banner-warn">${icon('alert')}<div><b>报告数据不可用</b>：${esc(payload.message || '可能已超过报告保留期')}</div></div>`;
    }

    let refundHtml = '';
    const refund = (report && report.refund) || payload.refund || null;
    if (refund && (refund.amountCents || refund.creditsRefunded)) {
      const st = refund.status || 'none';
      const okRefund = st === 'succeeded';
      refundHtml = `<div class="banner ${okRefund ? 'banner-success' : st === 'failed' ? 'banner-danger' : 'banner-info'} mb-16">${icon(okRefund ? 'check' : 'alert')}<div>
        <b>${okRefund ? '已自动退款' : st === 'failed' ? '自动退款处理中/失败' : '退款信息'}</b>：
        ${refund.amountCents ? `${fmtMoney(refund.amountCents)}` : ''}${refund.creditsRefunded ? `退还 ${esc(refund.creditsRefunded)} 次班级套餐额度` : ''}
        ${refund.reason ? `（${esc(refund.reason)}）` : ''}${st ? ` · 状态：${esc(st)}` : ''}${st === 'failed' && refund.error ? ` · ${esc(refund.error)}` : ''}
      </div></div>`;
    }
    const libAdded = report && report.libraryAdded;
    const libAddedHtml = libAdded ? `<div class="banner ${libAdded.added ? 'banner-success' : 'banner-info'} mb-16">${icon('library')}<div>${libAdded.added ? '本次论文已按你的勾选主动加入自建库，可参与后续互查。' : `未加入自建库：${esc(libAdded.reason || '未创建新记录')}`}</div></div>` : '';

    let body = '';
    let toolbar = '';
    if (completed && report) {
      body = payload.kind === 'library_batch' ? renderBatchReport(report, summary) : renderCheckReport(report, summary);
      toolbar = `<button class="btn btn-ghost btn-sm" data-dl="html">${icon('download')}HTML</button>
        <button class="btn btn-ghost btn-sm" data-dl="md">${icon('download')}Markdown</button>
        <button class="btn btn-ghost btn-sm" data-dl="pdf">${icon('download')}PDF</button>
        <button class="btn btn-ghost btn-sm" data-dl="docx">${icon('download')}Word</button>
        <button class="btn btn-ghost btn-sm" data-dl="json">${icon('download')}JSON</button>`;
    } else if ((status === 'failed' || status === 'expired') && summary && Object.keys(summary).length) {
      body = `<div class="metric-grid">${payload.kind === 'library_batch'
        ? metricCard('状态', reportStatusText(payload), payload.message || '', 'high')
        : metricCard('PaperPass', summary.paperpassSimilarity != null ? `${summary.paperpassSimilarity}%` : '未完成', summary.failedComponents?.map((k) => CHECK_SHORT[k] || k).join(' / ') || '', 'high')}
      </div>${report && payload.kind === 'check' ? `<div class="mt-16">${similarityComponent('paperpass', report.paperpass)}${similarityComponent('academic', report.academic)}${similarityComponent('private', report.private)}${aigcComponent(report.aigc)}</div>` : ''}`;
    }

    const disclaimers = [
      '本报告由系统自动生成，仅用于提交前写作自查参考，不构成任何学校或第三方官方检测结论。',
      '报告仅保存指标摘要与命中片段摘录，不保存论文原文；原始文件与检测文本仅内存解析，检测完成后缓存立即清除。',
      '检测工具不承诺降低重复率、不承诺降低 AIGC 检测比例、不承诺通过任何审核；不接入知网。',
      ...((report && Array.isArray(report.disclaimers)) ? report.disclaimers : []),
    ];

    main.innerHTML = `
      <div class="between mb-16">
        <a class="btn btn-ghost btn-sm" href="#/records">${icon('arrowLeft')}返回我的记录</a>
        <div class="row-wrap" style="gap:8px">
          ${toolbar}
          <button class="btn btn-ghost btn-sm" id="report-refresh">${icon('refresh')}刷新</button>
          <button class="btn btn-danger-soft btn-sm" id="report-delete">${icon('trash')}删除记录</button>
        </div>
      </div>
      <section class="card">
        <div class="card-head">
          <div>
            <h3>${esc(kindLabel)} · ${esc(payload.fileName || taskId)}</h3>
            <div class="hint">任务编号 <span class="mono">${esc(payload.taskId)}</span> · 状态：${esc(reportStatusText(payload))}</div>
          </div>
          <div class="row-wrap" style="gap:6px">${taskStatusBadge(status === 'completed' ? 'completed' : status === 'failed' ? 'failed' : status === 'expired' ? 'expired' : status === 'unpaid' || status === 'pending_payment' ? 'pending_payment' : 'running')}${order ? `<a class="badge badge-info" href="#/pay/${encodeURIComponent(order.orderNo)}">${icon('creditCard')}订单 ${esc(order.orderNo)} · ${esc(order.purposeLabel || order.purpose)}</a>` : ''}</div>
        </div>
        <div class="card-body">
          <div class="meta-row mb-16">${metaBits}</div>
          ${statusBanner}
          ${refundHtml}
          ${libAddedHtml}
          ${body}
          ${completed ? `<details class="details-box mt-24"><summary>${icon('globe')}查看原始 JSON 报告结构</summary><pre class="json-pre">${esc(JSON.stringify(report, null, 2))}</pre></details>` : ''}
          <div class="disclaimer-box mt-24">
            <div class="disclaimer-title">${icon('shield')}声明与使用边界</div>
            <ul>${[...new Set(disclaimers)].map((d) => `<li>${esc(d)}</li>`).join('')}</ul>
          </div>
        </div>
      </section>`;

    main.querySelectorAll('[data-dl]').forEach((btn) => btn.addEventListener('click', () => download(btn.dataset.dl)));
    main.querySelector('#report-refresh').addEventListener('click', () => load(true));
    main.querySelector('#report-delete').addEventListener('click', deleteRecord);
  };

  const schedulePoll = () => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(async () => {
      if (!alive) return;
      try {
        const next = await api.get(`/api/check/${encodeURIComponent(taskId)}/report`);
        if (!alive) return;
        render(next);
        if (['queued', 'running'].includes(next.reportStatus)) schedulePoll();
        else if (next.reportStatus === 'completed') toast('检测完成，报告已生成', 'success');
      } catch {
        if (alive) schedulePoll();
      }
    }, 2000);
  };

  const load = async (manual = false) => {
    if (manual) toast('正在刷新…', 'info', 1200);
    if (timer) { clearTimeout(timer); timer = null; }
    try {
      const payload = await api.get(`/api/check/${encodeURIComponent(taskId)}/report`);
      if (!alive) return;
      render(payload);
      if (['queued', 'running'].includes(payload.reportStatus)) schedulePoll();
    } catch (err) {
      if (!alive) return;
      if (err instanceof ApiError && err.status === 404) {
        main.innerHTML = errorBox('检测记录不存在或已删除', null) + `<div class="mt-16" style="text-align:center"><a class="btn btn-primary" href="#/records">返回我的记录</a></div>`;
      } else {
        main.innerHTML = errorBox(err.message || '报告加载失败', 'report-retry');
        main.querySelector('#report-retry')?.addEventListener('click', () => { main.innerHTML = loadingBox('正在加载报告…'); load(false); });
      }
    }
  };

  await load(false);
}