# 公共函数：读配置、调用 ffmpeg、找节拍、写字
import os, re, subprocess, sys
import numpy as np, yaml
from PIL import Image, ImageDraw, ImageFont, ImageFilter

HERE = os.path.dirname(os.path.abspath(__file__))
FONT_CN = os.path.join(HERE, 'fonts', 'SmileySans-Oblique.ttf')
FONT_EN = os.path.join(HERE, 'fonts', 'bebas.ttf')
SR = 48000

class KitError(Exception):
    """给使用者看的错误"""

def ffmpeg():
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return 'ffmpeg'

def run_ff(args, **kw):
    return subprocess.run([ffmpeg(), '-hide_banner', '-loglevel', 'error', *map(str, args)], capture_output=True, **kw)

def load_yaml(path):
    try:
        with open(path, encoding='utf-8-sig') as f:
            d = yaml.safe_load(f)
    except yaml.YAMLError as e:
        m = getattr(e, 'problem_mark', None)
        raise KitError(f'配置文件第 {m.line + 1 if m else "?"} 行附近格式不对。常见原因：用了中文冒号“：”、冒号后没空格、或缩进没对齐。')
    except UnicodeDecodeError:
        raise KitError('配置文件不是 UTF-8 编码。记事本里“另存为”，编码选 UTF-8。')
    if not isinstance(d, dict):
        raise KitError('配置文件是空的，或格式不对。')
    return d

def yes(v, default=False):
    if v is None: return default
    if isinstance(v, bool): return v
    if str(v).strip().lower() in ('是', '开', '要', 'yes', 'true', '1'): return True
    if str(v).strip().lower() in ('否', '不', '关', '不要', 'no', 'false', '0'): return False
    raise KitError(f'这里只能填“是”或“否”，现在是：{v}')

def sec(v, what='时间'):
    """秒数，或 1:23.5 这种写法"""
    if isinstance(v, str) and re.fullmatch(r'\d+(:\d+){1,2}(\.\d+)?', v.strip()):
        r = 0.
        for q in v.strip().split(':'): r = r * 60 + float(q)
        return r
    if isinstance(v, bool) or not isinstance(v, (int, float)): raise KitError(f'{what}要填秒数（比如 83.5 或 1:23.5），现在是：{v}')
    return float(v)

def find(folder, name, what='文件'):
    if not name:
        raise KitError(f'{what} 没填。')
    name = str(name)
    for p in (os.path.join(folder, '素材', name), os.path.join(folder, name), name):
        if os.path.isfile(p):
            return p
    raise KitError(f'找不到{what}：{name}\n请确认它在“素材”文件夹里，而且后缀（.mp4 .png 等）写对了。')

def media_info(path):
    t = subprocess.run([ffmpeg(), '-hide_banner', '-i', path], capture_output=True).stderr.decode('utf-8', 'ignore')
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', t)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
    v = re.search(r'Video:.*?(\d{2,5})x(\d{2,5})', t)
    return dur, ((int(v[1]), int(v[2])) if v else None), 'Audio:' in t

def read_audio(path, start=0, dur=None, filt=None, ch=2, sr=SR):
    a = (['-ss', f'{start:.4f}'] if start > 0 else []) + (['-t', f'{dur:.4f}'] if dur else []) + ['-i', path, '-vn']
    if filt: a += ['-af', filt]
    # 从头读时不能写 -ss 0：m4a、mkv 里的 AAC 会因此早 21 毫秒
    r = run_ff(a + ['-ac', ch, '-ar', sr, '-f', 's16le', '-'])
    x = np.frombuffer(r.stdout, np.int16).astype(np.float32) / 32768
    if not len(x): raise KitError(f'读不到声音：{os.path.basename(path)}')
    return x.reshape(-1, ch) if ch > 1 else x

COLORS = dict(紫=(160, 85, 255), 金=(255, 170, 70), 蓝=(60, 150, 255), 粉=(255, 90, 200), 绿=(60, 220, 190),
              红=(255, 60, 50), 橙=(250, 156, 30), 青=(70, 220, 255), 白=(255, 255, 255), 黄=(255, 220, 60))
def color(c, default='白'):
    """颜色名、#RRGGBB 或 [r,g,b] -> BGR"""
    c = c or default
    if isinstance(c, str):
        if c in COLORS: r = COLORS[c]
        elif re.fullmatch(r'#?[0-9a-fA-F]{6}', c): c = c.lstrip('#'); r = tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
        else: raise KitError(f'不认识的颜色：{c}。可以用 {"、".join(COLORS)}，或 "#FF8800" 这种写法（要带引号）。')
    else: r = tuple(c)
    return np.array(r[::-1], np.float32)

