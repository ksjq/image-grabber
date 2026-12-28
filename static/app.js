const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));

const state = {
  tasks: [], images: [], runs: [], authors: [],
  selected: new Set(), view: 'dashboard', pollTimer: null,
};
// 前端访问密码状态（由 /api/auth/status 初始化）
const authState = { enabled: false, scope: 'gallery', authed: true };

async function api(url, opts = {}) {
  const r = await fetch(url, opts);
  let data;
  try { data = await r.json(); } catch { data = {}; }
  if (r.status === 401 && data.need_login) {
    authState.authed = false;
    if (authState.scope === 'gallery') {
      if (state.view === 'images') loadImages();  // 切到图片库的锁定界面
    } else {
      location.href = '/login';
    }
    throw new Error('需要访问密码');
  }
  if (!r.ok) { toast(data.error || '请求失败'); throw new Error(data.error || 'error'); }
  return data;
}
const jsonOpts = (method, body) => ({
  method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});

let toastTimer;
function toast(msg) {
  const t = $('#toast');
  t.textContent = msg; t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.remove('show'), 2200);
}

function fmtBytes(n) {
  if (!n) return '0 B';
  const u = ['B', 'KB', 'MB', 'GB'];
  let i = 0; while (n >= 1024 && i < 3) { n /= 1024; i++; }
  return n.toFixed(1) + ' ' + u[i];
}
function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}

// ---------- 导航 ----------
$$('.nav-item').forEach(btn => btn.addEventListener('click', () => switchView(btn.dataset.view)));
function switchView(v) {
  state.view = v;
  $$('.nav-item').forEach(b => b.classList.toggle('active', b.dataset.view === v));
  $$('.view').forEach(s => s.classList.toggle('hidden', s.id !== 'view-' + v));
  const titles = { dashboard:'概览', tasks:'抓取任务', images:'图片库', pixiv:'P站搜索', video:'视频截帧', runs:'执行日志' };
  $('#viewTitle').textContent = titles[v];
  loadView();
}
function loadView() {
  if (state.view === 'dashboard') loadDashboard();
  else if (state.view === 'tasks') loadTasks();
  else if (state.view === 'images') loadImages();
  // <PIXIV_BRANCH_BEGIN>
  else if (state.view === 'pixiv') loadPixivView();
  // <PIXIV_BRANCH_END>
  else if (state.view === 'video') loadVideoView();
  else if (state.view === 'runs') loadRuns();
}

// <PIXIV_JS_BEGIN>
// ---------- P站 PID 搜索（源码版独立搜索口） ----------
const pixivState = { results: [] };

async function loadPixivView() {
  try {
    const s = await api('/api/pixiv/status');
    const bits = [];
    bits.push(s.proxy ? '代理 ✓' : '代理未配置（海外站点需在 proxy.json 配置代理）');
    bits.push(s.cookie ? 'Pixiv Cookie ✓' : 'Pixiv Cookie 未填（R-18 需要）');
    $('#pixivHint').textContent = '状态：' + bits.join(' · ') +
      '。支持作品 PID / 链接（多个用空格或逗号分隔），保存到图库时按 SHA256 去重。';
  } catch (e) {}
  if (!pixivState.results.length) {
    $('#pixivResults').innerHTML = '';
    $('#pixivEmpty').classList.remove('hidden');
  }
}

async function searchPixiv() {
  const raw = ($('#pixivInput').value || '').trim();
  if (!raw) return toast('请输入 Pixiv 作品 PID 或作品链接');
  const btn = $('#pixivSearchBtn');
  btn.disabled = true; btn.textContent = '搜索中…';
  $('#pixivEmpty').classList.add('hidden');
  $('#pixivResults').innerHTML = '<div class="muted" style="padding:8px">正在查询 Pixiv…</div>';
  try {
    const d = await api('/api/pixiv/search', jsonOpts('POST', { pid: raw }));
    pixivState.results = d.results || [];
    renderPixivResults();
    const ok = pixivState.results.filter(r => r.ok).length;
    toast(`搜索完成：${ok}/${pixivState.results.length} 个作品`);
  } catch (e) {
    $('#pixivResults').innerHTML = '<div class="muted" style="padding:8px">搜索失败</div>';
  }
  btn.disabled = false; btn.textContent = '搜索';
}

function renderPixivResults() {
  const box = $('#pixivResults');
  if (!pixivState.results.length) {
    box.innerHTML = '';
    $('#pixivEmpty').classList.remove('hidden');
    return;
  }
  box.innerHTML = pixivState.results.map((r, idx) => {
    if (!r.ok) {
      return `<div class="img-card" style="cursor:default;padding:12px">
        <div style="font-weight:600;margin-bottom:6px">PID ${esc(r.pid)}</div>
        <div style="color:#c00;font-size:12px;white-space:normal">${esc(r.error || '查询失败')}</div>
      </div>`;
    }
    const i = r.info || {};
    const tags = (i.tags || []).slice(0, 6).map(t => '#' + esc(t)).join(' ');
    const pages = (i.pages || []).length || i.page_count || 1;
    const note = i.ugoira_note ? `<div class="cap-main" style="font-size:11px;color:#b45309">${esc(i.ugoira_note)}</div>` : '';
    return `<div class="img-card" style="cursor:default">
      <img src="/api/pixiv/image/${encodeURIComponent(r.pid)}/0" alt="PID ${esc(r.pid)}" loading="lazy"
           onerror="this.style.opacity=.3;this.alt='预览加载失败（检查代理/Cookie）'">
      <div class="cap" style="flex-direction:column;align-items:stretch;gap:4px;white-space:normal">
        <div class="cap-main" style="font-weight:600" title="${esc(i.title)}">${esc(i.title || ('PID ' + r.pid))}</div>
        <div class="cap-main">${esc(i.author || '未知作者')} · ${esc(i.type_name || '插画')} · ${pages} 页${i.x_restrict ? ' · R-18' : ''}</div>
        <div class="cap-main" style="font-size:11px">${tags || '无标签'}</div>
        ${note}
        <div style="display:flex;gap:6px;margin-top:4px;align-items:center">
          <button class="btn primary" style="padding:3px 10px;font-size:11px" onclick="savePixiv(${idx})">保存全部 ${pages} 页</button>
          <a class="btn ghost" style="padding:3px 10px;font-size:11px;text-decoration:none" href="${esc(i.page_url)}" target="_blank" rel="noopener">作品页</a>
        </div>
        <div class="muted" id="pixivSaveMsg${idx}" style="font-size:11px"></div>
      </div>
    </div>`;
  }).join('');
}

async function savePixiv(idx) {
  const r = pixivState.results[idx];
  if (!r || !r.ok) return;
  const pid = r.pid;
  const msg = $('#pixivSaveMsg' + idx);
  if (msg) msg.textContent = '正在下载并保存…';
  const quality = $('#pixivQuality').value || 'original';
  try {
    const d = await api('/api/pixiv/save', jsonOpts('POST', { pid, quality }));
    let t = `已保存 ${d.saved} 页`;
    if (d.skipped) t += `，跳过重复 ${d.skipped} 页`;
    if (d.failed && d.failed.length) t += `，失败 ${d.failed.length} 页`;
    if (msg) msg.textContent = t + (d.ugoira_note ? '（' + d.ugoira_note + '）' : '');
    toast(`PID ${pid}：${t}`);
  } catch (e) {
    if (msg) msg.textContent = '保存失败：' + (e.message || '');
  }
}

async function pixivAutoLogin() {
  const btn = $('#pixivLoginBtn');
  btn.disabled = true;
  try {
    const d = await api('/api/pixiv/login', jsonOpts('POST', {}));
    toast(d.msg || '已启动 Pixiv 登录，请在浏览器窗口中登录');
  } catch (e) {
    btn.disabled = false;
    return;
  }
  const timer = setInterval(async () => {
    let s;
    try { s = await api('/api/pixiv/status'); } catch (e) { return; }
    const lg = s.login || {};
    if (lg.status === 'running') {
      $('#pixivHint').textContent = '状态：' + (lg.detail || '等待在浏览器中登录 Pixiv…');
      return;
    }
    clearInterval(timer);
    btn.disabled = false;
    if (lg.status === 'done') toast('Pixiv 登录成功，Cookie 已保存');
    else if (lg.status === 'cancelled') toast('已取消：登录窗口被关闭');
    else if (lg.status === 'timeout') toast('等待超时，未检测到登录');
    else if (lg.status === 'error') toast(lg.detail || 'Pixiv 登录失败');
    loadPixivView();
  }, 2000);
  setTimeout(() => { clearInterval(timer); btn.disabled = false; }, 300000);
}

async function editPixivCookie() {
  let cur = {};
  try { cur = await api('/api/pixiv/status'); } catch (e) {}
  const v = prompt('粘贴 Pixiv Cookie（如 PHPSESSID=xxxx，留空并确定 = 清除）：', '');
  if (v === null) return;
  try {
    const d = await api('/api/pixiv/cookie', jsonOpts('POST', { cookie: v }));
    toast(v.trim() ? 'Pixiv Cookie 已保存' : 'Pixiv Cookie 已清除');
    loadPixivView();
  } catch (e) {}
}
// <PIXIV_JS_END>

// ---------- 概览 ----------
async function loadDashboard() {
  const [s, runs] = await Promise.all([api('/api/stats'), api('/api/runs')]);
  const cards = [
    ['抓取任务', s.tasks, '≡', '#5b6ef5'], ['图片总数', s.images, '▤', '#2fae72'],
    ['作者数量', s.authors, '♟', '#8b5cf6'], ['收藏图片', s.favorites, '★', '#e0a020'],
    ['执行次数', s.runs, '◷', '#ec4899'], ['占用空间', fmtBytes(s.bytes), '▦', '#0ea5e9'],
  ];
  $('#statsGrid').innerHTML = cards.map(([k,v,ic,c]) =>
    `<div class="stat"><div class="ic" style="background:${c}">${ic}</div><div class="k">${k}</div><div class="v">${v}</div></div>`
  ).join('');
  $('#recentRuns').innerHTML = runs.length
    ? runs.slice(0,6).map(r => `<div class="run-row">
        <span class="badge ${r.status}">${statusText(r.status)}</span>
        <span>任务 #${r.task_id}</span>
        <span class="muted">待选 ${r.saved}/${r.total} 张</span>
        <span class="spacer"></span><span class="muted">${esc(r.started_at)}</span></div>`).join('')
    : '<div class="muted">暂无执行记录</div>';
}
function statusText(s){ return {success:'成功',error:'失败',running:'运行中',idle:'空闲'}[s] || s; }
const COMP_LABELS = { headshot:'头像', halfbody:'半身', fullbody:'全身' };
function compLabel(c){ return c && COMP_LABELS[c] ? ` · <b class="comp-tag ${c}">${COMP_LABELS[c]}</b>` : ''; }

