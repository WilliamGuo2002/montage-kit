'use strict';
// 所有时间都用帧号（每秒 60 帧），只有显示时才换成秒
const $ = id => document.getElementById(id), v = $('v');
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const C = { wave: css('--wave'), mark: css('--mark'), sel: css('--sel'), text: css('--text'), dim: css('--dim'), line: css('--line') };
let P = null, R = null, recs = [], live = false, FPS = 60,          // R：正在看的那段录屏；live：它准备好了，可以打点
   total = 1, marks = [], sel = null, cur = 0, peaks = new Uint8Array(), span = 600, left = 0;
let undo = [], redo = [], ticket = 0;

const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const fmt = f => { const s = f / FPS, m = Math.floor(s / 60); return `${m}:${(Math.floor((s - m * 60) * 100) / 100).toFixed(2).padStart(5, '0')}`; };
const rurl = p => url(`/recs/${R}${p}`);
const url = p => `/api/projects/${encodeURIComponent(P)}${p}`;
function show(id) { for (const s of ['home', 'wait', 'edit']) $(s).hidden = s !== id; }
let toastT;
function toast(t) { $('toast').textContent = t; $('toast').className = 'on'; clearTimeout(toastT); toastT = setTimeout(() => $('toast').className = '', 5000); }
async function api(u, o = {}) {
  let r;
  try { r = await fetch(u, o); } catch { throw new Error('程序没有响应，请关掉重新打开。'); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.error || '出错了，请重试。');
  return d;
}
const post = (u, b, method = 'POST') => api(u, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b) });

// ---------- 选录屏 ----------
async function home() {
  ticket++; P = R = null; recs = []; blank(); show('home');
  try {
    const L = await api('/api/projects'); $('recent').hidden = !L.length;
    $('recentList').replaceChildren(...L.map(p => {
      const li = document.createElement('li'), b = document.createElement('button'), n = document.createElement('b'), r = document.createElement('span'), c = document.createElement('span');
      n.textContent = p.id; r.textContent = p.recs; c.textContent = p.count || '—'; b.append(n, r, c); b.onclick = () => go(p.id); li.append(b); return li;
    }));
  } catch (e) { toast(e.message); }
}
const go = id => { const h = id ? '#' + encodeURIComponent(id) : ''; if (location.hash === h) route(); else location.hash = h; };
async function route() {
  const id = decodeURIComponent(location.hash.slice(1)); if (id && id === P && !$('edit').hidden) return;
  for (const s of savers) await s.flush();
  if (P && savers.some(s => s.pending)) { toast('刚才的改动还没保存上，先别离开。'); location.hash = '#' + encodeURIComponent(P); return; }   // 否则会存进别的项目
  song.close(); film.leave(); cards.leave(); if (id) open(id); else home();
}
$('pick').onclick = async () => {
  $('pick').disabled = true;
  try { const r = await api('/api/pick', { method: 'POST' }); if (r.id) { go(r.id); skipped(r); } } catch (e) { toast(e.message); }
  $('pick').disabled = false;
};
const skipped = r => { if (r.skipped?.length) toast(`有 ${r.skipped.length} 个文件没加进来：${r.skipped[0]}`); };
function send(u, file, progress) {
  return new Promise((ok, no) => {
    const x = new XMLHttpRequest(); x.open('POST', u); x.setRequestHeader('X-File-Name', encodeURIComponent(file.name)); x.upload.onprogress = e => progress(e.loaded / e.total);
    x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch {} x.status === 200 ? ok(d) : no(new Error(d.error || '复制失败，请重试。')); };
    x.onerror = () => no(new Error('复制中断了。请改用选文件的按钮，它不用复制。')); x.send(file);
  });
}
async function upload(files, pid) {     // 一段一段复制；某一段失败不影响别的
  const bad = []; let id = pid, rid = null;
  for (const s of savers) await s.flush();
  show('wait'); $('waitTitle').textContent = '正在本机复制录屏';
  for (const [i, f] of files.entries()) {
    $('waitText').textContent = files.length > 1 ? `${f.name}（${i + 1} / ${files.length}）` : f.name; $('bar').value = 0;
    try { const d = await send(id ? `/api/projects/${encodeURIComponent(id)}/recs/upload` : '/api/upload', f, p => $('bar').value = p); id = d.id; rid ??= d.rec; } catch (e) { bad.push(e.message); }
  }
  if (pid) { show('edit'); await refresh(); if (rid) choose(rid); } else if (id) go(id); else home();
  if (bad.length) toast(files.length > 1 ? `有 ${bad.length} 段没加进来：${bad[0]}` : bad[0]);
}
async function openPaths(paths, pid) {  // 独立窗口里拖进来的文件：直接用原路径，不复制
  const bad = []; let id = pid, rid = null; for (const s of savers) await s.flush();
  for (const path of paths) { try { const d = await post(id ? `/api/projects/${encodeURIComponent(id)}/recs/open` : '/api/open', { path }); id = d.id; rid ??= d.rec; } catch (e) { bad.push(e.message); } }
  if (pid) { await refresh(); if (rid) choose(rid); } else if (id) go(id);
  if (bad.length) toast(paths.length > 1 ? `有 ${bad.length} 个没加进来：${bad[0]}` : bad[0]);
}
function dropped(files, native) {
  if (!files.length || !$('wait').hidden) return; const rec = native ? openPaths : upload;
  if (!$('home').hidden) return rec(files);
  if (!$('songPane').hidden) return files.length > 1 ? toast('一次拖一首歌。') : song[native ? 'open' : 'upload'](files[0]);
  if (!$('marksPane').hidden) return rec(files, P);
  toast('加录屏请到“打点”，换歌请到“鼓点”。');
}
addEventListener('dragover', e => { e.preventDefault(); $('drop').classList.add('over'); });
addEventListener('dragleave', e => { if (!e.relatedTarget) $('drop').classList.remove('over'); });
addEventListener('drop', e => {
  e.preventDefault(); $('drop').classList.remove('over');
  if (!window.pywebview) dropped([...e.dataTransfer.files]);        // 独立窗口由 desktop.py 送来原路径
});

