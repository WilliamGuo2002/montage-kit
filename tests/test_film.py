# 出片：生成的 config 引擎认、每个击杀都在拍子上；先预览再正式版
import os, random, time

import pytest

from clips import make      # 先导入它，app 和 tool 才在搜索路径里
import make_config, marks, music, render, server
from common import load_yaml
from media import KitError
from montage import Project
from test_sync import errors, ok, recording, song


@pytest.fixture(scope='module')
def material(tmp_path_factory):
    d = tmp_path_factory.mktemp('m'); make(str(d / '录屏.mp4'), fps=30, seconds=40); song(str(d / '歌.wav'), 128, 6.25, 90, kick=True); return d


def check(d, frames, bpm=128., opt=None, drop=6.25):
    """生成 config 交给引擎排时间线（不渲染），返回每一小段的速度"""
    s = dict(文件=str(d / '歌.wav'), 重拍=drop, BPM=bpm); c, info = make_config.build([dict(文件=str(d / '录屏.mp4'), 击杀帧=frames, 时长=40., 有声音=True)], s, make_config.options(opt or {}))
    (d / 'config.yaml').write_text(make_config.text(c), 'utf-8'); p = Project(str(d / 'config.yaml')); V = []; hit = []; end = 0
    for sh in p.shots:
        an = sh['an']; assert sh['a'] >= end - 1e-3; end = sh['e']                     # 按顺序，不重复用同一段录屏
        hit += [h for h, _ in an[1:-1]] + ([an[0][0]] if an[0][0] > sh['a'] or an[0][0] in sh['q']['高光'] else [])
        assert all(abs(b * 2 - round(b * 2)) < 1e-6 for _, b in an); V += [(x1 - x0) / ((y1 - y0) * p.T) for (x0, y0), (x1, y1) in zip(an, an[1:])]
    assert sorted(hit) == [marks.seconds(f) for f in frames]; assert abs(p.END - info['时长']) < .06 and info['击杀'] == len(frames)
    return V, info, p


def test_random_kills_all_land_on_beats(material):
    r = random.Random(4); seen = []
    for _ in range(60):
        f = sorted(r.sample(range(0, 2399), r.choice([1, 2, 3, 5, 8, 14]))); V, *_ = check(material, f, r.uniform(70, 180)); seen += V
    assert max(seen) < 2.3; print('最快', max(seen), '最慢', min(seen))


def test_edges_of_the_recording(material):
    for f in ([0], [3], [20], [2399], [2390], [0, 2399], [100, 101, 102], list(range(300, 420, 10))): check(material, f, 95.); check(material, f, 170.)


def test_well_spaced_kills_look_natural(material):
    V, info, _ = check(material, [300, 420, 560, 1500]); assert info['段数'] == 2 and all(.6 < v < 1.6 for v in V), V


def test_title_and_early_drop(material):
    _, i, p = check(material, [600], opt=dict(标题='这波几分: 5')); assert p.hasopen and not i['提示'] and p.D > 2
    for f in (600, 150):                                                       # 开场背景里不能先看到击杀
        _, _, p = check(material, [f], opt=dict(标题='x')); a = p.c['开场']['视频']['从']; assert not a <= f / 60 <= a + p.D
    _, i, p = check(material, [600], opt=dict(标题='x'), drop=.3); assert not p.hasopen and i['提示']


def test_options():
    for bad in (dict(风格='x'), dict(画面比例='x'), dict(原声=2), dict(原声='1'), dict(标题='x' * 41), dict(标题=1)):
        with pytest.raises(KitError): make_config.options(bad)
    for r in make_config.RATIOS: make_config.options(dict(画面比例=r))


# ---------- 整个流程 ----------
@pytest.fixture
def web(tmp_path):
    src = str(tmp_path / '录屏.mkv'); K = recording(src, [2.1, 3.7, 10.2], seconds=13); a = str(tmp_path / '歌.wav'); song(a, 130, 2.5, 40)
    root = tmp_path / 'projects'; app = server.create_app(str(root)); c = app.test_client(); pid = c.post('/api/open', json=dict(path=src)).get_json()['id']; u = f'/api/projects/{pid}'
    while c.get(u).get_json()['recs'][0]['state'] == 'preparing': time.sleep(.05)
    c.post(u + '/song/open', json=dict(path=a)); c.put(u + '/song', json=dict(drop=2.5, bpm=130)); c.put(u + '/recs/1/marks', json=dict(marks=[round(k * 60) for k in K], lead=0))
    return c, u, root / pid