// ---------- 任务 ----------
async function loadTasks() {
  state.tasks = await api('/api/tasks');
  const kw = ($('#taskSearch').value || '').toLowerCase();
  const list = state.tasks.filter(t => t.name.toLowerCase().includes(kw));
  $('#taskGrid').innerHTML = list.length ? list.map(t => `
    <div class="task-card">
      <h4>${esc(t.name)}</h4>
      <div class="task-meta">
        模式：<b>${t.mode === 'author' ? '按作者' : '按关键词'}</b> &nbsp;
        内容：<b>${esc(t.query || '—')}</b>${t.mode==='keyword'&&t.match_mode&&t.match_mode!=='any'?` <span class="muted">[${t.match_mode==='all'?'全部命中':'模糊'}]</span>`:''}<br>
        站点：${esc(t.site || '不限')} &nbsp;|&nbsp; 页数：<b>${t.pages}</b> &nbsp;|&nbsp; 分辨率 ≥ <b>${t.min_width}×${t.min_height}</b><br>
        过滤：<b>${t.portrait_only ? '仅人像' : '全部图片'}</b> &nbsp;|&nbsp;
        图源：<b>${esc((() => { try { return JSON.parse(t.engines || '["bing"]').join('+'); } catch(e) { return 'bing'; } })())}</b><br>
        图片：<b>${t.image_count}</b> 张 &nbsp;|&nbsp; 执行：<b>${t.run_count}</b> 次 &nbsp;|&nbsp; 状态：
        <span class="badge ${t.progress&&t.progress.status==='paused'?'paused':t.running?'running':t.status}">${t.progress&&t.progress.status==='paused'?'已暂停':t.running?'运行中':statusText(t.status)}</span>
        ${t.running && t.progress ? progressHTML(t.progress.done, t.progress.total,
            t.progress.phase + ' · ' + (t.progress.detail||'')) : ''}
      </div>
      <div class="task-actions">
        <button class="btn primary" onclick="runTask(${t.id})" ${t.running?'disabled':''}>▶ 执行抓取</button>
        ${t.running && t.progress && t.progress.job_id ? `
          <button class="btn ${t.progress.status==='paused'?'hidden':''}" onclick="jobControl('${t.progress.job_id}','pause')" id="pause_${t.progress.job_id}">⏸ 暂停</button>
          <button class="btn ${t.progress.status==='paused'?'':'hidden'}" onclick="jobControl('${t.progress.job_id}','resume')" id="resume_${t.progress.job_id}">▶ 继续</button>
          <button class="btn danger ghost" onclick="jobControl('${t.progress.job_id}','stop')">⏹ 停止</button>
        ` : ''}
        <button class="btn" onclick="openPendingImages()">查看待选</button>
        <button class="btn" onclick="openTaskModal(${t.id})">编辑</button>
        <button class="btn danger ghost" onclick="delTask(${t.id})">删除</button>
      </div>
    </div>`).join('') : '<div class="empty">暂无任务，点击右上角「新建任务」创建。</div>';
  if (list.some(t => t.running)) schedulePoll();
}
$('#taskSearch').addEventListener('input', loadTasks);

// ---------- 待选图片（抓取后入库前筛选） ----------
let pendingImgState = { items: [], selected: new Set() };
async function openPendingImages() {
  $('#pendingImgModal').classList.remove('hidden');
  await loadPendingImages();
}
async function loadPendingImages() {
  try {
    const d = await api('/api/pending-images');
    pendingImgState.items = d.items || [];
    pendingImgState.selected.clear();
    renderPendingImages();
  } catch (e) { toast('加载待选失败'); }
}
function renderPendingImages() {
  const items = pendingImgState.items;
  $('#pendingImgStat').textContent = ` · 共 ${items.length} 张`;
  $('#pimgCommitBtn').disabled = pendingImgState.selected.size === 0;
  $('#pimgDelBtn').disabled = pendingImgState.selected.size === 0;
  if (!items.length) { $('#pendingImgGrid').innerHTML = '<div class="muted">暂无待选图片</div>'; return; }
  $('#pendingImgGrid').innerHTML = items.map((p, i) => `
    <div class="pending-item ${pendingImgState.selected.has(p.id)?'selected':''}" data-id="${p.id}">
      <img src="/media/${encodeURI(p.rel_path)}" loading="lazy" alt="">
      <div class="pi-title" title="${esc(p.title||'')}">${esc((p.title||p.author||'').slice(0,20))}</div>
      <label class="pi-sel"><input type="checkbox" ${pendingImgState.selected.has(p.id)?'checked':''}> 选中</label>
    </div>`).join('');
  $$('#pendingImgGrid .pi-sel input').forEach((cb) => cb.addEventListener('change', () => {
    const id = Number(cb.closest('.pending-item').dataset.id);
    if (cb.checked) pendingImgState.selected.add(id); else pendingImgState.selected.delete(id);
    cb.closest('.pending-item').classList.toggle('selected', cb.checked);
    $('#pimgCommitBtn').disabled = pendingImgState.selected.size === 0;
    $('#pimgDelBtn').disabled = pendingImgState.selected.size === 0;
  }));
}
$('#pimgAllBtn').addEventListener('click', () => {
  pendingImgState.items.forEach(p => pendingImgState.selected.add(p.id)); renderPendingImages();
});
$('#pimgNoneBtn').addEventListener('click', () => { pendingImgState.selected.clear(); renderPendingImages(); });
$('#pimgClearAllBtn').addEventListener('click', async () => {
  if (!confirm('清空全部待选图片？所有未入库的图片文件都会被删除，不可恢复。')) return;
  try {
    const d = await api('/api/pending-images/clear-all', {method:'POST'});
    toast(`已清空 ${d.deleted} 个文件`); await loadPendingImages();
  } catch (e) { toast('清空失败'); }
});
$('#pimgCommitBtn').addEventListener('click', async () => {
  const ids = Array.from(pendingImgState.selected);
  if (!ids.length) return;
  try {
    const d = await api('/api/pending-images/commit', jsonOpts('POST', {ids}));
    toast(`已入库 ${d.saved} 张`);
    await loadPendingImages(); loadFilters();
  } catch (e) { toast('入库失败'); }
});
$('#pimgDelBtn').addEventListener('click', async () => {
  const ids = Array.from(pendingImgState.selected);
  if (!ids.length || !confirm(`删除选中的 ${ids.length} 张待选图片？`)) return;
  try {
    await api('/api/pending-images/clear', jsonOpts('POST', {ids}));
    toast('已删除'); await loadPendingImages();
  } catch (e) { toast('删除失败'); }
});

// 任务控制：暂停/继续/停止（协作式，在安全点生效）
async function jobControl(jobId, action) {
  const labels = {pause:'暂停', resume:'继续', stop:'停止'};
  if (action === 'stop' && !confirm('确定停止当前任务？已完成的部分会保留。')) return;
  try {
    await api(`/api/job/${encodeURIComponent(jobId)}/${action}`, {method:'POST'});
    toast(`已发送${labels[action]}指令`);
    if (action === 'pause') {
      const p = document.getElementById('pause_' + jobId), r = document.getElementById('resume_' + jobId);
      if (p) p.classList.add('hidden'); if (r) r.classList.remove('hidden');
    } else if (action === 'resume') {
      const p = document.getElementById('pause_' + jobId), r = document.getElementById('resume_' + jobId);
      if (p) p.classList.remove('hidden'); if (r) r.classList.add('hidden');
    }
    loadTasks();
  } catch (e) { toast('操作失败：' + (e.message || 'error')); }
}

function openTaskModal(id = null) {
  $('#taskForm').reset();
  const t = id ? state.tasks.find(x => x.id === id) : null;
  $('#modalTitle').textContent = t ? '编辑任务' : '新建抓取任务';
  $('#f_id').value = t ? t.id : '';
  $('#f_name').value = t ? t.name : '';
  $('#f_mode').value = t ? t.mode : 'author';
  $('#f_query').value = t ? t.query : '';
  $('#f_site').value = t ? t.site : '';
  $('#f_pages').value = t ? t.pages : 2;
  $('#f_perPage').value = t ? t.per_page : 35;
  $('#f_minW').value = t ? t.min_width : 1280;
  $('#f_minH').value = t ? t.min_height : 720;
  syncResPreset(); // 根据宽高反推预设档位
  $('#f_workers').value = t ? t.workers : 4;
  $('#f_delay').value = t ? t.delay : 0.5;
  $('#f_authorDir').checked = t ? !!t.author_dir : true;
  $('#f_portrait').checked = t ? !!t.portrait_only : false;
  $('#f_matchMode').value = t ? (t.match_mode || 'any') : 'any';
  let savedEngines = ['bing','360','sogou','duitang'];
  if (t && t.engines) { try { savedEngines = JSON.parse(t.engines); } catch(e) {} }
  $$('.engine-opt').forEach(el => { el.checked = savedEngines.includes(el.value); });
  updateQueryLabel();
  $('#taskModal').classList.remove('hidden');
}
$('#f_mode').addEventListener('change', updateQueryLabel);
$('#f_matchMode').addEventListener('change', updateQueryLabel);
function updateQueryLabel() {
  const isKeyword = $('#f_mode').value === 'keyword';
  $('#f_queryLabel').textContent = isKeyword
    ? '关键词（多个用逗号或换行分隔）' : '作者名（多个用逗号或换行分隔）';
  $('#f_matchRow').style.display = isKeyword ? '' : 'none';
  const m = $('#f_matchMode').value;
  const hint = $('#f_matchHint');
  if (m === 'fuzzy') {
    hint.innerHTML = '<span class="wm-warn">⚠ 风险：模糊模式按词中的任意两字匹配，误抓率高（如「三角」会命中「三角形/三角裤」），请谨慎使用并人工复核。</span>';
  } else if (m === 'all') {
    hint.textContent = '严格：候选项必须同时包含所有关键词，可能漏图但更精准。';
  } else {
    hint.textContent = '宽松：命中任意一个关键词即保留（默认）。';
  }
}

// 分辨率预设联动：选档位 → 填宽高；手动改宽高 → 切回"自定义"
$('#f_resPreset').addEventListener('change', (e) => {
  const v = e.target.value;
  if (v === 'custom') return;
  const [w, h] = v.split('x').map(Number);
  $('#f_minW').value = w; $('#f_minH').value = h;
});
['#f_minW', '#f_minH'].forEach(sel => $(sel).addEventListener('input', () => {
  const w = +$('#f_minW').value, h = +$('#f_minH').value;
  const match = [...$('#f_resPreset').options].find(o => o.value !== 'custom' && o.value === `${w}x${h}`);
  $('#f_resPreset').value = match ? match.value : 'custom';
}));
function syncResPreset() {
  const w = +$('#f_minW').value, h = +$('#f_minH').value;
  const match = [...$('#f_resPreset').options].find(o => o.value !== 'custom' && o.value === `${w}x${h}`);
  $('#f_resPreset').value = match ? match.value : 'custom';
}
$('#newTaskBtn').addEventListener('click', () => openTaskModal());
$$('[data-close]').forEach(el => el.addEventListener('click', () => {
  el.closest('.modal').classList.add('hidden');
}));
$('#saveTaskBtn').addEventListener('click', async () => {
  const body = {
    name: $('#f_name').value.trim(),
    mode: $('#f_mode').value,
    query: $('#f_query').value.trim(),
    site: $('#f_site').value.trim(),
    pages: +$('#f_pages').value, per_page: +$('#f_perPage').value,
    min_width: +$('#f_minW').value, min_height: +$('#f_minH').value,
    workers: +$('#f_workers').value, delay: +$('#f_delay').value,
    author_dir: $('#f_authorDir').checked ? 1 : 0,
    portrait_only: $('#f_portrait').checked ? 1 : 0,
    engines: $$('.engine-opt:checked').map(el => el.value),
    match_mode: $('#f_matchMode').value,
  };
  if (!body.name || !body.query) { toast('请填写名称和作者/关键词'); return; }
  const id = $('#f_id').value;
  try {
    await api(id ? '/api/tasks/' + id : '/api/tasks', jsonOpts(id ? 'PUT' : 'POST', body));
    $('#taskModal').classList.add('hidden');
    toast(id ? '任务已更新' : '任务已创建');
    loadTasks();
  } catch {}
});
async function runTask(id) {
  try { await api(`/api/tasks/${id}/run`, {method:'POST'}); toast('已开始抓取，可在日志中查看进度'); loadTasks(); schedulePoll(); }
  catch {}
}
async function delTask(id) {
  if (!confirm('确定删除该任务？（不会删除已抓取的图片）')) return;
  await api('/api/tasks/' + id, {method:'DELETE'}); toast('已删除'); loadTasks();
}

// ---------- 图片 ----------
function showGalleryLock() {
  $('#galleryLock').classList.remove('hidden');
  $('#imagesBody').classList.add('hidden');
}
function hideGalleryLock() {
  $('#galleryLock').classList.add('hidden');
  $('#imagesBody').classList.remove('hidden');
}
async function unlockGallery() {
  const pw = $('#galleryPw').value;
  const err = $('#galleryPwErr');
  if (!pw) { err.textContent = '请输入访问密码'; return; }
  err.textContent = '';
  try {
    const r = await fetch('/api/auth/login', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: pw })
    });
    let d = {}; try { d = await r.json(); } catch (e) {}
    if (!r.ok) { err.textContent = d.error || '密码错误'; return; }
    authState.authed = true;
    $('#galleryPw').value = '';
    hideGalleryLock();
    await loadImages();
    toast('图片库已解锁');
  } catch (e) { err.textContent = '请求失败，请确认服务仍在运行'; }
}

