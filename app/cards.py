# 片段卡片：打点自动排成几段，用户再改顺序、去留、长短、慢动作、字幕和画面。改动存在 片段.json
import json, math, os, threading
from types import SimpleNamespace

import marks
from media import FPS, KitError
from montage import Project

NAME = '片段.json'
LEAD, TAIL, GAP = 1.5, .9, 4.      # 击杀前留多少秒、击杀后留多少秒、隔多久就分成两段
NEAR = 30                          # 打点微调过半秒以内，还算原来那张卡片
NUM = '零单双三四五六七八九十'
PACES = (None, 4, 2, 1)            # 两次击杀最多隔几拍；None 是尽量原速
RUSH = 1.5                         # 快节奏时，中间最多加速到这么多倍；再快就直接跳过去
PLAIN = dict(开=True, 开头=0, 结尾=0, 慢动作=False, 字幕=None)      # 开头、结尾：比自动的多几拍；字幕 None 是自动
_lock = threading.Lock()


def load(folder):
    p = os.path.join(folder, NAME)
    if not os.path.exists(p):
        return dict(自定顺序=False, 间隔=None, 片段=[], 画面={})
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        L = [dict(录屏=str(q['录屏']), 击杀帧=marks.check(q['击杀帧']), **edit(q)) for q in d['片段']]
        return dict(自定顺序=bool(d['自定顺序']), 间隔=pace(d.get('间隔')), 片段=L, 画面={str(k): frame(v) for k, v in d['画面'].items()})
    except (OSError, ValueError, KeyError, TypeError, AttributeError, KitError):
        raise KitError(f'片段设置读不出来，可能损坏了：{p}。到“片段”点“恢复自动排片”就能修好。')


def pace(v):
    if isinstance(v, bool) or v not in PACES: raise KitError('没有这个击杀间隔。')
    return v


def write(folder, d):
    marks.write(folder, dict(版本=1, **d), NAME)


def edit(q):
    """检查一张卡片的改动"""
    r = {k: q.get(k, v) for k, v in PLAIN.items()}; whole = lambda v: isinstance(v, int) and not isinstance(v, bool) and abs(v) <= 200
    if not (isinstance(r['开'], bool) and isinstance(r['慢动作'], bool) and whole(r['开头']) and whole(r['结尾']) and (r['字幕'] is None or isinstance(r['字幕'], str))):
        raise KitError('片段设置的格式不对。')
    if r['字幕'] is not None:
        r['字幕'] = ' '.join(r['字幕'].split())
        if len(r['字幕']) > 20: raise KitError('字幕最多 20 个字。')
    return r


def frame(q):
    """画面：裁切是上、下、左、右各切掉几成；中心是裁完以后保留哪一块"""
    c, m = q['裁切'], q['中心']; ok = lambda L, n: isinstance(L, list) and len(L) == n and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 1 for v in L)
    if not ok(c, 4) or not ok(m, 2) or c[0] + c[1] > .8 or c[2] + c[3] > .8:
        raise KitError('画面裁得太多了，至少要留两成。')
    return dict(裁切=[round(v, 5) for v in c], 中心=[round(v, 5) for v in m])


