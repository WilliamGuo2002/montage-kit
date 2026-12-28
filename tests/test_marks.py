# 打点测试：网页上选中的那一帧，和引擎按秒数读到的，必须是同一帧
import io, json, os, random, time

import numpy as np
import pytest
from PIL import Image

from clips import H, W, make, number, read_all
import marks, media, server
from common import KitError
from montage import Reader

_irregular = ('gt(mod(n*n*7+n*3,17),5)', lambda i: (i * i * 7 + i * 3) % 17 > 5)
CLIPS = {
    '60帧.mp4': dict(fps=60),
    '30帧.mp4': dict(fps=30),
    '120帧.mp4': dict(fps=120, seconds=4),
    '59.94帧.mkv': dict(fps=60000 / 1001),
    '不稳定帧率.mkv': dict(fps=60, keep=_irregular),
    '画面晚开始.mkv': dict(fps=60, shift=.5),
    '时间不从零开始.mkv': dict(fps=60, out=('-output_ts_offset', '1.4')),
    '录屏.flv': dict(fps=60, out=('-ar', '44100')),
    '没有声音.mp4': dict(fps=60, audio=False),
    'HEVC.mkv': dict(fps=60, codec=('libx265', '-preset', 'ultrafast', '-x265-params', 'log-level=none', '-pix_fmt', 'yuv420p')),
}

# 这个 flv 的画面时间正好卡在两个 1/60 秒格子的正中间，而 flv 只精确到毫秒，四舍五入会左右摇摆，允许差一帧
TIE = {'录屏.flv'}


@pytest.fixture(scope='module', params=CLIPS)
def clip(request, tmp_path_factory):
    d = tmp_path_factory.mktemp('clip'); src = str(d / request.param); out = str(d / 'proxy.mp4')
    times = make(src, **CLIPS[request.param]); n = media.make_proxy(src, out)
    return dict(name=request.param, src=src, proxy=out, n=n, ids=read_all(out), times=times)


def test_proxy_frame_is_source_time(clip):
    """小视频第 n 帧，就是原录屏第 n/60 秒的画面"""
    ids = clip['ids']; assert len(ids) == clip['n'] and None not in ids
    if clip['name'] in TIE:
        pytest.skip('声音编码会让这个文件的起点多出几十毫秒，这里不知道确切值；和引擎是否一致由下一项检查')
    order = sorted(clip['times'].items(), key=lambda q: q[1])
    for n, got in enumerate(ids):
        ok = {i for i, t in order if abs(t - n / 60) <= .5 / 60 + 1e-3}                  # 正好在这一刻的帧
        past = [i for i, t in order if t <= n / 60 + .5 / 60 + 1e-3]
        assert got in ok or got == (past[-1] if past else order[0][0]), n


def test_engine_reads_the_marked_frame(clip):
    """把打点换成秒数交给引擎，读到的画面和网页上选中的一样"""
    ids, n = clip['ids'], clip['n']; r = random.Random(1); bad = []
    for _ in range(12):
        f = r.randrange(60, n - 30); a = marks.seconds(f - r.randrange(5, 55)); h = marks.seconds(f)
        R = Reader(clip['src'], a, h + .2, W, H, None)
        try:
            got = number(R.get(h))
        finally:
            R.close()
        if got is None or abs(got - ids[f]) > (clip['name'] in TIE):
            bad.append((f, a, ids[f], got))
    assert not bad


def test_strip_shows_the_right_frames(clip):
    for first in (0, 1, 100, clip['n'] - 9):
        im = np.asarray(Image.open(io.BytesIO(media.strip(clip['proxy'], first, 9))).convert('RGB')); w = im.shape[1] // 9
        assert [number(im[:, i * w:(i + 1) * w]) for i in range(9)] == clip['ids'][first:first + 9]


# ---------- 保存 ----------
def test_check():
    assert marks.check([5, 1, 5], 10) == [1, 5]
    for v in ([10], [-1], [1.5], [True], 'x', None):
        with pytest.raises(KitError):
            marks.check(v, 10)


@pytest.fixture
def web(tmp_path):
    src = str(tmp_path / '我的 录屏.mp4'); make(src, seconds=2)
    app = server.create_app(str(tmp_path / 'projects')); return app.test_client(), src, tmp_path


def wait(c, pid, i=0):
    for _ in range(300):
        d = c.get(f'/api/projects/{pid}').get_json()
        if all(r['state'] != 'preparing' for r in d['recs']):
            return dict(d['recs'][i], lead=d['lead'])
        time.sleep(.05)
    raise AssertionError('一直没准备好')


def test_save_and_reopen(web):
    c, src, tmp = web; pid = c.post('/api/open', json=dict(path=src)).get_json()['id']
    d = wait(c, pid); assert d['state'] == 'ready' and d['frames'] == 120 and d['marks'] == [] and d['lead'] == .15
    assert c.put(f'/api/projects/{pid}/recs/1/marks', json=dict(marks=[90, 30], lead=0)).get_json() == dict(marks=[30, 90])
    again = server.create_app(str(tmp / 'projects')).test_client()                                       # 关掉再打开
    assert again.post('/api/open', json=dict(path=src)).get_json()['id'] == pid
    d = wait(again, pid); assert d['state'] == 'ready' and d['marks'] == [30, 90] and d['lead'] == 0
    j = json.loads((tmp / 'projects' / pid / '打点.json').read_text('utf-8')); assert j['录屏'][0]['击杀秒'] == [.5, 1.5]
    assert c.put(f'/api/projects/{pid}/recs/1/marks', json=dict(marks=[120], lead=0)).status_code == 400        # 超出长度不能存
    assert wait(c, pid)['marks'] == [30, 90]
    r = c.get(f'/api/projects/{pid}/recs/1/video', headers={'Range': 'bytes=0-99'}); assert r.status_code == 206 and len(r.data) == 100