async function loadImages() {
  if (authState.enabled && !authState.authed) {
    showGalleryLock();
    return;
  }
  hideGalleryLock();
  const params = new URLSearchParams();
  if ($('#imgSearch').value) params.set('q', $('#imgSearch').value);
  if ($('#imgAuthor').value) params.set('author', $('#imgAuthor').value);
  if ($('#imgTask').value) params.set('task_id', $('#imgTask').value);
  if ($('#imgRes').value) params.set('res', $('#imgRes').value);
  if ($('#imgSort').value) params.set('sort', $('#imgSort').value);
  if ($('#imgComp').value) params.set('composition', $('#imgComp').value);
  if ($('#imgSuspect').value) params.set('suspect', $('#imgSuspect').value);
  if ($('#imgFav').checked) params.set('favorite', '1');
  const data = await api('/api/images?' + params);
  state.images = data.items;
  state.selected.clear();
  $('#imgCount').textContent = `共 ${data.total} 张`;
  $('#bulkDeleteBtn').disabled = true;

  $('#imageGrid').innerHTML = data.items.map(im => `
    <div class="img-card">
      <img loading="lazy" src="/media/${encodeURI(im.rel_path)}" alt="${esc(im.author)}" onclick="openImage(${im.id})">
      <button class="fav ${im.favorite?'on':''}" title="收藏" onclick="toggleFav(${im.id},${im.favorite?0:1})">★</button>
      <button class="del" title="删除" onclick="delImage(${im.id})">✕</button>
      <input type="checkbox" class="img-check" data-id="${im.id}" ${state.selected.has(im.id)?'checked':''} onchange="toggleSel(${im.id},this.checked)" title="选中">
      <div class="cap"><span class="cap-main">${esc(im.author||'未分类')} · ${im.width}×${im.height}</span>${compLabel(im.composition)}${im.suspect?'<b class="suspect-tag">疑似</b>':''}</div>
    </div>`).join('');
  $('#imgEmpty').classList.toggle('hidden', data.items.length > 0);
  syncSelectUI();
}
$('#imgSearch').addEventListener('input', debounce(loadImages, 300));
$('#imgAuthor').addEventListener('change', loadImages);
$('#imgTask').addEventListener('change', loadImages);
$('#imgRes').addEventListener('change', loadImages);
$('#imgSort').addEventListener('change', loadImages);
$('#imgComp').addEventListener('change', loadImages);
$('#imgSuspect').addEventListener('change', loadImages);
$('#imgFav').addEventListener('change', loadImages);
$('#classifyBtn').addEventListener('click', async () => {
  const btn = $('#classifyBtn');
  btn.disabled = true; btn.textContent = '分析中...';
  toast('正在分析图片构图（人脸检测）...');
  try {
    const force = $('#classifyForce').checked;
    const d = await api('/api/images/classify', jsonOpts('POST', {force}));
    toast(d.updated ? `已整理 ${d.updated} 张图片构图` :
      '没有需要整理的图片（所有图已有构图标签，勾选「重算全部」可重新分析）');
    loadImages(); loadFilters();
  } catch {}
  finally { btn.disabled = false; btn.textContent = '整理构图'; }
});

async function loadFilters() {
  const [authors, tasks] = await Promise.all([api('/api/images/authors'), api('/api/tasks')]);
  $('#imgAuthor').innerHTML = '<option value="">全部作者</option>' +
    authors.map(a => `<option value="${esc(a.author)}">${esc(a.author)} (${a.c})</option>`).join('');
  $('#imgTask').innerHTML = '<option value="">全部任务</option>' +
    tasks.map(t => `<option value="${t.id}">${esc(t.name)}</option>`).join('');
}
// 根据当前选中集合，统一刷新复选框、全选框、删除按钮的状态
function syncSelectUI() {
  const total = state.images.length;
  const n = state.selected.size;
  $('#bulkDeleteBtn').disabled = n === 0;
  $('#bulkDeleteBtn').textContent = n ? `删除选中 (${n})` : '删除选中';
  const allBox = $('#selectAllBtn');
  if (allBox) {
    allBox.checked = total > 0 && n === total;
    allBox.indeterminate = n > 0 && n < total;
  }
  // 回显每张卡片的复选框（重新加载/筛选后保持选中状态）
  $$('.img-check').forEach(box => {
    const imId = Number(box.getAttribute('data-id') || 0);
    if (imId) box.checked = state.selected.has(imId);
  });
}
function toggleSel(id, on) {
  if (on) state.selected.add(id); else state.selected.delete(id);
  syncSelectUI();
}
// 全选/取消当前加载的全部图片
$('#selectAllBtn').addEventListener('change', (e) => {
  if (e.target.checked) {
    state.images.forEach(im => state.selected.add(im.id));
  } else {
    state.selected.clear();
  }
  syncSelectUI();
});
// 反选当前加载的图片
$('#invertSelBtn').addEventListener('click', () => {
  state.images.forEach(im => {
    if (state.selected.has(im.id)) state.selected.delete(im.id);
    else state.selected.add(im.id);
  });
  syncSelectUI();
});
$('#bulkDeleteBtn').addEventListener('click', async () => {
  const n = state.selected.size;
  if (!n) return;
  const allSelected = $('#selectAllBtn').checked;
  const totalShown = Number(($('#imgCount').textContent.match(/\d+/) || [0])[0]);
  // 全选且筛选结果多于已加载数时，删除覆盖筛选结果全集（view-scope）
  const deleteAllFiltered = allSelected && totalShown > state.images.length;
  const targetText = deleteAllFiltered
    ? `当前筛选下的全部 ${totalShown} 张`
    : `选中的 ${n} 张`;
  if (!confirm(`确定删除${targetText}图片？此操作不可撤销，图片文件会一并删除。`)) return;
  if (deleteAllFiltered) {
    const params = new URLSearchParams();
    if ($('#imgSearch').value) params.set('q', $('#imgSearch').value);
    if ($('#imgAuthor').value) params.set('author', $('#imgAuthor').value);
    if ($('#imgTask').value) params.set('task_id', $('#imgTask').value);
    if ($('#imgRes').value) params.set('res', $('#imgRes').value);
    if ($('#imgComp').value) params.set('composition', $('#imgComp').value);
    if ($('#imgSuspect').value) params.set('suspect', $('#imgSuspect').value);
    if ($('#imgFav').checked) params.set('favorite', '1');
    await api('/api/images/bulk-delete-filtered?' + params, jsonOpts('POST', {}));
  } else {
    await api('/api/images/bulk-delete', jsonOpts('POST', {ids:[...state.selected]}));
  }
  toast(`已批量删除 ${deleteAllFiltered ? totalShown : n} 张`); loadImages(); loadFilters();
});
$('#cleanNonPortraitBtn').addEventListener('click', async () => {
  toast('正在分析图片（人脸检测）...');
  try {
    const preview = await api('/api/images/non-portraits');
    if (!preview.count) { toast('没有发现非人像图片'); return; }
    if (!confirm(`检测到 ${preview.count} 张非人像图片（表情包/素材/动物图等），确定删除？`)) return;
    const d = await api('/api/images/non-portraits/clean', jsonOpts('POST', {confirm:true}));
    toast(`已清理 ${d.deleted} 张非人像图片`);
    loadImages(); loadFilters();
  } catch {}
});
async function toggleFav(id, val) {
  await api('/api/images/' + id, jsonOpts('PATCH', {favorite:val})); loadImages();
}
async function delImage(id) {
  if (!confirm('确定删除这张图片？')) return;
  await api('/api/images/' + id, {method:'DELETE'}); toast('已删除'); loadImages(); loadFilters();
}
function openImage(id) {
  const im = state.images.find(x => x.id === id); if (!im) return;
  $('#previewBody').innerHTML = `
    <img src="/media/${encodeURI(im.rel_path)}" alt="预览">
    <div class="preview-meta">
      <div><b>作者：</b>${esc(im.author||'未分类')} &nbsp; <b>尺寸：</b>${im.width}×${im.height} &nbsp; <b>大小：</b>${fmtBytes(im.bytes)}</div>
      <div><b>来源页：</b>${im.source_page ? `<a href="${esc(im.source_page)}" target="_blank">${esc(im.source_page)}</a>` : '—'}</div>
      <div><b>图片直链：</b>${im.image_url ? `<a href="${esc(im.image_url)}" target="_blank">${esc(im.image_url)}</a>` : '—'}</div>
    </div>`;
  $('#imgModal').classList.remove('hidden');
}

// ---------- 日志 ----------
async function loadRuns() {
  const runs = await api('/api/runs');
  $('#runsBody').innerHTML = runs.length ? runs.map(r => `
    <tr>
      <td>${r.id}</td><td>任务 #${r.task_id}</td>
      <td><span class="badge ${r.status}">${statusText(r.status)}</span></td>
      <td>${r.total}</td><td>${r.saved}</td>
      <td>${esc(r.started_at)}</td><td>${esc(r.finished_at||'—')}</td>
      <td>${esc(r.message||'—')}</td>
      <td><button class="icon-btn" onclick="delRun(${r.id})" title="删除">✕</button></td>
    </tr>`).join('') : '<tr><td colspan="9" class="muted">暂无执行日志</td></tr>';
}
async function delRun(id) { await api('/api/runs/' + id, {method:'DELETE'}); loadRuns(); }

// ---------- 轮询 ----------
function schedulePoll() {
  if (state.pollTimer) return;
  state.pollTimer = setInterval(async () => {
    const tasks = await api('/api/tasks');
    if (!tasks.some(t => t.running)) {
      clearInterval(state.pollTimer); state.pollTimer = null;
      toast('抓取任务已完成');
    }
    if (state.view === 'tasks') loadTasks();
    if (state.view === 'dashboard') loadDashboard();
    if (state.view === 'runs') loadRuns();
  }, 2500);
}

function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

$('#refreshBtn').addEventListener('click', () => { loadView(); loadFilters(); toast('已刷新'); });

// ---------- 黑名单管理 ----------
async function loadBlacklist() {
  const words = await api('/api/blacklist');
  $('#blList').innerHTML = words.length
    ? words.map(w => `<div class="bl-item"><span>${esc(w.word)}</span>
        <button class="icon-btn" onclick="delBlacklist(${w.id})" title="删除">✕</button></div>`).join('')
    : '<div class="muted">暂无自定义词。内置敏感词已默认启用。</div>';
}
async function addBlacklist() {
  const raw = $('#blInput').value.trim();
  if (!raw) return;
  const words = raw.split(/[,，]/).map(s => s.trim()).filter(Boolean);
  const d = await api('/api/blacklist', jsonOpts('POST', {words}));
  $('#blInput').value = '';
  toast(`已添加 ${d.added} 个词`);
  loadBlacklist();
}
async function delBlacklist(id) {
  await api('/api/blacklist/' + id, {method:'DELETE'});
  toast('已删除'); loadBlacklist();
}
async function rescanBlacklist() {
  toast('正在重新扫描全部图片...');
  const d = await api('/api/blacklist/rescan', jsonOpts('POST', {}));
  $('#blStat').textContent = `扫描 ${d.scanned} 张，标记疑似 ${d.suspects} 张`;
  toast('重新扫描完成'); loadImages(); loadFilters();
}
$('#blacklistBtn').addEventListener('click', () => {
  $('#blacklistModal').classList.remove('hidden'); loadBlacklist();
});
$('#blAddBtn').addEventListener('click', addBlacklist);
$('#blInput').addEventListener('keydown', e => { if (e.key === 'Enter') addBlacklist(); });
$('#blRescanBtn').addEventListener('click', rescanBlacklist);

// ---------- 视频截帧工作台 ----------
const videoState = { vid: '', meta: null, pending: [], nextId: 1, batchBusy: false, batchJob: '' };
const creatorState = { videos: [], selected: new Set(), info: null };
let dwDecision = null;  // 试运行决策：undefined=未定, null=取消, true=用去水印, false=保留水印

// 标签页切换
$$('.tab-btn').forEach(b => b.addEventListener('click', () => {
  $$('.tab-btn').forEach(x => x.classList.toggle('active', x === b));
  $$('.tab-panel').forEach(p => p.classList.toggle('hidden', p.id !== 'tab-' + b.dataset.tab));
  if (b.dataset.tab === 'cache') loadCacheList();
  if (b.dataset.tab === 'creator') loadCreatorLoginStatus();
}));
$('#creatorMode').addEventListener('change', e => {
  $('#creatorFrameOpts').classList.toggle('hidden', e.target.value !== 'frames');
});

