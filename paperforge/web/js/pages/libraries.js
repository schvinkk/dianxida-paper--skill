import { icon } from '../icons.js';
import { api } from '../api.js';
import { isLoggedIn, getState } from '../store.js';
import { mountShell } from '../layout.js';
import { navigate, navigateLogin } from '../router.js';
import { esc, fmtDate, fmtMoney, toast, openModal, confirmDialog, loadingBox, errorBox, emptyState, footerHtml } from '../ui.js';

export const SCOPE_LABELS = { class: '班级库', department: '院系库', group: '小组/课题组', other: '其他' };
export const ROLE_LABELS = { owner: '所有者', manager: '管理员', member: '成员', admin: '平台管理员' };

export function scopeBadge(scope) {
  return `<span class="tag tag-blue">${esc(SCOPE_LABELS[scope] || scope || '其他')}</span>`;
}

export function roleBadge(role) {
  const cls = role === 'owner' ? 'badge-violet' : role === 'manager' || role === 'admin' ? 'badge-blue' : 'badge-muted';
  return `<span class="badge ${cls}">${esc(ROLE_LABELS[role] || role || '成员')}</span>`;
}

function openCreateModal(onCreated) {
  openModal({
    title: '新建自建库',
    html: `<form id="lib-create-form" class="stack">
      <div class="field"><label for="lib-name">自建库名称</label><input class="input" id="lib-name" maxlength="80" placeholder="例如：2026 届计科 1 班毕业论文库" required></div>
      <div class="field"><label for="lib-scope">库类型</label><select class="select" id="lib-scope">
        <option value="class">班级库</option><option value="department">院系库</option><option value="group">小组 / 课题组</option><option value="other">其他</option>
      </select></div>
      <div class="field"><label for="lib-desc">说明（可选）</label><textarea class="textarea" id="lib-desc" maxlength="500" placeholder="写明用途、范围、入库约定等，便于成员了解"></textarea></div>
      <div class="banner banner-gray">${icon('shield')}<div>自建库仅保存你或成员<b>主动上传/主动勾选入库</b>的文档全文，用于库内互查；默认不入库，不对外公开。</div></div>
      <div id="lib-create-error" class="form-error hidden"></div>
    </form>`,
    actions: [
      { label: '取消', cls: 'btn-ghost', onClick: () => {} },
      { label: '创建自建库', cls: 'btn-primary', onClick: async (close) => {
        const name = document.getElementById('lib-name')?.value.trim();
        const scope = document.getElementById('lib-scope')?.value || 'class';
        const description = document.getElementById('lib-desc')?.value.trim() || '';
        const errEl = document.getElementById('lib-create-error');
        if (!name) { errEl.textContent = '请填写自建库名称'; errEl.classList.remove('hidden'); return false; }
        try {
          const res = await api.post('/api/libraries', { name, description, scope });
          close();
          toast('自建库已创建', 'success');
          onCreated(res.library);
        } catch (err) {
          errEl.textContent = err.message || '创建失败'; errEl.classList.remove('hidden'); return false;
        }
        return true;
      }},
    ],
    onMount: (modal) => {
      // 在输入框按 Enter 时触发“创建自建库”，避免表单原生提交导致整页刷新
      modal.querySelector('#lib-create-form')?.addEventListener('submit', (e) => {
        e.preventDefault();
        modal.querySelector('[data-modal-action="1"]')?.click();
      });
    },
  });
}

