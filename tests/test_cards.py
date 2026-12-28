# 片段卡片：怎么改都仍然卡点；改动跟着打点走；画面裁切和引擎算的一样
import copy, os, random, time

import numpy as np
import pytest

from clips import make      # 先导入它，app 和 tool 才在搜索路径里
import cards, make_config, marks, media, server
from media import KitError
from montage import Project
from test_film import finish
from test_sync import errors, light, ok, onset, recording, song, sound, turn

T = 60 / 128
CLIP = lambda f, i='1', dur=40.: dict(编号=i, 文件=f'{i}.mp4', 击杀帧=f, 时长=dur, 有声音=True, 大小=(1920, 1080))
NONE = dict(自定顺序=False, 片段=[], 画面={})


def saved(segs, custom=False, **kw):
    """把现在的片段原样存下来，kw：{第几张: 改动}"""
    L = [dict(录屏=s['录屏'], 击杀帧=s['击杀帧'], **{k: s[k] for k in cards.PLAIN}) for s in segs]
    for i, e in kw.items(): L[int(i[1:])].update(e)
    return dict(自定顺序=custom, 片段=L, 画面={})


def test_random_edits_never_break_the_cut(tmp_path):
    make(str(tmp_path / '1.mp4'), fps=30, seconds=40); song(str(tmp_path / '歌.wav'), 128, 6.25, 90, kick=True); r = random.Random(7); slow = 0
    for _ in range(80):
        bpm = r.uniform(70, 180); t = 60 / bpm; f = sorted(r.sample(range(2400), r.choice([1, 2, 3, 5, 8, 14]))); clip = dict(CLIP(f), 文件=str(tmp_path / '1.mp4'), 时长=40.)
        S = saved(cards.resolve([clip], t, NONE), True)
        for q in S['片段']: q.update(开=r.random() < .8, 开头=r.randint(-6, 12), 结尾=r.randint(-6, 12), 慢动作=r.random() < .5, 字幕=r.choice([None, '', '漂亮']))
        S['片段'][0]['开'] = True; r.shuffle(S['片段']); segs = cards.resolve([clip], t, copy.deepcopy(S)); on = [s for s in segs if s['开']]
        for a, b in zip(sorted(on, key=lambda s: s['a']), sorted(on, key=lambda s: s['a'])[1:]): assert a['e'] <= b['a'] + 1e-3                             # 不重复用同一段画面
        for s in on: assert [h for h in map(marks.seconds, f) if s['a'] < h < s['e'] - 1e-3 and h not in s['g']] == [] and s['拍数'] >= 1                     # 不会带进别的击杀
        c, info = make_config.build([clip], dict(文件=str(tmp_path / '歌.wav'), 重拍=6.25, BPM=bpm), make_config.options({}), saved=S)
        (tmp_path / 'config.yaml').write_text(make_config.text(c), 'utf-8'); p = Project(str(tmp_path / 'config.yaml')); hit = []
        for sh in p.shots:
            an = sh['an']; H = sh['q'].get('高光') or []; got = [h for h, _ in an[1:-1]] + ([an[0][0]] if an[0][0] in H else []); hit += got; assert sorted(got) == sorted(H)
            assert all(abs(b * 4 - round(b * 4)) < 1e-6 for _, b in an)
        slow += sum(s['慢'] for s in on); assert sorted(hit) == sorted(h for s in on for h in s['g']) and abs(p.END - info['时长']) < .06
        for s, q in zip(on, p.segs):                                                                                                                          # 字幕正好在最后一杀出现
            if s['字']: assert next(b for sh in p.shots if sh['seg'] is q for h, b in sh['an'] if h == s['g'][-1]) == q['b0'] + s['字幕拍']
    assert slow > 30


def test_buttons_stop_where_they_should():
    f = [300, 420, 1500]; c = [CLIP(f)]; a = cards.resolve(c, T, NONE); assert [len(s['g']) for s in a] == [2, 1] and a[0]['自动字幕'] == '双杀' and a[1]['自动字幕'] == ''
    for key, k in (('开头', 0), ('结尾', 1)):
        for d, can in ((1, '能加'), (-1, '能减')):
            S = saved(a); n = 0
            while (s := cards.resolve(c, T, S)[0])[can][k]:
                b = s['拍数']; S['片段'][0][key] = s[key] + d; s = cards.resolve(c, T, S)[0]; assert s['拍数'] == b + d; n += 1; assert n < 60                        # 每按一下正好一拍
            S['片段'][0][key] += d; assert cards.resolve(c, T, S)[0]['拍数'] == s['拍数'] and n