// ---------- 通用进度条与轮询 ----------
function progressHTML(done, total, label) {
  const pct = total ? Math.min(100, Math.round(done / total * 100)) : 0;
  return `<div class="pbar-wrap"><div class="pbar-label">${esc(label||'')} <b>${done}/${total}</b></div>` +
         `<div class="pbar"><div class="pbar-fill" style="width:${pct}%"></div></div></div>`;
}
async function pollJob(jobId, onTick, timeoutMs = 21600000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const p = await api('/api/progress/' + encodeURIComponent(jobId));
    if (onTick) onTick(p);
    if (p.status === 'done' || p.status === 'stopped') return p.result || {};
    if (p.status === 'error') throw new Error(p.detail || '任务失败');
    if (p.status === 'not_found') throw new Error('进度不存在');
    await new Promise(r => setTimeout(r, 700));
  }
  throw new Error('任务超时');
}

// ---------- 去水印试运行（策略链效果确认） ----------
async function runDewatermarkPreview(imageDataUrl, sourcePage) {
  if (!imageDataUrl) return toast('没有可试运行的图片');
  dwDecision = undefined;
  toast('正在试运行去水印策略…');
  try {
    const d = await api('/api/video/preview-dewatermark',
      jsonOpts('POST', {image: imageDataUrl, source_page: sourcePage}));
    $('#dwBefore').src = d.before;
    $('#dwAfter').src = d.after;
    const ev = d.evaluation || {};
    const chain = (d.chain || []).map(c => `${c.strategy}(${c.status}${c.score!==undefined?','+c.score+'分':''})`).join(' → ');
    $('#dwPreviewInfo').innerHTML = `平台: <b>${esc(d.platform||'未知')}</b> · 匹配策略: <b>${esc(d.strategy)}</b>` +
      (chain ? `<br>尝试链: ${esc(chain)}` : '');
    $('#dwEval').innerHTML =
      `<span class="${d.passed?'pass':'fail'}">${d.passed?'✓ 效果达标':'✕ 效果不达标（建议保留水印）'}</span>` +
      ` · 评分 ${ev.score||0} · 水印区改动 ${ev.region_change||0}% · 主体改动 ${ev.center_change||0}%` +
      `<br><span class="muted">${esc(d.reason||'')}。请对比左右两图，选择合适的方案继续。</span>`;
    $('#dwApplyBtn').disabled = !d.dewatermarked;
    $('#dwPreviewModal').classList.remove('hidden');
  } catch (e) {}
}
$('#dwCancelBtn').addEventListener('click', () => {
  dwDecision = null; $('#dwPreviewModal').classList.add('hidden');
});
$('#dwKeepBtn').addEventListener('click', () => {
  dwDecision = false; $('#dwPreviewModal').classList.add('hidden');
  toast('将以「保留水印」方案继续');
});
$('#dwApplyBtn').addEventListener('click', () => {
  dwDecision = true; $('#dwPreviewModal').classList.add('hidden');
  toast('将以「去水印」方案继续');
});
// 等待用户在试运行弹窗做决定
function waitDwDecision() {
  return new Promise(resolve => {
    const timer = setInterval(() => {
      if (dwDecision !== undefined) { clearInterval(timer); resolve(dwDecision); }
    }, 150);
  });
}

// ---------- 高消耗视频解析风险提示（只提示，由用户自己判断是否继续） ----------
function showVideoRisk(risk) {
  return new Promise(resolve => {
    const modal = $('#videoRiskModal');
    if (!modal) return resolve(false);
    const high = risk.level === 'high';
    $('#riskLevel').textContent = high ? '高消耗' : '较高消耗';
    $('#riskLevel').className = 'risk-level ' + (high ? 'high' : 'medium');
    $('#riskName').textContent = risk.title || '';
    $('#riskName').style.display = risk.title ? '' : 'none';
    let facts = Array.isArray(risk.facts) ? risk.facts.slice() : [];
    if (!facts.length) {
      if (risk.size_mb) facts.push(`体积 <b>${esc(risk.size_mb)} MB</b>`);
      if (risk.duration_sec) facts.push(`时长 <b>${fmtTime(risk.duration_sec)}</b>`);
      if (risk.quality) facts.push(`画质 <b>${esc(risk.quality)}</b>`);
      if (risk.memory_mb) facts.push(`预计内存 <b>约 ${Math.round(risk.memory_mb)} MB</b>`);
      if (risk.ram_gb) facts.push(`本机内存 <b>约 ${risk.ram_gb} GB</b>`);
      if (risk.limit_mb) facts.push(`当前上限 <b>${risk.limit_mb} MB</b>`);
    }
    $('#riskFacts').innerHTML = facts.map(f => `<span>${f}</span>`).join('');
    $('#riskReasons').innerHTML = (risk.reasons || []).map(r => `<li>${esc(r)}</li>`).join('');
    $('#riskNote').textContent = risk.advice ||
      '解析期间会占用较多内存、磁盘缓存与时间，并可能更容易触发平台限流；是否继续由你判断。';
    const finish = (val) => {
      modal.classList.add('hidden');
      $('#riskOkBtn').onclick = null; $('#riskCancelBtn').onclick = null;
      resolve(val);
    };
    $('#riskOkBtn').onclick = () => finish(true);
    $('#riskCancelBtn').onclick = () => finish(false);
    modal.querySelectorAll('[data-close]').forEach(el => { el.onclick = () => finish(false); });
    modal.classList.remove('hidden');
  });
}

// 解析前预检：普通视频直接放行；高消耗视频弹窗，用户点「继续解析」才返回 true
async function confirmVideoRisk(source, quality) {
  let pre;
  try {
    pre = await api('/api/video/precheck', jsonOpts('POST', {source, quality}));
  } catch (e) {
    return true;  // 预检失败不阻断，正式加载会给出具体错误
  }
  if (pre.over_limit) { alert(pre.over_limit); return false; }
  if (pre.risk) {
    const ok = await showVideoRisk(pre.risk);
    if (!ok) toast('已取消解析');
    return ok;
  }
  return true;
}

// 批量截帧前的高消耗视频选择：返回 {action:'cancel'} 或 {action:'proceed', policy:'all'|'selected'|'none', bvids:[]}
function showBatchRisk(hcVideos, totalDur, count, maxDur) {
  return new Promise(resolve => {
    const modal = $('#batchRiskModal');
    if (!modal) return resolve({ action: 'cancel' });
    const hcCount = hcVideos.length;
    const high = hcCount >= 3 || maxDur >= 1200;
    $('#brLevel').textContent = hcCount ? (high ? '含多个高消耗' : '含高消耗') : '时长较长';
    $('#brLevel').className = 'risk-level ' + (high ? 'high' : 'medium');
    const facts = [
      `视频数 <b>${count} 个</b>`,
      `累计时长 <b>约 ${Math.round(totalDur / 60)} 分钟</b>`,
      `最长 <b>${fmtTime(maxDur)}</b>`,
    ];
    if (hcCount) facts.push(`高消耗(≥10分钟) <b>${hcCount} 个</b>`);
    $('#brFacts').innerHTML = facts.map(f => `<span>${f}</span>`).join('');
    if (hcCount) {
      $('#brHcBox').style.display = '';
      $('#brList').innerHTML = hcVideos.map(v => `
        <label class="br-row">
          <input type="checkbox" class="br-cb" data-bv="${esc(v.bvid)}" checked>
          <span class="br-title">${esc(v.title || v.bvid)}</span>
          <span class="br-dur">${fmtTime(Number(v.duration) || 0)}</span>
        </label>`).join('');
      const cbs = () => $$('#brList .br-cb');
      const upd = () => {
        const n = cbs().filter(c => c.checked).length;
        $('#brSelectedInfo').textContent = `已勾选 ${n}/${hcCount} 个`;
        $('#brSelectedBtn').disabled = n === 0;
      };
      $('#brCheckAll').onclick = () => { cbs().forEach(c => { c.checked = true; }); upd(); };
      $('#brCheckNone').onclick = () => { cbs().forEach(c => { c.checked = false; }); upd(); };
      cbs().forEach(c => { c.onchange = upd; });
      upd();
      $('#brNoneBtn').style.display = '';
      $('#brSelectedBtn').style.display = '';
      $('#brAllBtn').textContent = '全部下载（含高消耗）';
    } else {
      $('#brHcBox').style.display = 'none';
      $('#brNoneBtn').style.display = 'none';
      $('#brSelectedBtn').style.display = 'none';
      $('#brAllBtn').textContent = '继续批量截帧';
    }
    const reasons = [];
    if (hcCount) reasons.push(`${hcCount} 个视频时长 ≥ 10 分钟（最长 ${fmtTime(maxDur)}），解析时更占内存与时间，下载也更费流量`);
    if (totalDur >= 1800) reasons.push(`累计时长约 ${Math.round(totalDur / 60)} 分钟，批量下载与截帧需要较长时间，请保持网络稳定`);
    reasons.push('未勾选/不下载的高消耗视频会被直接跳过（计入「已跳过」，不算失败），短视频照常处理；个别视频失败也不会终止整批');
    reasons.push('单个视频体积 ≥200MB 时解析会整体读入内存（约占用同等内存）；批量连续下载更容易触发平台限流，可降低画质或分批勾选');
    $('#brReasons').innerHTML = reasons.map(r => `<li>${esc(r)}</li>`).join('');
    $('#brNote').textContent = '是否下载高消耗视频、下载哪些，由你在这里决定；开始后本次批量将按你的选择执行，不再逐条询问。';
    const finish = (res) => {
      modal.classList.add('hidden');
      ['#brCancelBtn', '#brNoneBtn', '#brSelectedBtn', '#brAllBtn'].forEach(s => { $(s).onclick = null; });
      resolve(res);
    };
    $('#brCancelBtn').onclick = () => finish({ action: 'cancel' });
    $('#brNoneBtn').onclick = () => finish({ action: 'proceed', policy: 'none', bvids: [] });
    $('#brSelectedBtn').onclick = () => finish({ action: 'proceed', policy: 'selected',
      bvids: $$('#brList .br-cb').filter(c => c.checked).map(c => c.dataset.bv) });
    $('#brAllBtn').onclick = () => finish({ action: 'proceed', policy: 'all', bvids: [] });
    modal.querySelectorAll('[data-close]').forEach(el => { el.onclick = () => finish({ action: 'cancel' }); });
    modal.classList.remove('hidden');
  });
}

// ---------- 博主批量 ----------
function setCreatorBusy(text) {
  const box = $('#creatorBusy');
  if (!box) return;
  if (text) {
    $('#creatorBusyText').textContent = text;
    box.classList.remove('hidden');
  } else {
    box.classList.add('hidden');
  }
}

async function loadCreatorLoginStatus() {
  try {
    const s = await api('/api/credentials/status');
    $('#creatorLoginStatus').innerHTML =
      `<span class="ls-chip ${s.bilibili?'on':''}">B站 ${s.bilibili?'✓已登录':'○匿名可用'}</span>` +
      `<span class="ls-chip ${s.douyin?'on':''}">抖音 ${s.douyin?'✓已登录':'✗未登录'}</span>` +
      `<span class="ls-chip ${s.kuaishou?'on':''}">快手 ${s.kuaishou?'✓已登录':'✗未登录'}</span>`;
    const set = (id, on) => { const el = $(id); if (el) el.textContent = on ? '✓ 已登录' : '✗ 未登录'; };
    set('#credStateBili', s.bilibili); set('#credStateDouyin', s.douyin); set('#credStateKuaishou', s.kuaishou);
  } catch (e) {}
}

// ---------- 登录风控提示（只提示，不改浏览器网络行为） ----------
let loginTipShown = false;
async function checkLoginTips() {
  if (loginTipShown) return;
  try {
    const d = await api('/api/browser/status');
    const hints = d.login_hints || [];
    const box = $('#credLoginTip');
    if (!box || !hints.length) return;
    box.innerHTML = '⚠ ' + hints.map(h => `<div>· ${h}</div>`).join('');
    box.style.display = '';
    loginTipShown = true;
  } catch (e) { /* 静默 */ }
}