def split(frames, T, dur, most=None):
    """把击杀分成几段。n0、n1：第一次击杀前、最后一次击杀后各几拍；步：相邻两次击杀隔几拍、中间剪不剪
    most 是 None：段内尽量原速，隔得太远才剪掉。most 是 N：每次击杀前后各留半个 N，前后两次击杀最多隔 N 拍，换段也一样"""
    H = [marks.seconds(f) for f in frames]; fast = most is not None; lead, tail = (most / 2, most / 2) if fast else (max(2, round(LEAD / T)), max(1, round(TAIL / T)))
    whole = (lambda x: int(x * 2 + 1e-6) / 2) if fast else (lambda x: int(x + 1e-6)); far = GAP if fast else max(GAP, (lead + tail) * T); G = [[0]]
    for i in range(1, len(H)):
        G[-1].append(i) if H[i] - H[i - 1] <= far else G.append([i])
    out = []
    for i, I in enumerate(G):
        g = [H[j] for j in I]; n0 = min(lead, whole(g[0] / T)); a = g[0] - n0 * T; hfix = tfix = False      # 击杀前正好 n0 拍，原速播放
        if not n0:                                                        # 录屏一开头就是击杀
            a = 0.; n0 = min(1, lead) if g[0] >= .12 else 0; hfix = True
        steps = []
        for x, y in zip(g, g[1:]):
            m = max(1, round((y - x) / T)); m = min(m, most) if fast else m; steps.append((m, fast and y - x > RUSH * m * T))
        nx = H[G[i + 1][0]] - lead * T if i + 1 < len(G) else dur; room = whole((min(nx, dur) - g[-1]) / T)
        n1 = min(tail, max(0, room)); mid = sum(m for m, _ in steps)
        if not fast and (n0 + mid + n1) % 2 and room > n1: n1 += 1          # 换段落在双数拍上，听着更顺
        e = g[-1] + n1 * T
        if not n1: n1 = min(1, tail); e = max(min(nx, dur), g[-1] + .3 * T); tfix = True      # 录屏快结束了：放慢，不够就定格
        out.append(dict(击杀帧=[frames[j] for j in I], g=g, a=a, e=e, n0=n0, mid=mid, n1=n1, hfix=hfix, tfix=tfix, 步=steps))
    return out


def match(saved, segs):
    """保存过的改动 -> 现在的片段：同一段录屏里，重合的击杀最多的那个"""
    free = list(segs); got = []
    for q in saved:
        n = lambda s: sum(any(abs(f - k) <= NEAR for k in q['击杀帧']) for f in s['击杀帧']) if s['录屏'] == q['录屏'] else 0
        s = max(free, key=n, default=None)
        if s and n(s): s.update({k: q[k] for k in PLAIN}); free.remove(s); got.append(s)
    return got


def limits(L, i, dur):
    """这一段最早、最晚能用到录屏的哪里：不碰到别的击杀，也不和前后片段重复"""
    lo, hi = (L[i - 1]['g'][-1] + 1 / FPS if i else 0.), (L[i + 1]['g'][0] - 1 / FPS if i + 1 < len(L) else dur)
    if i and L[i - 1]['开']: lo = max(lo, L[i - 1]['e'])
    if i + 1 < len(L) and L[i + 1]['开']: hi = min(hi, L[i + 1]['a'])
    return lo, hi


def stretch(L, T, dur):
    """按用户加减的拍数改长短"""
    def place(s):
        if not s['hfix']: s['a'] = s['g'][0] - (s['n0'] + s['开头']) * T
        if not s['tfix']: s['e'] = s['g'][-1] + (s['n1'] + s['结尾']) * T
    least = lambda n: n % 1 or 1                                               # 最少留一拍；快节奏里本来就只有半拍的，留半拍
    for i, s in enumerate(L):
        lo, hi = L[i - 1]['g'][-1] + 1 / FPS if i else 0., L[i + 1]['g'][0] - 1 / FPS if i + 1 < len(L) else dur
        cut = lambda n, d, room: max(int(least(n) - n), min(d, max(0, int(room / T - n + 1e-6))))
        s['开头'] = 0 if s['hfix'] else cut(s['n0'], s['开头'], s['g'][0] - lo); s['结尾'] = 0 if s['tfix'] else cut(s['n1'], s['结尾'], hi - s['g'][-1]); place(s)
    for x, y in zip(L, L[1:]):
        while x['开'] and y['开'] and x['e'] > y['a'] + 1e-6 and (x['结尾'] > 0 or y['开头'] > 0):
            if x['结尾'] > 0: x['结尾'] -= 1
            else: y['开头'] -= 1
            place(x); place(y)
    for i, s in enumerate(L):
        lo, hi = limits(L, i, dur)
        s['能加'] = [not s['hfix'] and s['a'] - T >= lo - 1e-6, not s['tfix'] and s['e'] + T <= hi + 1e-6]
        s['能减'] = [not s['hfix'] and s['n0'] + s['开头'] - 1 >= least(s['n0']), not s['tfix'] and s['n1'] + s['结尾'] - 1 >= least(s['n1'])]


