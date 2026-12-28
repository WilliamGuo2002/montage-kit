# 打点数据：projects/<项目>/打点.json
import json, math, os, re, threading

from media import FPS, KitError

NAME = '打点.json'
LEAD = .15        # 按空格总比看到击杀慢一点，默认往前补这么多秒
_lock = threading.Lock()


def seconds(frame):
    """帧号 -> 填进 config“高光”的秒数"""
    return round(frame / FPS, 4)


def check(frames, total=None):
    """整理帧号：必须是整数、不超出视频；排序、去重"""
    if not isinstance(frames, list) or any(isinstance(f, bool) or not isinstance(f, int) for f in frames):
        raise KitError('打点数据格式不对。')
    if any(f < 0 or (total is not None and f >= total) for f in frames):
        raise KitError('有打点超出了录屏长度。')
    return sorted(set(frames))


def check_lead(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not 0 <= v <= 1:
        raise KitError('提前量要在 0 到 1 秒之间。')
    return round(float(v), 3)


def load(folder):
    """{'版本', '提前量', '下一个', '录屏': [{'编号', '文件', '击杀帧', '击杀秒'}]}，录屏的顺序就是成片的顺序"""
    p = os.path.join(folder, NAME)
    try:
        with open(p, encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d['录屏'], str):          # 旧项目：一个项目只有一段录屏
            d = {'提前量': d['提前量'], '下一个': 2, '录屏': [{'编号': '1', '文件': d['录屏'], '击杀帧': d['击杀帧']}]}
        L = [{'编号': r['编号'], '文件': r['文件'], '击杀帧': check(r['击杀帧'])} for r in d['录屏']]
        ids = [r['编号'] for r in L]
        if not L or len(set(ids)) < len(L) or not all(isinstance(r['文件'], str) and re.fullmatch(r'\d+', r['编号']) for r in L) or not isinstance(d['下一个'], int):
            raise ValueError
        for r in L: r['击杀秒'] = [seconds(f) for f in r['击杀帧']]          # 给人看的，程序只认“击杀帧”
        return {'版本': 2, '帧率': FPS, '提前量': check_lead(d['提前量']), '下一个': max(d['下一个'], *(int(i) + 1 for i in ids)), '录屏': L}
    except (OSError, ValueError, KeyError, TypeError, KitError):
        raise KitError(f'打点文件读不出来，可能损坏了：{p}')


def rec(d, rid):
    r = next((r for r in d['录屏'] if r['编号'] == rid), None)
    if not r:
        raise KitError('这段录屏已经移除了。')
    return r


def write(folder, d, name=NAME):
    """先写临时文件再替换，中途断电也不会弄坏原来的内容"""
    p = os.path.join(folder, name)
    with open(p + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.flush(); os.fsync(f.fileno())
    os.replace(p + '.tmp', p)


def save(folder, rid, frames, lead, total):
    frames, lead = check(frames, total), check_lead(lead)
    with _lock:
        d = load(folder); r = rec(d, rid)
        r['击杀帧'], r['击杀秒'], d['提前量'] = frames, [seconds(f) for f in frames], lead
        write(folder, d)
    return r


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def add(folder, src):
    """把一段录屏加进项目，返回编号；已经在里面就直接返回"""
    with _lock:
        d = load(folder); r = next((r for r in d['录屏'] if same(r['文件'], src)), None)
        if not r:
            r = {'编号': str(d['下一个']), '文件': os.path.abspath(src), '击杀帧': [], '击杀秒': []}; d['下一个'] += 1; d['录屏'].append(r); write(folder, d)
        return r['编号']


def remove(folder, rid):
    with _lock:
        d = load(folder); r = rec(d, rid)
        if len(d['录屏']) == 1:
            raise KitError('项目里至少要留一段录屏。')
        d['录屏'].remove(r); write(folder, d)


def reorder(folder, ids):
    with _lock:
        d = load(folder)
        if not isinstance(ids, list) or sorted(map(str, ids)) != sorted(r['编号'] for r in d['录屏']):
            raise KitError('录屏列表已经变了，请再试一次。')
        d['录屏'] = [rec(d, i) for i in ids]; write(folder, d)


def project_for(root, src):
    """找到这段录屏所在的项目文件夹（有几个就取最近用过的）；没有就新建一个"""
    src = os.path.abspath(src)
    os.makedirs(root, exist_ok=True)
    with _lock:
        L = [n for n in os.listdir(root) if os.path.isfile(os.path.join(root, n, NAME))]
        for n in sorted(L, key=lambda n: -os.path.getmtime(os.path.join(root, n, NAME))):
            try:
                if any(same(r['文件'], src) for r in load(os.path.join(root, n))['录屏']):
                    return n
            except KitError:
                continue
        base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', os.path.splitext(os.path.basename(src))[0]).strip(' .')[:60].strip(' .') or '录屏'
        name, i = base, 2
        while True:
            try:
                os.mkdir(os.path.join(root, name)); break
            except FileExistsError:
                name = f'{base}_{i}'; i += 1
        write(os.path.join(root, name), {'版本': 2, '帧率': FPS, '提前量': LEAD, '下一个': 2, '录屏': [{'编号': '1', '文件': src, '击杀帧': [], '击杀秒': []}]})
        return name