// 凭证管理
async function credLogin(platform) {
  try {
    const d = await api('/api/credentials/login/' + platform, {method:'POST'});
    $('#credLoginMsg').textContent = d.msg || d.reason || '';
    toast(d.msg || d.reason || '已启动登录');
    if (d.ok) {
      // 轮询登录状态
      let n = 0;
      const timer = setInterval(async () => {
        try {
          const s = await api('/api/credentials/status');
          const st = s[platform + '_login'];
          if (st && st.status !== 'running') {
            clearInterval(timer);
            $('#credLoginMsg').textContent = st.detail || '';
            loadCreatorLoginStatus();
          }
        } catch (e) {}
        if (++n > 120) clearInterval(timer); // 最多轮询 6 分钟
      }, 3000);
    }
  } catch (e) { toast('启动登录失败'); }
}
async function credSet(platform, cookie) {
  if (!cookie) return toast('请先填入 Cookie');
  try {
    const d = await api('/api/credentials/set', jsonOpts('POST', {platform, cookie}));
    toast(d.msg || d.reason || '完成');
    $('#credLoginMsg').textContent = d.msg || d.reason || '';
    loadCreatorLoginStatus();
  } catch (e) { toast('填入失败'); }
}
async function credClear(platform) {
  if (!confirm('确定清除该平台的登录凭证？')) return;
  try {
    const d = await api('/api/credentials/clear', jsonOpts('POST', {platform}));
    toast(d.msg || d.reason || '完成');
    $('#credLoginMsg').textContent = d.msg || d.reason || '';
    loadCreatorLoginStatus();
  } catch (e) { toast('清除失败'); }
}
$('#credRefreshBtn').addEventListener('click', loadCreatorLoginStatus);
$('#credPanelToggleBtn').addEventListener('click', () => {
  const b = $('#credBody'); b.classList.toggle('hidden');
  if (!b.classList.contains('hidden')) checkLoginTips();
  $('#credPanelToggleBtn').textContent = b.classList.contains('hidden') ? '管理 ▾' : '收起 ▴';
});
$('#credLoginBili').addEventListener('click', () => credLogin('bilibili'));
$('#credLoginDouyin').addEventListener('click', () => credLogin('douyin'));
$('#credLoginKuaishou').addEventListener('click', () => credLogin('kuaishou'));
$('#credSetBili').addEventListener('click', () => credSet('bilibili', $('#credCookieBili').value.trim()));
$('#credClearBili').addEventListener('click', () => credClear('bilibili'));
$('#credClearDouyin').addEventListener('click', () => credClear('douyin'));
$('#credClearKuaishou').addEventListener('click', () => credClear('kuaishou'));

async function verifyCreator() {
  const raw = $('#creatorUid').value.trim();
  if (!raw) return toast('请输入博主 UID');
  setCreatorBusy('正在查询作者…（抖音/快手会打开浏览器，如需验证码请在浏览器中完成）');
  let info = null;
  // B站接口有随机风控，前端重试最多3次
  for (let attempt = 0; attempt < 3 && !info; attempt++) {
    try {
      info = await api('/api/creator/info', jsonOpts('POST',
        {uid: raw, platform: $('#creatorPlatform').value}));
    } catch (e) {
      if (attempt < 2) { toast('查询被风控，正在重试…'); await new Promise(r => setTimeout(r, 1200)); }
    }
  }
  if (!info) { setCreatorBusy(''); return; }
  try {
    creatorState.info = info;
    $('#verifyFace').src = info.face
      ? '/api/creator/cover?url=' + encodeURIComponent(info.face) + '&bvid=face_' + info.uid
      : '';
    const platName = {bilibili:'B站', douyin:'抖音', kuaishou:'快手'}[info.platform] || 'B站';
    $('#verifyName').textContent = info.name || '（无昵称）';
    const idText = info.resolved_id ? `抖音号 ${info.resolved_id}` :
      `${platName} · ${String(info.uid).slice(0,32)}`;
    $('#verifyMeta').textContent = idText +
      (info.fans ? ` · 粉丝 ${Number(info.fans).toLocaleString()}` : '') +
      (info.level ? ` · Lv${info.level}` : '');
    $('#verifySign').textContent = info.need_login || info.hint
      ? `⚠ ${info.hint || '请先登录该平台'}`
      : (info.sign || '');
    // 自动检测到的作品总数 + 抓取数量输入框（留空 = 全部）
    const total = Number(info.video_count) || 0;
    $('#creatorTotal').textContent = total > 0 ? `作品约 ${total} 个` : '';
    $('#creatorMax').placeholder = total > 0 ? `全部(${total})` : '全部';
    $('#creatorVerifyCard').classList.remove('hidden');
    $('#creatorLoadBtn').classList.remove('hidden');
    $('#creatorStat').textContent = '';
    toast('已查到作者，请核对后点「确认并抓封面」');
  } catch (e) {
    $('#creatorVerifyCard').classList.add('hidden');
    $('#creatorLoadBtn').classList.add('hidden');
  } finally {
    setCreatorBusy('');
  }
}
async function loadCreatorVideos() {
  if (!creatorState.info) return toast('请先点「查作者」核对身份');
  const uid = creatorState.info.uid;
  const plat = $('#creatorPlatform').value;
  const maxRaw = ($('#creatorMax').value || '').trim();
  const maxVal = maxRaw ? Math.max(1, parseInt(maxRaw, 10) || 0) : 0;
  $('#creatorLoadBtn').disabled = true;
  setCreatorBusy('正在启动抓取…（不下载视频，抖音/快手会打开浏览器）');
  try {
    const started = await api('/api/creator/videos', jsonOpts('POST',
      {uid, platform: plat, max: maxVal}));
    if (!started.job_id) throw new Error(started.error || '启动抓取失败');
    // 后台分批抓取，轮询进度（每批暂停时也会显示在忙碌提示里）
    const d = await pollJob(started.job_id, (p) => {
      if (p.status === 'running') {
        setCreatorBusy(`${p.phase || '抓取中'} · ${p.detail || ''}`);
      }
    });
    creatorState.videos = d.videos || [];
    creatorState.selected.clear();
    const platName = {bilibili:'B站', douyin:'抖音', kuaishou:'快手'}[d.platform] || 'B站';
    $('#creatorStat').textContent = `${platName} · ${d.uid} · ${d.count} 个视频` +
      (maxVal ? `（本次上限 ${maxVal}）` : '（全部）');
    $('#creatorWallPanel').style.display = 'block';
    renderCreatorWall();
    toast(`抓到 ${d.count} 个视频封面，点封面可进入自由截帧`);
  } catch (e) {
    toast('抓取失败：' + (e.message || e));
  }
  setCreatorBusy('');
  $('#creatorLoadBtn').disabled = false;
}
// 点封面图 → 跳到单视频工作台并加载该 BV
async function openCreatorVideo(bvid) {
  const v = creatorState.videos.find(x => x.bvid === bvid);
  // 切到单视频 tab
  $$('.tab-btn').forEach(x => x.classList.toggle('active', x.dataset.tab === 'single'));
  $$('.tab-panel').forEach(p => p.classList.toggle('hidden', p.id !== 'tab-single'));
  const source = (v && (v.bvid || '').startsWith('BV')) ? bvid
    : ((v && (v.url || v.source_page)) || bvid);
  $('#videoSource').value = source;
  toast(`正在加载 ${v ? v.title : bvid} …`);
  try {
    const quality = $('#videoQuality').value;
    if (!(await confirmVideoRisk(source, quality))) return;
    const meta = await api('/api/video/load', jsonOpts('POST',
      {source, quality, confirmed: true}));
    openVideo(meta);
  } catch (e) {}
}
function renderCreatorWall() {
  $('#creatorCount').textContent = `(${creatorState.videos.length})`;
  $('#creatorRunBtn').disabled = creatorState.selected.size === 0;
  $('#creatorPreviewBtn').disabled = creatorState.selected.size === 0;
  if (!creatorState.videos.length) {
    $('#creatorGrid').innerHTML = '<div class="muted">该博主暂无视频动态</div>';
    return;
  }
  $('#creatorGrid').innerHTML = creatorState.videos.map((v, i) => `
    <div class="creator-card ${creatorState.selected.has(v.bvid)?'selected':''}" data-i="${i}">
      <div class="cc-cover" data-bv="${esc(v.bvid)}" title="点击进入自由截帧">
        <img src="/api/creator/cover?bvid=${encodeURIComponent(v.bvid)}&url=${encodeURIComponent(v.cover)}" loading="lazy" alt="">
        <span class="cc-play">▷ 截帧</span>
      </div>
      <div class="cc-body">
        <label class="cc-sel"><input type="checkbox" data-i="${i}" ${creatorState.selected.has(v.bvid)?'checked':''}> 选</label>
        <div class="cc-title" title="${esc(v.title)}">${esc(v.title)}</div>
        <div class="cc-meta"><span>${fmtTime(v.duration)}</span><span>${esc(v.bvid).slice(0,10)}</span></div>
      </div>
    </div>`).join('');
  // 点封面图 → 进入该视频自由截帧
  $$('.cc-cover').forEach(el => el.addEventListener('click', () => openCreatorVideo(el.dataset.bv)));
  // 勾选框 → 选中
  $$('.creator-card .cc-sel input').forEach(cb => cb.addEventListener('change', () => {
    const i = Number(cb.dataset.i), bv = creatorState.videos[i].bvid;
    if (cb.checked) creatorState.selected.add(bv);
    else creatorState.selected.delete(bv);
    cb.closest('.creator-card').classList.toggle('selected', cb.checked);
    $('#creatorRunBtn').disabled = creatorState.selected.size === 0;
  $('#creatorPreviewBtn').disabled = creatorState.selected.size === 0;
  }));
}
$('#creatorPlatform').addEventListener('change', () => {
  // 换站点时清空旧的作者确认状态，避免拿A站的info去抓B站
  creatorState.info = null;
  $('#creatorVerifyCard').classList.add('hidden');
  $('#creatorLoadBtn').classList.add('hidden');
  $('#creatorWallPanel').style.display = 'none';
  $('#creatorStat').textContent = '';
});
$('#creatorVerifyBtn').addEventListener('click', verifyCreator);
$('#creatorUid').addEventListener('keydown', e => { if (e.key === 'Enter') verifyCreator(); });
$('#creatorLoadBtn').addEventListener('click', loadCreatorVideos);
$('#creatorPreviewBtn').addEventListener('click', async () => {
  const first = creatorState.videos.find(v => creatorState.selected.has(v.bvid));
  if (!first) return toast('请先勾选至少一个视频');
  toast('正在加载首个视频…');
  try {
    const quality = $('#creatorQuality').value;
    if (!(await confirmVideoRisk(first.bvid, quality))) return;
    const meta = await api('/api/video/load', jsonOpts('POST',
      {source: first.bvid, quality, confirmed: true}));
    const fr = await api('/api/video/frame', jsonOpts('POST', {vid: meta.vid, t: 1.0}));
    await runDewatermarkPreview(fr.image, `https://www.bilibili.com/video/${first.bvid}`);
  } catch (e) {}
});
$('#creatorAllBtn').addEventListener('click', () => {
  creatorState.videos.forEach(v => creatorState.selected.add(v.bvid));
  renderCreatorWall();
});
$('#creatorNoneBtn').addEventListener('click', () => { creatorState.selected.clear(); renderCreatorWall(); });
$('#creatorRunBtn').addEventListener('click', async () => {
  const bvids = Array.from(creatorState.selected);
  const mode = $('#creatorMode').value;
  if (!bvids.length) return;
  const body = {mode, bvids, videos: creatorState.videos.filter(v => creatorState.selected.has(v.bvid)),
                dewatermark: $('#creatorDewatermark').checked,
                cleanup_cache: $('#creatorCleanup').checked,
                batch_size: Math.max(1, parseInt($('#creatorBatchSize').value) || 10),
                batch_pause: Math.max(0, parseFloat($('#creatorBatchPause').value) || 0)};
  if (mode === 'frames') {
    body.quality = $('#creatorQuality').value;
    body.frame_mode = 'count';
    body.frame_arg = parseInt($('#creatorFrameN').value) || 8;
    // 抓取前风控：先识别高消耗视频（时长 ≥10 分钟），由用户选择 全部下载 / 勾选部分 / 不下载
    const durs = body.videos.map(v => Number(v.duration) || 0);
    const hcVideos = body.videos.filter(v => (Number(v.duration) || 0) >= 600);
    const totalDur = durs.reduce((a, b) => a + b, 0);
    const maxDur = durs.length ? Math.max(...durs) : 0;
    let hcAsked = false;
    if (hcVideos.length > 0 || totalDur >= 1800) {
      hcAsked = true;
      const choice = await showBatchRisk(hcVideos, totalDur, body.videos.length, maxDur);
      if (!choice || choice.action !== 'proceed') { toast('已取消批量任务'); return; }
      body.high_cost_policy = choice.policy;           // all=全部下载 / selected=仅勾选 / none=不下载
      if (choice.policy === 'selected') body.high_cost_bvids = choice.bvids;
      body.allow_high_cost = choice.policy === 'all';  // 兼容旧字段
    } else {
      body.high_cost_policy = 'all';
    }
    // 批量前先试运行 1 张，让用户确认去水印效果（优先用短视频，避免为试运行先下载长视频）
    if (body.dewatermark) {
      try {
        const firstVid = body.videos.find(v => (Number(v.duration) || 0) < 600) || body.videos[0];
        if (!(await confirmVideoRisk(firstVid.bvid, body.quality))) {
          toast('已取消批量任务'); return;
        }
        const firstFrame = await api('/api/video/frame', jsonOpts('POST',
          {vid: (await api('/api/video/load', jsonOpts('POST',
            {source: firstVid.bvid, quality: body.quality, confirmed: true}))).vid, t: 1.0}));
        await runDewatermarkPreview(firstFrame.image, `https://www.bilibili.com/video/${firstVid.bvid}`);
        const decision = await waitDwDecision();
        if (decision === null) { toast('已取消批量任务'); $('#creatorRunBtn').disabled = false; return; }
        body.dewatermark = decision;  // true=去水印继续, false=保留水印继续
      } catch (e) {
        toast('试运行失败，按原设置继续');
      }
    }
    if (!hcAsked && !confirm(`将对 ${bvids.length} 个视频各截取 ${body.frame_arg} 帧并入库${body.dewatermark?'（去水印）':'（保留水印）'}（每批 ${body.batch_size} 个，暂停 ${body.batch_pause} 秒），继续？`)) return;
  }
  const btn = $('#creatorRunBtn');
  btn.disabled = true;
  $('#creatorResult').classList.remove('hidden');
  $('#creatorResult').innerHTML = progressHTML(0, bvids.length, '正在启动…');
  toast(`正在处理 ${bvids.length} 个视频…`);
  try {
    const started = await api('/api/creator/batch-capture', jsonOpts('POST', body));
    const jid = started.job_id;
    const d = await pollJob(jid, (p) => {
      $('#creatorResult').innerHTML = progressHTML(p.done, p.total, `${p.phase} · ${p.detail}`) +
        `<div class="task-actions" style="margin-top:8px">
           <button class="btn" onclick="jobControl('${jid}','pause')">⏸ 暂停</button>
           <button class="btn" onclick="jobControl('${jid}','stop')">⏹ 停止</button>
         </div>`;
    });
    const skipped = d.results.filter(r => r.skipped);
    const fails = d.results.filter(r => !r.ok && !r.skipped);
    const okList = d.results.filter(r => r.ok);
    $('#creatorResult').innerHTML =
      `<b>${d.stopped ? '批量已停止' : '批量完成'}</b>：成功 ${d.success}/${d.total}` +
      (skipped.length ? ` · 按选择跳过 ${skipped.length} 个高消耗` : '') +
      (okList.length ? '<br><span class="muted">成功：' + okList.slice(0,8).map(r =>
        `${esc(r.bvid)}${r.saved ? '(' + r.saved + '帧)' : ''}`).join('、') +
        (okList.length > 8 ? ` 等${okList.length}个` : '') + '</span>' : '') +
      (skipped.length ? '<br><span class="muted">已跳过（高消耗，按你的选择未下载）：' +
        skipped.slice(0,8).map(r => `${esc(r.title || r.bvid)}${r.duration ? '(' + fmtTime(r.duration) + ')' : ''}`).join('、') +
        (skipped.length > 8 ? ` 等${skipped.length}个` : '') + '</span>' : '') +
      (fails.length ? `<br><span style="color:#c00">失败 ${fails.length} 个：</span>` +
        fails.slice(0,5).map(f => `${f.bvid}(${esc(f.reason||'')})`).join('、') : '');
    toast(`批量完成：成功 ${d.success}/${d.total}` +
      (skipped.length ? `，跳过 ${skipped.length} 个高消耗` : '') +
      (d.cleaned ? `，已清理 ${d.cleaned} 个视频缓存` : ''));
    if (mode === 'frames') loadCacheList();
  } catch (e) {
    $('#creatorResult').innerHTML = '批量执行失败：' + esc(e.message || 'error');
  }
  btn.disabled = false;
});

