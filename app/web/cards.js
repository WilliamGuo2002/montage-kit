'use strict';
// 片段卡片：自动排好的几段，用户改顺序、去留、长短、慢动作、字幕和画面
const cards = (() => {
  let D = null, L = [], my = 0, ver = 0, dragged = null, pick = null, loaded = ''; const els = new Map(), box = $('cards'), film = $('cardVideo');
  const KEYS = ['编号', '开', '开头', '结尾', '慢动作', '字幕'], RATIO = { 横版: 16 / 9, 竖屏留边: 16 / 9, 竖版: 9 / 16, 方形: 1 }, FULL = { 裁切: [0, 0, 0, 0], 中心: [.5, .5] };
  const save = saver(async () => {
    const n = ver, d = await post(url('/cards'), { cards: L.map(c => Object.fromEntries(KEYS.map(k => [k, c[k]]))) }, 'PUT');
    if (n === ver && D) { D = d; L = d.cards; show(); }
  }); savers.push(save);
  const saveFrame = saver(async () => { for (const [r, f] of [...dirty]) { dirty.delete(r); try { await post(url(`/recs/${r}/frame`), f, 'PUT'); } catch (e) { if (!dirty.has(r)) dirty.set(r, f); throw e; } } }), dirty = new Map(); savers.push(saveFrame);
  const changed = () => { ver++; show(); save.changed(); };
  const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text) e.textContent = text; return e; };

  async function enter() {
    const me = ++my; stop();
    try { for (const s of savers) await s.flush(); const d = await api(url('/cards')); if (me !== my) return; D = d; L = d.cards; show(); } catch (e) { if (me === my) toast(e.message); }
  }
  function leave() { my++; stop(); if ($('frameBox').open) $('frameBox').close(); D = null; L = []; loaded = ''; film.removeAttribute('src'); film.load(); els.clear(); box.replaceChildren(); }

  // ---------- 卡片 ----------
  const get = id => L.find(c => c.编号 === id);
  const cur = () => get(pick) || L[0];
  function make(id) {                    // 底下的一格：只看小图、序号和长度，参数都在右边
    const li = el('li'), pic = el('div', 'pic'), cap = el('div', 'cap'), num = el('span'), len = el('span'); cap.append(num, len); li.append(pic, cap); li.draggable = true;
    li.onclick = () => { stop(); pick = id; show(); }; li.ondblclick = () => play();
    li.ondragstart = e => { dragged = id; e.dataTransfer.effectAllowed = 'move'; e.dataTransfer.setData('text/plain', id); li.classList.add('drag'); };
    li.ondragend = () => { dragged = null; li.classList.remove('drag'); for (const c of box.children) c.classList.remove('before', 'after'); };
    li.ondragover = e => { if (!dragged || dragged === id) return; e.preventDefault(); const f = L.findIndex(c => c.编号 === dragged) < L.findIndex(c => c.编号 === id); li.classList.add(f ? 'after' : 'before'); };
    li.ondragleave = e => { if (!li.contains(e.relatedTarget)) li.classList.remove('before', 'after'); };
    li.ondrop = e => { if (!dragged || dragged === id) return; e.preventDefault(); li.classList.remove('before', 'after'); pick = dragged; place(dragged, L.findIndex(c => c.编号 === id)); };
    return { li, pic, num, len };
  }
  function show() {
    if (!D) return;
    $('cardsEmpty').hidden = !D.blocked; $('cardsEmpty').textContent = D.blocked || ''; $('clipSide').hidden = film.hidden = !!D.blocked; $('cardsNext').hidden = $('clipPlay').hidden = !!D.blocked; $('cardsReset').disabled = !D.edited && !save.pending;
    const live = L.filter(c => c.开); $('cardsSum').textContent = D.blocked ? '' : `${live.length} 段，${live.reduce((n, c) => n + c.击杀, 0)} 次击杀，约 ${live.reduce((n, c) => n + c.秒, 0).toFixed(1)} 秒`;
    for (const [id, e] of els) if (!get(id)) { e.li.remove(); els.delete(id); }
    $('pace').value = D.pace ?? ''; $('pace').parentElement.hidden = !!D.blocked;
    const now = cur(); pick = now?.编号 ?? null; let k = 0, no = '';
    L.forEach((c, i) => {
      let e = els.get(c.编号); if (!e) els.set(c.编号, e = make(c.编号)); if (box.children[i] !== e.li) box.insertBefore(e.li, box.children[i] || null);
      const src = `url("${url(`/recs/${c.录屏}/strip?first=${c.帧}&count=1`)}")`; if (e.src !== src) { e.src = src; e.pic.style.backgroundImage = src; }
      e.li.className = (c.开 ? '' : 'off ') + (c === now ? 'sel' : ''); e.li.style.flexGrow = c.拍数; const t = c.开 ? String(++k) : '不用'; if (c === now) no = t; e.num.textContent = t + (c.字幕 ?? c.自动字幕 ? '  ' + (c.字幕 ?? c.自动字幕) : ''); e.len.textContent = `${c.秒} 秒`;
    });
    if (!now) return; const c = now, i = L.indexOf(c);
    $('clipTitle').textContent = c.开 ? `第 ${no} 段` : '不用的片段'; $('clipFrom').textContent = `${c.名字}，${fmt(Math.round(c.从 * 60))} 起，${c.击杀} 次击杀`; $('clipSide').classList.toggle('off', !c.开);
    $('clipOn').checked = c.开; $('clipSlow').checked = c.慢动作 && c.能慢; $('clipSlow').disabled = !c.能慢; $('clipSlowRow').title = c.能慢 ? '最后一杀之后放慢一半、稍微放大' : '击杀后面的录屏太短，放不了慢动作'; $('clipLen').textContent = `${c.拍数} 拍，${c.秒} 秒`;
    if (document.activeElement !== $('clipText')) $('clipText').value = c.字幕 ?? c.自动字幕; $('clipAuto').hidden = c.字幕 === null || c.字幕 === c.自动字幕;
    document.querySelectorAll('[data-trim]').forEach((d, j) => { const [a, b] = d.querySelectorAll('button'); a.disabled = !c.能减[j]; b.disabled = !c.能加[j]; d.querySelector('output').textContent = `${j ? c.后 : c.前} 拍`; });
    $('clipUp').disabled = !i; $('clipDown').disabled = i === L.length - 1;
    const key = `${c.录屏}|${c.从}`; if (key !== loaded && film.paused) { const u = url(`/recs/${c.录屏}/video`); if (film.getAttribute('src') !== u) film.src = u; film.currentTime = c.从; loaded = key; }
  }
  $('clipOn').onchange = () => { cur().开 = $('clipOn').checked; changed(); }; $('clipSlow').onchange = () => { cur().慢动作 = $('clipSlow').checked; changed(); }; $('clipAuto').onclick = () => { cur().字幕 = null; changed(); };
  let typing = null; $('clipText').onfocus = () => typing = pick;        // 打着字就去点别的片段：字幕要记在原来那段上
  $('clipText').onchange = () => { const c = get(typing) || cur(), v = $('clipText').value.trim().replace(/\s+/g, ' '); c.字幕 = v === c.自动字幕 ? null : v; changed(); }; $('clipText').onkeydown = e => { if (e.key === 'Enter') $('clipText').blur(); };
  document.querySelectorAll('[data-trim]').forEach(d => { const [a, b] = d.querySelectorAll('button'); a.onclick = () => bump(pick, d.dataset.trim, -1); b.onclick = () => bump(pick, d.dataset.trim, 1); });
  $('clipUp').onclick = () => shift(pick, -1); $('clipDown').onclick = () => shift(pick, 1); $('clipView').onclick = () => openFrame(pick);
  async function bump(id, key, d) {       // 先等上一次算完：能不能再加，要看引擎那边的录屏长度和前后片段
    await save.flush(); const c = get(id); if (!c || !(d > 0 ? c.能加 : c.能减)[key === '开头' ? 0 : 1]) return; c[key] += d; changed();
  }
  function place(id, to) { const i = L.findIndex(c => c.编号 === id); if (i < 0 || to < 0 || to >= L.length || i === to) return; L.splice(to, 0, ...L.splice(i, 1)); changed(); }
  const shift = (id, d) => place(id, L.findIndex(c => c.编号 === id) + d);

  // ---------- 播放一段 ----------
  function stop() { film.pause(); $('clipPlay').textContent = '播放'; }
  function play() {
    if (!film.paused) return stop(); const c = cur(); if (!c) return; if (film.currentTime < c.从 - .05 || film.currentTime >= c.到 - .05) film.currentTime = c.从; $('clipPlay').textContent = '暂停'; film.play().catch(() => stop());
  }
  function watch() {                    // 剪掉的空档直接跳过；放到这一段的结尾就停
    const c = cur(); if (c && !film.paused && !film.seeking) { const t = film.currentTime, k = c.镜.findIndex(([a, e]) => t < e); if (k < 0) { stop(); film.currentTime = c.从; } else if (t < c.镜[k][0] - .02) film.currentTime = c.镜[k][0]; }
    if (!film.paused) requestAnimationFrame(watch);
  }
  film.onplay = watch; film.onended = stop; film.onclick = $('clipPlay').onclick = play;
  addEventListener('keydown', e => { if (e.code !== 'Space' || $('cardsPane').hidden || $('edit').hidden || $('frameBox').open || !D || D.blocked || e.target.tagName === 'INPUT') return; e.preventDefault(); if (!e.repeat) play(); });

  // ---------- 画面 ----------
  let F = null, R = null, grab = null; const stage = $('frameStage'), img = $('frameImg'), keep = $('frameKeep'), cut = $('frameCut');
  function openFrame(id) {
    stop(); const c = get(id); R = c.录屏; F = structuredClone(D.frames[R] || FULL); $('frameName').textContent = c.名字; img.onload = drawFrame; img.onerror = () => $('frameHint').textContent = '这一帧的画面读不出来。'; img.src = url(`/recs/${R}/frame?at=${c.帧}`); $('frameBox').showModal(); drawFrame();
  }
  function win() {                       // 裁完以后真正会用到的那一块，和引擎的算法一样：铺满画面，多出来的切掉
    const [t, b, l, r] = F.裁切, W = (img.naturalWidth || 16) * (1 - l - r), H = (img.naturalHeight || 9) * (1 - t - b), A = RATIO[D.ratio], w = Math.min(W, H * A), h = Math.min(H, W / A);
    return { W, H, w, h, x: clamp(F.中心[0] * W - w / 2, 0, W - w), y: clamp(F.中心[1] * H - h / 2, 0, H - h) };
  }
  const pos = (e, l, t, w, h) => { e.style.left = l * 100 + '%'; e.style.top = t * 100 + '%'; e.style.width = w * 100 + '%'; e.style.height = h * 100 + '%'; };
  function drawFrame() {
    if (!F) return; const [t, b, l, r] = F.裁切, q = win(), cw = 1 - l - r, ch = 1 - t - b; pos(cut, l, t, cw, ch); pos(keep, q.x / q.W, q.y / q.H, q.w / q.W, q.h / q.H);
    const free = q.W - q.w > 1 || q.H - q.h > 1; keep.classList.toggle('free', free); $('frameHint').textContent = (free ? '亮的部分留在成片里，可以拖动。' : '亮的部分留在成片里。') + '拖四边切黑边。对这段录屏的所有片段生效。';
  }
  function setFrame() { D.frames[R] = structuredClone(F); dirty.set(R, D.frames[R]); drawFrame(); saveFrame.changed(); }
  function edge(i, v) { F.裁切[i] = clamp(v, 0, .8 - F.裁切[i ^ 1]); }
  function slide(dx, dy) {                // 按画面里的像素挪动保留的那一块
    const q = win(); F.中心 = [q.W > q.w ? clamp((q.x + dx + q.w / 2) / q.W, 0, 1) : F.中心[0], q.H > q.h ? clamp((q.y + dy + q.h / 2) / q.H, 0, 1) : F.中心[1]];
  }
  for (const h of cut.querySelectorAll('button')) {
    const i = +h.dataset.i, s = i % 2 ? -1 : 1;
    h.onpointerdown = e => { if (e.button) return; e.preventDefault(); h.setPointerCapture(e.pointerId); grab = i; h.focus(); };
    h.onpointermove = e => { if (grab !== i) return; const r = img.getBoundingClientRect(), p = i < 2 ? (e.clientY - r.top) / r.height : (e.clientX - r.left) / r.width; edge(i, i % 2 ? 1 - p : p); drawFrame(); };
    h.onpointerup = h.onpointercancel = () => { if (grab === i) { grab = null; setFrame(); } };
    h.onkeydown = e => { const d = { ArrowUp: i < 2 && -1, ArrowDown: i < 2 && 1, ArrowLeft: i > 1 && -1, ArrowRight: i > 1 && 1 }[e.key]; if (d) { e.preventDefault(); edge(i, F.裁切[i] + d * s * .002); setFrame(); } };
  }
  keep.onpointerdown = e => { if (e.button) return; keep.setPointerCapture(e.pointerId); grab = [e.clientX, e.clientY]; };
  keep.onpointermove = e => { if (!Array.isArray(grab)) return; const k = img.naturalWidth / img.getBoundingClientRect().width; slide((e.clientX - grab[0]) * k, (e.clientY - grab[1]) * k); grab = [e.clientX, e.clientY]; drawFrame(); };
  keep.onpointerup = keep.onpointercancel = () => { if (Array.isArray(grab)) { grab = null; setFrame(); } };
  keep.onkeydown = e => { const d = { ArrowUp: [0, -1], ArrowDown: [0, 1], ArrowLeft: [-1, 0], ArrowRight: [1, 0] }[e.key]; if (d) { e.preventDefault(); slide(d[0] * 8, d[1] * 8); setFrame(); } };
  $('frameAuto').onclick = async () => {
    const r = R; $('frameAuto').disabled = true;
    try { const { crop } = await api(url(`/recs/${r}/bars`)); if (r !== R || !$('frameBox').open) return; if (crop.some(v => v)) { F.裁切 = crop; setFrame(); } else $('frameHint').textContent = '没有找到黑边。有的话可以自己拖四条边。'; } catch (e) { $('frameHint').textContent = e.message; } finally { $('frameAuto').disabled = false; }
  };
  $('frameReset').onclick = () => { F = structuredClone(FULL); setFrame(); }; $('frameClose').onclick = () => $('frameBox').close();

  // ---------- 整体 ----------
  let sure;
  const calm = () => { clearTimeout(sure); sure = null; $('cardsReset').textContent = '恢复自动排片'; };
  $('cardsReset').onclick = async () => {
    if (!sure) { $('cardsReset').textContent = '改动会清空，确定？'; sure = setTimeout(calm, 4000); return; }
    calm(); try { await save.flush(); await api(url('/cards'), { method: 'DELETE' }); ver++; await enter(); } catch (e) { toast(e.message); }
  };
  $('pace').onchange = async () => {
    const me = my; stop(); try { await save.flush(); const d = await post(url('/pace'), { pace: $('pace').value ? +$('pace').value : null }, 'PUT'); if (me !== my || !D) return; ver++; D = d; L = d.cards; loaded = ''; status('已保存'); } catch (e) { toast(e.message); } show();
  };
  $('cardsNext').onclick = () => tab('film');
  return { enter, leave };
})();
