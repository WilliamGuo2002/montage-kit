# 卡点精度测试：真的用引擎出片，再从成片里量“击杀画面出现”和“鼓点响起”差多少，不能超过一帧
import json, os, subprocess, sys, wave

import numpy as np
import pytest

from clips import H, ROOT, W, make
import marks
from common import SR, analyze, read_audio, run_ff
from montage import Project

PEAK = .1         # 画面变化超过 10% 就算“看得见”


# ---------- 素材 ----------
def recording(path, kills, fps=60, seconds=12, keep=None):
    """每次击杀，画面在黑和白之间翻转，同时响一声。返回每次击杀真正的秒数"""
    frames = [round(k * fps) for k in kills]
    if keep:
        frames = [next(i for i in range(f, f + 60) if keep[1](i)) for f in frames]
    dark, light = (np.full((H, W, 3), v, np.uint8) for v in (40, 200))
    when = '+'.join(f'between(t,{f / fps:.6f},{f / fps + .02:.6f})' for f in frames)
    make(path, fps=fps, seconds=seconds, keep=keep, draw=lambda i: light if sum(i >= f for f in frames) % 2 else dark,
         sound=f"aevalsrc='.8*sin(2*PI*1500*t)*({when})':s=48000", out=('-c:a', 'pcm_s16le'))
    return [f / fps for f in frames]


def song(path, bpm, drop, seconds, kick=False, sweep=0):
    """每一拍响一下的歌。kick：低音鼓，重拍之前很轻，给自动分析用；sweep：鼓声开头从高音滑下来"""
    x = np.zeros(int(seconds * SR), np.float32); T = 60 / bpm; k = -int(drop / T)
    q = np.arange(int(.2 * SR)) / SR if kick else np.arange(int(.01 * SR)) / SR
    hit = np.sin(2 * np.pi * (55 * q + sweep * (1 - np.exp(-q * 30)))) * np.exp(-q * 14) if kick else np.sin(2 * np.pi * 3000 * q) * np.exp(-q * 400)
    while (t := drop + k * T) < seconds - .3:
        i = round(t * SR); x[i:i + len(hit)] += hit * (.8 if k >= 0 or not kick else .04); k += 1
    with wave.open(path, 'wb') as o:
        o.setnchannels(1); o.setsampwidth(2); o.setframerate(SR); o.writeframes((x * 32767).astype('<i2').tobytes())


# ---------- 从成片里量 ----------
def light(path):
    """成片每一帧画面正中的亮度"""
    r = run_ff(['-i', path, '-an', '-fps_mode', 'passthrough', '-vf', 'crop=iw/4:ih/4,scale=16:16:flags=area,format=gray', '-f', 'rawvideo', '-'])
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, 256).mean(1)


def sound(path):
    """成片的声音。故意不用引擎的 read_audio，免得它有错时测试跟着错"""
    return np.frombuffer(run_ff(['-i', path, '-vn', '-ac', 1, '-ar', SR, '-f', 's16le', '-']).stdout, np.int16).astype(np.float32) / 32768


def onset(x, t, reach=.15):
    """t 附近声音响起的瞬间；没有就返回 None"""
    a = max(0, int((t - reach) * SR)); s = np.abs(x[a:int((t + reach) * SR)])
    return (a + int(np.argmax(s > .3 * s.max()))) / SR if len(s) and s.max() > .05 else None


def turn(L, i, reach):
    """第 i 帧附近的明暗翻转：(刚看得见的帧, 完全变过去的帧)"""
    a, b = max(0, i - reach), min(len(L) - 1, i + reach); p = (L[a:b + 1] - L[a]) / (L[b] - L[a])
    return a + int(np.argmax(p > PEAK)), a + int(np.argmax(p > 1 - PEAK))


def render(tmp, segs, fps=60, bpm=130., drop=2.5, seconds=60, preview=True, music=None, **more):
    song(str(tmp / 'bgm.wav'), bpm, drop, seconds)
    c = {'类型': '混剪', '输出': '成片.mp4', '帧率': fps, '特效强度': 0, '闪白强度': 0, '音乐': {'文件': 'bgm.wav', '重拍在第几秒': drop, 'BPM': round(bpm, 2), **(music or {})}, '片段': segs, **more}
    (tmp / 'config.yaml').write_text(json.dumps(c, ensure_ascii=False), 'utf-8')          # JSON 也是合法的 YAML
    p = Project(str(tmp / 'config.yaml'), preview); out = str(tmp / 'out.mp4'); p.render(out)
    return p, out