// ---------- 缓存管理 ----------
async function loadCacheList() {
  try {
    const list = await api('/api/video/list');
    $('#cacheCount').textContent = `(${list.length})`;
    $('#cacheSize').textContent = list.length ? '共 ' + fmtBytes(list.reduce((s,v) => s + (v.size||0), 0)) : '';
    $('#cacheClearBtn').disabled = list.length === 0;
    if (!list.length) { $('#cacheList').innerHTML = '<div class="muted">暂无缓存视频</div>'; return; }
    $('#cacheList').innerHTML = list.map(v => `
      <div class="cache-row">
        <div class="cr-info"><div class="cr-title">${esc(v.title||v.vid)}</div>
        <div class="cr-sub">${fmtBytes(v.size)} · ${esc(v.quality||'')} · ${v.width}×${v.height} · ${fmtTime(v.duration)} · ${esc(v.vid)}</div></div>
        <button class="btn ghost" data-vid="${v.vid}">删除</button>
      </div>`).join('');
    $$('#cacheList .cache-row button').forEach(b => b.addEventListener('click', async () => {
      await api('/api/video/' + b.dataset.vid, {method:'DELETE'});
      toast('已删除缓存'); loadCacheList(); loadVideoView();
    }));
  } catch (e) {}
}
$('#cacheRefreshBtn').addEventListener('click', loadCacheList);
$('#cacheClearBtn').addEventListener('click', async () => {
  const list = await api('/api/video/list');
  if (!list.length || !confirm(`确认清空全部 ${list.length} 个视频缓存？已入库图片不受影响。`)) return;
  const btn = $('#cacheClearBtn');
  const box = $('#cacheProgress');
  btn.disabled = true;
  box.classList.remove('hidden');
  box.innerHTML = progressHTML(0, list.length, '正在启动清空缓存…');
  try {
    const started = await api('/api/video/cache/clear', jsonOpts('POST', {}));
    const jid = started.job_id;
    const d = await pollJob(jid, (p) => {
      box.innerHTML = progressHTML(p.done || 0, p.total || list.length,
        `${p.phase || '清空缓存'} · ${p.detail || ''}`);
    });
    const r = d || {};
    const failN = (r.failed && r.failed.length) || 0;
    if (r.blocked) {
      box.innerHTML = progressHTML(r.total || 0, r.total || 0,
        `已中断 · 已删除 ${r.deleted || 0} 个，剩余 ${r.remaining || 0} 个未删（当前运行环境的安全策略限制了批量删除，请在终端/双击启动脚本自行启动服务后再点「清空缓存」）`);
      toast(`已删除 ${r.deleted || 0} 个，剩余 ${r.remaining || 0} 个被环境安全策略拦截`);
    } else {
      box.innerHTML = progressHTML(r.total || 0, r.total || 0,
        `完成 · 已删除 ${r.deleted || 0} 个缓存文件` + (failN ? `，${failN} 个失败（可能被占用）` : ''));
      toast(`缓存已清空：删除 ${r.deleted || 0} 个文件` + (failN ? `，${failN} 个失败` : ''));
    }
    setTimeout(() => box.classList.add('hidden'), 6000);
  } catch (e) {
    box.innerHTML = `<div class="muted" style="color:#c00">清空失败：${esc(e.message || 'error')}</div>`;
  }
  btn.disabled = false;
  loadCacheList();
  loadVideoView();
});

function fmtTime(s) {
  s = Math.max(0, Number(s) || 0);
  const m = Math.floor(s / 60), ss = Math.floor(s % 60);
  return String(m).padStart(2,'0') + ':' + String(ss).padStart(2,'0');
}
async function loadVideoView() {
  try {
    const list = await api('/api/video/list');
    const sel = $('#videoSaved');
    sel.innerHTML = '<option value="">已缓存的视频…</option>' +
      list.map(v => `<option value="${v.vid}">${esc(v.title||v.vid)} · ${fmtTime(v.duration)}</option>`).join('');
    if (videoState.vid && list.some(v => v.vid === videoState.vid)) sel.value = videoState.vid;
  } catch (e) {}
}
function openVideo(meta) {
  videoState.vid = meta.vid; videoState.meta = meta; videoState.pending = [];
  $('#videoWorkbench').style.display = 'grid';
  const v = $('#videoPlayer');
  v.src = `/api/video/stream/${meta.vid}`;
  v.load();
  $('#videoMeta').innerHTML = `<b>${esc(meta.title||'视频')}</b> · ${esc(meta.author||'')} · ${meta.width}×${meta.height} · ${fmtTime(meta.duration)} · ${fmtBytes(meta.size)} · 画质:${esc(meta.quality||'—')}<br>拖动进度条选位置，点「截取当前帧」；或用定帧批量生成。`;
  $('#videoTime').textContent = `00:00 / ${fmtTime(meta.duration)}`;
  renderPending();
  toast('视频已加载');
}
$('#videoLoadBtn').addEventListener('click', async () => {
  const src = $('#videoSource').value.trim();
  if (!src) return toast('请输入 BV 号或视频路径');
  const btn = $('#videoLoadBtn');
  btn.disabled = true;
  const quality = $('#videoQuality').value;
  $('#videoLoadProgress').classList.remove('hidden');
  $('#videoLoadProgress').innerHTML = progressHTML(0, 4, '正在预检视频信息（不下载）…');
  // 高消耗视频先给风险提示，由用户决定是否继续
  const proceed = await confirmVideoRisk(src, quality);
  if (!proceed) {
    btn.disabled = false;
    $('#videoLoadProgress').classList.add('hidden');
    return;
  }
  $('#videoLoadProgress').innerHTML = progressHTML(0, 4, '正在启动加载…');
  try {
    const started = await api('/api/video/load-async', jsonOpts('POST', {source: src, quality, confirmed: true}));
    const meta = await pollJob(started.job_id, (p) => {
      $('#videoLoadProgress').innerHTML = progressHTML(p.done, p.total || 4,
        `${p.phase || ''} · ${p.detail || ''}`);
    });
    openVideo(meta); loadVideoView();
    $('#videoLoadProgress').classList.add('hidden');
    toast('视频加载完成');
  } catch (e) {
    $('#videoLoadProgress').innerHTML = `<div class="hint" style="color:#c00">加载失败：${esc(e.message || 'error')}</div>`;
  }
  btn.disabled = false;
});
$('#videoSaved').addEventListener('change', async (e) => {
  const vid = e.target.value;
  if (!vid) return;
  try {
    const list = await api('/api/video/list');
    const meta = list.find(v => v.vid === vid);
    if (meta) openVideo(meta);
  } catch (e) {}
});
$('#videoDelBtn').addEventListener('click', async () => {
  if (!videoState.vid) return toast('没有加载的视频');
  if (!confirm('删除这个视频的缓存？（已入库的图片不受影响）')) return;
  await api('/api/video/' + videoState.vid, {method:'DELETE'});
  $('#videoPlayer').removeAttribute('src'); $('#videoPlayer').load();
  $('#videoWorkbench').style.display = 'none';
  videoState.vid = ''; videoState.meta = null; videoState.pending = [];
  loadVideoView(); toast('缓存已删除');
});