# ---------- 节拍分析 ----------
def analyze(path):
    sr, hop = 22050, 128
    x = read_audio(path, ch=1, sr=sr)
    n = 1024; w = np.hanning(n).astype(np.float32)
    k = max(1, (len(x) - n) // hop)
    lo = np.empty(k, np.float32); al = np.empty(k, np.float32)
    for i in range(0, k, 4000):
        j = np.arange(i, min(k, i + 4000))
        S = np.abs(np.fft.rfft(x[j[:, None] * hop + np.arange(n)] * w, axis=1))
        lo[j] = S[:, 1:7].sum(1); al[j] = S.sum(1)
    t = (np.arange(k) * hop + n / 2) / sr
    f = lambda e: np.maximum(0, np.diff(np.log(e + .02 * e.max() + 1e-6), prepend=0))
    o = f(lo) + .5 * f(al); o[:2] = 0
    o = np.convolve(o, np.ones(5) / 5, 'same'); z = o - np.convolve(o, np.ones(344) / 344, 'same')
    def score(b):
        p = np.exp(-2j * np.pi * t[None] * np.atleast_1d(b)[:, None] / 60)
        return np.abs(p @ z) + .5 * np.abs((p * p) @ z)
    bp = np.arange(85, 175, .1); sc = np.concatenate([score(bp[i:i + 50]) for i in range(0, len(bp), 50)])
    b0 = bp[sc.argmax()]; fine = np.arange(b0 - .15, b0 + .15, .01); bpm = float(fine[score(fine).argmax()]); T = 60 / bpm
    ph = np.arange(0, T, .004); dur = len(x) / sr
    def grid(p): return np.interp(np.arange(p, dur, T), t, z).mean()
    p0 = ph[np.argmax([grid(p) for p in ph])]
    beats = np.arange(p0, dur - .05, T)
    E = np.array([lo[(t >= b - .02) & (t < b + T * .8)].mean() if b < dur else 0 for b in beats]); dB = 20 * np.log10(E + E.max() * 1e-3)
    # 重拍候选：之后 8 拍的低音明显强于之前 4 拍
    g = []; top = np.percentile(dB, 75)
    for i in range(1, len(beats) - 4):
        after = np.median(dB[i:i + 8]); before = np.clip(dB[max(0, i - 4):i], top - 25, None).mean()
        if after < top - 8 or dB[i] < top - 6: continue          # 重拍本身和后面都必须真的有低音
        g.append((after - before + .8 * min(20, dB[i] - max(dB[i - 1], top - 25)), i))
    def onset(b):   # 精确到低音真正砸下的瞬间
        a, c = int((b - .12) * sr), int((b + .14) * sr); a = max(0, a); s = x[a:c]
        F = np.fft.rfft(s); F[np.fft.rfftfreq(len(s), 1 / sr) > 160] = 0
        e = np.convolve(np.abs(np.fft.irfft(F, len(s))), np.ones(220) / 220, 'same')
        return (a + int(np.argmax(e > .5 * e.max()))) / sr
    c = []
    for s, i in sorted(g, reverse=True):
        if all(abs(i - j) > 3 for j in c): c.append(i)
        if len(c) == 3: break
    drops = [round(onset(beats[i]), 3) for i in c] or [round(float(p0), 3)]
    # 用重拍后的鼓点再校准一次速度
    d = drops[0]; ks = np.arange(1, int((min(dur, d + 40) - d) / T) - 1); pts = []
    for q in ks:
        b = d + q * T; r = onset(b)
        if abs(r - b) < .035: pts.append((q, r - d))
    if len(pts) >= 6:
        q, r = np.array(pts).T; T2 = float((q * r).sum() / (q * q).sum())
        if abs(T2 / T - 1) < .01: T = T2; bpm = 60 / T
    quiet = []
    for q in range(1, int((dur - d) / T)):
        m = (t >= d + q * T - .02) & (t < d + (q + .8) * T); quiet.append((q, 20 * np.log10(lo[m].mean() + 1e-6)))
    med = np.median([v for _, v in quiet]) if quiet else 0
    return dict(bpm=round(bpm, 2), beat=T, drops=drops, dur=dur, empty=[q for q, v in quiet if v < med - 9], x=x, sr=sr)

# ---------- 文字 ----------
class Layer:
    """一块带透明度的图，可以快速贴到画面上"""
    def __init__(s, im):
        b = im.getbbox() or (0, 0, 1, 1); a = np.asarray(im.crop(b)).astype(np.float32)
        s.x, s.y = b[0], b[1]; s.a = a[..., 3:] / 255; s.c = a[..., 2::-1] * s.a; s.w = b[2] - b[0]
    def put(s, f, o=1.):
        if o <= 0: return
        h, w = s.a.shape[:2]; r = f[s.y:s.y + h, s.x:s.x + w]
        r[:] = (r * (1 - s.a * o) + s.c * o).astype(np.uint8)

_f = {}
def font(n, en=False):
    k = (int(n), en)
    if k not in _f: _f[k] = ImageFont.truetype(FONT_EN if en else FONT_CN, max(8, int(n)))
    return _f[k]
def text_w(t, n): return font(n).getlength(t)
def fit(t, n, maxw):
    w = text_w(t, n)
    return n if w <= maxw else n * maxw / w
def draw_text(d, xy, t, n, anchor='mm', col=(255, 255, 255)):
    k = max(1, round(n / 45)); o = k + max(3, round(n / 14)); F = font(n)
    d.text(xy, t, font=F, anchor=anchor, fill='black', stroke_width=o, stroke_fill='black')
    d.text(xy, t, font=F, anchor=anchor, fill=col, stroke_width=k, stroke_fill=col)
def draw_tag(size, cx, cy, t, n, col=(250, 156, 30)):
    """小标题：开头的英文自动用又高又窄的大写斜体"""
    im = Image.new('RGBA', size); m = re.match(r'[A-Za-z0-9 ]+', t); en = m[0].rstrip().upper() if m else ''; rest = t[len(m[0].rstrip()):] if m else t
    fe = font(n * 1.14, True); we = fe.getlength(en); wc = text_w(rest, n); x = cx - (we + wc) / 2; base = cy + n * .37
    if rest: draw_text(ImageDraw.Draw(im), (x + we, cy), rest, n, 'lm', col)
    if en:
        e = Image.new('RGBA', size); d = ImageDraw.Draw(e); s = max(3, round(n / 11))
        d.text((x, base), en, font=fe, anchor='ls', fill='black', stroke_width=s, stroke_fill='black'); d.text((x, base), en, font=fe, anchor='ls', fill=col)
        im.alpha_composite(e.transform(size, Image.AFFINE, (1, .15, -.15 * cy, 0, 1, 0), Image.BICUBIC))
    return im