def test_existing_project_is_never_overwritten(web):
    c, src, tmp = web; old = tmp / 'projects' / '我的 录屏'; old.mkdir(parents=True); (old / 'config.yaml').write_text('别动我', 'utf-8')
    assert c.post('/api/open', json=dict(path=src)).get_json()['id'] == '我的 录屏_2'
    assert os.listdir(old) == ['config.yaml']


def test_damaged_marks_are_not_replaced(web):
    c, src, tmp = web; pid = c.post('/api/open', json=dict(path=src)).get_json()['id']; wait(c, pid)
    p = tmp / 'projects' / pid / '打点.json'; p.write_text('{坏了', 'utf-8')
    assert c.put(f'/api/projects/{pid}/recs/1/marks', json=dict(marks=[1], lead=0)).status_code == 400
    assert p.read_text('utf-8') == '{坏了'


def test_upload(web):
    from urllib.parse import quote
    c, src, tmp = web; data = open(src, 'rb').read(); h = {'X-File-Name': quote('../拖进来.mp4')}
    pid = c.post('/api/upload', data=data, headers=h).get_json()['id']; assert pid == '拖进来' and wait(c, pid)['state'] == 'ready'
    assert os.listdir(tmp / 'projects' / '拖入的录屏') == ['拖进来.mp4']
    assert c.post('/api/upload', data=b'not a video', headers=h).status_code == 400
    assert os.listdir(tmp / 'projects' / '拖入的录屏') == ['拖进来.mp4']


def test_only_this_computer(web):
    c, src, _ = web
    assert c.get('/api/projects', headers={'Host': 'evil.example'}).status_code == 403
    assert c.post('/api/open', json=dict(path=src), headers={'Sec-Fetch-Site': 'cross-site'}).status_code == 403
    assert c.get('/api/projects/..').status_code in (400, 404)
    assert c.post('/api/open', json=dict(path=__file__)).status_code == 400
    assert 'ts' in c.post('/api/open', json=dict(path='录屏.ts')).get_json()['error']


# ---------- 几段录屏 ----------
def test_several_recordings(web):
    c, src, tmp = web; b = str(tmp / 'b.mp4'); make(b, seconds=1); pid = c.post('/api/open', json=dict(path=src)).get_json()['id']; u = f'/api/projects/{pid}'
    assert c.post(u + '/recs/open', json=dict(path=b)).get_json()['rec'] == '2' == c.post(u + '/recs/open', json=dict(path=b)).get_json()['rec']      # 同一段不会加两次
    assert wait(c, pid, 0)['frames'] == 120 and wait(c, pid, 1)['frames'] == 60
    assert c.put(u + '/recs/1/marks', json=dict(marks=[100], lead=0)).status_code == 200 and c.put(u + '/recs/2/marks', json=dict(marks=[100], lead=0)).status_code == 400
    c.put(u + '/recs/2/marks', json=dict(marks=[7], lead=0)); assert c.put(u + '/order', json=dict(order=['2', '1'])).status_code == 200
    assert [(r['id'], r['marks']) for r in c.get(u).get_json()['recs']] == [('2', [7]), ('1', [100])]
    for bad in (['1'], ['1', '1'], ['1', '3'], None): assert c.put(u + '/order', json=dict(order=bad)).status_code == 400
    assert c.post('/api/open', json=dict(path=b)).get_json()['id'] == pid                                    # 从哪一段都能回到这个项目
    assert c.delete(u + '/recs/2').status_code == 200 and c.delete(u + '/recs/1').status_code == 400         # 最后一段不能移除
    folder = tmp / 'projects' / pid / '缓存'; assert not (folder / '2').exists() and (folder / '小视频.mp4').exists() and os.path.isfile(b)
    assert c.post(u + '/recs/open', json=dict(path=b)).get_json()['rec'] == '3' and wait(c, pid, 1)['marks'] == []       # 编号不重复用
    assert c.get(u + '/recs/..%5C1/video').status_code in (400, 404)


def test_removing_while_preparing(web):
    c, src, tmp = web; b = str(tmp / 'b.mp4'); make(b, seconds=20); pid = c.post('/api/open', json=dict(path=src)).get_json()['id']; u = f'/api/projects/{pid}'; wait(c, pid)
    c.post(u + '/recs/open', json=dict(path=b)); c.get(u); assert c.delete(u + '/recs/2').status_code == 200; folder = tmp / 'projects' / pid / '缓存'; jobs = c.application.jobs
    for _ in range(300):
        if not jobs.d: break
        time.sleep(.05)
    time.sleep(.3); assert not jobs.d and not jobs.gone and not (folder / '2').exists()


def test_old_project_still_opens(web):
    c, src, tmp = web; p = tmp / 'projects' / '旧的'; p.mkdir(parents=True)
    (p / '打点.json').write_text(json.dumps(dict(版本=1, 录屏=src, 帧率=60, 提前量=.2, 击杀帧=[30, 90], 击杀秒=[.5, 1.5])), 'utf-8')
    assert c.post('/api/open', json=dict(path=src)).get_json()['id'] == '旧的'; d = wait(c, '旧的'); assert d['marks'] == [30, 90] and d['lead'] == .2 and d['id'] == '1'
    c.put('/api/projects/旧的/recs/1/marks', json=dict(marks=[31], lead=.2)); assert json.loads((p / '打点.json').read_text('utf-8'))['录屏'][0]['击杀帧'] == [31]