// 播放器控制
const vp = () => $('#videoPlayer');
$('#videoPlayBtn').addEventListener('click', () => {
  const v = vp();
  if (v.paused) { v.play(); $('#videoPlayBtn').textContent = '⏸ 暂停'; }
  else { v.pause(); $('#videoPlayBtn').textContent = '▶ 播放'; }
});
$('#videoBackBtn').addEventListener('click', () => { vp().currentTime = Math.max(0, vp().currentTime - 1); });
$('#videoFwdBtn').addEventListener('click', () => { vp().currentTime = Math.min(vp().duration||0, vp().currentTime + 1); });
vp().addEventListener('timeupdate', () => {
  const v = vp();
  $('#videoTime').textContent = `${fmtTime(v.currentTime)} / ${fmtTime(v.duration||0)}`;
  if (!videoState.dragging) $('#videoSeek').value = v.duration ? (v.currentTime/v.duration*100) : 0;
});
vp().addEventListener('ended', () => { $('#videoPlayBtn').textContent = '▶ 播放'; });
$('#videoSeek').addEventListener('input', (e) => {
  videoState.dragging = true;
  const v = vp();
  if (v.duration) v.currentTime = parseFloat(e.target.value)/100 * v.duration;
  $('#videoTime').textContent = `${fmtTime(v.currentTime)} / ${fmtTime(v.duration||0)}`;
});
$('#videoSeek').addEventListener('change', () => { videoState.dragging = false; });

function addPending(frames) {
  let added = 0, dup = 0;
  for (const f of frames || []) {
    const ft = Number(f.t) || 0;
    if (videoState.pending.some(p => Math.abs((Number(p.t) || 0) - ft) < 0.05)) { dup++; continue; }
    videoState.pending.push({ id: videoState.nextId++, t: f.t, image: f.image,
                              width: f.width, height: f.height, checked: true });
    added++;
  }
  renderPending();
  return { added, dup };
}
// 待选帧放大预览与连续筛选（滚轮缩放 + 拖动平移 + 双击复位）
let frameZoomIdx = 0;
let frameZoomScale = 1;
let frameZoomX = 0, frameZoomY = 0;
let frameDrag = null;

function applyFrameTransform() {
  const img = $('#fzImage');
  if (!img) return;
  const s = frameZoomScale;
  img.style.transform = `translate(${frameZoomX}px, ${frameZoomY}px) scale(${s})`;
  $('#fzMeta').textContent = `${fmtTime((videoState.pending[frameZoomIdx]||{}).t||0)} · ` +
    `${(videoState.pending[frameZoomIdx]||{}).width||0}×${(videoState.pending[frameZoomIdx]||{}).height||0} · ${Math.round(s*100)}%`;
}
function resetFrameZoom() {
  frameZoomScale = 1; frameZoomX = 0; frameZoomY = 0; applyFrameTransform();
}
function showFrameZoom() {
  const f = videoState.pending[frameZoomIdx];
  if (!f) { $('#frameZoomModal').classList.add('hidden'); return; }
  $('#fzImage').src = f.image;
  $('#fzIndex').textContent = `(${frameZoomIdx + 1}/${videoState.pending.length})`;
  $('#fzCheckBtn').textContent = f.checked ? '✓ 已选中（点击取消）' : '○ 选中此帧';
  $('#fzCheckBtn').className = f.checked ? 'btn primary' : 'btn ghost';
  resetFrameZoom();
}
function openFrameZoom(i) {
  frameZoomIdx = i;
  $('#frameZoomModal').classList.remove('hidden');
  showFrameZoom();
}
// 滚轮缩放：以鼠标位置为中心
$('#fzStage').addEventListener('wheel', (e) => {
  e.preventDefault();
  const stage = $('#fzStage');
  const rect = stage.getBoundingClientRect();
  const mx = e.clientX - rect.left - rect.width / 2;
  const my = e.clientY - rect.top - rect.height / 2;
  const old = frameZoomScale;
  const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
  frameZoomScale = Math.max(0.4, Math.min(6, old * factor));
  // 保持鼠标下的点在缩放后位置不变
  const ratio = frameZoomScale / old;
  frameZoomX = mx - (mx - frameZoomX) * ratio;
  frameZoomY = my - (my - frameZoomY) * ratio;
  applyFrameTransform();
}, {passive: false});
// 拖动平移
$('#fzStage').addEventListener('mousedown', (e) => {
  frameDrag = {x: e.clientX, y: e.clientY, ox: frameZoomX, oy: frameZoomY};
  $('#fzStage').style.cursor = 'grabbing';
});
document.addEventListener('mousemove', (e) => {
  if (!frameDrag) return;
  frameZoomX = frameDrag.ox + (e.clientX - frameDrag.x);
  frameZoomY = frameDrag.oy + (e.clientY - frameDrag.y);
  applyFrameTransform();
});
document.addEventListener('mouseup', () => {
  if (frameDrag) { frameDrag = null; $('#fzStage').style.cursor = 'grab'; }
});
// 双击复位
$('#fzStage').addEventListener('dblclick', resetFrameZoom);
$('#fzPrevBtn').addEventListener('click', () => {
  if (!videoState.pending.length) return;
  frameZoomIdx = (frameZoomIdx - 1 + videoState.pending.length) % videoState.pending.length;
  showFrameZoom();
});
$('#fzNextBtn').addEventListener('click', () => {
  if (!videoState.pending.length) return;
  frameZoomIdx = (frameZoomIdx + 1) % videoState.pending.length;
  showFrameZoom();
});
$('#fzCheckBtn').addEventListener('click', () => {
  const f = videoState.pending[frameZoomIdx];
  if (!f) return;
  f.checked = !f.checked;
  showFrameZoom(); renderPending();
});
// 键盘左右切换、Esc 关闭（在预览打开时）
document.addEventListener('keydown', (e) => {
  if ($('#frameZoomModal').classList.contains('hidden')) return;
  if (e.key === 'ArrowLeft') $('#fzPrevBtn').click();
  else if (e.key === 'ArrowRight') $('#fzNextBtn').click();
  else if (e.key === 'Escape') $('#frameZoomModal').classList.add('hidden');
});

function renderPending() {
  const grid = $('#pendingGrid');
  $('#pendingCount').textContent = `(${videoState.pending.length})`;
  $('#pendingSaveBtn').disabled = videoState.pending.length === 0;
  $('#pendingPreviewBtn').disabled = videoState.pending.length === 0;
  $('#pendingClearBtn').disabled = videoState.pending.length === 0;
  if (!videoState.pending.length) {
    grid.innerHTML = '<div class="muted">暂无待选帧，先在左侧截取。</div>'; return;
  }
  grid.innerHTML = videoState.pending.map((f,i) => `
    <div class="pending-item">
      <img src="${f.image}" alt="frame" class="pi-zoom" data-i="${i}" title="点击放大预览">
      <button class="pi-del" data-i="${i}" title="移除">✕</button>
      <div class="pi-bar"><input type="checkbox" data-i="${i}" ${f.checked?'checked':''}>
        <span class="pi-time">${fmtTime(f.t)}</span><span class="muted">${f.width}×${f.height}</span></div>
    </div>`).join('');
  grid.querySelectorAll('.pi-zoom').forEach(img => img.addEventListener('click', () => {
    openFrameZoom(Number(img.dataset.i));
  }));
  grid.querySelectorAll('.pi-del').forEach(b => b.addEventListener('click', () => {
    videoState.pending.splice(Number(b.dataset.i), 1); renderPending();
  }));
  grid.querySelectorAll('.pi-bar input').forEach(cb => cb.addEventListener('change', () => {
    videoState.pending[Number(cb.dataset.i)].checked = cb.checked; updateSaveBtn();
  }));
}
function updateSaveBtn() {
  $('#pendingSaveBtn').disabled = !videoState.pending.some(f => f.checked);
  $('#pendingPreviewBtn').disabled = !videoState.pending.some(f => f.checked);
}
$('#grabCurrentBtn').addEventListener('click', async () => {
  if (!videoState.vid) return toast('请先加载视频');
  if (videoState.batchBusy) return toast('批量截帧进行中，请稍候或先停止');
  const t = vp().currentTime || 0;
  try {
    const d = await api('/api/video/frame', jsonOpts('POST', {vid: videoState.vid, t}));
    const r = addPending([d]);
    toast(r.added ? `已截取 ${fmtTime(t)} 的帧` : `${fmtTime(t)} 的帧已在待选区`);
  } catch (e) {}
});

// 批量生成：后台任务 + 进度条 + 按钮禁用/后端防重（同一视频同时只允许一个任务）
function setFrameBatchBusy(busy, jobId) {
  videoState.batchBusy = !!busy;
  videoState.batchJob = busy ? (jobId || '') : '';
  ['#grabBatchBtn', '#grabCountBtn', '#grabCurrentBtn'].forEach(s => {
    const el = $(s); if (el) el.disabled = !!busy;
  });
}
async function runFrameBatch(mode, label, payload) {
  if (!videoState.vid) return toast('请先加载视频');
  if (videoState.batchBusy) return toast('批量截帧正在进行中，请等待完成或先停止');
  const myVid = videoState.vid;
  const box = $('#frameBatchProgress');
  setFrameBatchBusy(true);
  box.classList.remove('hidden');
  box.innerHTML = progressHTML(0, 0, `正在启动「${label}」…`);
  try {
    const started = await api('/api/video/frames-batch-async', jsonOpts('POST',
      Object.assign({vid: myVid, mode}, payload)));
    const jid = started.job_id;
    videoState.batchJob = jid;
    let last = {};
    const res = await pollJob(jid, (p) => {
      last = p;
      const total = p.total || started.total || 0;
      box.innerHTML = progressHTML(p.done || 0, total,
        `${p.phase || '批量截帧'} · ${p.detail || ''}`) +
        `<div class="task-actions" style="margin-top:6px">
           <button class="btn ghost" style="padding:4px 10px;font-size:12px"
             onclick="jobControl('${jid}','stop')">⏹ 停止</button>
         </div>`;
    });
    const frames = (res && res.frames) || [];
    const stopped = last.status === 'stopped';
    if (videoState.vid === myVid) {
      const r = addPending(frames);
      const total = started.total || frames.length;
      box.innerHTML = progressHTML(stopped ? frames.length : total, total,
        `${stopped ? '已停止' : '完成'}：生成 ${frames.length} 帧，新增 ${r.added} 帧` +
        (r.dup ? `，${r.dup} 帧已在待选区（跳过重复）` : ''));
      toast(`${stopped ? '批量截帧已停止' : '批量截帧完成'}：新增 ${r.added} 帧` +
        (r.dup ? `，跳过重复 ${r.dup} 帧` : ''));
    }
    setTimeout(() => { if (!videoState.batchBusy) box.classList.add('hidden'); }, 4000);
  } catch (e) {
    box.innerHTML = `<div class="hint" style="color:#c00">${esc(e.message || '批量截帧失败')}</div>`;
    toast('批量截帧失败：' + (e.message || 'error'));
  } finally {
    setFrameBatchBusy(false);
  }
}
$('#grabBatchBtn').addEventListener('click', () => {
  const step = parseFloat($('#frameInterval').value) || 2;
  runFrameBatch('interval', `间隔 ${step} 秒`, {interval: step});
});
$('#grabCountBtn').addEventListener('click', () => {
  const n = parseInt($('#frameCount').value) || 10;
  runFrameBatch('count', `均匀取 ${n} 帧`, {count: n});
});
$('#pendingPreviewBtn').addEventListener('click', async () => {
  const first = videoState.pending.find(f => f.checked);
  if (!first) return toast('请先勾选一帧');
  const meta = videoState.meta || {};
  await runDewatermarkPreview(first.image, meta.source_page || '');
});
$('#pendingClearBtn').addEventListener('click', () => { videoState.pending = []; renderPending(); });
$('#pendingSaveBtn').addEventListener('click', async () => {
  const sel = videoState.pending.filter(f => f.checked);
  if (!sel.length) return toast('没有勾选的帧');
  try {
    const d = await api('/api/video/save-frames', jsonOpts('POST', {
      vid: videoState.vid, frames: sel.map(f => ({t: f.t, image: f.image})),
      dewatermark: $('#pendingDewatermark').checked }));
    toast(`已入库 ${d.saved} 帧到图库${d.dewatermarked ? '（已去水印）' : ''}`);
    // 移除已保存的勾选帧
    videoState.pending = videoState.pending.filter(f => !f.checked); renderPending();
    loadFilters();
  } catch (e) {}
});

