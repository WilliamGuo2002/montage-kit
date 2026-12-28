# 本地服务：只监听 127.0.0.1，视频不离开这台电脑
import json, os, shutil, socket, subprocess, sys, threading, time, traceback, urllib.parse, urllib.request, webbrowser

from flask import Flask, Response, jsonify, request, send_file

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import cards, make_config, marks, media, music, render  # noqa: E402
from media import KitError  # noqa: E402

PORT = 8765
VIDEO = ('.mp4', '.mkv', '.mov', '.avi', '.flv', '.webm', '.m4v', '.wmv')


class Jobs:
    """每段录屏在后台准备小视频，排队一段一段来，免得几段一起把电脑占满"""
    FILES = ('小视频.mp4', '波形.bin', 'info.json', '小视频.mp4.part', '小视频.mp4.log')

    def __init__(s, root):
        s.root, s.d, s.lock, s.turn, s.gone = root, {}, threading.Lock(), threading.Semaphore(1), set()

    def folder(s, pid):
        p = os.path.join(s.root, pid)
        if pid != os.path.basename(pid) or pid in ('', '.', '..') or not os.path.isfile(os.path.join(p, marks.NAME)):
            raise KitError('找不到这个项目。')
        return p

    def cache(s, pid, rid, name=''):
        return os.path.join(s.folder(pid), '缓存', *([] if rid == '1' else [rid]), name)      # 第 1 段沿用旧项目的位置

    def info(s, pid, rid):
        """小视频已经做好、而且录屏没变过，就返回它的信息"""
        src = marks.rec(marks.load(s.folder(pid)), rid)['文件']
        try:
            with open(s.cache(pid, rid, 'info.json'), encoding='utf-8') as f:
                i = json.load(f)
        except (OSError, ValueError):
            return None
        if not os.path.isfile(s.cache(pid, rid, '小视频.mp4')):
            return None
        try:
            st = os.stat(src)
        except OSError:
            return i           # 录屏暂时不在（比如移动硬盘没插），仍可打点
        return i if [st.st_size, st.st_mtime_ns] == i.get('原文件') else None

    def state(s, pid, rid):
        k = pid, rid
        with s.lock:
            if k in s.d:
                return dict(s.d[k])
            i = s.info(pid, rid)
            if i:
                return dict(state='ready', progress=1, frames=i['frames'])
            s.d[k] = dict(state='preparing', progress=0)
        threading.Thread(target=s.run, args=k, daemon=True).start()
        return dict(state='preparing', progress=0)

    def retry(s, pid, rid):
        with s.lock:
            if s.d.get((pid, rid), {}).get('state') == 'error':
                del s.d[pid, rid]

    def forget(s, pid, rid):
        """录屏移出了项目：停掉准备，删掉小视频。原录屏不动"""
        with s.lock:
            busy = s.d.get((pid, rid), {}).get('state') == 'preparing'
            if busy: s.gone.add((pid, rid))
            else: s.d.pop((pid, rid), None)
        if not busy: s.clean(pid, rid)

    def clean(s, pid, rid):
        for n in s.FILES:
            try: os.remove(s.cache(pid, rid, n))
            except OSError: pass
        if rid != '1':
            try: os.rmdir(s.cache(pid, rid))
            except OSError: pass

    def run(s, pid, rid):
        k = pid, rid; j = s.d[k]

        def progress(p):
            if k in s.gone: raise KitError('已移除。')
            j.update(progress=p)
        with s.turn:
            try:
                progress(0); src = marks.rec(marks.load(s.folder(pid)), rid)['文件']; os.makedirs(s.cache(pid, rid), exist_ok=True)
                if not os.path.isfile(src):
                    raise KitError(f'找不到录屏：{src}')
                st = os.stat(src); out = s.cache(pid, rid, '小视频.mp4')
                n = media.make_proxy(src, out, progress)
                with open(s.cache(pid, rid, '波形.bin'), 'wb') as f:
                    f.write(media.peaks(out))
                with open(s.cache(pid, rid, 'info.json'), 'w', encoding='utf-8') as f:
                    json.dump(dict(frames=n, 原文件=[st.st_size, st.st_mtime_ns]), f, ensure_ascii=False)
                progress(1); end = None
            except KitError as e:
                end = dict(state='error', error=str(e))
            except Exception as e:
                traceback.print_exc(); end = dict(state='error', error=f'准备录屏时出错：{e}')
        with s.lock:
            gone = k in s.gone; s.gone.discard(k)
            if end and not gone: j.update(end)
            else: s.d.pop(k, None)
        if gone: s.clean(pid, rid)