async function open(id) {
  const my = ++ticket; P = id; R = null; recs = []; blank();
  try {
    const d = await api(url('')); if (my !== ticket) return;
    const g = await api(url('/song')).then(r => r.song, e => { toast(e.message + ' 重新选一次歌就能修好。'); return null; }); if (my !== ticket) return;
    FPS = d.fps; recs = d.recs; $('name').textContent = id; $('lead').value = d.lead; status('已保存'); setRate(1); show('edit'); song.load(g); tab(g || recs.some(r => r.marks.length) ? 'marks' : 'song');
    await choose(recs[0].id); poll(my);
  } catch (e) { if (my === ticket) { go(''); toast(e.message); } }
}
$('goHome').onclick = () => go('');

// ---------- 几段录屏 ----------
const rec = () => recs.find(r => r.id === R);
function blank() { live = false; v.pause(); v.removeAttribute('src'); v.load(); marks = []; peaks = new Uint8Array(); total = 1; sel = null; cur = left = 0; undo = []; redo = []; drag = null; stripKey = ''; }
async function choose(id) {
  await markSaver.flush(); if (markSaver.pending) return toast('刚才的改动还没保存上，稍后再切换。');       // 否则会存进别的录屏
  if (id !== R) { R = id; blank(); } await enter();
}
async function enter() {                // 小视频准备好了才能打点；没好就盖住画面，显示进度
  const r = rec(), id = R, p = P; cover(); drawRecs(); draw(); if (!r || r.state !== 'ready' || live) return;
  try {
    const w = new Uint8Array(await (await fetch(rurl('/peaks'))).arrayBuffer()); if (id !== R || p !== P || live) return;
    peaks = w; total = r.frames; marks = r.marks; span = Math.min(600, total); v.src = rurl('/video'); live = true; cover(); draw();
  } catch (e) { toast('录屏打不开，请回到项目列表再打开一次。'); }
}
function cover() {
  const r = rec(), bad = r?.state === 'error'; $('cover').hidden = !r || r.state === 'ready';
  if (r && !$('cover').hidden) { $('coverText').textContent = bad ? r.error : r.progress ? '正在转成方便逐帧查看的小视频，只需要做一次。原录屏不会改动。' : '正在排队准备……'; $('coverBar').hidden = bad; $('coverBar').value = r.progress; $('coverRetry').hidden = !bad; }
}
async function refresh() {              // 只更新录屏的准备进度；正在看的这段，打点以网页上的为准
  const p = P, d = await api(url('')); if (p !== P) return;
  recs = d.recs.map(r => r.id === R && live ? { ...r, marks } : r); drawRecs();
}
async function poll(my) {
  while (my === ticket) {
    if (recs.some(r => r.state === 'preparing')) { try { await refresh(); if (my !== ticket) return; if (rec() && !live) await enter(); } catch {} }
    await new Promise(r => setTimeout(r, 500));
  }
}
let recsKey = '';
function drawRecs() {
  const n = r => r.id === R && live ? marks.length : r.marks.length, t = r => r.state === 'ready' ? `${n(r)} 个` : r.state === 'error' ? '出错' : r.progress ? `${Math.floor(r.progress * 100)}%` : '排队';
  const k = R + JSON.stringify(recs.map(r => [r.id, r.name, t(r)])); if (k === recsKey) return; recsKey = k; $('recCount').textContent = recs.length;
  const btn = (text, title, f, off) => { const b = document.createElement('button'); b.textContent = text; b.title = title; b.disabled = off; b.onclick = f; return b; };
  $('recs').replaceChildren(...recs.map((r, i) => {
    const li = document.createElement('li'), a = document.createElement('button'), nm = document.createElement('b'), c = document.createElement('span'), tools = document.createElement('div'); li.classList.toggle('on', r.id === R);
    a.className = 'name'; a.title = r.name; nm.textContent = `${i + 1}. ${r.name}`; c.textContent = t(r); a.append(nm, c); a.onclick = () => choose(r.id); tools.className = 'tools';
    let sure = false; const del = btn('移除', '只是移出这个项目，原录屏不会删除', () => { if (n(r) && !sure) { sure = true; del.textContent = `连同 ${n(r)} 个击杀点移除？`; return; } drop(r.id); }, recs.length < 2);
    if (recs.length > 1) tools.append(btn('上移', '在成片里提前', () => shift(i, -1), !i), btn('下移', '在成片里推后', () => shift(i, 1), i === recs.length - 1), del); li.append(a, tools); return li;
  }));
}
async function shift(i, d) {
  const L = [...recs]; L.splice(i + d, 0, ...L.splice(i, 1));
  try { await post(url('/order'), { order: L.map(r => r.id) }, 'PUT'); recs = L; } catch (e) { toast(e.message); try { await refresh(); } catch {} } drawRecs();
}
async function drop(id) {
  await markSaver.flush(); const i = recs.findIndex(r => r.id === id);
  if (id === R) { v.pause(); v.removeAttribute('src'); v.load(); }       // 先放开文件，才删得掉小视频
  try { await api(url(`/recs/${id}`), { method: 'DELETE' }); recs = recs.filter(r => r.id !== id); if (id === R) await choose(recs[Math.min(i, recs.length - 1)].id); else drawRecs(); }
  catch (e) { toast(e.message); if (id === R) { live = false; await enter(); } }
}
$('recAdd').onclick = async () => {
  $('recAdd').disabled = true; const p = P;
  try { const r = await api(url('/recs/pick'), { method: 'POST' }); if (r.id && p === P) { await refresh(); await choose(r.rec); skipped(r); } } catch (e) { toast(e.message); }
  $('recAdd').disabled = false;
};
$('coverRetry').onclick = async () => { try { await api(rurl('/retry'), { method: 'POST' }); await refresh(); await enter(); } catch (e) { toast(e.message); } };

