# 打点用的小视频、波形、逐帧小图。都由 ffmpeg 在本机生成
import os, subprocess, sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tool'))
from common import KitError, ffmpeg, media_info, run_ff  # noqa: E402

FPS = 60          # 和引擎 Reader.FPS 一致：第 n 帧就是第 n/60 秒
PEAKS = 100       # 波形每秒多少个点
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def probe(path):
    """(时长, (宽, 高), 有没有声音)；不是视频就报错"""
    if not os.path.isfile(path):
        raise KitError(f'找不到录屏：{path}')
    dur, size, has = media_info(path)
    if not size or dur <= 0:
        raise KitError(f'这个文件读不出画面：{os.path.basename(path)}。请选录屏文件（mp4、mkv、mov 等）。')
    return dur, size, has


def make_proxy(src, out, on_progress=lambda p: None):
    """转成浏览器能放、能逐帧跳的固定 60 帧小视频，返回总帧数"""
    dur, _, has = probe(src)
    tmp = out + '.part'
    # start_time=0：画面比声音晚开始时用第一帧补齐，保证帧号和原文件的秒数对得上
    vf = f"fps={FPS}:start_time=0,scale=-2:'min(720,trunc(ih/2)*2)',format=yuv420p"
    cmd = [ffmpeg(), '-hide_banner', '-loglevel', 'error', '-nostats', '-y', '-i', src, '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
           '-vf', vf, '-c:v', 'libx264', '-preset', 'ultrafast', '-crf', '24', '-g', '10', '-bf', '0',
           '-af', 'aresample=async=1:first_pts=0', '-c:a', 'aac', '-ac', '2', '-ar', '48000', '-b:a', '160k',
           '-movflags', '+faststart', '-progress', 'pipe:1', '-f', 'mp4', tmp]
    if not has:
        i = cmd.index('-af'); del cmd[i:i + 2]
    frames = 0
    with open(out + '.log', 'w+b') as log:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=log, creationflags=NO_WINDOW)
        try:
            for line in p.stdout:
                k, _, v = line.decode('ascii', 'ignore').strip().partition('=')
                if k == 'frame' and v.strip().isdigit():
                    frames = int(v)
                    on_progress(min(.99, frames / FPS / dur))
        finally:
            if p.poll() is None and sys.exc_info()[0]:
                p.kill()
            p.wait()
        log.seek(0)
        err = log.read().decode('utf-8', 'ignore').strip()
    if p.returncode or not frames:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise KitError('录屏转换失败。' + (err.splitlines()[-1] if err else '文件可能已损坏，或磁盘满了。'))
    os.replace(tmp, out)
    os.remove(out + '.log')
    return frames


def peaks(proxy):
    """波形：每 1/100 秒一个 0–255 的响度。没有声音返回空"""
    if not media_info(proxy)[2]:
        return b''
    sr = 8000
    x = np.abs(np.frombuffer(run_ff(['-i', proxy, '-vn', '-ac', 1, '-ar', sr, '-f', 's16le', '-']).stdout, np.int16).astype(np.float32))
    n = sr // PEAKS
    if len(x) < n:
        return b''
    m = x[:len(x) // n * n].reshape(-1, n).max(1)
    return (np.sqrt(m / max(1., m.max())) * 255).astype(np.uint8).tobytes()


def strip(proxy, first, count, width=240):
    """从第 first 帧起连续 count 帧，横着拼成一张 jpg"""
    r = run_ff(['-ss', f'{max(0, (first - .5) / FPS):.5f}', '-i', proxy, '-an', '-vf', f'scale={width}:-2,tile={count}x1', '-frames:v', 1,
                '-q:v', 4, '-f', 'mjpeg', '-'])
    if not r.stdout:
        raise KitError('取不到这几帧的画面。')
    return r.stdout


def black_bars(proxy, frames, dark=20):
    """四周一直是黑的部分占几成：[上, 下, 左, 右]。看 10 个时间点，免得把暗场当成黑边"""
    w, h = media_info(proxy)[1]; m = np.zeros((h, w), np.uint8)
    for i in range(10):
        b = run_ff(['-ss', f'{frames * (i + .5) / 10 / FPS:.4f}', '-i', proxy, '-an', '-frames:v', 1, '-pix_fmt', 'gray', '-f', 'rawvideo', '-']).stdout
        if len(b) == w * h: m = np.maximum(m, np.frombuffer(b, np.uint8).reshape(h, w))
    if m.max() < 60: return [0, 0, 0, 0]                                         # 整段都很暗，看不出来
    out = []
    for lit in (np.percentile(m, 98, axis=1) > dark, np.percentile(m, 98, axis=0) > dark):
        i = np.flatnonzero(lit); n = len(lit); out += [int(i[0]) if len(i) else 0, n - 1 - int(i[-1]) if len(i) else 0]
    f = [(k + 1) / n if k > 2 else 0. for k, n in zip(out, (h, h, w, w))]          # 多切一行，边上常有一条虚的
    return [round(v, 5) for v in f] if f[0] + f[1] < .7 and f[2] + f[3] < .7 else [0, 0, 0, 0]