def test_edits_follow_the_kills():
    c = [CLIP([300, 420, 1500]), CLIP([200], '2')]; a = cards.resolve(c, T, NONE); S = saved(a[::-1], True, _1=dict(慢动作=True)); assert [s['编号'] for s in cards.resolve(c, T, S)] == ['2-200', '1-1500', '1-300']
    c[0]['击杀帧'] = [303, 420, 900, 1498]; L = cards.resolve(c, T, S)                                                                 # 微调两个、新打一个
    assert [s['编号'] for s in L] == ['2-200', '1-1498', '1-303', '1-900'] and [s['慢动作'] for s in L] == [False, True, False, False]
    c[0]['击杀帧'] = [900]; assert [s['编号'] for s in cards.resolve(c, T, S)] == ['1-900', '2-200']                                       # 删掉的不留痕迹


def test_bad_edits():
    for q in (dict(开=1), dict(开头=1.5), dict(结尾='1'), dict(字幕='x' * 21), dict(字幕=3), dict(慢动作=None)):
        with pytest.raises(KitError): cards.edit(q)
    for q in (dict(裁切=[.5, .4, 0, 0], 中心=[.5, .5]), dict(裁切=[0, 0, 0], 中心=[.5, .5]), dict(裁切=[0, 0, 0, -1], 中心=[.5, .5]), dict(裁切=[0] * 4, 中心=[2, 0])):
        with pytest.raises(KitError): cards.frame(q)


def test_black_bars(tmp_path):
    im = np.zeros((360, 640, 3), np.uint8); im[45:315, 80:560] = 150; p = str(tmp_path / 'a.mp4'); write(p, im)
    t, b, l, r = media.black_bars(p, 120); assert all(0 <= x - y < .006 for x, y in ((t, .125), (b, .125), (l, .125), (r, .125)))
    write(p, np.full((360, 640, 3), 150, np.uint8)); assert media.black_bars(p, 120) == [0, 0, 0, 0]
    write(p, np.full((360, 640, 3), 5, np.uint8)); assert media.black_bars(p, 120) == [0, 0, 0, 0]


def write(p, im):
    from common import ffmpeg
    import subprocess
    subprocess.run([ffmpeg(), '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{im.shape[1]}x{im.shape[0]}', '-r', '60', '-i', '-', '-pix_fmt', 'yuv420p', p], input=im.tobytes() * 120, check=True)


# ---------- 真的出一条片子 ----------
@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setitem(make_config.STYLES, '标准', dict(特效强度=0, 每拍脉冲=0, 闪白强度=0, 高光力度=.7)); src = str(tmp_path / '录屏.mkv'); K = recording(src, [2.1, 3.7, 10.2], seconds=14); a = str(tmp_path / '歌.wav'); song(a, 130, 2.5, 40)
    root = tmp_path / 'projects'; c = server.create_app(str(root)).test_client(); pid = c.post('/api/open', json=dict(path=src)).get_json()['id']; u = f'/api/projects/{pid}'
    while c.get(u).get_json()['recs'][0]['state'] == 'preparing': time.sleep(.05)
    assert '击杀点' in c.get(u + '/cards').get_json()['blocked']
    c.put(u + '/recs/1/marks', json=dict(marks=[round(k * 60) for k in K], lead=0)); c.post(u + '/song/open', json=dict(path=a)); c.put(u + '/song', json=dict(drop=2.5, bpm=130)); return c, u, root / pid


def test_edited_film_is_still_on_beat(web):
    c, u, folder = web; L = c.get(u + '/cards').get_json()['cards']; assert [q['击杀'] for q in L] == [2, 1]
    L = L[::-1]; L[0].update(慢动作=True, 结尾=1, 字幕='就这一下'); L[1].update(慢动作=True, 开头=1, 字幕='')
    d = c.put(u + '/cards', json=dict(cards=L)).get_json(); assert [q['编号'] for q in d['cards']] == [q['编号'] for q in L] and d['cards'][0]['结尾'] == 1 and d['edited']
    c.post(u + '/film/preview'); d = finish(c, u); assert d['job']['state'] == 'done', d
    p = Project(str(folder / 'config.yaml'), True); out = str(folder / d['preview']['name']); R = errors(p, out); V, x = light(out), sound(out)          # 段中间的击杀
    for sh in p.shots:                                                                                                                                      # 慢动作的击杀在镜头的第一帧
        if sh['q'].get('缩放') == make_config.SLOW_ZOOM:
            t = p.t(sh['b0']); beat = onset(x, t); first, full = turn(V, int(t * p.fps), 10); R.append((sh['b0'], .5, round((first / p.fps - beat) * p.fps, 2), round((full / p.fps - beat) * p.fps, 2)))
    assert len(R) == 3; ok(R)
    L[0]['开'] = False; c.put(u + '/cards', json=dict(cards=L)); f = c.get(u + '/film').get_json(); assert not f['preview']['fresh'] and f['plan']['击杀'] == 2           # 改了片段，要重新预览
    L[1]['开'] = False; c.put(u + '/cards', json=dict(cards=L)); assert '全都关掉' in c.get(u + '/film').get_json()['blocked'] and len(c.get(u + '/cards').get_json()['cards']) == 2