function tab(t) {
  for (const [n, p, b] of [['song', 'songPane', 'tabSong'], ['marks', 'marksPane', 'tabMarks'], ['cards', 'cardsPane', 'tabCards'], ['film', 'filmPane', 'tabFilm']]) { $(p).hidden = n !== t; $(b).classList.toggle('on', n === t); }
  if (t !== 'marks') v.pause(); if (t !== 'song') song.stop(); if (t !== 'film') film.leave(); if (t !== 'cards') cards.leave();
  if (t === 'song') song.draw(); else if (t === 'marks') { stripKey = ''; draw(); } else if (t === 'cards') cards.enter(); else film.enter();
}
$('tabSong').onclick = () => tab('song'); $('tabMarks').onclick = () => tab('marks'); $('tabCards').onclick = () => tab('cards'); $('tabFilm').onclick = () => tab('film');

// ---------- 保存 ----------
function status(t, bad) { $('saved').textContent = t; $('saved').className = bad ? 'bad' : ''; }
function saver(send) {                 // 改动合并着存；存不上就每 3 秒重试
  let dirty = false, busy = null, timer;
  const run = async () => {
    clearTimeout(timer);
    while (dirty) {
      dirty = false;
      try { await send(); } catch (e) { dirty = true; status('没保存上：' + e.message, true); timer = setTimeout(() => { if (dirty && !busy) self.changed(); }, 3000); return; }
    }
    status('已保存');
  };
  const self = {
    changed() { dirty = true; status('正在保存…'); if (!busy) busy = run().finally(() => busy = null); },
    async flush() { if (busy) await busy; if (dirty) await run(); },
    get pending() { return dirty || !!busy; },
  };
  return self;
}
const markSaver = saver(() => { const r = rec(), m = marks; return post(rurl('/marks'), { marks: m, lead: lead() }, 'PUT').then(() => { if (r) r.marks = m; }); }), savers = [markSaver], changed = () => markSaver.changed();
addEventListener('beforeunload', e => { if (savers.some(s => s.pending)) e.preventDefault(); });
const lead = () => { const x = parseFloat($('lead').value); return Number.isFinite(x) ? clamp(x, 0, 1) : 0; };
$('lead').onchange = () => { $('lead').value = lead(); if (live) changed(); };

