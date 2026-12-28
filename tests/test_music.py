# 找鼓点：选歌、自动分析、保存；以及网页听到的秒数和引擎读到的一致
import json, os
from urllib.parse import quote

import numpy as np
import pytest

from clips import make      # 先导入它，app 和 tool 才在搜索路径里
import music, server
from common import SR, read_audio, run_ff
from test_sync import onset, song


@pytest.fixture
def web(tmp_path):
    src = str(tmp_path / '录屏.mp4'); make(src, seconds=1); a = str(tmp_path / '我的 歌.wav'); song(a, 128, 6.25, 40, kick=True)
    c = server.create_app(str(tmp_path / 'projects')).test_client(); pid = c.post('/api/open', json=dict(path=src)).get_json()['id']
    return c, f'/api/projects/{pid}/song', a, tmp_path / 'projects' / pid


def test_find_tune_and_reopen(web):
    c, u, a, folder = web; assert c.get(u).get_json() == dict(song=None)
    s = c.post(u + '/open', json=dict(path=a)).get_json()['song']; assert s['name'] == '我的 歌.wav' and abs(s['drop'] - 6.25) < .003 and abs(s['bpm'] - 128) < .02
    s = c.put(u, json=dict(drop=6.25 + 60 / 128, bpm=128.004)).get_json()['song']; assert s['drop'] == 6.7188 and s['bpm'] == 128.004
    again = server.create_app(str(folder.parent)).test_client()
    assert again.get(u).get_json()['song'] == s and again.post(u + '/open', json=dict(path=a)).get_json()['song'] == s      # 再选同一首，调好的不丢
    assert abs(s['auto']['drops'][0] - 6.25) < .003


def test_bad_values_are_refused(web):
    c, u, a, folder = web; assert c.put(u, json=dict(drop=1, bpm=120)).status_code == 400
    s = c.post(u + '/open', json=dict(path=a)).get_json()['song']
    for b in (dict(drop=-1, bpm=120), dict(drop=99, bpm=120), dict(drop=1, bpm=0), dict(drop=1, bpm=999), dict(drop='1', bpm=120), dict(drop=None, bpm=120), dict()):
        assert c.put(u, json=b).status_code == 400
    assert c.get(u).get_json()['song'] == s


def test_songs_that_cannot_work(web, tmp_path):
    c, u, a, folder = web; p = str(tmp_path / 'x.wav')
    for args in (['-f', 'lavfi', '-i', 'anullsrc', '-t', 20], ['-i', a, '-t', 3]):
        run_ff(['-y', *args, p]); r = c.post(u + '/open', json=dict(path=p)); assert r.status_code == 400 and r.get_json()['error']
    run_ff(['-y', '-i', a, '-t', 11, p]); assert c.post(u + '/open', json=dict(path=p)).status_code == 200
    (tmp_path / 'y.mp3').write_text('不是歌'); assert c.post(u + '/open', json=dict(path=str(tmp_path / 'y.mp3'))).status_code == 400


@pytest.mark.parametrize('ext', ['mp3', 'm4a', 'flac', 'ogg'])
def test_page_and_engine_hear_the_same_second(web, tmp_path, ext):
    c, u, a, folder = web; b = str(tmp_path / f'b.{ext}'); run_ff(['-i', a, *(['-c:a', 'aac'] if ext == 'm4a' else []), b])
    assert c.post(u + '/open', json=dict(path=b)).status_code == 200; r = c.get(u + '/audio'); assert r.status_code == 200
    (tmp_path / 'p.wav').write_bytes(r.data); x, y = read_audio(str(tmp_path / 'p.wav'), 0, ch=1), read_audio(b, 0, ch=1)
    x, y = x / np.abs(x).max(), y / np.abs(y).max()                    # 单声道转立体声会改音量，这里只比时间
    n = min(len(x), len(y)); assert abs(len(x) - len(y)) < 5 and np.abs(x[:n] - y[:n]).max() < .01
    assert abs(onset(x, 6.25) - 6.25) < .003


def test_upload_and_changed_file(web):
    c, u, a, folder = web; h = {'X-File-Name': quote('拖进来的歌.wav')}
    assert c.post(u + '/upload', data=open(a, 'rb').read(), headers=h).get_json()['song']['name'] == '拖进来的歌.wav'
    assert c.post(u + '/upload', data=b'x' * 999, headers=h).status_code == 400 and os.listdir(folder / '素材') == ['拖进来的歌.wav']
    assert c.post(u + '/upload', data=b'x', headers={'X-File-Name': 'a.exe'}).status_code == 400
    song(str(folder / '素材' / '拖进来的歌.wav'), 100, 3, 30); r = c.get(u + '/audio'); assert r.status_code == 400 and '重新选' in r.get_json()['error']


def test_damaged_settings_say_so(web):
    c, u, a, folder = web; c.post(u + '/open', json=dict(path=a)); (folder / '歌.json').write_text('{坏了', 'utf-8')
    assert c.get(u).status_code == 400 and c.put(u, json=dict(drop=1, bpm=120)).status_code == 400
    assert (folder / '歌.json').read_text('utf-8') == '{坏了' and c.post(u + '/open', json=dict(path=a)).status_code == 200