def test_saving_and_repair(web):
    c, u, folder = web; L = c.get(u + '/cards').get_json()['cards']; p = folder / '片段.json'
    for bad in (L[:1], L + L[:1], [dict(L[0], 开头='x'), L[1]], None): assert c.put(u + '/cards', json=dict(cards=bad)).status_code == 400
    assert not p.exists() and c.put(u + '/recs/1/frame', json=dict(裁切=[.1, .1, 0, 0], 中心=[.2, .5])).status_code == 200 and c.put(u + '/recs/1/frame', json=dict(裁切=[.1])).status_code == 400
    assert c.put(u + '/recs/9/frame', json=dict(裁切=[0] * 4, 中心=[.5, .5])).status_code == 400
    c.put(u + '/cards', json=dict(cards=L[::-1])); assert c.delete(u + '/cards').status_code == 200; d = c.get(u + '/cards').get_json(); assert [q['编号'] for q in d['cards']] == [q['编号'] for q in L] and d['frames']['1']['中心'] == [.2, .5]
    p.write_text('{坏了', 'utf-8'); assert '恢复自动' in c.get(u + '/cards').get_json()['blocked'] and c.put(u + '/cards', json=dict(cards=L)).status_code == 400 and p.read_text('utf-8') == '{坏了'
    c.delete(u + '/cards'); assert len(c.get(u + '/cards').get_json()['cards']) == 2
    r = c.get(u + '/recs/1/frame?at=5'); assert r.status_code == 200 and r.data[:2] == b'\xff\xd8' and c.get(u + '/recs/1/frame?at=99999').status_code == 400


@pytest.mark.parametrize('ratio,left', [('竖版', 0.), ('方形', 1.), ('横版', .5)])
def test_framing_matches_the_page(tmp_path, ratio, left):
    """画面从左到右由暗到亮，两边和上下有黑边：成片里的亮度范围，要等于网页上框出来的那一块"""
    im = np.zeros((360, 640, 3), np.uint8); im[60:300, 100:540] = np.linspace(40, 230, 440).astype(np.uint8)[None, :, None]; src = str(tmp_path / 'a.mp4'); write(src, im); song(str(tmp_path / '歌.wav'), 128, 2.5, 40)
    clip = dict(编号='1', 文件=src, 击杀帧=[60], 时长=2., 有声音=False, 大小=(640, 360)); fr = dict(裁切=[60 / 360, 60 / 360, 100 / 640, 100 / 640], 中心=[left, .5])
    c, _ = make_config.build([clip], dict(文件=str(tmp_path / '歌.wav'), 重拍=2.5, BPM=128), make_config.options(dict(画面比例=ratio, 风格='干净')), saved=dict(NONE, 画面={'1': fr}))
    assert '&' not in make_config.text(c); c.update(特效强度=0, 每拍脉冲=0, 闪白强度=0); (tmp_path / 'config.yaml').write_text(make_config.text(c), 'utf-8'); p = Project(str(tmp_path / 'config.yaml'), True); p.prep(); p.cs = 0; p.rd = None; f = p.main_frame(p.t(1)); p.rd.close()
    A = p.ww / p.wh; w = min(440, 240 * A); x0 = min(max(left * 440 - w / 2, 0), 440 - w); lo, hi = (40 + 190 * x / 440 for x in (x0, x0 + w)); row = f[f.shape[0] // 2, :, 1].astype(float)
    assert f[2:-2, 2:-2].min() > 30 and abs(row[3] - lo) < 12 and abs(row[-4] - hi) < 12, (row[3], lo, row[-4], hi)