// ---------- 画面 ----------
let want = null;                       // 拖动时只追最新的位置，不排队
function seek(f) {
  cur = clamp(Math.round(f), 0, total - 1); want = cur; follow(); if (!v.seeking) doSeek(); draw();
}
function doSeek() { if (want !== null) { const t = (want + .5) / FPS; want = null; v.currentTime = t; } }   // 停在这一帧的正中间，避免取整取到隔壁
v.onseeked = () => { if (want !== null) doSeek(); };
function tick(now, m) { if (!v.paused) { cur = clamp(Math.round(m.mediaTime * FPS), 0, total - 1); follow(); draw(); } v.requestVideoFrameCallback(tick); }
if (v.requestVideoFrameCallback) v.requestVideoFrameCallback(tick);
else toast('这个浏览器不支持逐帧定位，请用新版 Edge 或 Chrome 打开。');
v.onplay = () => { $('play').textContent = '暂停'; sel = null; draw(); };
v.onpause = () => { $('play').textContent = '播放'; if (P && !v.ended && want === null && !v.seeking) seek(cur); else draw(); };
v.onerror = () => { if (P && v.getAttribute('src')) toast('录屏播放失败，请回到项目列表再打开一次。'); };
const toggle = () => !live ? 0 : v.paused ? v.play().catch(() => {}) : v.pause();
function setRate(r) { v.defaultPlaybackRate = v.playbackRate = r; for (const b of $('rates').children) b.classList.toggle('on', +b.dataset.r === r); }
$('rates').onclick = e => { if (e.target.dataset.r) setRate(+e.target.dataset.r); };
$('play').onclick = toggle; v.onclick = toggle;