// ---------- 验证码提示（采集时轮询，提示用户去浏览器处理） ----------
let captchaShown = false;
async function pollCaptcha() {
  try {
    const d = await api('/api/captcha-status');
    if (d && d.needed) {
      $('#captchaText').textContent = d.reason || '请在弹出的浏览器中完成验证码，完成后程序会自动继续。';
      $('#captchaWait').textContent = `已等待 ${d.waiting_sec || 0} 秒 · 完成后无需操作，程序自动继续`;
      $('#captchaAlert').classList.remove('hidden');
      captchaShown = true;
    } else if (captchaShown) {
      $('#captchaAlert').classList.add('hidden');
      captchaShown = false;
    }
  } catch (e) { /* 静默 */ }
}
setInterval(pollCaptcha, 1500);

// ---------- 更新检查 + 一键更新（GitHub Releases 策略） ----------
let updateInfo = null;
async function checkVersion() {
  try {
    const d = await api('/api/version');
    if (d && d.version) {
      const vb = $('#verBadge');
      if (vb) vb.textContent = 'v' + d.version;
    }
    // 用 updater 的 check 拿完整信息（下载链接/说明/校验）
    const u = await api('/api/update/check');
    if (u && u.ok && u.has_update) {
      updateInfo = u;
      $('#updateDetail').textContent = `当前 ${u.current} → 最新 ${u.latest}`;
      $('#updateNotes').textContent = u.notes || '';
      $('#updateLink').href = u.url || '#';
      $('#updateAutoBtn').style.display = u.zip_url ? '' : 'none';
      $('#updateBanner').classList.remove('hidden');
    }
  } catch (e) { /* 静默：离线/限流不影响使用 */ }
}

// 一键更新：触发后端下载→校验→解压→生成替换脚本，轮询进度，完成后重启
async function startAutoUpdate() {
  if (!updateInfo) return toast('暂无可用更新信息');
  if (!confirm('将自动下载并安装新版本，期间会重启程序。继续？')) return;
  $('#updateProgress').classList.remove('hidden');
  $('#updateAutoBtn').disabled = true;
  try {
    await api('/api/update/apply', jsonOpts('POST', {info: updateInfo}));
    pollUpdate();
  } catch (e) {
    $('#updateMsg').textContent = '更新失败：' + (e.message || 'error');
    $('#updateAutoBtn').disabled = false;
  }
}
let updating = false;
async function pollUpdate() {
  if (updating) return;
  updating = true;
  try {
    const s = await api('/api/update/state');
    $('#updateBar').style.width = (s.progress || 0) + '%';
    $('#updateMsg').textContent = s.msg || '';
    if (s.status === 'ready') {
      $('#updateMsg').innerHTML = '更新包已就绪。' +
        '<button class="btn primary" id="updateFinishBtn" style="padding:3px 10px;font-size:11px;margin-left:6px">完成更新并重启</button>';
      $('#updateFinishBtn').onclick = async () => {
        await api('/api/update/exit', {method:'POST'});
        $('#updateMsg').textContent = '程序正在退出以完成更新…';
      };
    } else if (s.status === 'error') {
      $('#updateMsg').textContent = '更新失败：' + (s.error || '未知错误');
      $('#updateAutoBtn').disabled = false;
    } else if (s.status !== 'idle') {
      setTimeout(pollUpdate, 1000);
    }
  } catch (e) {}
  updating = false;
}
$('#updateAutoBtn').addEventListener('click', startAutoUpdate);

// ---------- 开屏免责声明 ----------
const DISCLAIMER_KEY = 'imggrabber_disclaimer_agreed';
function initDisclaimer() {
  let agreed = false;
  try { agreed = localStorage.getItem(DISCLAIMER_KEY) === '1'; } catch (e) {}
  if (agreed) return;
  $('#disclaimerOverlay').classList.remove('hidden');
}
$('#disAgreeBtn').addEventListener('click', () => {
  if ($('#disNeverShow').checked) {
    try { localStorage.setItem(DISCLAIMER_KEY, '1'); } catch (e) {}
  }
  $('#disclaimerOverlay').classList.add('hidden');
});

// ---------- 浏览器选择（不强制 Edge：Chromium 系任一即可） ----------
async function loadBrowserStatus() {
  const sel = $('#browserSelect');
  const st = $('#browserState');
  if (!sel || !st) return;
  try {
    const d = await api('/api/browser/status');
    const list = d.candidates || [];
    const active = d.active || null;
    const cfg = d.config || {};
    const manual = cfg.browser || cfg.path || '';
    sel.innerHTML = '<option value="">自动探测</option>';
    list.forEach(b => {
      const o = document.createElement('option');
      o.value = b.kind;
      o.textContent = b.name + (b.version ? ' ' + b.version : '');
      if (active && b.kind === active.kind && !manual) o.selected = true;
      sel.appendChild(o);
    });
    if (manual) {
      const o = document.createElement('option');
      o.value = cfg.browser || '__manual__';
      o.textContent = cfg.browser ? ('已指定：' + cfg.browser) : '已指定自定义路径';
      o.selected = true;
      sel.appendChild(o);
    }
    st.textContent = active ? active.name : '未检测到';
    showBrowserBanner(d);
  } catch (e) { /* 静默 */ }
}

function showBrowserBanner(d) {
  const banner = $('#browserBanner');
  if (!banner) return;
  try { if (sessionStorage.getItem('ig_bb_closed') === '1') return; } catch (e) {}
  let msg = '';
  const exitBtn = $('#browserBannerExit');
  if (d.mode === 'default') {
    msg = '未检测到 Chromium 系浏览器（Chrome / Edge / Chromium / Brave），已用系统默认浏览器打开本页面。'
        + '主界面功能正常；辅助登录与博主采集需要 Chromium 系浏览器。';
    if (exitBtn) exitBtn.classList.remove('hidden');
  } else if (!d.available) {
    msg = '未检测到 Chromium 系浏览器（Chrome / Edge / Chromium / Brave）：主界面可用，'
        + '辅助登录与博主采集不可用。可安装其中之一，或设置 IMG_BROWSER_PATH 环境变量。';
    if (exitBtn) exitBtn.classList.remove('hidden');
  }
  if (msg) {
    $('#browserBannerText').textContent = msg;
    banner.classList.remove('hidden');
  }
}

async function applyBrowserChoice(kind) {
  try {
    const d = kind
      ? await api('/api/browser/select', jsonOpts('POST', {kind}))
      : await api('/api/browser/reset', jsonOpts('POST', {}));
    toast(d.msg || d.reason || '已更新');
    await loadBrowserStatus();
  } catch (e) { toast('切换失败'); }
}
$('#browserSelect').addEventListener('change', () => {
  const v = $('#browserSelect').value;
  applyBrowserChoice(v === '__manual__' ? '' : v);
});
$('#browserAutoBtn').addEventListener('click', () => {
  $('#browserSelect').value = '';
  applyBrowserChoice('');
});
$('#browserBannerClose').addEventListener('click', () => {
  const b = $('#browserBanner');
  if (b) b.classList.add('hidden');
  try { sessionStorage.setItem('ig_bb_closed', '1'); } catch (e) {}
});
$('#browserBannerExit').addEventListener('click', async () => {
  if (!confirm('确定退出图片抓取管理器？')) return;
  try {
    await api('/api/shutdown', jsonOpts('POST', {}));
    document.body.innerHTML = '<div style="padding:40px;text-align:center;color:#666">程序已退出，可以关闭本页面了。</div>';
  } catch (e) { toast('退出失败'); }
});

// ---------- 前端访问密码（可选） ----------
function updateAuthUI() {
  const btn = $('#authBtn');
  if (!btn) return;
  if (authState.enabled) {
    btn.textContent = authState.scope === 'all' ? '🔐 密码·整个前端' : '🔐 密码·仅图片库';
    btn.title = '访问密码已启用（点击设置/修改生效范围或清除）';
  } else {
    btn.textContent = '🔑 设置密码';
    btn.title = '给前端设置访问密码（默认只保护图片库）';
  }
}

function openAuthModal() {
  $('#authScope').value = authState.scope || 'gallery';
  $('#authNewPw').value = '';
  $('#authCurPw').value = '';
  const en = authState.enabled;
  $('#authPwLabel').textContent = en ? '新密码（留空 = 不改密码）' : '新密码（至少 4 位）';
  $('#authStateHint').textContent = en
    ? '当前已启用密码：留空新密码可只修改生效范围；修改密码请填新密码；清除请点左下角「清除密码」。'
    : '当前未启用密码：填写新密码并保存即可启用（默认只保护图片库，图片文件与图片接口需密码）。';
  $('#authClearBtn').classList.toggle('hidden', !en);
  $('#authLockBtn').classList.toggle('hidden', !en);
  $('#authModal').classList.remove('hidden');
  setTimeout(() => $('#authNewPw').focus(), 30);
}

async function lockAuth() {
  try { await api('/api/auth/logout', jsonOpts('POST', {})); } catch (e) {}
  authState.authed = false;
  $('#authModal').classList.add('hidden');
  if (authState.scope === 'all') { location.href = '/login'; return; }
  toast('已锁定，查看图片库需重新输入密码');
  if (state.view === 'images') loadImages();
  updateAuthUI();
}

async function saveAuthSettings() {
  const scope = $('#authScope').value;
  const pw = $('#authNewPw').value;
  const cur = $('#authCurPw').value;
  if (!authState.enabled && pw.length < 4) return toast('请输入至少 4 位密码');
  if (pw && pw.length < 4) return toast('密码至少 4 位');
  try {
    const d = await api('/api/auth/set', jsonOpts('POST', { password: pw, scope, current: cur }));
    authState.enabled = !!d.enabled;
    authState.scope = d.scope || scope;
    authState.authed = true;
    $('#authModal').classList.add('hidden');
    const scopeName = authState.scope === 'all' ? '整个前端' : '仅图片库';
    toast(authState.enabled ? `访问密码已保存（生效范围：${scopeName}）` : '访问密码已清除');
    updateAuthUI();
    if (state.view === 'images') loadImages();
  } catch (e) {}
}

async function clearAuthPassword() {
  if (!confirm('确定清除访问密码？清除后图片库恢复免密访问。')) return;
  try {
    await api('/api/auth/set', jsonOpts('POST', { password: '' }));
    authState.enabled = false;
    authState.scope = 'gallery';
    authState.authed = true;
    $('#authModal').classList.add('hidden');
    toast('访问密码已清除');
    updateAuthUI();
    if (state.view === 'images') loadImages();
  } catch (e) {}
}

async function initAuth() {
  const btn = $('#authBtn');
  if (btn) btn.onclick = openAuthModal;
  try {
    const s = await api('/api/auth/status');
    authState.enabled = !!s.enabled;
    authState.scope = s.scope || 'gallery';
    authState.authed = s.authed !== false;
  } catch (e) { return; }
  updateAuthUI();
  if (state.view === 'images') loadImages();
}

// ---------- 访问密码弹窗事件 ----------
$('#authSaveBtn').addEventListener('click', saveAuthSettings);
$('#authClearBtn').addEventListener('click', clearAuthPassword);
$('#authLockBtn').addEventListener('click', lockAuth);
$('#galleryUnlockBtn').addEventListener('click', unlockGallery);
$('#galleryPw').addEventListener('keydown', (e) => { if (e.key === 'Enter') unlockGallery(); });

// <PIXIV_EVENTS_BEGIN>
// ---------- P站 PID 搜索事件 ----------
$('#pixivSearchBtn').addEventListener('click', searchPixiv);
$('#pixivLoginBtn').addEventListener('click', pixivAutoLogin);
$('#pixivCookieBtn').addEventListener('click', editPixivCookie);
$('#pixivInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') searchPixiv(); });
// <PIXIV_EVENTS_END>

// ---------- 启动 ----------
loadFilters();
loadView();
setInterval(loadFilters, 8000);
checkVersion();
initDisclaimer();
loadBrowserStatus();
checkLoginTips();
initAuth();