def errors(p, out):
    """每次击杀：(第几拍, 速度, 画面刚出现差几帧, 画面完全出现差几帧)。负数是早了"""
    L, x = light(out), sound(out); R = []
    for sh in p.shots:
        for q in range(1, len(sh['an']) - 1):
            (x0, y0), (_, b), (x2, y2) = sh['an'][q - 1:q + 2]; h = sh['an'][q][0]; t = p.t(b); beat = onset(x, t) if abs(b - round(b)) < 1e-6 else t
            assert beat is not None, f'第 {b} 拍没有鼓点'
            v = (h - x0) / ((b - y0) * p.T); gap = min(b - y0, y2 - b) * p.T
            first, full = turn(L, int(t * p.fps), max(3, min(12, int(gap * p.fps * .8))))
            R.append((b, round(v, 2), round((first / p.fps - beat) * p.fps, 2), round((full / p.fps - beat) * p.fps, 2)))
    assert R
    return R


def ok(R):
    print('\n拍  速度  刚出现  完全出现（帧）', *R, sep='\n'); bad = [r for r in R if max(abs(r[2]), abs(r[3])) > 1]
    assert not bad, f'超过一帧：{bad}'


def speeds(kills, v, T, name='录屏.mkv', n=4):
    """一个片段，击杀前后都以 v 倍速播放"""
    f = marks.seconds(round(kills * 60)); a = marks.seconds(round((f - n * T * v) * 60))
    return {'文件': name, '从': a, '到': f + n * T * v, '拍数': 2 * n, '高光': [f]}


# ---------- 测试 ----------
IRREGULAR = ('gt(mod(n*n*7+n*3,17),5)', lambda i: (i * i * 7 + i * 3) % 17 > 5)


@pytest.mark.parametrize('out_fps', [30, 60])
@pytest.mark.parametrize('src', [dict(fps=30), dict(fps=60), dict(fps=120), dict(fps=60, keep=IRREGULAR)], ids=['src30', 'src60', 'src120', 'srcvfr'])
def test_kill_lands_on_beat(tmp_path, src, out_fps):
    """慢放、原速、快放，击杀都砸在鼓点上"""
    k, = recording(str(tmp_path / '录屏.mkv'), [6.], **src); T = 60 / 130
    ok(errors(*render(tmp_path, [speeds(k, v, T) for v in (.3, .4, .5, .7, .9, 1, 1.3, 2, 2.5)], out_fps)))


def test_many_kills_in_one_clip(tmp_path):
    """一段里连续击杀，每一下都要准"""
    K = recording(str(tmp_path / '录屏.mkv'), [2.13, 3.4, 3.95, 5.72, 7.01, 9.88])
    ok(errors(*render(tmp_path, [{'文件': '录屏.mkv', '从': marks.seconds(60), '到': 11, '高光': [marks.seconds(round(k * 60)) for k in K]}])))


def test_any_start_time(tmp_path):
    """手写的“从”可以是任意秒数"""
    k, = recording(str(tmp_path / '录屏.mkv'), [6.]); r = np.random.default_rng(2)
    ok(errors(*render(tmp_path, [{'文件': '录屏.mkv', '从': round(float(a), 4), '到': 7.4, '高光': [k]} for a in [*r.uniform(4, 5.4, 12), 4.1667, 4.9667]])))


def test_with_opening(tmp_path):
    k, = recording(str(tmp_path / '录屏.mkv'), [6.]); T = 60 / 97.3
    ok(errors(*render(tmp_path, [speeds(k, v, T) for v in (.5, 1)], bpm=97.3, drop=5.123, 开场={'标题': '开场', '视频': {'文件': '录屏.mkv', '从': 1}})))


def test_long_and_looped_song(tmp_path):
    """两分钟的成片，歌中途循环，BPM 只写两位小数，最后也不能漂"""
    k, = recording(str(tmp_path / '录屏.mkv'), [6.]); bpm = 129.954; T = 60 / bpm
    p, out = render(tmp_path, [speeds(k, 1, T, n=8)] * 16, 30, bpm=bpm, seconds=70); assert p.END > 110 and any('循环' in w for w in p.warn); ok(errors(p, out))