def finish(c, u, seconds=60):
    t = time.time()
    while (d := c.get(u + '/film').get_json())['job']['state'] == 'running':
        assert time.time() - t < seconds; time.sleep(.1)
    return d


def test_preview_then_final(web, monkeypatch):
    c, u, folder = web; monkeypatch.setitem(make_config.STYLES, '标准', dict(特效强度=0, 每拍脉冲=0, 闪白强度=0, 高光力度=.7))      # 关掉特效才量得准画面
    assert c.post(u + '/film/final').status_code == 400                                                                                       # 没预览不能出正式版
    (folder / 'config.yaml').write_text('我手写的', 'utf-8')
    assert c.post(u + '/film/preview').status_code == 200 and c.post(u + '/film/preview').status_code == 400                                   # 同时只出一条
    d = finish(c, u); assert d['job']['state'] == 'done' and d['preview']['fresh'] and not d['preview']['warnings'], d
    assert (folder / 'config_手改1.yaml').read_text('utf-8') == '我手写的'
    ok(errors(Project(str(folder / 'config.yaml'), True), str(folder / d['preview']['name'])))
    assert c.put(u + '/film', json=dict(d['options'], 风格='炸裂')).status_code == 200
    assert not c.get(u + '/film').get_json()['preview']['fresh'] and c.post(u + '/film/final').status_code == 400                               # 改了设置，要重新预览
    c.put(u + '/film', json=d['options']); names = []
    for _ in range(2):
        assert c.post(u + '/film/final').status_code == 200; d = finish(c, u, 120); assert d['job']['state'] == 'done', d; names.append(d['final']['name'])
    assert names == ['录屏.mp4', '录屏_2.mp4'] and all((folder / n).stat().st_size > 1000 for n in names)                                        # 不覆盖上一条成片
    ok(errors(Project(str(folder / 'config.yaml')), str(folder / names[1]))); assert not (folder / 'config_手改2.yaml').exists()
    r = c.get(u + '/film/final.mp4', headers={'Range': 'bytes=0-9'}); assert r.status_code == 206


def test_cancel_and_failure_leave_nothing_half_done(web):
    c, u, folder = web; assert c.post(u + '/film/preview').status_code == 200; t = time.time()
    while not any(p.suffix == '.mp4' for p in folder.iterdir()) and time.time() - t < 20: time.sleep(.05)
    c.post(u + '/film/cancel'); d = finish(c, u); assert d['job']['cancelled'] and d['preview'] is None and not [p for p in folder.iterdir() if p.suffix == '.mp4']
    s = music.load(str(folder))['文件']; os.replace(s, s + 'x'); d = c.get(u + '/film').get_json(); assert '找不到这首歌' in d['blocked'] and c.post(u + '/film/preview').status_code == 400
    os.replace(s + 'x', s); c.put(u + '/recs/1/marks', json=dict(marks=[], lead=0)); assert '击杀点' in c.get(u + '/film').get_json()['blocked']


def test_several_recordings_make_one_film(web, tmp_path, monkeypatch):
    c, u, folder = web; monkeypatch.setitem(make_config.STYLES, '标准', dict(特效强度=0, 每拍脉冲=0, 闪白强度=0, 高光力度=.7))
    b, idle = str(tmp_path / '第二局.mkv'), str(tmp_path / '空.mkv'); K = recording(b, [1.9, 4.3], fps=30, seconds=8); recording(idle, [1], seconds=3)          # 帧率也不一样
    for f in (b, idle): assert c.post(u + '/recs/open', json=dict(path=f)).status_code == 200
    while any(r['state'] == 'preparing' for r in c.get(u).get_json()['recs']): time.sleep(.05)
    c.put(u + '/recs/2/marks', json=dict(marks=[round(k * 60) for k in K], lead=0)); c.post(u + '/film/preview'); d = finish(c, u)
    assert d['job']['state'] == 'done' and d['plan']['击杀'] == 5 and '1 段录屏没有击杀点' in d['preview']['warnings'][0], d
    p = Project(str(folder / 'config.yaml'), True); R = errors(p, str(folder / d['preview']['name'])); assert len(R) == 5; ok(R)
    c.put(u + '/order', json=dict(order=['2', '3', '1'])); assert not c.get(u + '/film').get_json()['preview']['fresh']                                      # 换了顺序，要重新预览
    c.post(u + '/film/preview'); d = finish(c, u); p = Project(str(folder / 'config.yaml'), True); assert os.path.basename(p.c['片段'][0]['文件']) == '第二局.mkv'
    R = errors(p, str(folder / d['preview']['name'])); assert len(R) == 5; ok(R)
