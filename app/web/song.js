'use strict';
// 找鼓点：重拍和 BPM。时间都是歌里的秒数，和引擎一致
const song = (() => {
  let S = null, buf = null, amp = null, ctx = null, songOut, clickOut, src = null, t0 = 0, from = 0, until = 0, loop = false, next = 0, timer, my = 0, left = 0, span = 6, raf = 0;
  const beat = () => 60 / S.bpm, save = saver(() => post(url('/song'), { drop: S.drop, bpm: S.bpm }, 'PUT'));
  savers.push(save);
  const time = s => `${Math.floor(s / 60)}:${(s % 60).toFixed(3).padStart(6, '0')}`;

  // ---------- 选歌 ----------
  function busy(t, x = '') { $('songEdit').hidden = true; $('songDrop').hidden = false; $('songTitle').textContent = t; $('songText').textContent = x; $('songPick').hidden = $('songHint').hidden = true; }
  function idle() { $('songEdit').hidden = true; $('songDrop').hidden = false; $('songTitle').textContent = '还没有选歌'; $('songText').textContent = ''; $('songPick').hidden = $('songHint').hidden = false; }
  async function load(d) {
    stop(); const me = ++my; S = d; buf = amp = null; if (!d) return idle();
    busy('正在打开这首歌', d.name);
    try {
      const r = await fetch(url('/song/audio')); if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || '歌读不出来，请重试。');
      const raw = await r.arrayBuffer(); if (me !== my) return;
      ctx ??= setup(); const b = await ctx.decodeAudioData(raw); if (me !== my) return;
      buf = b; amp = shape(b); span = Math.min(12 * beat(), b.duration); look();
      $('songName').textContent = d.name; $('songDrop').hidden = true; $('songEdit').hidden = false; show();
    } catch (e) { if (me === my) { idle(); $('songTitle').textContent = '这首歌没打开'; $('songText').textContent = e.message; } }
  }
  async function choose(ask) {
    const old = S, me = ++my; stop(); await save.flush(); if (me !== my) return;
    if (save.pending) { toast('刚才的改动还没保存上，稍后再换歌。'); return S && buf ? 0 : load(S); }
    busy('正在找鼓点', '一首歌通常只要几秒。');
    try { const d = await ask(); if (me === my) load(d.cancelled ? old : d.song); }
    catch (e) { if (me === my) { toast(e.message); load(old); } }
  }
  const pick = () => choose(() => api(url('/song/pick'), { method: 'POST' }));
  const upload = f => choose(() => api(url('/song/upload'), { method: 'POST', headers: { 'X-File-Name': encodeURIComponent(f.name) }, body: f }));
  const open = path => choose(() => post(url('/song/open'), { path }));
  $('songPick').onclick = $('songChange').onclick = pick;

  // ---------- 播放：歌和节拍声在同一个时钟上，差不到一个采样 ----------
  function setup() {
    const c = new AudioContext({ sampleRate: 48000 }); songOut = c.createGain(); clickOut = c.createGain(); songOut.gain.value = .7; clickOut.gain.value = .5; songOut.connect(c.destination); clickOut.connect(c.destination); return c;
  }
  function click(at, strong) {
    const n = 960, b = ctx.createBuffer(1, n, 48000), x = b.getChannelData(0), f = strong ? 2000 : 1300; for (let i = 0; i < n; i++) x[i] = Math.cos(2 * Math.PI * f * i / 48000) * Math.exp(-i / 160) * (strong ? 1 : .6);
    const s = ctx.createBufferSource(); s.buffer = b; s.connect(clickOut); s.start(at); s.at = at; pending.push(s); s.onended = () => { pending = pending.filter(p => p !== s); };
  }
  let pending = [];
  function cancel(after) { for (const p of pending) if (p.at > after) { try { p.stop(); p.disconnect(); } catch {} } pending = pending.filter(p => p.at <= after); }
  async function play(a, b, again) {
    if (!buf) return; stop(); const me = my; await ctx.resume(); if (me !== my || $('songPane').hidden) return; halt();
    from = clamp(a, 0, buf.duration - .05); until = Math.min(b, buf.duration); loop = again; t0 = ctx.currentTime + .08; next = from;
    src = ctx.createBufferSource(); src.buffer = buf; src.connect(songOut); src.start(t0, from, until - from);
    pump(); timer = setInterval(pump, 25); $('audition').textContent = '停止'; tick();
  }
  function pump() {                    // 只提前 0.12 秒安排节拍声，边听边调马上生效
    const now = from + ctx.currentTime - t0;
    if (now >= until) { if (loop) audition(); else stop(); return; }
    const end = Math.min(until, now + .12), T = beat();
    for (let k = Math.ceil((next - S.drop) / T - 1e-9); S.drop + k * T < end; k++) { const s = S.drop + k * T; if (s >= next && $('ticks').checked && s >= now) click(t0 + s - from, k === 0 || k % 4 === 0); }
    next = Math.max(next, end);
  }
  function halt() { clearInterval(timer); cancelAnimationFrame(raf); if (src) { try { src.stop(); } catch {} src.disconnect(); src = null; } if (ctx) cancel(-1); }
  function stop() { halt(); $('audition').textContent = '试听重拍'; if (S && buf) draw(); }
  const audition = () => play(S.drop - 4 * beat(), S.drop + 8 * beat(), true);
  const at = () => src ? clamp(from + ctx.currentTime - (ctx.outputLatency || 0) - t0, from, until) : null;
  function tick() { if (!src) return; const p = at(); if (p < left || p > left + span) left = p - span * .1; draw(); raf = requestAnimationFrame(tick); }
  $('audition').onclick = () => src ? stop() : audition();
  $('late').onclick = () => { const T = beat(), k = Math.floor((Math.min(buf.duration, S.drop + 75) - 10 - S.drop) / T); if (k < 8) return toast('重拍后面太短，没有后段可听。'); play(S.drop + (k - k % 4) * T - .02, buf.duration, false); };

  // ---------- 调整 ----------
  function look() { left = S.drop - 4 * beat(); }
  function set(drop, bpm, jump) {
    if (!Number.isFinite(drop) || !Number.isFinite(bpm)) return show();
    if (bpm < 40 || bpm > 300) { show(); return toast('BPM 要在 40 到 300 之间。'); }
    if (drop < 0 || drop >= buf.duration) { show(); return toast(drop < 0 ? '前面没有更早的拍子了。' : '后面没有更晚的拍子了。'); }
    const same = drop === S.drop && bpm === S.bpm; S.drop = drop; S.bpm = bpm; if (same) return show(); save.changed();
    if (src) { const now = from + ctx.currentTime - t0; cancel(ctx.currentTime + .01); next = now + .01; if (jump && loop) audition(); }
    if (jump) look(); show();
  }
  const ms = n => set(Math.round((S.drop + n / 1000) * 1e4) / 1e4, S.bpm), beats = n => set(S.drop + n * beat(), S.bpm, true), tempo = b => set(S.drop, Math.round(b * 1000) / 1000);
  $('beatBack').onclick = () => beats(-1); $('beatFwd').onclick = () => beats(1);
  for (const b of document.querySelectorAll('[data-ms]')) b.onclick = () => ms(+b.dataset.ms);
  for (const b of document.querySelectorAll('[data-bpm]')) b.onclick = () => tempo(S.bpm + +b.dataset.bpm);
  $('dropAt').onchange = () => set(parseFloat($('dropAt').value), S.bpm, true); $('bpm').onchange = () => tempo(parseFloat($('bpm').value));
  $('half').onclick = () => tempo(S.bpm / 2); $('double').onclick = () => tempo(S.bpm * 2); $('whole').onclick = () => tempo(Math.round(S.bpm));
  $('songReset').onclick = () => set(S.auto.drops[0], S.auto.bpm, true); $('songDone').onclick = () => tab('marks'); $('ticks').onchange = () => { if (src && !$('ticks').checked) cancel(ctx.currentTime); };
  function show() {
    $('dropAt').value = S.drop.toFixed(3); $('bpm').value = +S.bpm.toFixed(3);
    const r = Math.round(S.bpm); $('whole').hidden = S.bpm === r || Math.abs(S.bpm - r) > .15; $('whole').textContent = `试试整数 ${r}`; $('whole').title = '很多歌的速度正好是整数';
    $('others').replaceChildren(...(S.auto.drops.length > 1 ? S.auto.drops : []).map((d, i) => { const b = document.createElement('button'); b.textContent = `${i ? '备选' : '首选'} ${time(d).slice(0, -1)}`; b.classList.toggle('on', Math.abs(d - S.drop) < beat() / 2); b.onclick = () => set(d, S.bpm, true); return b; }));
    draw();
  }
  addEventListener('keydown', e => {
    if ($('edit').hidden || $('songPane').hidden || $('songEdit').hidden) return;
    if (e.target.tagName === 'INPUT' && e.target.type === 'number') { if (e.key === 'Enter') e.target.blur(); return; }
    if (e.ctrlKey || e.metaKey || e.altKey) return; let f;
    if (e.code === 'Space') f = () => { if (!e.repeat) $('audition').onclick(); };
    else if (e.code === 'ArrowLeft') f = () => ms(e.shiftKey ? -10 : -1);
    else if (e.code === 'ArrowRight') f = () => ms(e.shiftKey ? 10 : 1);
    else if (e.code === 'ArrowUp') f = () => beats(-1);
    else if (e.code === 'ArrowDown') f = () => beats(1);
    if (f) { e.preventDefault(); f(); }
  });

  // ---------- 波形 ----------
  function shape(b) {                  // 每 64 个采样取一个最大值，画整首歌时不用再扫一遍
    const L = b.getChannelData(0), R = b.numberOfChannels > 1 ? b.getChannelData(1) : L, n = Math.ceil(L.length / 64), p = new Float32Array(n); let top = 1e-6;
    for (let i = 0; i < L.length; i++) { const a = Math.max(Math.abs(L[i]), Math.abs(R[i])), k = i >> 6; if (a > p[k]) p[k] = a; if (a > top) top = a; }
    for (let i = 0; i < n; i++) p[i] /= top; return p;
  }
  function surface(c) {
    const w = c.clientWidth, h = c.clientHeight, k = devicePixelRatio || 1; if (!w) return null;
    if (c.width !== Math.round(w * k) || c.height !== Math.round(h * k)) { c.width = Math.round(w * k); c.height = Math.round(h * k); }
    const g = c.getContext('2d'); g.setTransform(k, 0, 0, k, 0, 0); g.clearRect(0, 0, w, h); return { g, w, h };
  }
  function wave(o, a, n, top) {
    const { g, w, h } = o, r = 48000 / 64; g.fillStyle = C.wave;
    for (let x = 0; x < w; x++) { const i = Math.max(0, Math.floor((a + x / w * n) * r)), j = Math.max(i + 1, Math.floor((a + (x + 1) / w * n) * r)); let m = 0; if (a + x / w * n >= 0) for (let q = i; q < j && q < amp.length; q++) if (amp[q] > m) m = amp[q]; const y = m * (h - top) * .92; g.fillRect(x, top + (h - top - y) / 2, 1, y); }
  }
  const A = $('songAll'), Z = $('songZoom'), Q = $('close'), WIDE = .1;
  let grab = null;
  function draw() {
    if (!S || !buf || $('songPane').hidden) return; const T = beat(), p = at(); let o;
    $('songTime').textContent = p === null ? '' : `${time(p).slice(0, -2)} · 第 ${Math.floor((p - S.drop) / T + 1e-6)} 拍`;
    if (o = surface(A)) { wave(o, 0, buf.duration, 0); const X = s => s / buf.duration * o.w; o.g.strokeStyle = C.dim; o.g.strokeRect(X(left) + .5, .5, Math.max(3, X(span)), o.h - 1); o.g.fillStyle = C.mark; o.g.fillRect(X(S.drop) - 1, 0, 2, o.h); if (p !== null) { o.g.fillStyle = C.text; o.g.fillRect(X(p), 0, 1, o.h); } }
    if (o = surface(Z)) {
      wave(o, left, span, 20); const { g, w, h } = o, X = s => (s - left) / span * w, every = [1, 4, 16, 64, 256].find(q => q * T / span * w > 14) || 1024; g.font = '12px sans-serif';
      for (let k = Math.ceil((left - S.drop) / T / every) * every; S.drop + k * T < left + span; k += every) { const s = S.drop + k * T, x = X(s); if (s < 0 || s > buf.duration) continue; const big = k % (4 * every) === 0 || k % 4 === 0; g.fillStyle = k === 0 ? C.mark : big ? C.text : C.dim; g.fillRect(x - (k === 0 ? 1.5 : .5), k === 0 ? 0 : 16, k === 0 ? 3 : 1, h); if (k === 0 || big) g.fillText(k === 0 ? '重拍' : `${k} 拍`, x + 5, 13); }
      if (p !== null) { g.fillStyle = C.text; g.fillRect(X(p), 0, 1, h); }
    }
    if (o = surface(Q)) {
      const c = grab ? grab.mid : S.drop, { g, w, h } = o, L = buf.getChannelData(0), R = buf.numberOfChannels > 1 ? buf.getChannelData(1) : L, i0 = Math.round((c - WIDE) * 48000), n = WIDE * 2 * 48000; let top = 1e-6;
      for (let i = Math.max(0, i0); i < i0 + n && i < L.length; i++) top = Math.max(top, Math.abs(L[i] + R[i]) / 2);
      g.fillStyle = C.wave;                                       // 这么近时画真实的波形，能看清鼓声从哪里开始
      for (let x = 0; x < w; x++) { let lo = 1, hi = -1; for (let i = i0 + Math.floor(x / w * n); i <= i0 + Math.floor((x + 1) / w * n); i++) if (i >= 0 && i < L.length) { const y = (L[i] + R[i]) / 2 / top; if (y < lo) lo = y; if (y > hi) hi = y; } if (hi >= lo) g.fillRect(x, h / 2 - hi * h * .45, 1, Math.max(1, (hi - lo) * h * .45)); }
      const X = s => (s - c + WIDE) / WIDE / 2 * w; g.fillStyle = C.mark; g.fillRect(X(S.drop) - 1, 0, 2, h);
    }
  }
  const spot = (c, e, a, n) => { const r = c.getBoundingClientRect(); return a + (e.clientX - r.left) / r.width * n; };
  A.onclick = e => { const s = spot(A, e, 0, buf.duration); left = s - span * .1; play(s, buf.duration, false); };
  Z.onclick = e => play(Math.max(0, spot(Z, e, left, span)), buf.duration, false);
  Z.addEventListener('wheel', e => { e.preventDefault(); const f = spot(Z, e, left, span), u = (f - left) / span; span = clamp(span * Math.exp(clamp(e.deltaY, -200, 200) * .002), .2, buf.duration); left = f - u * span; draw(); }, { passive: false });
  Q.onpointerdown = e => { if (e.button) return; Q.setPointerCapture(e.pointerId); grab = { mid: S.drop, x: e.clientX, drop: S.drop }; };
  Q.onpointermove = e => { if (!grab) return; const d = grab.drop + (e.clientX - grab.x) / Q.getBoundingClientRect().width * WIDE * 2; set(clamp(Math.round(d * 1e4) / 1e4, 0, buf.duration - .001), S.bpm); };
  Q.onpointerup = Q.onpointercancel = () => { grab = null; draw(); };
  new ResizeObserver(draw).observe($('songEdit'));

  return { load, upload, open, draw, stop, close() { my++; stop(); S = buf = amp = null; }, debug: () => ({ S, buf, ctx, songOut, clickOut, from, t0 }) };
})();