export async function renderLibraries(app) {
  document.title = '自建库互查 · PaperForge 论文工坊';
  if (!isLoggedIn()) { navigateLogin('/libraries'); return; }
  const main = mountShell(app, { active: 'libraries', title: '自建库互查', subtitle: '班级库 · 往届库 · 纵横互查' });
  const state = getState();
  let libs = [];

  const load = async () => {
    const res = await api.get('/api/libraries');
    libs = res.items || [];
  };

  const draw = () => {
    const unit = state.pricing?.items?.find((i) => i.key === 'private')?.unitPriceCents;
    main.innerHTML = `
      <header class="page-head" style="margin-bottom:16px">
        <div>
          <div class="section-eyebrow">自建库互查 · 纵向与横向</div>
          <h1 style="margin-top:8px">把身边的论文，变成可比对的库。</h1>
          <div class="sub">与往届库、班级库或课题组库做纵向查重，也可以把多篇论文横向两两互查。仅你主动入库的文档参与比对，默认不入库。</div>
        </div>
        <div class="page-actions">
          <button class="btn btn-ghost btn-sm" id="lib-refresh">${icon('refresh')}刷新</button>
          <button class="btn btn-primary" id="lib-create">${icon('plus')}新建自建库</button>
        </div>
      </header>
      ${libs.length ? `<div class="grid grid-3">${libs.map((l) => {
        const canManage = ['owner', 'manager', 'admin'].includes(l.role);
        const canDelete = ['owner', 'admin'].includes(l.role);
        return `<section class="card lib-card">
          <div class="card-body">
            <div class="between" style="align-items:flex-start">
              <div class="row" style="gap:10px;min-width:0">
                <div class="feature-icon bg-violet" style="margin:0;width:38px;height:38px">${icon('library')}</div>
                <div style="min-width:0"><h3 class="lib-name">${esc(l.name)}</h3><div class="row-wrap" style="gap:5px;margin-top:4px">${scopeBadge(l.scope)}${roleBadge(l.role)}</div></div>
              </div>
            </div>
            <p class="lib-desc">${esc(l.description || '暂无说明')}</p>
            <div class="lib-stats">
              <div><b>${esc(l.documentCount ?? 0)}</b><span>库内文档</span></div>
              <div><b>${esc(l.memberCount ?? 0)}</b><span>成员</span></div>
              <div><b>${esc(l.checkCredits ?? 0)}</b><span>互查次数</span></div>
            </div>
            <div class="small muted">创建于 ${fmtDate(l.createdAt)} · 库版本 v${esc(l.version ?? 1)}</div>
            <div class="row-wrap mt-16">
              <a class="btn btn-primary" href="#/library/${l.id}">${icon('arrowRight')}进入自建库</a>
              ${canManage ? `<button class="btn btn-soft btn-sm" data-buy="${l.id}">${icon('creditCard')}班级套餐</button>` : ''}
              ${canDelete ? `<button class="btn btn-danger-soft btn-sm" data-del="${l.id}">${icon('trash')}删除</button>` : ''}
            </div>
          </div>
        </section>`;
      }).join('')}</div>` : emptyState('你还没有自建库', '创建班级库或往届论文库，即可进行自建库纵向查重与多篇论文横向互查；也可以先手动导入文档建立比对基线。', `<button class="btn btn-primary" id="lib-create-empty">${icon('plus')}创建第一个自建库</button>`)}

      <section class="grid grid-3 mt-24">
        <div class="feature-card"><div class="feature-icon bg-blue">${icon('layers')}</div><h3>纵向查重</h3><p>上传 1–50 篇论文，逐篇与自建库比对，命中片段高亮并与库内文档对应，适合班级论文自查。</p></div>
        <div class="feature-card"><div class="feature-icon bg-violet">${icon('users')}</div><h3>横向互查</h3><p>上传 2–50 篇论文两两比对，输出每篇最高相似度、相似文档对及命中片段，快速定位异常相似。</p></div>
        <div class="feature-card"><div class="feature-icon bg-green">${icon('creditCard')}</div><h3>按篇计费 / 班级套餐</h3><p>按篇计费 ${unit != null ? `${fmtMoney(unit)} / 篇` : '见价目表'}；库所有者可购买 ${esc(state.pricing?.classPackagePriceYuan || '150.00')} 元班级套餐，获得 ${esc(state.pricing?.classPackageCredits || 50)} 次互查额度，失败自动退回。</p></div>
      </section>

      <div class="banner banner-gray mt-24">${icon('shield')}<div><b>隐私说明：</b>检测文本仅在内存中解析并放入临时缓存，检测成功后立即清除；自建库仅保存你主动上传入库的文档全文，文档列表不返回全文内容。默认不入库，不接知网。</div></div>
      ${footerHtml()}
    `;

    const openCreate = () => openCreateModal((lib) => navigate(`/library/${lib.id}`));
    main.querySelector('#lib-create')?.addEventListener('click', openCreate);
    main.querySelector('#lib-create-empty')?.addEventListener('click', openCreate);
    main.querySelector('#lib-refresh')?.addEventListener('click', async (e) => {
      const b = e.currentTarget; b.disabled = true; b.innerHTML = '<span class="spinner"></span>刷新中…';
      try { await load(); draw(); toast('已刷新', 'success'); } catch (err) { toast(err.message || '刷新失败', 'error'); b.disabled = false; draw(); }
    });
    main.querySelectorAll('[data-buy]').forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true; const orig = b.innerHTML; b.innerHTML = '<span class="spinner"></span>';
      try {
        const res = await api.post(`/api/library/${b.dataset.buy}/package`, {});
        if (res.requiresPayment && res.orderNo) navigate(`/pay/${encodeURIComponent(res.orderNo)}`);
        else { toast('套餐已生效', 'success'); await load(); draw(); }
      } catch (err) { toast(err.message || '购买失败', 'error'); b.disabled = false; b.innerHTML = orig; }
    }));
    main.querySelectorAll('[data-del]').forEach((b) => b.addEventListener('click', async () => {
      const lib = libs.find((x) => String(x.id) === b.dataset.del);
      const ok = await confirmDialog({ title: `删除自建库「${lib?.name || ''}」？`, message: '库内所有文档、成员关系与剩余互查次数将一并删除且不可恢复。已生成的历史检测报告不受影响。', confirmText: '确认删除', danger: true });
      if (!ok) return;
      b.disabled = true;
      try { await api.del(`/api/libraries/${b.dataset.del}`); toast('自建库已删除', 'success'); await load(); draw(); }
      catch (err) { toast(err.message || '删除失败', 'error'); b.disabled = false; }
    }));
  };

  main.innerHTML = loadingBox('正在加载自建库…');
  try { await load(); draw(); }
  catch (err) {
    main.innerHTML = errorBox(err.message || '加载失败', 'libs-retry');
    main.querySelector('#libs-retry')?.addEventListener('click', () => renderLibraries(app));
  }
}