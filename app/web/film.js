'use strict';
// 出片：选风格 -> 预览 -> 正式版
const film = (() => {
  let D = null, my = 0, timer, shown = '', saw = false;      // saw：看着它开始出片的，失败时要提醒
  const read = () => ({ 风格: document.querySelector('[name=style]:checked').value, 画面比例: $('ratio').value, 原声: +$('volume').value, 标题: $('title').value });
  const save = saver(() => post(url('/film'), read(), 'PUT')); savers.push(save);

  async function enter() {
    const me = ++my; clearTimeout(timer);
    try { for (const s of savers) await s.flush(); const d = await api(url('/film')); if (me !== my) return; const first = !D; D = d; if (first) fill(); show(); }
    catch (e) { if (me !== my) return; toast(e.message); }
    if (me !== my || !D) return;
    if (D.job.state === 'running') { saw = true; timer = setTimeout(enter, 500); }
    else { if (saw && D.job.state === 'error' && !D.job.cancelled) toast(D.job.error); saw = false; }
  }
  function leave() { my++; clearTimeout(timer); $('filmVideo').pause(); D = null; }
  function fill() {
    const o = D.options; document.querySelector(`[name=style][value="${o.风格}"]`).checked = true; $('ratio').value = o.画面比例; $('title').value = o.标题;
    $('volume').value = [0, .4, .8].reduce((a, b) => Math.abs(b - o.原声) < Math.abs(a - o.原声) ? b : a);
  }
  function show() {
    const p = D.plan, j = D.job, run = j.state === 'running', fresh = D.preview?.fresh;
    $('filmPlan').textContent = D.blocked || `${p.击杀} 次击杀，分成 ${p.段数} 段，约 ${p.时长} 秒。${p.提示.join('')}`;
    for (const e of document.querySelectorAll('#styles input, #ratio, #volume, #title')) e.disabled = run;
    $('doPreview').disabled = run || !!D.blocked; $('doFinal').disabled = run || !!D.blocked || !fresh;
    $('doPreview').classList.toggle('primary', !fresh); $('doFinal').classList.toggle('primary', !!fresh); $('doPreview').textContent = D.preview ? '重新出预览' : '出预览';
    $('filmHint').textContent = D.blocked || run ? '' : fresh ? '' : D.preview ? '改过设置，先重新出预览' : '看过预览才能出正式版';
    $('filmBusy').hidden = !run; $('filmBar').value = j.progress || 0; $('filmBusyText').textContent = `${j.final ? '正在出正式版' : '正在出预览'} ${Math.round((j.progress || 0) * 100)}%`;
    const last = D.final?.fresh ? D.final : D.preview, W = run || !last ? [] : last.warnings; $('filmWarn').replaceChildren(...W.map(t => { const l = document.createElement('li'); l.textContent = t; return l; }));
    $('filmDone').hidden = run || !D.final; $('filmName').textContent = D.final?.name || '';
    const k = run && !j.final ? '' : D.final?.fresh ? `final.mp4?${D.final.v}` : D.preview ? `preview.mp4?${D.preview.v}` : '', full = k && P + k;
    if (full !== shown) { shown = full; const x = $('filmVideo'); x.pause(); if (k) x.src = url('/film/' + k); else { x.removeAttribute('src'); x.load(); } x.hidden = !k; $('filmEmpty').hidden = !!k; }
  }
  async function act(what) {
    try { for (const s of savers) await s.flush(); if (savers.some(s => s.pending)) return toast('刚才的改动还没保存上，稍后再试。'); await api(url('/film/' + what), { method: 'POST' }); if (what === 'preview' || what === 'final') saw = true; } catch (e) { toast(e.message); }
    enter();
  }
  $('doPreview').onclick = () => { shown = '-'; $('filmVideo').pause(); $('filmVideo').removeAttribute('src'); $('filmVideo').load(); act('preview'); };
  $('doFinal').onclick = () => act('final'); $('filmCancel').onclick = () => act('cancel'); $('filmReveal').onclick = () => act('reveal');
  for (const e of document.querySelectorAll('#styles input, #ratio, #volume, #title')) e.onchange = async () => { save.changed(); await save.flush(); if (!save.pending && !$('filmPane').hidden) enter(); };
  return { enter, leave };
})();