def test_full_quality(tmp_path):
    k, = recording(str(tmp_path / '录屏.mkv'), [6.])
    ok(errors(*render(tmp_path, [speeds(k, v, 60 / 130, n=2) for v in (.4, 1)], preview=False)))


def test_hit_effect_is_on_beat(tmp_path):
    """闪白特效也要和鼓点同时"""
    make(str(tmp_path / '录屏.mkv'), seconds=8, draw=lambda i: np.full((H, W, 3), 40, np.uint8)); T = 60 / 130; s = speeds(5., 1, T); s['闪白'] = 0
    p, out = render(tmp_path, [s], **{'闪白强度': 1, '特效强度': .5}); L, x = light(out), sound(out); t = p.t(4); i = int(t * 60)
    first = i - 6 + int(np.argmax(L[i - 6:i + 6] > L[i - 6] + 15)); assert abs(first / 60 - onset(x, t)) * 60 <= 1


def test_kill_sound_is_on_beat(tmp_path):
    """游戏原声里的击杀声，变速后也砸在鼓点上"""
    k, = recording(str(tmp_path / '录屏.mkv'), [6.]); T = 60 / 130; V = (.3, .5, .7, 1, 1.3, 2, 2.5)
    p, out = render(tmp_path, [dict(speeds(k, v, T), 原声=1) for v in V], music={'音量': 0}); x = sound(out); R = []
    for v, sh in zip(V, p.shots):
        o = onset(x, p.t(sh['an'][1][1])); R.append((v, None if o is None else round((o - p.t(sh['an'][1][1])) * 60, 2)))
    print(R); assert all(e is not None and abs(e) <= 1 for _, e in R), R


@pytest.mark.parametrize('bpm', [92.3, 110., 128., 129.95, 145.7, 170.])
def test_auto_bpm_does_not_drift(tmp_path, bpm):
    """自动找的重拍和 BPM，用到一分钟后误差仍在 60 帧的一帧以内"""
    p = str(tmp_path / 'a.wav'); song(p, bpm, 14.2, 90, kick=True); r = analyze(p); T = 60 / bpm; n = round(60 / T)
    e0 = (r['drops'][0] - 14.2) * 60; e = (r['drops'][0] + n * 60 / r['bpm'] - 14.2 - n * T) * 60
    print(bpm, r['bpm'], r['drops'], round(e0, 2), round(e, 2)); assert abs(e0) <= 1 and abs(e) <= 1


@pytest.mark.parametrize('kills', [[5., 7.], [5., 5.]], ids=['at_end', 'same_time'])
def test_never_hangs(tmp_path, kills):
    recording(str(tmp_path / '录屏.mkv'), [5.], seconds=8); song(str(tmp_path / 'bgm.wav'), 130, 2, 30)
    c = {'类型': '混剪', '输出': 'a.mp4', '音乐': {'文件': 'bgm.wav', '重拍在第几秒': 2, 'BPM': 130}, '片段': [{'文件': '录屏.mkv', '从': 4, '到': 7, '高光': kills, '原声': 1}]}
    (tmp_path / 'config.yaml').write_text(json.dumps(c, ensure_ascii=False), 'utf-8')
    subprocess.run([sys.executable, '-X', 'utf8', os.path.join(ROOT, 'tool', 'run.py'), str(tmp_path / 'config.yaml'), '--preview'], check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=20)


@pytest.mark.parametrize('ext', ['wav', 'mp3', 'm4a', 'mkv'])
def test_song_format_does_not_shift_beats(tmp_path, ext):
    """同一首歌换个格式，引擎读到的鼓点位置不能变"""
    a, b = str(tmp_path / 'a.wav'), str(tmp_path / f'b.{ext}'); song(a, 120, .5, 8); run_ff(['-i', a, *([] if ext in ('wav', 'mp3') else ['-c:a', 'aac']), b])
    assert abs(onset(read_audio(b, 0, ch=1), 2.) - 2.) < .002


@pytest.mark.xfail(strict=True, reason='已知：鼓声开头带高音滑音时，自动重拍会晚约 19 毫秒。留给第 3 步的试听和毫秒级微调')
def test_auto_drop_with_sweeping_kick(tmp_path):
    p = str(tmp_path / 'a.wav'); song(p, 128, 14.2, 60, kick=True, sweep=6); assert abs(analyze(p)['drops'][0] - 14.2) * 60 <= 1