// ---------- 打点 ----------
function apply(next, s) {
  undo.push({ marks, sel }); redo = []; marks = next.sort((a, b) => a - b); sel = s; changed(); draw();
}
function add() {
  if (!live) return;
  const moving = !v.paused, f = clamp(cur - (moving ? Math.round(lead() * v.playbackRate * FPS) : 0), 0, total - 1);
  if (marks.includes(f)) { if (!moving) { sel = f; draw(); } return; }
  apply([...marks, f], moving ? null : f);
  $('flash').className = ''; void $('flash').offsetWidth; $('flash').className = 'go';
}
function pick(f) { v.pause(); sel = f; seek(f); }
function remove(f) { apply(marks.filter(m => m !== f), sel === f ? null : sel); }
function move(to) {
  to = clamp(to, 0, total - 1); if (sel === null || to === sel) return;
  if (marks.includes(to)) return toast('那一帧已经有击杀点了。');
  apply(marks.map(m => m === sel ? to : m), to); seek(to);
}
function step(n) { if (!live) return; if (sel !== null) move(sel + n); else { v.pause(); seek(cur + n); } }
function hop(d) {
  if (!marks.length) return;
  const at = sel ?? cur, f = d > 0 ? marks.find(m => m > at) : marks.findLast(m => m < at); if (f !== undefined) pick(f);
}
function history(a, b) { const s = a.pop(); if (!s) return; b.push({ marks, sel }); marks = s.marks; sel = s.sel; changed(); if (sel !== null) { v.pause(); seek(sel); } draw(); }
$('mark').onclick = add; $('undo').onclick = () => history(undo, redo); $('redo').onclick = () => history(redo, undo);
$('prev').onclick = () => hop(-1); $('next').onclick = () => hop(1); $('back').onclick = () => step(-1); $('fwd').onclick = () => step(1); $('del').onclick = () => remove(sel);
document.addEventListener('pointerup', () => setTimeout(() => { if (document.activeElement?.tagName === 'BUTTON') document.activeElement.blur(); }));   // 点过按钮后，空格仍然是打点

addEventListener('keydown', e => {
  if ($('edit').hidden || $('marksPane').hidden || e.target.tagName === 'INPUT') { if (e.key === 'Enter' && e.target.id === 'lead') e.target.blur(); return; }
  const ctrl = e.ctrlKey || e.metaKey, n = e.shiftKey ? 10 : 1; let f;
  if (ctrl && e.code === 'KeyZ') f = () => e.shiftKey ? history(redo, undo) : history(undo, redo);
  else if (ctrl && e.code === 'KeyY') f = () => history(redo, undo);
  else if (ctrl || e.altKey) return;
  else if (e.code === 'Space') f = () => { if (!e.repeat) add(); };
  else if (e.code === 'KeyP') f = () => { if (!e.repeat) toggle(); };
  else if (e.code === 'ArrowLeft') f = () => step(-n);
  else if (e.code === 'ArrowRight') f = () => step(n);
  else if (e.code === 'ArrowUp') f = () => hop(-1);
  else if (e.code === 'ArrowDown') f = () => hop(1);
  else if (e.code === 'Delete' || e.code === 'Backspace') f = () => { if (sel !== null) remove(sel); };
  else if (e.code === 'Escape') f = () => { sel = null; draw(); };
  if (f) { e.preventDefault(); f(); }
});
addEventListener('keyup', e => { if (e.code === 'Space' && !$('edit').hidden && e.target.tagName === 'BUTTON') e.preventDefault(); });

