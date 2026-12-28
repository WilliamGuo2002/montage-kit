# 混剪工具的程序入口：自己的窗口，不开浏览器。
# 界面用系统自带的 WebView2 画，后台服务只在本机、只给这个窗口用
import ctypes, os, runpy, subprocess, sys, threading, time

FROZEN = getattr(sys, 'frozen', False)
TITLE = '混剪工具'
k32, u32 = ctypes.WinDLL('kernel32', use_last_error=True), ctypes.windll.user32


def hide_consoles():
    """没有黑窗口的程序每调用一次 ffmpeg，系统就会闪一个黑窗口出来；统一关掉"""
    init = subprocess.Popen.__init__

    def quiet(self, *a, **k):
        k['creationflags'] = k.get('creationflags', 0) | subprocess.CREATE_NO_WINDOW; init(self, *a, **k)
    subprocess.Popen.__init__ = quiet


def die_together():
    """程序一退出，正在跑的 ffmpeg 和出片进程也跟着结束"""
    class Basic(ctypes.Structure):
        _fields_ = [('a', ctypes.c_int64), ('b', ctypes.c_int64), ('flags', ctypes.c_uint32), ('c', ctypes.c_size_t), ('d', ctypes.c_size_t), ('e', ctypes.c_uint32), ('f', ctypes.c_size_t), ('g', ctypes.c_uint32), ('h', ctypes.c_uint32)]

    class Limits(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('m', ctypes.c_size_t * 4)]
    k32.CreateJobObjectW.restype = k32.GetCurrentProcess.restype = ctypes.c_void_p; job = ctypes.c_void_p(k32.CreateJobObjectW(None, None)); x = Limits(); x.basic.flags = 0x2000
    k32.SetInformationJobObject(job, 9, ctypes.byref(x), ctypes.sizeof(x)); k32.AssignProcessToJobObject(job, ctypes.c_void_p(k32.GetCurrentProcess()))
    return job


def projects_folder():
    """作品放在“视频\\混剪工具”，换新版程序时不会被一起删掉。程序还在工具包里时，继续用工具包的 projects"""
    here = os.path.dirname(os.path.abspath(sys.executable if FROZEN else __file__))
    for kit in (os.path.dirname(here), here):
        if os.path.isfile(os.path.join(kit, 'tool', 'montage.py')): return os.path.join(kit, 'projects')
    b = ctypes.create_unicode_buffer(260); ctypes.windll.shell32.SHGetFolderPathW(None, 0x0e, None, 0, b)
    return os.path.join(b.value or os.path.expanduser('~'), TITLE)


def box(text, flags=0x10):
    return u32.MessageBoxW(None, text, TITLE, flags | 0x10000)


def has_webview2():
    import winreg
    k = r'Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}'
    for h, p in ((winreg.HKEY_LOCAL_MACHINE, 'SOFTWARE\\WOW6432Node\\'), (winreg.HKEY_LOCAL_MACHINE, 'SOFTWARE\\'), (winreg.HKEY_CURRENT_USER, 'Software\\')):
        try:
            with winreg.OpenKey(h, p + k) as q:
                if winreg.QueryValueEx(q, 'pv')[0] not in ('', '0.0.0.0'): return True
        except OSError: pass
    return False


def main():
    root = projects_folder(); os.makedirs(root, exist_ok=True)
    if FROZEN: sys.stdout = sys.stderr = open(os.path.join(root, '日志.txt'), 'w', encoding='utf-8', buffering=1)
    mutex = k32.CreateMutexW(None, False, 'Local\\montage-kit-window' + os.environ.get('MONTAGE_KIT_TEST', ''))                 # 已经开着：把那个窗口叫到前面
    if ctypes.get_last_error() == 183 and (w := u32.FindWindowW(None, TITLE)):
        u32.ShowWindow(w, 9); u32.SetForegroundWindow(w); return
    if not has_webview2(): return box('这台电脑缺少 Microsoft Edge WebView2 运行时，窗口打不开。\n\n到微软官网搜索“WebView2 运行时”，装好后再打开本程序。')
    import json, urllib.parse, logging
    import webview
    from webview.dom import DOMEventHandler
    from werkzeug.serving import make_server
    import server
    logging.getLogger('werkzeug').setLevel(logging.ERROR); job = die_together()

    def pick(title, what, exts, many=False):
        r = win.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=many, file_types=(f'{what} ({";".join("*" + e for e in exts)})', '所有文件 (*.*)'))
        return (list(r) if many else r[0]) if r else ([] if many else '')
    pid, bad = None, None
    try: pid = server.from_args(root, [a for a in sys.argv[1:] if not a.startswith('--')])      # 把录屏拖到程序图标上
    except server.KitError as e: bad = str(e)
    app = server.create_app(root, pick); srv = make_server('127.0.0.1', 0, app, threaded=True); threading.Thread(target=srv.serve_forever, daemon=True).start()
    win = webview.create_window(TITLE, f'http://127.0.0.1:{srv.server_port}/' + (f'#{urllib.parse.quote(pid)}' if pid else ''), width=1240, height=820, min_size=(900, 640), background_color='#262626')

    def shown():
        h = win.native.Handle.ToInt64(); on = ctypes.c_int(1); ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(h), 20, ctypes.byref(on), 4)      # 深色标题栏

    def dropped(e):
        L = [p for f in e['dataTransfer']['files'] if (p := f.get('pywebviewFullPath'))]
        if L: win.run_js(f'dropped({json.dumps(L)}, true)')

    def loaded():
        win.dom.document.events.drop += DOMEventHandler(dropped, prevent_default=True)
        if bad: win.run_js(f'toast({json.dumps(bad)})')

    def closing():
        return not app.films.active or box('正在出片，现在关闭会中断。确定关闭吗？', 0x24) == 6
    win.events.shown += shown; win.events.loaded += loaded; win.events.closing += closing
    webview.start(gui='edgechromium', icon=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icon.ico'))
    if f := app.films.active: app.films.cancel(f)
    for _ in range(50):                                                                       # 等它把半截的片子删掉
        if not app.films.active: break
        time.sleep(.1)
    time.sleep(.5); os._exit(0)                                                               # 留半秒，把最后一次改动存完


if __name__ == '__main__':
    if '--render' in sys.argv:                                                                # 出片在另一个进程里跑，界面不会卡
        for i, n in ((1, 'stdout'), (2, 'stderr')):                                           # 主程序按 UTF-8 读进度；打包后默认不是
            if getattr(sys, n) is None: setattr(sys, n, open(i, 'w', encoding='utf-8', buffering=1))
            else: getattr(sys, n).reconfigure(encoding='utf-8', errors='replace', line_buffering=True)
        code = 1
        try: hide_consoles(); sys.argv.remove('--render'); runpy.run_module('run', run_name='__main__'); code = 0
        except SystemExit as e: code = e.code or 0
        except BaseException:                                                                 # 不能让系统弹错误框，那样会一直等着
            import traceback
            traceback.print_exc()
        sys.stdout.flush(); os._exit(code)
    else:
        if FROZEN: hide_consoles()
        try: main()
        except Exception as e:
            import traceback
            traceback.print_exc(); box(f'程序没能打开：{e}'); os._exit(1)