def no_ts(path):
    # 引擎从 ts 中间开始读时，可能找不到画面（见 tests/test_marks.py）
    if path.lower().endswith(('.ts', '.m2ts', '.mts')):
        raise KitError('暂时不支持 ts 录屏。用 OBS 的话，点“文件 → 录像转封装”转成 mp4 再选。')


def pick_file(title, what, exts, many=False):
    """Windows 自带的选文件窗口，拿到的是原路径，不用复制"""
    import tkinter
    from tkinter import filedialog
    w = tkinter.Tk(); w.withdraw(); w.attributes('-topmost', True)
    try:
        return (filedialog.askopenfilenames if many else filedialog.askopenfilename)(parent=w, title=title, filetypes=[(what, ' '.join('*' + e for e in exts)), ('所有文件', '*.*')])
    finally:
        w.destroy()


def create_app(root, picker=pick_file):
    app = Flask(__name__, static_folder=os.path.join(HERE, 'web'), static_url_path='/web')
    app.json.ensure_ascii = False
    jobs = app.jobs = Jobs(root)
    picking = threading.Lock(); films = app.films = render.Renderer()

    @app.before_request
    def only_local():
        # 别的网站不能借浏览器来读录屏或改打点
        host = urllib.parse.urlsplit('//' + request.host).hostname
        if host not in ('127.0.0.1', 'localhost') or request.headers.get('Sec-Fetch-Site', 'none') not in ('none', 'same-origin'):
            return jsonify(error='只能在本机使用。'), 403

    @app.errorhandler(KitError)
    def kit_error(e):
        return jsonify(error=str(e)), 400

    @app.get('/')
    def index():
        return send_file(os.path.join(HERE, 'web', 'index.html'), max_age=0)

    @app.get('/api/ping')
    def ping():
        return jsonify(app='montage-kit', root=root)

    def opened(paths, pid=None):
        """打开或新建项目；给了 pid 就加进那个项目。坏文件跳过并说明，全坏才算失败"""
        rid, bad = None, []
        for path in paths:
            try:
                no_ts(path); media.probe(path)
            except KitError as e:
                bad.append(str(e)); continue
            pid = pid or marks.project_for(root, path); q = marks.add(jobs.folder(pid), path); jobs.retry(pid, q); rid = rid or q
        if not rid:
            raise KitError(bad[0] if bad else '没有选录屏。')
        return jsonify(id=pid, rec=rid, skipped=bad)

    @app.get('/api/projects')
    def projects():
        L = []
        for n in os.listdir(root) if os.path.isdir(root) else []:
            p = os.path.join(root, n, marks.NAME)
            if os.path.isfile(p):
                try:
                    L.append((os.path.getmtime(p), (lambda R: dict(id=n, recs=len(R), count=sum(len(r['击杀帧']) for r in R)))(marks.load(os.path.join(root, n))['录屏'])))
                except KitError:
                    pass
        return jsonify([d for _, d in sorted(L, key=lambda q: -q[0])])

    def ask(*a):
        if not picking.acquire(blocking=False):
            raise KitError('选文件的窗口已经打开了，可能被别的窗口挡住。')
        try:
            return picker(*a)
        finally:
            picking.release()

    @app.post('/api/pick')
    @app.post('/api/projects/<pid>/recs/pick')
    def pick(pid=None):
        if pid: jobs.folder(pid)
        paths = ask('选择录屏（可以多选）', '录屏', VIDEO, True)
        return opened(paths, pid) if paths else jsonify(id=None)

    @app.post('/api/open')
    @app.post('/api/projects/<pid>/recs/open')
    def open_path(pid=None):
        if pid: jobs.folder(pid)
        return opened([str((request.get_json() or {}).get('path', ''))], pid)

    def receive(inbox, exts, what):
        """拖进网页的文件：浏览器不给原路径，只能在本机复制一份。返回存好的路径"""
        name = os.path.basename(urllib.parse.unquote(request.headers.get('X-File-Name', '')).replace('\\', '/'))
        size = request.content_length or 0
        if os.path.splitext(name)[1].lower() not in exts:
            raise KitError(f'请拖进{what}文件（{"、".join(e[1:] for e in exts[:4])} 等）。')
        os.makedirs(inbox, exist_ok=True)
        if shutil.disk_usage(inbox).free < size * 1.3:
            raise KitError(f'磁盘空间不够复制这个{what}。请改用“选择{what}”，它不用复制。')
        stem, ext = os.path.splitext(''.join('_' if c in '<>:"/\\|?*' or ord(c) < 32 else c for c in name))
        dst, i = os.path.join(inbox, stem + ext), 2
        while os.path.exists(dst):
            dst = os.path.join(inbox, f'{stem}_{i}{ext}'); i += 1
        tmp = f'{dst}.{time.time_ns()}.part'; got = 0
        try:
            with open(tmp, 'wb') as f:
                while b := request.stream.read(1 << 20):
                    f.write(b); got += len(b)
            if got != size or not size:
                raise KitError(f'{what}没有传完，请重试。')
            os.replace(tmp, dst)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return dst

    @app.post('/api/upload')
    @app.post('/api/projects/<pid>/recs/upload')
    def upload(pid=None):
        if pid: jobs.folder(pid)
        dst = receive(os.path.join(root, '拖入的录屏'), VIDEO, '录屏')
        try:
            return opened([dst], pid)
        except KitError:
            os.remove(dst); raise

    # ---------- 歌 ----------
    def song_json(d):
        return jsonify(song=d and dict(name=os.path.basename(d['文件']), drop=d['重拍'], bpm=d['BPM'], dur=d['时长'], auto=dict(drops=d['自动']['重拍'], bpm=d['自动']['BPM'])))

    @app.get('/api/projects/<pid>/song')
    def song(pid):
        return song_json(music.load(jobs.folder(pid)))

    @app.post('/api/projects/<pid>/song/pick')
    def song_pick(pid):
        folder = jobs.folder(pid); path = ask('选择歌曲', '歌曲', music.AUDIO)
        return song_json(music.choose(folder, path)) if path else jsonify(cancelled=True)

    @app.post('/api/projects/<pid>/song/open')
    def song_open(pid):
        return song_json(music.choose(jobs.folder(pid), str((request.get_json() or {}).get('path', ''))))

    @app.post('/api/projects/<pid>/song/upload')
    def song_upload(pid):
        folder = jobs.folder(pid); dst = receive(os.path.join(folder, '素材'), music.AUDIO, '歌曲')
        try:
            return song_json(music.choose(folder, dst))
        except Exception:
            os.remove(dst); raise

    @app.put('/api/projects/<pid>/song')
    def song_save(pid):
        b = request.get_json() or {}
        return song_json(music.save(jobs.folder(pid), b.get('drop'), b.get('bpm')))

    @app.get('/api/projects/<pid>/song/audio')
    def song_audio(pid):
        r = send_file(music.audio(jobs.folder(pid)), mimetype='audio/wav', conditional=True); r.headers['Cache-Control'] = 'no-cache'
        return r

    # ---------- 录屏和打点 ----------
    @app.get('/api/projects/<pid>')
    def project(pid):
        d = marks.load(jobs.folder(pid))
        return jsonify(id=pid, fps=media.FPS, lead=d['提前量'], recs=[dict(id=r['编号'], name=os.path.basename(r['文件']), marks=r['击杀帧'], **jobs.state(pid, r['编号'])) for r in d['录屏']])

    @app.put('/api/projects/<pid>/order')
    def order(pid):
        folder = jobs.folder(pid); marks.reorder(folder, (request.get_json() or {}).get('order')); cards.auto_order(folder)
        return jsonify(ok=True)

    @app.delete('/api/projects/<pid>/recs/<rid>')
    def remove(pid, rid):
        marks.remove(jobs.folder(pid), rid); jobs.forget(pid, rid)
        return jsonify(ok=True)

    @app.post('/api/projects/<pid>/recs/<rid>/retry')
    def retry(pid, rid):
        jobs.folder(pid); jobs.retry(pid, rid)
        return jsonify(ok=True)

    def ready(pid, rid):
        i = jobs.info(pid, rid)
        if not i:
            raise KitError('录屏还没准备好。')
        return i

    @app.put('/api/projects/<pid>/recs/<rid>/marks')
    def put_marks(pid, rid):
        b = request.get_json() or {}
        return jsonify(marks=marks.save(jobs.folder(pid), rid, b.get('marks'), b.get('lead'), ready(pid, rid)['frames'])['击杀帧'])

    @app.get('/api/projects/<pid>/recs/<rid>/video')
    def video(pid, rid):
        ready(pid, rid)
        return send_file(jobs.cache(pid, rid, '小视频.mp4'), mimetype='video/mp4', conditional=True)

    @app.get('/api/projects/<pid>/recs/<rid>/peaks')
    def wave(pid, rid):
        ready(pid, rid)
        return send_file(jobs.cache(pid, rid, '波形.bin'), mimetype='application/octet-stream')

    @app.get('/api/projects/<pid>/recs/<rid>/strip')
    def strip(pid, rid):
        n = ready(pid, rid)['frames']; first = request.args.get('first', 0, int); count = request.args.get('count', 9, int)
        if not 0 <= first < n or not 1 <= count <= 30:
            raise KitError('没有这几帧。')
        r = Response(media.strip(jobs.cache(pid, rid, '小视频.mp4'), first, count), mimetype='image/jpeg')
        r.headers['Cache-Control'] = 'private, max-age=3600'
        return r

    def totals(pid):
        """每段录屏有多少帧；还没准备好的是 None"""
        return {r['编号']: (jobs.info(pid, r['编号']) or {}).get('frames') for r in marks.load(jobs.folder(pid))['录屏']}

    @app.get('/api/projects/<pid>/recs/<rid>/frame')
    def one_frame(pid, rid):
        n = ready(pid, rid)['frames']; at = request.args.get('at', 0, int)
        if not 0 <= at < n:
            raise KitError('没有这一帧。')
        r = Response(media.strip(jobs.cache(pid, rid, '小视频.mp4'), at, 1, 960), mimetype='image/jpeg')
        r.headers['Cache-Control'] = 'private, max-age=3600'
        return r

    @app.get('/api/projects/<pid>/recs/<rid>/bars')
    def bars(pid, rid):
        return jsonify(crop=media.black_bars(jobs.cache(pid, rid, '小视频.mp4'), ready(pid, rid)['frames']))

    # ---------- 片段卡片 ----------
    def segments(pid):
        folder = jobs.folder(pid); clips, s, _ = render.prepare(folder, totals(pid)); T = 60 / s['BPM']; d = cards.load(folder)
        return folder, T, d, cards.resolve(clips, T, d)

    def cards_json(pid):
        _, T, d, L = segments(pid)
        return jsonify(cards=[cards.public(s, T) for s in L], frames=d['画面'], edited=bool(d['片段']) or d['间隔'] is not None, pace=d['间隔'], ratio=render.load(jobs.folder(pid))['设置']['画面比例'], blocked=None)

    @app.get('/api/projects/<pid>/cards')
    def cards_get(pid):
        jobs.folder(pid)
        try: return cards_json(pid)
        except KitError as e: return jsonify(cards=[], frames={}, edited=os.path.exists(os.path.join(jobs.folder(pid), cards.NAME)), ratio='横版', blocked=str(e))

    @app.put('/api/projects/<pid>/cards')
    def cards_put(pid):
        folder, _, _, L = segments(pid); cards.save(folder, L, (request.get_json() or {}).get('cards'))
        return cards_json(pid)

    @app.put('/api/projects/<pid>/pace')
    def pace_put(pid):
        cards.save_pace(jobs.folder(pid), (request.get_json() or {}).get('pace'))
        return cards_json(pid)

    @app.delete('/api/projects/<pid>/cards')
    def cards_reset(pid):
        cards.reset(jobs.folder(pid))
        return jsonify(ok=True)

    @app.put('/api/projects/<pid>/recs/<rid>/frame')
    def frame_put(pid, rid):
        cards.save_frame(jobs.folder(pid), rid, request.get_json())
        return jsonify(ok=True)

    # ---------- 出片 ----------
    @app.get('/api/projects/<pid>/film')
    def film(pid):
        folder = jobs.folder(pid); n = totals(pid); d = render.load(folder); r = dict(options=d['设置'], job=films.job(folder), plan=None, blocked=None)
        fp = None
        try:
            c, r['plan'] = render.plan(folder, n, d['设置']); fp = render.fingerprint(c)
        except KitError as e:
            r['blocked'] = str(e)
        for k, q in (('preview', d['预览']), ('final', d['正式'])):
            f = q.get('文件'); r[k] = dict(name=f, fresh=q.get('指纹') == fp, warnings=q.get('提醒', []), seconds=q.get('用时'), v=os.stat(os.path.join(folder, f)).st_mtime_ns % 10 ** 12) if f and os.path.isfile(os.path.join(folder, f)) else None
        return jsonify(r)

    @app.put('/api/projects/<pid>/film')
    def film_options(pid):
        films.save(jobs.folder(pid), 设置=make_config.options(request.get_json()))
        return jsonify(ok=True)

    @app.post('/api/projects/<pid>/film/<what>')
    def film_do(pid, what):
        folder = jobs.folder(pid)
        if what in ('preview', 'final'):
            films.start(folder, totals(pid), what == 'final')
        elif what == 'cancel':
            films.cancel(folder)
        elif what == 'reveal':
            subprocess.Popen(f'explorer /select,"{film_path(folder, "正式")}"')
        else:
            raise KitError('没有这个操作。')
        return jsonify(ok=True)

    def film_path(folder, k):
        f = render.load(folder)[k].get('文件'); p = os.path.join(folder, os.path.basename(f or ''))
        if not f or not os.path.isfile(p):
            raise KitError('找不到这条片子，可能被移动或删除了。')
        return p

    @app.get('/api/projects/<pid>/film/<what>.mp4')
    def film_file(pid, what):
        r = send_file(film_path(jobs.folder(pid), '正式' if what == 'final' else '预览'), mimetype='video/mp4', conditional=True); r.headers['Cache-Control'] = 'no-cache'
        return r

    return app