// ---------- 波形 ----------
const Z = $('zoom'), A = $('all');
let drag = null;
function follow() { if (drag) return; if (cur < left || cur > left + span * .9) left = cur - span * .15; left = clamp(left, 0, Math.max(0, total - span)); }
const range = c => c === Z ? [left, span] : [0, total];
function paint(c) {
  const w = c.clientWidth, h = c.clientHeight, k = devicePixelRatio || 1; if (!w) return;
  if (c.width !== Math.round(w * k) || c.height !== Math.round(h * k)) { c.width = Math.round(w * k); c.height = Math.round(h * k); }
  const g = c.getContext('2d'), [a, n] = range(c), X = f => (f - a) / n * w, big = c === Z, top = big ? 20 : 0; g.setTransform(k, 0, 0, k, 0, 0); g.clearRect(0, 0, w, h);
  g.fillStyle = C.wave; const pp = 100 / FPS;
  for (let x = 0; x < w; x++) {
    const i = Math.floor((a + x / w * n) * pp), j = Math.max(i + 1, Math.floor((a + (x + 1) / w * n) * pp)); let m = 0;
    for (let q = i; q < j && q < peaks.length; q++) if (peaks[q] > m) m = peaks[q];
    const y = m / 255 * (h - top) * .9; g.fillRect(x, top + (h - top - y) / 2, 1, y);
  }
  if (big) {
    const s = [.1, .25, .5, 1, 2, 5, 10, 30, 60, 120, 300, 600].find(s => s * FPS / n * w > 70) || 1200; g.font = '12px sans-serif';
    for (let t = Math.ceil(a / FPS / s) * s; t * FPS < a + n; t += s) { const x = X(t * FPS); g.fillStyle = C.line; g.fillRect(x, 0, 1, h); g.fillStyle = C.dim; g.fillText(fmt(Math.round(t * FPS)), x + 4, 13); }
  } else { g.strokeStyle = C.dim; g.strokeRect(X(left) + .5, .5, Math.max(3, span / n * w) - 1, h - 1); }
  for (const m of marks) {
    const x = X(m + .5); if (x < -8 || x > w + 8) continue;
    g.fillStyle = m === sel ? C.sel : C.mark; g.fillRect(x - 1, 0, 2, h);
    if (big) { g.beginPath(); g.moveTo(x - 7, 0); g.lineTo(x + 7, 0); g.lineTo(x + 7, 10); g.lineTo(x, 18); g.lineTo(x - 7, 10); g.fill(); }
  }
  g.fillStyle = C.text; g.fillRect(X(cur + .5) - .5, 0, 1, h);
}
for (const c of [Z, A]) {
  const at = e => { const r = c.getBoundingClientRect(), [a, n] = range(c); return clamp(Math.floor(a + (e.clientX - r.left) / r.width * n), 0, total - 1); };
  const near = e => { const r = c.getBoundingClientRect(), x = e.clientX - r.left; let b = null, d = 9; for (const m of marks) { const q = Math.abs((m + .5 - left) / span * r.width - x); if (q < d) { d = q; b = m; } } return b; };
  c.onpointerdown = e => {
    if (e.button || !live) return; v.pause(); c.setPointerCapture(e.pointerId); const m = c === Z ? near(e) : null;
    drag = { m, from: marks, x: e.clientX, moved: false }; if (m !== null) { sel = m; seek(m); } else { sel = null; seek(at(e)); }
  };
  c.onpointermove = e => {
    if (!drag) { if (c === Z) c.style.cursor = near(e) !== null ? 'ew-resize' : 'pointer'; return; }
    if (drag.m === null) return seek(at(e));
    if (!drag.moved && Math.abs(e.clientX - drag.x) < 3) return;        // 只是点一下，不要误挪
    const f = at(e), rest = drag.from.filter(m => m !== drag.m); drag.moved = true;
    if (f !== sel && !rest.includes(f)) { marks = [...rest, f].sort((a, b) => a - b); sel = f; seek(f); }
  };
  c.onpointerup = c.onpointercancel = () => {
    if (!drag) return; const d = drag; drag = null;
    if (d.m !== null && sel !== d.m) { undo.push({ marks: d.from, sel: d.m }); redo = []; changed(); }
    follow(); draw();
  };
}
Z.addEventListener('wheel', e => {
  e.preventDefault(); const r = Z.getBoundingClientRect(), u = (e.clientX - r.left) / r.width, f = left + u * span;
  span = clamp(span * Math.exp(clamp(e.deltaY, -200, 200) * .002), Math.min(60, total), total); left = clamp(f - u * span, 0, total - span); draw();
}, { passive: false });

