# 击杀间隔：一拍一个也要准，而且真的有那么快
import copy, os, random, time

import pytest

from clips import make      # 先导入它，app 和 tool 才在搜索路径里
import cards, make_config, marks, server
from media import KitError
from montage import Project
from test_cards import CLIP, NONE, saved
from test_film import finish
from test_sync import errors, light, ok, onset, recording, song, sound, turn


@pytest.fixture(scope='module')
def d(tmp_path_factory):
    d = tmp_path_factory.mktemp('p'); song(str(d / '歌.wav'), 128, 6.25, 90, kick=True)
    for i in '12': make(str(d / f'{i}.mp4'), fps=30, seconds=40)
    return d


def beats(d, clips, bpm, S):
    """生成 config 交给引擎排时间线，返回 [(录屏, 击杀, 第几拍)] 和每小段的速度"""
    clips = [dict(q, 文件=str(d / q['文件'])) for q in clips]; T = 60 / bpm
    c, info = make_config.build(clips, dict(文件=str(d / '歌.wav'), 重拍=6.25, BPM=bpm), make_config.options({}), saved=copy.deepcopy(S)); (d / 'config.yaml').write_text(make_config.text(c), 'utf-8'); p = Project(str(d / 'config.yaml')); R = []; V = []
    for sh in p.shots:
        an = sh['an']; H = sh['q'].get('高光') or []; got = an[1:-1] + ([an[0]] if an[0][0] in H else []); assert sorted(h for h, _ in got) == sorted(H); R += [(sh['f'], h, b) for h, b in got]; V += [(x1 - x0) / ((y1 - y0) * T) for (x0, y0), (x1, y1) in zip(an, an[1:])]
    assert abs(p.END - info['时长']) < .06; R.sort(key=lambda r: r[2])
    for s, q in zip([s for s in cards.resolve(clips, T, S) if s['开']], p.segs):                      # 字幕出现的那一拍正好有击杀，而且来得及看
        if s['字']: b = q['b0'] + s['字幕拍']; assert any(abs(b - r[2]) < 1e-6 for r in R) and ((s['拍数'] - s['字幕拍']) * T >= .9 or s['字幕拍'] <= s['前拍'])
    return R, V


@pytest.mark.parametrize('most', [1, 2, 4])
def test_spacing_is_kept(d, most):
    r = random.Random(most)
    for _ in range(25):
        C = [CLIP(sorted(r.sample(range(2400), r.choice([1, 2, 4, 9]))), i) for i in '12']; bpm = r.uniform(70, 180); S = dict(NONE, 间隔=most); R, V = beats(d, C, bpm, S)
        assert len(R) == sum(len(q['击杀帧']) for q in C) and all(b == int(b) for *_, b in R), R; gaps = [y[2] - x[2] for x, y in zip(R, R[1:])]
        assert all(1 <= g <= most for g in gaps), gaps                                                  # 段和段之间、录屏和录屏之间都算
        if most == 1: assert R[0][2] <= 1 and set(gaps) == {1}


@pytest.mark.parametrize('most', [1, 2, 4])
def test_random_edits(d, most):
    r = random.Random(most + 10); slow = 0
    for _ in range(25):
        C = [CLIP(sorted(r.sample(range(2400), r.choice([1, 2, 4, 9]))), i) for i in '12']; bpm = r.uniform(70, 180); T = 60 / bpm; S = dict(saved(cards.resolve(C, T, dict(NONE, 间隔=most)), True), 间隔=most)
        for q in S['片段']: q.update(开=r.random() < .8, 开头=r.randint(-4, 6), 结尾=r.randint(-4, 6), 慢动作=r.random() < .4)
        S['片段'][0]['开'] = True; r.shuffle(S['片段']); R, V = beats(d, C, bpm, S); on = [s for s in cards.resolve(C, T, copy.deepcopy(S)) if s['开']]; slow += sum(s['慢'] for s in on)
        assert all(b == int(b) for *_, b in R) and len({b for *_, b in R}) == len(R) == sum(len(s['g']) for s in on)
        for i in '12':                                                                                  # 不重复用同一段画面，也不带进别的击杀
            M = sorted((m[0], m[1], m[3]) for s in on if s['录屏'] == i for m in s['镜']); H = [marks.seconds(f) for q in C if q['编号'] == i for f in q['击杀帧']]
            assert all(x[1] <= y[0] + 2e-3 for x, y in zip(M, M[1:])), M; assert all(h in g for a, e, g in M for h in H if a < h < e - 1e-3)
    assert slow > 10


def test_natural_speed_between_cuts(d):
    R, V = beats(d, [CLIP([300, 480, 660, 1500])], 130., dict(NONE, 间隔=1)); assert [b for *_, b in R] == [1, 2, 3, 4] and all(.45 < v < 1.05 for v in V), V      # 隔 3 秒：剪掉空档，不是加速


def test_bad_spacing():
    for v in (3, 0, '1', True, .5):
        with pytest.raises(KitError): cards.pace(v)


def test_one_kill_per_beat_film(tmp_path, monkeypatch):
    monkeypatch.setitem(make_config.STYLES, '标准', dict(特效强度=0, 每拍脉冲=0, 闪白强度=0, 高光力度=.7)); a, b, s = str(tmp_path / 'a.mkv'), str(tmp_path / 'b.mkv'), str(tmp_path / '歌.wav')
    K = [recording(a, [2.1, 3.7, 4.1, 10.2], seconds=13), recording(b, [1.9, 6.3], fps=30, seconds=9)]; song(s, 134.64, 2.5, 30); root = tmp_path / 'projects'; c = server.create_app(str(root)).test_client(); pid = c.post('/api/open', json=dict(path=a)).get_json()['id']; u = f'/api/projects/{pid}'
    c.post(u + '/recs/open', json=dict(path=b))
    while any(r['state'] == 'preparing' for r in c.get(u).get_json()['recs']): time.sleep(.05)
    for i, k in enumerate(K, 1): c.put(u + f'/recs/{i}/marks', json=dict(marks=[round(x * 60) for x in k], lead=0))
    c.post(u + '/song/open', json=dict(path=s)); c.put(u + '/song', json=dict(drop=2.5, bpm=134.64)); assert c.put(u + '/pace', json=dict(pace=3)).status_code == 400
    r = c.put(u + '/pace', json=dict(pace=1)).get_json(); assert r['pace'] == 1 and r['edited']; r['cards'][-1]['慢动作'] = True; assert c.put(u + '/cards', json=dict(cards=r['cards'])).get_json()['pace'] == 1
    c.post(u + '/film/preview'); f = finish(c, u); assert f['job']['state'] == 'done' and not f['preview']['warnings'], f; folder = root / pid; p = Project(str(folder / 'config.yaml'), True); out = str(folder / f['preview']['name']); R = errors(p, out); V, x = light(out), sound(out)
    for sh in p.shots:
        if sh['q'].get('缩放'): t = p.t(sh['b0']); q = onset(x, t); m = turn(V, int(t * p.fps), 10); R.append((sh['b0'], .5, *(round((v / p.fps - q) * p.fps, 2) for v in m)))
    assert [q[0] for q in R] == [1, 2, 3, 4, 5, 6]; ok(R)
    c.delete(u + '/cards'); assert c.get(u + '/cards').get_json()['pace'] is None
