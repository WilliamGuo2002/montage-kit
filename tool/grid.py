# 九宫格：8 张氛围图 + 中间英雄（单人，或两人对角分割）
import os
from PIL import ImageEnhance, ImageOps
from common import *
sm = lambda t: (lambda t: t * t * (3 - 2 * t))(np.clip(t, 0, 1))
TONES = {'冷': ((4, -2, 14), (2, 2, 4)), '暖': ((10, 2, -4), (8, 3, -6)), '冷暖': ((4, -3, 14), (4, 2, -6)), '中性': ((0, 0, 0), (0, 0, 0))}
ORDER = ['左上', '中上', '右上', '左中', '右中', '左下', '中下', '右下']
rgb = lambda c, d: tuple(int(v) for v in color(c, d)[::-1])

def hero(h, folder, T, spot, dh):
    """一位英雄：背景光晕 + 柔边立绘"""
    im = Image.open(find(folder, h.get('文件'), '立绘')).convert('RGBA'); 
    if yes(h.get('翻转')): im = ImageOps.mirror(im)
    ht = float(h.get('大小', dh)) * T; s = ht / im.height; px, py = h.get('对准', (.5, .47)); dx, dy = (v * T for v in h.get('放在', spot))
    im = im.convert('RGBa').resize((round(im.width * s), round(im.height * s)), Image.LANCZOS).convert('RGBA'); w, k = im.size
    a = np.asarray(im.getchannel('A')).astype(float); L, R, B = (float(v) * T for v in h.get('柔边', (.05, .05, .14)))
    if L: a = a * sm(np.arange(w) / L)[None]
    if R: a = a * sm((w - 1 - np.arange(w)) / R)[None]
    if B: a = a * sm((k - 1 - np.arange(k)) / B)[:, None]
    c = ImageEnhance.Brightness(ImageEnhance.Color(im.convert('RGB').filter(ImageFilter.UnsharpMask(2, 70, 2))).enhance(float(h.get('饱和', .9)))).enhance(float(h.get('亮度', .95))).convert('RGBA'); c.putalpha(Image.fromarray(a.astype(np.uint8)))
    yy, xx = np.mgrid[0:T, 0:T]; g = np.exp(-((xx - dx) ** 2 + (yy - dy) ** 2) / (2 * (.32 * T) ** 2))[..., None]; gl = np.array(rgb(h.get('光晕色'), '紫')) * (.52 if not yes(h.get('光晕原色')) else 1); bg = np.array(h['背景色'] if isinstance(h.get('背景色'), list) else gl * .2)
    out = Image.fromarray((bg * (1 - g) + gl * g).astype(np.uint8)).convert('RGBA'); lay = Image.new('RGBA', (T, T)); lay.paste(c, (round(dx - px * w), round(dy - py * k)))
    return Image.alpha_composite(out, lay).convert('RGB')

def main(path):
    c = load_yaml(path); folder = os.path.dirname(os.path.abspath(path)); T = int(c.get('尺寸', 2160)) // 3
    tone = c.get('色调', '冷暖')
    if isinstance(tone, str) and tone not in TONES: raise KitError(f'“色调”只能是：{"、".join(TONES)}，或自定义 暗部/亮部。')
    sh, li = TONES[tone] if isinstance(tone, str) else (tone.get('暗部', (0, 0, 0)), tone.get('亮部', (0, 0, 0)))
    m = c.get('中间') or {}
    if m.get('单人'): mid = hero(m['单人'], folder, T, (.5, .5), .95)
    elif m.get('左上') and m.get('右下'):
        A = hero(m['左上'], folder, T, (.31, .31), .66); B = hero(m['右下'], folder, T, (.70, .64), .58)
        k = Image.new('L', (2 * T, 2 * T), 0); ImageDraw.Draw(k).polygon([(0, 0), (2 * T, 0), (0, 2 * T)], fill=255); mid = Image.composite(A, B, k.resize((T, T), Image.LANCZOS))
        ImageDraw.Draw(mid).line([(T, 0), (0, T)], fill=(225, 220, 205), width=max(2, T // 144))
    else: raise KitError('“中间”要填“单人”，或者“左上”和“右下”两位英雄。')
    q = c.get('格子') or {}
    if isinstance(q, list): q = dict(zip(ORDER, q))
    miss = [k for k in ORDER if k not in q]
    if miss: raise KitError('“格子”还缺：' + '、'.join(miss))
    G = np.zeros((3 * T, 3 * T, 3), np.float32); G[T:2 * T, T:2 * T] = np.asarray(mid)
    for i, k in zip([0, 1, 2, 3, 5, 6, 7, 8], ORDER):
        g = q[k] if isinstance(q[k], dict) else {'文件': q[k]}; im = ImageOps.exif_transpose(Image.open(find(folder, g.get('文件'), f'“{k}”的图片'))).convert('RGB')
        s = min(im.size) * min(1., float(g.get('大小', 1))); cx, cy = g.get('中心', (.5, .5)); x = np.clip(cx * im.width - s / 2, 0, im.width - s); y = np.clip(cy * im.height - s / 2, 0, im.height - s)
        if s < T * .5: print(f'提醒：“{k}”只用到原图 {int(s)} 像素，放大后会糊。')
        im = im.crop((round(x), round(y), round(x + s), round(y + s))); im = im.rotate(float(g['旋转'])) if g.get('旋转') else im
        im = ImageEnhance.Brightness(ImageEnhance.Contrast(ImageEnhance.Color(im.resize((T, T), Image.LANCZOS)).enhance(float(g.get('饱和', .6)))).enhance(1.1)).enhance(float(g.get('亮度', .92)))
        a = np.asarray(im).astype(np.float32); l = a.mean(2, keepdims=True) / 255; r, w = divmod(i, 3); G[r * T:r * T + T, w * T:w * T + T] = a + np.array(sh) * (1 - l) + np.array(li) * l
    G += np.random.default_rng(1).normal(0, float(c.get('颗粒', 5)) + 1e-6, (3 * T, 3 * T, 1)); out = os.path.join(folder, str(c.get('输出', '九宫格.jpg')))
    Image.fromarray(np.clip(G, 0, 255).astype(np.uint8)).save(out, quality=93); print(f'\n完成：{out}（{3 * T}×{3 * T}）')
