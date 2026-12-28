# 出片：调用现有的 tool/run.py，读它打印的进度。同一时间只出一条
import hashlib, json, os, re, subprocess, sys, threading, time

import cards, make_config, marks, music
from media import FPS, KitError, media_info

RUN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'tool', 'run.py')
ENGINE = [sys.executable, '--render'] if getattr(sys, 'frozen', False) else [sys.executable, '-X', 'utf8', '-u', RUN]      # 打包后没有单独的 python
NAME = '出片.json'


def load(folder):
    """设置和上次出片的记录。坏了就当没有：打点和歌不在这里，丢了只要重选风格"""
    try:
        with open(os.path.join(folder, NAME), encoding='utf-8') as f:
            d = json.load(f)
        return dict(设置=make_config.options(d.get('设置')), 预览=d.get('预览') or {}, 正式=d.get('正式') or {}, 配置=d.get('配置'))
    except (OSError, ValueError, AttributeError, TypeError, KitError):
        return dict(设置=make_config.options({}), 预览={}, 正式={}, 配置=None)


def digest(s):
    return hashlib.sha256(s.encode('utf-8')).hexdigest()


def prepare(folder, totals):
    """出片要用的录屏和歌。返回 (录屏, 歌, 没有击杀点的录屏有几段)"""
    clips, idle = [], 0
    for r in marks.load(folder)['录屏']:
        src, n = r['文件'], totals.get(r['编号'])
        if not r['击杀帧']: idle += 1; continue
        if not os.path.isfile(src):
            raise KitError(f'找不到录屏：{src}。出片要用原录屏，放回原处再试。')
        if not n:
            raise KitError(f'“{os.path.basename(src)}”还没准备好，稍等一下。')
        _, size, has = media_info(src); clips.append(dict(编号=r['编号'], 文件=src, 击杀帧=r['击杀帧'], 时长=n / FPS, 有声音=has, 大小=size))
    if not clips: raise KitError('还没有击杀点，先去“打点”。')
    s = music.load(folder)
    if not s: raise KitError('还没有选歌，先去“鼓点”。')
    if not os.path.isfile(s['文件']):
        raise KitError(f'找不到这首歌：{s["文件"]}')
    return clips, s, idle


def plan(folder, totals, opt=None, output='成片.mp4'):
    clips, s, idle = prepare(folder, totals)
    c, info = make_config.build(clips, s, opt or load(folder)['设置'], output, cards.load(folder))
    if idle: info['提示'].append(f'有 {idle} 段录屏没有击杀点，不会放进成片。')
    return c, info


def fingerprint(c):
    """预览之后有没有改过打点、歌或风格"""
    return digest(json.dumps({k: v for k, v in c.items() if k != '输出'}, ensure_ascii=False, sort_keys=True))


def write_config(folder, c, last):
    p = os.path.join(folder, 'config.yaml'); t = make_config.text(c)
    if os.path.exists(p):
        with open(p, 'rb') as f:
            old = f.read()
        if hashlib.sha256(old).hexdigest() != last:          # 用户手改过：先留一份
            i = 1
            while os.path.exists(b := os.path.join(folder, f'config_手改{i}.yaml')): i += 1
            with open(b, 'xb') as f:
                f.write(old)
    with open(p + '.tmp', 'w', encoding='utf-8', newline='\n') as f:
        f.write(t)
    os.replace(p + '.tmp', p)
    return p, digest(t)


class Renderer:
    def __init__(s):
        s.lock = threading.Lock(); s.d = {}; s.active = None; s.p = None; s.stop = False

    def job(s, folder):
        with s.lock:
            return dict(s.d.get(folder) or dict(state='idle'))

    def save(s, folder, **kw):
        with s.lock:
            d = load(folder); d.update(kw); marks.write(folder, dict(版本=1, **d), NAME)

    def start(s, folder, totals, final):
        base = re.sub(r'\.+$', '', os.path.basename(folder)); d = load(folder); name = f'{base}.mp4'; i = 2
        if final:                                             # 正式版从不覆盖以前的成片
            while os.path.exists(os.path.join(folder, name)): name = f'{base}_{i}.mp4'; i += 1
        c, info = plan(folder, totals, d['设置'], name); fp = fingerprint(c)
        if final and d['预览'].get('指纹') != fp:
            raise KitError('打点、歌或风格改过了，先重新出一次预览。')
        with s.lock:
            if s.active:
                raise KitError('正在出另一条片子，等它完成或先取消。')
            s.active = folder; s.stop = False; s.d[folder] = dict(state='running', final=final, progress=0)
        out = os.path.join(folder, name if final else f'{base}_预览.mp4')
        try:
            cfg, h = write_config(folder, c, d['配置']); s.save(folder, 配置=h, **({} if final else dict(预览={})))
        except Exception:
            with s.lock:
                s.active = None; s.d.pop(folder, None)
            raise
        threading.Thread(target=s.run, args=(folder, cfg, out, final, fp, info), daemon=True).start()

    def run(s, folder, cfg, out, final, fp, info):
        j = s.d[folder]; t0 = time.time(); lines = []; err = None
        try:
            with s.lock:
                if not s.stop:
                    # 和本工具共用一个窗口：关掉窗口，出片也会跟着停
                    s.p = subprocess.Popen([*ENGINE, cfg] + ([] if final else ['--preview']), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            buf = b''
            while s.p and (b := s.p.stdout.read1(4096)):
                buf += b; *done, buf = re.split(rb'[\r\n]+', buf)
                for q in [*done, buf]:
                    if m := re.match(r'出片中 (\d+)%', q.decode('utf-8', 'ignore')): j['progress'] = int(m[1]) / 100
                lines += [q.decode('utf-8', 'replace').strip() for q in done]
            lines.append(buf.decode('utf-8', 'replace').strip()); code = s.p.wait() if s.p else 1
            if s.stop:
                raise KitError('已取消。')
            if code or not os.path.isfile(out):
                k = next((i for i, q in enumerate(lines) if q.startswith('[出错了]')), None)
                if k is None: print('\n'.join(lines))
                raise KitError(' '.join(lines[k:]).replace('[出错了]', '').strip() if k is not None else '出片失败。详细原因在“日志.txt”里。')
            warn = info['提示'] + [re.sub(r'可以改“从/到/拍数”。$', '', q[3:]) for q in lines if q.startswith('提醒：')]
            r = dict(文件=os.path.basename(out), 指纹=fp, 提醒=warn, 用时=round(time.time() - t0))
            s.save(folder, **{'正式' if final else '预览': r})
        except KitError as e:
            err = str(e)
        except Exception as e:
            err = f'出片失败：{e}'
        if err:
            for p in (out, os.path.splitext(out)[0] + '_总览.jpg'):    # 没做完的半截文件
                for _ in range(20):
                    try:
                        if os.path.exists(p): os.remove(p)
                        break
                    except OSError: time.sleep(.1)
        with s.lock:
            s.p = None; s.active = None; s.d[folder] = dict(state='error', final=final, error=err, cancelled=s.stop) if err else dict(state='done', final=final)

    def cancel(s, folder):
        with s.lock:
            if s.active != folder: return
            s.stop = True
            if s.p and s.p.poll() is None:                     # 连同它启动的 ffmpeg 一起停
                subprocess.run(['taskkill', '/T', '/F', '/PID', str(s.p.pid)], capture_output=True)
