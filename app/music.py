# 歌：projects/<项目>/歌.json。找重拍和 BPM 用引擎自带的 analyze()
import json, math, os, threading

import numpy as np

import marks
from media import KitError, media_info, run_ff
from common import analyze

NAME = '歌.json'
AUDIO = ('.mp3', '.wav', '.m4a', '.flac', '.ogg', '.aac', '.wma', '.opus', '.mp4', '.mkv', '.mov', '.webm')
SHORT, LONG = 10, 15 * 60
_lock = threading.Lock()


def stamp(path):
    st = os.stat(path); return [st.st_size, st.st_mtime_ns]


def check(drop, bpm, dur):
    for v in (drop, bpm):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise KitError('重拍和 BPM 要填数字。')
    if not 40 <= bpm <= 300:
        raise KitError('BPM 要在 40 到 300 之间。')
    if not 0 <= drop < dur:
        raise KitError('重拍超出了这首歌的长度。')
    return round(float(drop), 4), round(float(bpm), 3)


def load(folder):
    """没选过歌返回 None"""
    p = os.path.join(folder, NAME)
    if not os.path.exists(p):
        return None
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        if not isinstance(d['文件'], str) or not isinstance(d['自动']['重拍'], list):
            raise ValueError
        d['重拍'], d['BPM'] = check(d['重拍'], d['BPM'], d['时长'])
        check(d['自动']['重拍'][0], d['自动']['BPM'], d['时长'])
        return d
    except (OSError, ValueError, KeyError, IndexError, TypeError, KitError):
        raise KitError(f'歌的设置读不出来，可能损坏了：{p}')


def choose(folder, path):
    """选一首歌并自动分析。还是原来那首、文件也没变过，就保留已经调好的重拍"""
    path = os.path.abspath(path)
    if not os.path.isfile(path):
        raise KitError(f'找不到这首歌：{path}')
    dur, _, has = media_info(path)
    if not has:
        raise KitError(f'这个文件里没有声音：{os.path.basename(path)}。请选歌曲文件（mp3、wav、m4a、flac 等）。')
    if not SHORT <= dur <= LONG:
        raise KitError(f'歌的长度要在 {SHORT} 秒到 {LONG // 60} 分钟之间，这首是 {dur:.0f} 秒。')
    with _lock:
        try:
            old = load(folder)
        except KitError:
            old = None             # 设置坏了，重新选歌就是在修它
        if old and os.path.normcase(old['文件']) == os.path.normcase(path) and old['原文件'] == stamp(path):
            return old
        r = analyze(path)
        if np.abs(r['x']).max() < .003:
            raise KitError('这首歌几乎没有声音，找不到鼓点。')
        dur = float(r['dur']); drops = [float(v) for v in r['drops'] if 0 <= v < dur]
        if not drops:
            raise KitError('这首歌找不到鼓点，换一首节奏明显的试试。')
        d = {'版本': 1, '文件': path, '原文件': stamp(path), '时长': dur, '重拍': drops[0], 'BPM': float(r['bpm']), '自动': {'重拍': drops, 'BPM': float(r['bpm'])}}
        marks.write(folder, d, NAME)
        return d


def save(folder, drop, bpm):
    with _lock:
        d = load(folder)
        if not d:
            raise KitError('还没有选歌。')
        d['重拍'], d['BPM'] = check(drop, bpm, d['时长'])
        marks.write(folder, d, NAME)
        return d


def audio(folder):
    """给网页试听的 wav。解码方式和引擎相同，所以网页上的秒数就是引擎里的秒数"""
    with _lock:
        d = load(folder)
        if not d:
            raise KitError('还没有选歌。')
        c = os.path.join(folder, '缓存'); out, key = os.path.join(c, '歌.wav'), os.path.join(c, '歌.txt'); src = d['文件']; want = json.dumps([src, d['原文件']])
        try:
            with open(key, encoding='utf-8') as f:
                if f.read() == want and os.path.isfile(out):
                    return out
        except OSError:
            pass
        if not os.path.isfile(src):
            raise KitError(f'找不到这首歌：{src}')
        if stamp(src) != d['原文件']:
            raise KitError('这首歌的文件被改动过，请重新选一次歌。')
        os.makedirs(c, exist_ok=True)
        if os.path.exists(key):
            os.remove(key)
        r = run_ff(['-y', '-i', src, '-vn', '-ac', 2, '-ar', 48000, '-c:a', 'pcm_s16le', '-f', 'wav', out])
        if r.returncode:
            raise KitError('这首歌转换失败，文件可能已损坏，或磁盘满了。')
        with open(key, 'w', encoding='utf-8') as f:
            f.write(want)
        return out