def settle(out, groups, T, fast):
    """慢动作占两倍拍数；再给个别片段补半拍，让每一段的击杀都落在整拍上（快节奏里换段在半拍处）"""
    where = {id(s): (L, i, dur) for L, dur in groups for i, s in enumerate(L)}; pos = 0.; last = None
    for s in out:
        s['前'], s['后'] = s['n0'] + s['开头'], s['n1'] + s['结尾']; s['能慢'] = min(s['e'], s['时长']) - s['g'][-1] >= (.25 if fast else .5) * T; s['慢'] = s['慢动作'] and s['能慢']; s['前拍'], s['后拍'] = s['前'], s['后'] * (2 if s['慢'] else 1)

    def longer(s, d):
        L, i, dur = where[id(s)]; s['后拍'] += d
        if not s['tfix']: s['e'] = max(s['e'], min(s['e'] + d * T * (.5 if s['慢'] else 1), limits(L, i, dur)[1]))
    for s in (s for s in out if s['开']):
        d = -(pos + s['前拍']) % 1
        if d and last: longer(last, d); pos += d
        elif d:
            L, i, dur = where[id(s)]; s['前拍'] += d
            if not s['hfix'] and s['a'] - d * T >= limits(L, i, dur)[0]: s['a'] -= d * T
        pos += s['前拍'] + s['mid'] + s['后拍']; last = s
    if fast and last and last['后拍'] < 2: longer(last, 2 - last['后拍'])           # 最后一杀别刚出现就结束


def single(q, b, plan):
    """引擎按比例分拍，和排好的对不上时：每次击杀都做成一个镜头的第一帧，落点就定死了"""
    a, e, k, g = q; cut = [(a, b, [])] + [(h, plan[h], [h]) for h in g] + [(e, b + k, [])]
    return [[x, round(max(x + .005, y - (1 / FPS if j + 2 < len(cut) else 0)), 4), v - u, h] for j, ((x, u, h), (y, v, _)) in enumerate(zip(cut, cut[1:])) if v > u + 1e-6]


def finish(s, T, fast):
    """定下每个镜头和字幕。镜：[从, 到, 拍数, [击杀]]，快节奏时一段里会有好几个"""
    s['a'], s['e'] = round(max(0., s['a']), 4), round(s['e'], 4); q = [s['a'], 0, s['前拍'], [s['g'][0]]]; M = [q]
    for x, y, (m, jump) in zip(s['g'], s['g'][1:], s['步']):
        if jump: q[1] = round(x + m / 2 * T, 4); q[2] += m / 2; q = [round(y - m / 2 * T, 4), 0, m / 2, [y]]; M.append(q)
        else: q[2] += m; q[3].append(y)
    q[1] = s['e']; q[2] += s['后拍']; s['拍数'] = sum(k for _, _, k, _ in M)
    n = len(s['g']); s['自动字幕'] = '' if n < 2 else NUM[n] + '杀' if n < len(NUM) else f'{n} 连杀'
    s['字'] = s['自动字幕'] if s['字幕'] is None else s['字幕']
    b0 = -s['前拍'] % 1; ask = lambda a, e, b, k, g: {h: y for h, y in Project.anchors(SimpleNamespace(T=T, hits=[], warn=[], t=lambda b: b), a, e, b, float(k), g, s['名字']) if h in g}
    plan = [b0 + s['前拍']]                                                       # 排好的：每次击杀在第几拍
    for m, _ in s['步']: plan.append(plan[-1] + m)
    plan = dict(zip(s['g'], plan))
    if fast: M = [x for q, b in zip(M, [b0 + sum(k for _, _, k, _ in M[:i]) for i in range(len(M))]) for x in ([q] if ask(*q[:2], b, *q[2:]) == {h: plan[h] for h in q[3]} else single(q, b, plan))]
    b = b0; at = {}                                                             # 问引擎：实际落在第几拍
    for a, e, k, g in M:
        if s['慢'] and g and g[-1] == s['g'][-1]: k -= s['后拍']; e = g[-1]; at[e] = b + k; g = g[:-1]
        if g: at.update(ask(a, e, b, k, g))
        b += k
    s['镜'] = M; B = [at[h] - b0 for h in s['g']]; s['字幕拍'] = B[-1]; s['快'] = fast
    if fast: s['字幕拍'] = next((x for x in reversed(B) if (s['拍数'] - x) * T >= .9), B[0])      # 段很短时早点出来，不然看不清


