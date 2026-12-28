# 卡点混剪：读配置 -> 对齐鼓点 -> 出片
import os, sys, math, wave, tempfile
import cv2, numpy as np
from common import *

VOICE = 'highpass=f=70,acompressor=threshold=0.08:ratio=5:attack=4:release=90:makeup=5,alimiter=limit=0.9:level=1'
RATIOS = {'横版': (1920, 1080), '竖屏留边': (1080, 1920), '竖版': (1080, 1920), '方形': (1080, 1080)}

def num(d, k, default=None, what=''):
    v = d.get(k, default)
    if v is None: raise KitError(f'{what}缺少“{k}”。')
    return sec(v, f'{what}的“{k}”')
def lst(v): return [] if v is None else v if isinstance(v, list) else [v]

class Reader:
    """顺着时间读一段视频，自动处理黑边、裁切、可变帧率"""
    FPS = 60
    def __init__(s, path, a, b, w, h, crop, zoom=1., center=(.5, .5), cuts=()):
        a = max(0., math.floor(a * s.FPS + .02) / s.FPS - .0005)      # 对齐到整帧再提前一点点，第一帧才不会漏，后面也不会整段错一帧
        z = max(1., zoom); W, H = round(w * z / 2) * 2, round(h * z / 2) * 2; vf = []
        if crop: t, bt, l, r = crop; vf.append(f'crop=iw-{l + r}:ih-{t + bt}:{l}:{t}')
        cx, cy = center
        vf += [f'fps={s.FPS}', f'scale={W}:{H}:force_original_aspect_ratio=increase:flags=bicubic',
               f"crop={w}:{h}:'min(max({cx}*iw-ow/2,0),iw-ow)':'min(max({cy}*ih-oh/2,0),ih-oh)'"]
        s.w, s.h, s.i = w, h, -1; s.cur = s.prev = None; s.a = a; s.cuts = {round((c - a) * s.FPS) for c in cuts}
        s.p = subprocess.Popen([ffmpeg(), '-hide_banner', '-loglevel', 'error', '-ss', f'{a:.4f}', '-t', f'{b - a + .3:.4f}', '-i', path, '-an', '-vf', ','.join(vf),
                                '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        s.name = os.path.basename(path)
    def _next(s):
        n = s.w * s.h * 3; b = s.p.stdout.read(n) if s.p else b''
        if len(b) < n:
            if s.cur is None: raise KitError(f'{s.name} 在 {s.a:.2f} 秒处读不到画面，检查时间有没有超出视频长度。')
            s.i += 1; s.prev = s.cur; return
        s.prev = s.cur; s.cur = np.frombuffer(b, np.uint8).reshape(s.h, s.w, 3); s.i += 1
    def get(s, t, blend=False):
        k = max(0., (t - s.a) * s.FPS); i = int(k + .02)                # 到了时间才换下一帧
        if blend and k - i > .05 and i + 1 not in s.cuts: i += 1        # 慢放时混合前后两帧；击杀那一帧不提前露出来
        else: blend = False
        while s.i < i: s._next()
        f = i - k
        return cv2.addWeighted(s.prev, f, s.cur, 1 - f, 0) if blend and f > .02 and s.prev is not None and s.i == i else s.cur
    def close(s):
        if s.p: s.p.stdout.close(); s.p.kill(); s.p.wait(); s.p = None

class Project:
    def __init__(s, path, preview=False):
        s.dir = os.path.dirname(os.path.abspath(path)); c = s.c = load_yaml(path); s.warn = []; s.preview = preview
        r = c.get('画面比例', '横版')
        if r not in RATIOS: raise KitError(f'“画面比例”只能是：{"、".join(RATIOS)}')
        s.ratio = r; W, H = RATIOS[r]; sc = .4 if preview else 1; W, H = round(W * sc / 2) * 2, round(H * sc / 2) * 2
        s.W, s.H = W, H; wide = yes(c.get('宽银幕黑边')); s.fps = int(c.get('帧率', 30))
        s.ww, s.wh = W, H
        if r == '竖屏留边': s.wh = round(W * (800 / 1920 if wide else 9 / 16) / 2) * 2
        elif wide and r == '横版': s.wh = round(H * 800 / 1080 / 2) * 2
        s.wx, s.wy = 0, (H - s.wh) // 2
        s.u = (H / 1080 if r == '横版' else W / 1080 * .92); s.fxu = W / 1920
        fx = float(c.get('特效强度', 1)); s.fx = fx; s.pulse = float(c.get('每拍脉冲', 1)) * fx; s.fl = float(c.get('闪白强度', 1))
        s.music(); s.build()
    # ---- 素材 ----
    def media(s, name, what='视频'):
        return find(s.dir, name, what)
    def crop(s, name):
        v = (s.c.get('素材裁切') or {}).get(name)
        if v is None: return None
        if not (isinstance(v, list) and len(v) == 4): raise KitError(f'“素材裁切”里 {name} 要写成 [上, 下, 左, 右] 四个像素数。')
        return [int(q) for q in v]
    # ---- 音乐 ----
    def music(s):
        m = s.c.get('音乐') or {}; s.mp = s.media(m.get('文件'), '音乐'); s.mdur = media_info(s.mp)[0]
        drop, bpm = m.get('重拍在第几秒'), m.get('BPM')
        if drop is None or bpm is None:
            print('没填重拍或 BPM，自动分析中……'); r = analyze(s.mp); drop = r['drops'][0] if drop is None else drop; bpm = r['bpm'] if bpm is None else bpm
            print(f'  自动结果：重拍 {drop} 秒，{bpm} BPM。建议用 beats.bat 核对一下。')
        s.T = 60 / float(bpm); s.drop = sec(drop, '“重拍在第几秒”'); s.hasopen = bool(s.c.get('开场'))
        s.m0 = sec(m.get('从第几秒开始', max(0, s.drop - 6 * s.T) if s.hasopen else s.drop), '“从第几秒开始”'); s.D = s.drop - s.m0
        if s.D < 0: raise KitError('“从第几秒开始”不能晚于重拍。')
        if s.hasopen and s.D < .8: raise KitError('有开场时，音乐要从重拍前至少 1 秒开始。')
        s.mvol = float(m.get('音量', 1))
    def t(s, beat): return s.D + beat * s.T
    # ---- 时间线 ----
    def build(s):
        T = s.T; s.shots = []; s.segs = []; s.hits = []; s.booms = []; s.mutes = []; b = 0.
        P = lst(s.c.get('片段'))
        if not P: raise KitError('“片段”是空的，至少要有一段。')
        for n, g in enumerate(P, 1):
            w = f'第 {n} 个片段'; name = g.get('名字', w); shots = lst(g.get('镜头')) or [g]; seg = dict(b0=b, g=g, name=name, no=n); acc = None
            if g.get('语音'):
                seg['vf'] = s.media(g['语音'], '语音'); full = media_info(seg['vf'])[0]; vs = num(g, '语音从', 0, w); ve = min(full, num(g, '语音到', full, w)); vd = ve - vs
                if vd <= 0: raise KitError(f'{w}：“语音到”要大于“语音从”，而且不能超过语音长度 {full:.2f} 秒。')
                acc = num(g, '重音在第几秒', vs + vd * .6, w) - vs
                if not 0 <= acc <= vd: raise KitError(f'{w}：“重音在第几秒”不在语音范围 {vs:.2f}–{ve:.2f} 秒内。')
                seg['vd'] = vd; seg['vs'] = vs
            free = [q for q in shots if q.get('拍数') is None]; total = g.get('拍数'); fixed = sum(float(q['拍数']) for q in shots if q.get('拍数') is not None)
            ab = g.get('重音落在第几拍')
            if acc is not None and ab is None: ab = math.ceil(acc / T - .05) or 1
            if total is None and acc is not None and free: total = ab + math.ceil((seg['vd'] - acc) / T) + 1
            b1 = b
            for j, q in enumerate(shots, 1):
                ww = f'{name} 的第 {j} 个镜头'; f = q.get('文件') or g.get('文件'); p = s.media(f, ww + '的视频'); dur = media_info(p)[0]
                a = num(q, '从', None, ww); H = sorted({sec(h, ww + '的“高光”') for h in lst(q.get('高光'))}); spd = float(q.get('速度', 1))
                k = q.get('拍数'); e = q.get('到')
                if e is None: e = min(dur, max((H[-1] + .8) if H else 0, a + (float(k) * T * spd if k else 4 * T)))
                e = sec(e, ww + '的“到”')
                if a >= dur: raise KitError(f'{ww}：从 {a:g} 秒开始，但视频只有 {dur:.1f} 秒。')
                if e <= a: raise KitError(f'{ww}：“到”要大于“从”。')
                if e > dur + .05: s.warn.append(f'{ww}：“到 {e}”超出视频长度 {dur:.1f} 秒，最后会定格。')
                if any(not a <= h <= e for h in H): raise KitError(f'{ww}：“高光”的时间要在“从”和“到”之间。')
                if k is None: k = (float(total) - fixed) / len(free) if total is not None and q is not g else float(total) if total is not None else max(1, round((e - a) / spd / T), len(H) + (1 if H else 0))
                k = float(k)
                if k <= 0: raise KitError(f'{ww}：分到的拍数是 {k:g}，检查“拍数”加起来有没有超。')
                an = s.anchors(a, e, b1, k, H, ww); sh = dict(p=p, f=f, a=a, e=e, b0=b1, b1=b1 + k, an=an, q=q, seg=seg, no=j, vol=float(q.get('原声', g.get('原声', 0))), slow=q.get('变速') == '先快后慢', has=None)
                for h, hb in an[1:-1]: s.hits.append((s.t(hb), float(q.get('高光力度', .7)), .4))
                s.shots.append(sh); b1 += k
            seg['b1'] = b1
            if total is not None and abs(b1 - b - float(total)) > .01: s.warn.append(f'{name}：镜头加起来是 {b1 - b:g} 拍，和“拍数” {float(total):g} 不一致，按镜头的算。')
            if acc is not None:
                seg['acc'] = s.t(b + ab); seg['v0'] = seg['acc'] - acc
                if seg['v0'] < -.01: raise KitError(f'{name}：台词放不下，把“重音落在第几拍”调大。')
                last = s.segs[-1] if s.segs else None
                if last and last.get('v0') is not None and last['v0'] + last['vd'] > seg['v0'] + .15: s.warn.append(f'{name}的台词和上一段的尾音重叠了，可以把“重音落在第几拍”调大一点。')
                s.hits.append((seg['acc'], float(g.get('重音力度', 1)), 1.))
            for q in lst(g.get('重击在第几拍')): s.hits.append((s.t(b + float(q)), 1., 1.))
            if g.get('轰鸣在第几拍') is not None: s.booms.append(s.t(b + float(g['轰鸣在第几拍'])))
            if g.get('静音拍'):
                x, y = map(float, g['静音拍']); seg['mute'] = (s.t(b + x), s.t(b + y)); s.mutes.append(seg['mute'])
            s.segs.append(seg); b = b1
        e = s.c.get('结尾'); s.bend = b; s.b_all = b + (float(e.get('拍数', 5)) if e else 0); s.END = s.t(s.b_all)
        s.hits.sort()
    def anchors(s, a, e, b0, k, H, ww):
        """高光（击杀瞬间）-> 整拍。返回 [(素材秒, 第几拍)…]，中间自动变速"""
        out = [(a, b0)]; prev = b0
        for i, h in enumerate(H):
            left = len(H) - i - 1; ideal = b0 + (h - a) / (e - a) * k; end = b0 + k
            for step in (1, .5, .25):
                lo = math.floor(prev / step + 1e-6) * step + step; hi = math.ceil(end / step - 1e-6) * step - step * (left + 1)
                if i == 0 and h - a < .12: lo = math.ceil(b0 / step - 1e-6) * step
                if hi >= lo: b = min(max(round(ideal / step) * step, lo), hi); break
            else: raise KitError(f'{ww}：高光太多，{k:g} 拍放不下，把“拍数”调大。')
            if b > prev: out.append((h, b)); prev = b
            else: out[0] = (h, b0); s.hits.append((s.t(b0), .7, .4))
        out.append((e, b0 + k))
        for (x0, y0), (x1, y1) in zip(out, out[1:]):
            v = (x1 - x0) / max(1e-6, (y1 - y0) * s.T)
            if v > 2.5 or v < .3: s.warn.append(f'{ww}：{x0:.2f}–{x1:.2f} 秒这段变成 {v:.1f} 倍速，看着会明显{"快进" if v > 1 else "慢放"}。可以改“从/到/拍数”。')
        return out
    def src(s, sh, t):
        b = (t - s.D) / s.T
        if sh['slow'] and len(sh['an']) == 2:
            u = min(1, max(0, (b - sh['b0']) / (sh['b1'] - sh['b0']))); return sh['a'] + (1 - (1 - u) ** 2.2) * (sh['e'] - sh['a'])
        return float(np.interp(b, [q[1] for q in sh['an']], [q[0] for q in sh['an']]))
    # ---- 声音 ----
    def audio(s, out):
        n = int((s.END + .02) * SR); X = lambda q: int(q * SR); M = read_audio(s.mp, 0); m0 = X(s.m0); A = np.zeros((n, 2), np.float32); T = s.T
        # 音乐不够长时，在整 4 拍处跳回听起来最像的位置
        at, src = 0, m0; F = X(.006); jumps = 0
        while at < n:
            have = len(M) - src - X(.08)
            if have >= n - at: A[at:] = M[src:src + n - at]; break
            nb = math.floor((src + have) / SR / T - s.drop / T + 1e-6); nb -= nb % 4; cut = X(s.drop + nb * T); 
            if cut <= src or nb < 8: s.warn.append('音乐太短，后面会没有声音。换长一点的音乐。'); A[at:at + max(0, have)] = M[src:src + max(0, have)]; break
            sp = lambda q: np.log(np.abs(np.fft.rfft(M[X(s.drop + q * T) - X(4 * T):X(s.drop + q * T)].mean(1)))[20:6000] + 1)
            ref = sp(nb); best = max((q for q in range(4, nb - 3, 4)), key=lambda q: np.corrcoef(ref, sp(q))[0, 1] - .002 * q)
            L = min(cut - src, n - at); A[at:at + L] = M[src:src + L]; e = min(F, n - at - L)
            nx = X(s.drop + best * T); tail = M[cut:cut + e].copy(); at += L; src = nx; jumps += 1
            if at < n:
                r = np.linspace(0, 1, max(1, e))[:, None]; M2 = M[src:src + e] * r + tail * (1 - r); M = M.copy(); M[src:src + e] = M2
        if jumps: s.warn.append(f'音乐不够长，自动循环了 {jumps} 次。想更自然，就换更长的音乐。')
        g = np.ones(n, np.float32); tt = np.arange(n) / SR
        for q in s.segs:
            if q.get('v0') is None: continue
            a, c, e = q['v0'], q['acc'], q['v0'] + q['vd']; d = float(q['g'].get('台词时音乐', .33))
            k = np.interp(tt, [a - .05, a + .08, c - .03, c, max(c + .01, e - .1), e + .35], [1, d, d, max(d, .6), max(d, .65), 1]); g = np.minimum(g, k)
        for a, b in s.mutes: g[max(0, X(a)):X(b)] = 0
        fade = min(1.6, s.END / 4); g *= np.interp(tt, [0, .004, s.END - fade, s.END - .02], [0, 1, 1, 0]).astype(np.float32); A *= g[:, None] * .95 * s.mvol
        def add(x, t0, gain=1.):
            i = X(t0)
            if i < 0: x = x[-i:]; i = 0
            x = x[:max(0, n - i)]; A[i:i + len(x)] += (x if x.ndim == 2 else x[:, None]) * gain
        for q in s.segs:
            if q.get('vf'):
                x = read_audio(q['vf'], q['vs'], q['vd'], VOICE, ch=1).copy(); f = X(.01); x[:f] *= np.linspace(0, 1, f); x[-f:] *= np.linspace(1, 0, f); add(x, q['v0'], float(q['g'].get('语音音量', 1)))
        for sh in s.shots:                                   # 游戏原声，跟着画面一起变速
            if sh['vol'] <= 0: continue
            if not media_info(sh['p'])[2]: s.warn.append(f'{sh["f"]} 没有声音，原声跳过。'); continue
            for (x0, y0), (x1, y1) in zip(sh['an'], sh['an'][1:]):
                d = (y1 - y0) * T; v = (x1 - x0) / d; ch = []
                if v < .01: continue                             # 画面定格，没有声音可放
                while v < .5: ch.append('atempo=0.5'); v /= .5
                ch.append(f'atempo={v:.5f}'); x = read_audio(sh['p'], x0, x1 - x0, ','.join(ch)).copy()[:X(d)]; f = min(X(.008), len(x) // 2)
                if f: x[:f] *= np.linspace(0, 1, f)[:, None]; x[-f:] *= np.linspace(1, 0, f)[:, None]
                add(x, s.t(y0), sh['vol'])
        for t0 in s.booms:
            r = np.random.default_rng(5); q = np.arange(X(2.2)) / SR; bm = np.sin(2 * np.pi * (34 * q + 14 * (1 - np.exp(-q * 9)) / 1.5)) * np.exp(-q * 1.9) * .55
            ns = np.cumsum(r.normal(size=len(q))); ns -= np.convolve(ns, np.ones(1200) / 1200, 'same'); ns /= np.abs(ns).max(); bm += ns * np.exp(-q * 2.4) * .5; bm[:96] *= np.linspace(0, 1, 96); add(bm.astype(np.float32), t0)
        A = np.tanh(A) * .95
        with wave.open(out, 'wb') as o: o.setnchannels(2); o.setsampwidth(2); o.setframerate(SR); o.writeframes((A * 32767).astype('<i2').tobytes())
    # ---- 画面小工具 ----
    def view(s, f, z, dx, dy):
        w, h = s.ww, s.wh; M = np.float32([[z, 0, w / 2 - w / 2 * z + dx], [0, z, h / 2 - h / 2 * z + dy]])
        return cv2.warpAffine(f, M, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    @staticmethod
    def flash(f, a): return cv2.addWeighted(f, 1 - a, np.full_like(f, 255), a, 0) if a > .01 else f
    @staticmethod
    def split(f, k):
        if k < 1: return f
        p = cv2.copyMakeBorder(f, 0, 0, k, k, cv2.BORDER_REPLICATE); w = f.shape[1]
        return cv2.merge([p[:, 2 * k:2 * k + w, 0], f[..., 1], p[:, :w, 2]])
    def shake(s, j): return s.rng.uniform(-1, 1, 2) * j * s.fxu
    def blank(s): return Image.new('RGBA', (s.W, s.H))
    def words(s, big, small, steps, y, ys, n, ns):
        n = fit(big, n, s.W * (.72 if s.ratio == '横版' else .8)); w = text_w(big, n); x0 = s.W / 2 - w / 2; out = []
        for m in steps:
            im = s.blank(); d = ImageDraw.Draw(im); draw_text(d, (x0, y), big[:m], n, 'lm')
            if small: draw_text(d, (s.W / 2, ys), small, fit(small, ns, s.W * .8), 'mm', (235, 235, 235))
            out.append(Layer(im))
        return out, x0
    def icon(s, name, size):
        k = (name, size)
        if k not in s.ic:
            im = Image.open(find(s.dir, name, '图标')).convert('RGBA'); a = im.getchannel('A')
            if a.getextrema()[0] > 250: s.warn.append(f'图标 {name} 没有透明底，会显示成方块。')
            a = a.crop(a.getbbox()); z = size / max(a.size); a = a.resize((max(1, round(a.width * z)), max(1, round(a.height * z))), Image.LANCZOS); P = int(size * 1.15)
            m = np.zeros((2 * P, 2 * P), np.float32); X, Y = P - a.width // 2, P - a.height // 2; m[Y:Y + a.height, X:X + a.width] = np.asarray(a) / 255.
            e = max(3, int(size * .13) | 1); ol = cv2.GaussianBlur(cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (e, e))), (0, 0), max(.6, size / 100)); B = lambda q: cv2.GaussianBlur(m, (0, 0), size * q)
            s.ic[k] = [v[..., None] for v in (m, np.maximum(ol, .6 * B(.09)), B(.16) * .9 + B(.42) * 1.3)]
        return s.ic[k]
    def stamp(s, f, name, size, x, y, o, glow, col):
        size = max(8, int(round(size / 2) * 2)); a, sh, g = s.icon(name, size); P = a.shape[0] // 2; x, y = int(x), int(y)
        x0, x1, y0, y1 = max(0, x - P), min(s.W, x + P), max(0, y - P), min(s.H, y + P)
        if x1 <= x0 or y1 <= y0: return
        a, sh, g = (v[y0 - y + P:y1 - y + P, x0 - x + P:x1 - x + P] for v in (a, sh, g)); r = f[y0:y1, x0:x1]
        p = (r.astype(np.float32) + g * col * glow) * (1 - min(1, o * 1.3) * sh); r[:] = (p * (1 - a * o) + 255 * a * o).clip(0, 255)
    # ---- 台词 ----
    def prep(s):
        s.ic = {}; s.rng = np.random.default_rng(3); u = s.u; bot = s.wy + s.wh; L = s.ratio == '横版'
        for q in s.segs:
            g = q['g']; tx = str(g.get('台词') or ''); sm = str(g.get('小字') or '')
            if not tx: q['cap'] = None; continue
            if s.ratio == '竖屏留边': y = bot + 130 * u; ys = y + 95 * u
            elif s.ratio == '竖版': y = s.H * .70; ys = y + 95 * u
            else: y = bot - (144 if sm else 95) * u; ys = bot - 52 * u
            if L and g.get('台词位置') == '上': y = s.wy + 110 * u; ys = y + 92 * u
            # 逐字：标点跟着前一个字走
            cut = [i + 1 for i in range(len(tx)) if i + 1 == len(tx) or tx[i + 1] not in '！？!?，,。.…— ']
            cut = [c for i, c in enumerate(cut) if i + 1 == len(cut) or not (tx[c - 1].isascii() and tx[c - 1].isalnum() and tx[c].isascii() and tx[c].isalnum())]
            if q.get('v0') is not None:
                tm = lst(g.get('逐字秒'))
                if tm:
                    if len(tm) != len(cut): raise KitError(f'{q["name"]}：“逐字秒”填了 {len(tm)} 个，但台词要分 {len(cut)} 次出现（标点不算，连着的英文算一次）。')
                    times = [q['v0'] + sec(v, '“逐字秒”') - q['vs'] for v in tm]
                else:
                    x = np.abs(read_audio(q['vf'], q['vs'], q['vd'], ch=1)); o = np.argmax(x > .12 * x.max()) / SR; e = q['acc'] - q['v0']; times = list(q['v0'] + np.linspace(min(o, e), e, len(cut)))
                end = s.t(q['b1'])
            else:
                a = s.t(q['b0'] + float(g.get('台词从第几拍', 0))); times = [a]; cut = [len(tx)]; end = s.t(q['b0'] + float(g['台词到第几拍'])) if g.get('台词到第几拍') is not None else s.t(q['b1'])
            if q.get('mute'): end = min(end, q['mute'][0])
            Ls, x0 = s.words(tx, sm, cut, y, ys, float(g.get('字号', 112)) * u, 48 * u); q['cap'] = dict(L=Ls, t=times, end=end, key=q.get('acc', times[0]), x=x0 - 90 * u, y=y - (0 if not sm else 0))
    def caption(s, f, t):
        for q in s.segs:
            g = q['g']; ic = g.get('图标'); col = color(g.get('颜色'), '橙'); mu = q.get('mute')
            if mu and ic and mu[0] <= t < mu[1]:
                k = (t - mu[0]) / (mu[1] - mu[0]); s.stamp(f, ic, (150 + 24 * k) * s.u, s.W / 2, s.wy + s.wh * .76, 1, .45 + .9 * k * k, col); continue
            c = q['cap']
            if not c or not c['t'][0] <= t < c['end']: continue
            hard = q is s.segs[-1] or q.get('mute'); o = 1 if hard else min(1, max(0, (c['end'] - t) / .25))
            c['L'][max(0, sum(t >= v for v in c['t']) - 1)].put(f, o)
            if ic:
                a = min(1, (t - c['t'][0]) / .2) * .55; gl = 0; sz = 100
                if t >= c['key']: d = t - c['key']; a = 1; gl = .35 + 1.1 * math.exp(-d * 5); sz = 100 + 48 * math.exp(-d * 9)
                s.stamp(f, ic, sz * s.u, c['x'], c['y'], a * o, gl * o, col)
    # ---- 开场 / 结尾 ----
    def layout(s):
        u, wy, wh, W, H = s.u, s.wy, s.wh, s.W, s.H
        if s.ratio == '竖屏留边': return dict(tag=wy - 300 * u, title=wy - 180 * u, icon=wy + wh + 160 * u, gap=190 * u, isz=118 * u, etag=wy - 300 * u, etitle=wy - 180 * u, eicon=wy + wh / 2, enum=wy + wh + 100 * u)
        if s.ratio == '竖版': return dict(tag=H * .60, title=H * .665, icon=H * .755, gap=190 * u, isz=118 * u, etag=H * .28, etitle=H * .345, eicon=H * .5, enum=H * .59)
        k = wh / 800 / u if s.ratio == '横版' else 1; y = lambda v: wy + v / 800 * wh
        return dict(tag=y(464), title=y(562), icon=y(690), gap=190 * u, isz=118 * u, etag=y(140), etitle=y(250), eicon=y(475), enum=y(628))
    def head(s, d, y0, y1, n):
        im = s.blank()
        if d.get('小标题'): m = 66 * s.u; im.alpha_composite(draw_tag((s.W, s.H), s.W / 2, y0, str(d['小标题']), m))
        if d.get('标题'): t = str(d['标题']); draw_text(ImageDraw.Draw(im), (s.W / 2, y1), t, fit(t, n * s.u, s.W * .88), 'mm')
        return Layer(im)
    def prep_open(s):
        o = s.c.get('开场'); s.op = None
        if not o: return
        F = lst(o.get('闪现')); lay = s.layout(); O = dict(L=s.head(o, lay['tag'], lay['title'], 124), F=[], y=lay['icon'], gap=lay['gap'], sz=lay['isz'], V=None)
        for i, q in enumerate(F, 1):
            w = f'开场第 {i} 个闪现'; p = s.media(q.get('文件'), w); a = num(q, '时间', None, w); r = Reader(p, a, a + .1, s.ww, s.wh, s.crop(q['文件']), float(q.get('缩放', 1)), q.get('中心', (.5, .5))); im = r.get(a).copy(); r.close()
            if q.get('颜色'):      # 暗调单色，像剪影；亮度自动拉平
                g = cv2.cvtColor(im, 6).astype(np.float32) / 255; hi = max(.15, float(np.percentile(g, 98))); lo = float(np.percentile(g, 25)) * .7; g = np.clip((g - lo) / (hi - lo), 0, 1) ** 1.25 * .85 * float(q.get('亮度', 1)); im = g[..., None] * color(q['颜色'])
            O['F'].append((im.astype(np.float32), q.get('图标'), color(q.get('颜色'), '白')))
        ts = lst(o.get('闪现时间'))
        if ts and len(ts) != len(F) + 1 and len(ts) != len(F): raise KitError(f'“闪现时间”要填 {len(F)} 个（或 {len(F) + 1} 个，最后一个是全部亮起）。')
        if not ts and F:            # 踩在半拍上，最后留一点时间让图标全亮
            h = s.T / 2; m = len(F) + 1; av = int(s.D / h); st = max(1, min(2, av // m)); ts = [max(0., s.D - (m * st - i * st) * h) if av >= m else s.D * i / m for i in range(m)]; ts[0] = 0.
        O['t'] = [float(v) for v in ts]
        if o.get('视频'): q = o['视频']; p = s.media(q.get('文件'), '开场视频'); a = num(q, '从', None, '开场视频'); O['V'] = (Reader(p, a, a + s.D + .2, s.ww, s.wh, s.crop(q['文件']), float(q.get('缩放', 1)), q.get('中心', (.5, .5))), a, float(q.get('亮度', .6)))
        if not F and not O['V']: raise KitError('“开场”里要有“闪现”或“视频”。')
        s.op = O
    def opening(s, t):
        O = s.op; f = np.zeros((s.H, s.W, 3), np.uint8); win = f[s.wy:s.wy + s.wh]; n = max(0, sum(t >= v - 1e-6 for v in O['t']) - 1) if O['F'] else 0
        t0 = O['t'][n] if O['F'] else math.floor(t / s.T) * s.T; h = math.exp(-(t - t0) * 11); N = len(O['F'])
        if O['V']: r, a, br = O['V']; im = cv2.convertScaleAbs(r.get(a + t), alpha=br)
        else: im = (O['F'][n if n < N else 0][0] * (.55 + .75 * h if n < N else .55 + .5 * h)).clip(0, 255).astype(np.uint8)
        im = s.view(im, 1.05 + .05 * h * s.fx, *s.shake(9 * h * s.fx)); win[:] = s.flash(im, .35 * s.fl * max(0, 1 - (t - t0) * 12)); O['L'].put(f)
        ic = [q for q in O['F'] if q[1]]
        for i, (_, name, col) in enumerate(ic):
            on = n >= N or O['F'][n][1] == name; s.stamp(f, name, O['sz'], s.W / 2 + (i - (len(ic) - 1) / 2) * O['gap'], O['y'], 1 if on else .34, (.4 + .9 * h) if on and n < N else 0, col)
        return f
    def prep_end(s):
        e = s.c.get('结尾'); s.en = None
        if not e: return
        y = s.layout(); I = lst(e.get('图标')); n = len(I); gap = min(270 * s.u, s.W * .86 / max(1, n)); num_ = []
        for i in range(n):
            im = s.blank(); draw_text(ImageDraw.Draw(im), (s.W / 2 + (i - (n - 1) / 2) * gap, y['enum']), str(i + 1), 84 * s.u); num_.append(Layer(im))
        cs = [color(next((g['g'].get('颜色') for g in s.segs if g['g'].get('图标') == k), None), '橙') for k in I]
        s.en = dict(L=s.head(e, y['etag'], y['etitle'], 140), I=I, gap=gap, y=y['eicon'], N=num_ if yes(e.get('编号'), True) else None, c=cs, sz=min(170 * s.u, gap * .7), bg=None)
    def ending(s, t, last):
        E = s.en; b = (t - s.D) / s.T - s.bend; f = np.zeros((s.H, s.W, 3), np.uint8)
        if E['bg'] is None: k = 14 * s.fxu; E['bg'] = cv2.convertScaleAbs(cv2.GaussianBlur(last, (0, 0), max(1, k)), alpha=.25)
        f[s.wy:s.wy + s.wh] = s.flash(s.view(E['bg'], 1.05 + .02 * b, 0, 0), .5 * s.fl * max(0, 1 - b * 4)); E['L'].put(f); n = len(E['I'])
        for i, k in enumerate(E['I']):
            d = (b - .5 * i) * s.T
            if d >= 0:
                s.stamp(f, k, E['sz'] * (1 + .4 * math.exp(-d * 10)), s.W / 2 + (i - (n - 1) / 2) * E['gap'], E['y'], min(1, d / .05 + .01), .4 + 1.2 * math.exp(-d * 6), E['c'][i])
                if E['N']: E['N'][i].put(f)
        return f
    # ---- 主画面 ----
    def main_frame(s, t):
        b = (t - s.D) / s.T
        while s.cs + 1 < len(s.shots) and b >= s.shots[s.cs + 1]['b0'] - 1e-6: s.cs += 1; s.rd.close(); s.rd = None
        sh = s.shots[s.cs]; q = sh['q']; g = sh['seg']['g']
        if s.rd is None: s.rd = Reader(sh['p'], sh['a'], sh['e'], s.ww, s.wh, s.crop(sh['f']), float(q.get('缩放', 1)), q.get('中心', (.5, .5)), [h for h, _ in sh['an'][1:-1]])
        x = s.src(sh, t); v = (s.src(sh, t + .02) - x) / .02; im = s.rd.get(x, blend=0 < v < .75)
        h = math.exp(-(b % 1) * 6) * s.pulse; mu = sh['seg'].get('mute'); 
        if mu and mu[0] <= t < mu[1]: h = 0
        sl = fl = 0.
        for t0, k, w in s.hits:
            if t0 > t + 1e-6: break
            d = (t - t0) / s.T; sl = max(sl, k * math.exp(-d * 1.2 * (1 if k > .9 else 2))); fl = max(fl, w * max(0, 1 - d * 4))
        fl = max(fl, float(q.get('闪白', .3)) * max(0, 1 - (b - sh['b0']) * 4)); sl *= s.fx
        nx = next((a for a, k, w in s.hits if a > t and k > .9), None); ramp = max(0, 1 - (nx - t) / s.T) * s.fx if nx else 0    # 重音前一拍开始抖
        u = (b - sh['b0']) / (sh['b1'] - sh['b0']); im = s.view(im, 1.03 + .04 * u * min(1, s.fx) + .05 * h + .13 * sl, *s.shake(9 * h * (sl < .1) + 8 * ramp + 42 * sl))
        sat, br = float(q.get('饱和', g.get('饱和', 1))), float(q.get('亮度', g.get('亮度', 1)))
        if abs(sat - 1) > .01: im = cv2.addWeighted(im, sat, cv2.cvtColor(cv2.cvtColor(im, 6), 8), 1 - sat, 0)
        if abs(br - 1) > .01: im = cv2.convertScaleAbs(im, alpha=br)
        s.last = im
        return s.flash(s.split(im, int(22 * sl * s.fxu)), min(1, fl * s.fl))
    def render(s, out):
        s.prep(); s.prep_open(); s.prep_end(); s.cs = 0; s.rd = None; s.last = np.zeros((s.wh, s.ww, 3), np.uint8); N = int(s.END * s.fps); th = []; ev = max(1, N // 36)
        with tempfile.TemporaryDirectory() as d:
            wv = os.path.join(d, 'a.wav'); print('合成声音……'); s.audio(wv)
            p = subprocess.Popen([ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{s.W}x{s.H}', '-r', str(s.fps), '-i', '-', '-i', wv, '-c:v', 'libx264',
                                  '-crf', '26' if s.preview else '17', '-preset', 'ultrafast' if s.preview else 'medium', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '256k', '-shortest', '-movflags', '+faststart', out], stdin=subprocess.PIPE)
            try:
                for i in range(N):
                    t = (i + .5) / s.fps; b = (t - s.D) / s.T
                    if t < s.D and s.op: f = s.opening(t)
                    elif s.en and b >= s.bend: f = s.ending(t, s.last)
                    else: f = np.zeros((s.H, s.W, 3), np.uint8); f[s.wy:s.wy + s.wh] = s.main_frame(max(t, s.D)); s.caption(f, t)
                    k = (s.END - t) / (.6 * s.T)
                    if k < 1: f = cv2.convertScaleAbs(f, alpha=max(0, k))
                    p.stdin.write(f.tobytes())
                    if i % ev == ev // 2 and len(th) < 36: th.append(Image.fromarray(cv2.resize(f, (320, round(320 * s.H / s.W)), interpolation=3)[..., ::-1]))
                    if i % max(1, N // 20) == 0: print(f'\r出片中 {i * 100 // N}%', end='', flush=True)
                p.stdin.close(); p.wait(); print('\r出片中 100%')
            except BrokenPipeError: raise KitError('写视频失败：输出文件可能正被播放器打开，关掉再试。')
            finally:
                if s.rd: s.rd.close()
                if p.poll() is None: p.kill()
            if p.returncode: raise KitError('写视频失败：输出文件可能正被播放器打开，或磁盘满了。')
        w, h = th[0].size; S = Image.new('RGB', (w * 6, h * math.ceil(len(th) / 6)))
        for i, m in enumerate(th): S.paste(m, (i % 6 * w, i // 6 * h))
        S.save(os.path.splitext(out)[0] + '_总览.jpg', quality=88)
    def report(s):
        print(f'\n速度 {60 / s.T:.2f} BPM，一拍 {s.T:.3f} 秒，总长 {s.END:.1f} 秒（重拍在成片第 {s.D:.2f} 秒）\n')
        for q in s.segs:
            print(f'  {s.t(q["b0"]):6.2f}s  {q["name"]}  {q["b1"] - q["b0"]:g} 拍' + (f'  台词 {q["v0"]:.2f}s 起，重音 {q["acc"]:.2f}s' if q.get('v0') is not None else ''))
            for sh in s.shots:
                if sh['seg'] is q and len(sh['an']) > 2: print('            高光落点：' + '，'.join(f'{x:.2f}s→第{b:g}拍({s.t(b):.2f}s)' for x, b in sh['an'][1:-1]))

def main(path, preview=False):
    p = Project(path, preview); p.report(); name = str(p.c.get('输出', '成片.mp4')); name += '' if name.lower().endswith('.mp4') else '.mp4'
    out = os.path.join(p.dir, name[:-4] + ('_预览' if preview else '') + '.mp4'); p.render(out)
    for w in p.warn: print('提醒：' + w)
    print(f'\n完成：{out}')