def running(port):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ping', timeout=1) as r:
            return json.load(r).get('app') == 'montage-kit'
    except Exception:
        return False


def from_args(root, args):
    """把录屏拖到程序图标上：直接用原文件，返回项目名"""
    for a in args:
        no_ts(a); media.probe(a)
    pid = marks.project_for(root, args[0]) if args else None
    for a in args[1:]: marks.add(os.path.join(root, pid), a)
    return pid


def main():
    root = os.path.join(os.path.dirname(HERE), 'projects')
    args = [a for a in sys.argv[1:] if not a.startswith('--')]; port = PORT; url = f'http://127.0.0.1:{port}/'
    pid = from_args(root, args)
    page = lambda: url + (f'#{urllib.parse.quote(pid)}' if pid else '')
    if running(port):
        print('工具已经开着了，正在打开网页。'); webbrowser.open(page()); return
    with socket.socket() as s:
        if s.connect_ex(('127.0.0.1', port)) == 0:
            with socket.socket() as q:
                q.bind(('127.0.0.1', 0)); port = q.getsockname()[1]
            url = f'http://127.0.0.1:{port}/'
    app = create_app(root)
    print(f'工具已打开：{url}\n用的时候别关这个窗口；用完关掉它就退出了。')
    if '--no-browser' not in sys.argv:
        threading.Timer(.8, lambda: webbrowser.open(page())).start()
    import logging; logging.getLogger('werkzeug').setLevel(logging.ERROR)
    app.run('127.0.0.1', port, threaded=True)


if __name__ == '__main__':
    try:
        main()
    except KitError as e:
        print('\n[出错了]', e); sys.exit(1)