def resolve(clips, T, saved):
    """自动排片 + 用户的改动 -> 成片顺序的片段（关掉的也在里面，“开”是 False）"""
    segs = []; groups = []; most = saved.get('间隔'); fast = most is not None
    for q in clips:
        L = split(q['击杀帧'], T, q['时长'], most); groups.append((L, q['时长']))
        for s in L: s.update(PLAIN, 录屏=q.get('编号', '1'), 文件=q['文件'], 名字=os.path.basename(q['文件']), 时长=q['时长'], 有声音=q['有声音'], 编号=f'{q.get("编号", "1")}-{s["击杀帧"][0]}')
        segs += L
    got = match(saved['片段'], segs)
    for L, dur in groups: stretch(L, T, dur)
    out = got if saved['自定顺序'] else segs; seen = {id(s) for s in out}
    for i, s in enumerate(segs):                                               # 新打的点：跟在自动顺序里的前一段后面
        if id(s) not in seen: out.insert(next(k for k, q in enumerate(out) if q is segs[i - 1]) + 1 if i else 0, s); seen.add(id(s))
    settle(out, groups, T, fast)
    for s in out: finish(s, T, fast)
    return out


def save(folder, segs, L):
    """segs：现在的片段；L：网页传来的全部卡片，按成片顺序"""
    now = {s['编号']: s for s in segs}
    if not isinstance(L, list) or not all(isinstance(q, dict) for q in L) or len(L) != len(now) or {q.get('编号') for q in L} != set(now):
        raise KitError('打点已经变了，请重新打开“片段”。')
    # 自动顺序：录屏的先后，段内按时间
    order = [r['编号'] for r in marks.load(folder)['录屏']]; auto = sorted(now, key=lambda k: (order.index(now[k]['录屏']), now[k]['击杀帧'][0]))
    with _lock:
        d = load(folder); d['自定顺序'] = [q['编号'] for q in L] != auto
        d['片段'] = [dict(录屏=now[q['编号']]['录屏'], 击杀帧=now[q['编号']]['击杀帧'], **edit(q)) for q in L]; write(folder, d)


def save_frame(folder, rid, q):
    marks.rec(marks.load(folder), rid)
    try: q = frame(q)
    except (KeyError, TypeError): raise KitError('画面设置的格式不对。')
    with _lock:
        d = load(folder); d['画面'][rid] = q; write(folder, d)


def save_pace(folder, v):
    v = pace(v)
    with _lock:
        d = load(folder); d['间隔'] = v; write(folder, d)


def reset(folder):
    """恢复自动排片。画面裁切和排片无关，能读出来就留着"""
    with _lock:
        try: keep = load(folder)['画面']
        except KitError: keep = {}
        write(folder, dict(自定顺序=False, 间隔=None, 片段=[], 画面=keep))


def auto_order(folder):
    """在“打点”里调了录屏先后，就按新的先后重排"""
    with _lock:
        try: d = load(folder)
        except KitError: return
        if d['自定顺序']: d['自定顺序'] = False; write(folder, d)


def public(s, T):
    return dict(编号=s['编号'], 录屏=s['录屏'], 名字=s['名字'], 击杀=len(s['g']), 帧=s['击杀帧'][-1], 从=s['a'], 到=min(s['e'], s['时长']), 拍数=s['拍数'], 秒=round(s['拍数'] * T, 1),
                前=s['前'], 后=s['后'], 自动字幕=s['自动字幕'], 能加=s['能加'], 能减=s['能减'], 能慢=s['能慢'], 镜=[[a, min(e, s['时长'])] for a, e, _, _ in s['镜']], **{k: s[k] for k in PLAIN})