// ---------- 列表和逐帧小图 ----------
let queued = false, listKey = '', stripKey = '', stripT;
function draw() { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; if (!$('edit').hidden) render(); }); } }
function render() {
  paint(Z); paint(A); $('time').textContent = `${fmt(cur)} / ${fmt(total)}`; $('undo').disabled = !undo.length; $('redo').disabled = !redo.length;
  drawRecs(); const k = P + '|' + R + '|' + marks.join() + '|' + sel;
  if (k !== listKey) {
    listKey = k; $('count').textContent = marks.length; $('empty').hidden = marks.length > 0;
    $('list').replaceChildren(...marks.map((m, i) => {
      const li = document.createElement('li'), a = document.createElement('button'), x = document.createElement('button'); if (m === sel) li.className = 'sel';
      a.textContent = `${i + 1}.  ${fmt(m)}`; a.onclick = () => pick(m); x.textContent = '×'; x.title = '删除'; x.setAttribute('aria-label', `删除第 ${i + 1} 个击杀点`); x.onclick = () => remove(m); li.append(a, x); return li;
    }));
    $('list').querySelector('.sel')?.scrollIntoView({ block: 'nearest' });
  }
  strip();
}
function strip() {
  $('fineButtons').hidden = sel === null; $('strip').hidden = sel === null;
  if (sel === null) { stripKey = ''; $('fineText').textContent = marks.length ? '选一个击杀点，逐帧校准' : ''; return; }
  $('fineText').textContent = `第 ${marks.indexOf(sel) + 1} 个：点击杀发生的那一帧`;
  if (drag) return;
  const first = clamp(sel - 4, 0, Math.max(0, total - 9)), n = Math.min(9, total), k = `${P}|${R}|${first}|${sel}`; if (k === stripKey) return; stripKey = k;
  if (!$('strip').children.length) for (let i = 0; i < 9; i++) { const b = document.createElement('button'); b.append(document.createElement('span')); $('strip').append(b); }
  const B = [...$('strip').children];
  B.forEach((b, i) => { const f = first + i; b.hidden = i >= n; b.className = f === sel ? 'sel' : ''; b.firstChild.textContent = f === sel ? '击杀' : (f > sel ? '+' : '−') + Math.abs(f - sel); b.onclick = () => move(f); b.style.backgroundImage = ''; });
  clearTimeout(stripT); stripT = setTimeout(() => {
    const im = new Image(); im.src = rurl(`/strip?first=${first}&count=${n}`);
    im.onload = () => {
      if (k !== stripKey) return; const fw = im.width / n;
      B.forEach((b, i) => { const s = Math.max(b.clientWidth / fw, b.clientHeight / im.height); b.style.backgroundImage = `url("${im.src}")`; b.style.backgroundSize = `${im.width * s}px ${im.height * s}px`; b.style.backgroundPosition = `${-(i * fw * s + (fw * s - b.clientWidth) / 2)}px ${-(im.height * s - b.clientHeight) / 2}px`; });
    };
    im.onerror = () => { if (k === stripKey) toast('逐帧小图没取到，请再点一次这个击杀点。'); };
  }, 120);
}
new ResizeObserver(() => { stripKey = ''; draw(); }).observe($('edit'));
addEventListener('hashchange', route);
addEventListener('DOMContentLoaded', route);       // 等 song.js 也加载好
