# 生成每一帧都带编号（条形码）的测试录屏
import os, subprocess, sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for d in ('app', 'tool'):
    sys.path.insert(0, os.path.join(ROOT, d))
from common import ffmpeg  # noqa: E402

W, H, BITS = 640, 360, 12


def picture(i):
    """第 i 帧：12 个黑白格子就是 i 的二进制"""
    f = np.full((H, W, 3), 60, np.uint8)
    for b in range(BITS):
        f[100:260, 20 + b * 50:60 + b * 50] = 255 if i >> b & 1 else 0
    return f


def number(f):
    """从画面读回编号；两帧混在一起、读不准时返回 None"""
    h, w = f.shape[:2]; n = 0
    for b in range(BITS):
        v = float(f[int(h * .4):int(h * .6), int((32 + b * 50) / W * w):int((48 + b * 50) / W * w)].mean())
        if 70 < v < 185:
            return None
        n |= (v > 127) << b
    return n


def make(path, fps=60, seconds=6, keep=None, shift=0, audio=True, codec=('libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p'), out=(), draw=picture, sound='sine=frequency=440:sample_rate=48000'):
    """keep：(ffmpeg 表达式, 同样条件的函数)，只留下满足条件的帧（可变帧率）；shift：画面比声音晚开始多少秒。返回 {编号: 原文件里的秒数}"""
    n = int(fps * seconds); ids = [i for i in range(n) if keep is None or keep[1](i)]
    vf = ([f"select='{keep[0]}'"] if keep else []) + ([f'setpts=PTS+{shift}/TB'] if shift else [])
    cmd = [ffmpeg(), '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-']
    if audio:
        cmd += ['-f', 'lavfi', '-t', str(seconds + shift), '-i', sound, '-map', '0:v', '-map', '1:a']
    cmd += (['-vf', ','.join(vf)] if vf else []) + ['-fps_mode', 'passthrough', '-c:v', *codec, *out, path]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(n):
        p.stdin.write(draw(i).tobytes())
    p.stdin.close()
    assert p.wait() == 0
    return {i: i / fps + shift for i in ids}


def read_all(path):
    """按顺序读出视频里每一帧的编号"""
    r = subprocess.run([ffmpeg(), '-loglevel', 'error', '-i', path, '-an', '-fps_mode', 'passthrough', '-vf', f'scale={W}:{H}', '-pix_fmt', 'bgr24', '-f', 'rawvideo', '-'], capture_output=True)
    return [number(f) for f in np.frombuffer(r.stdout, np.uint8).reshape(-1, H, W, 3)]
