# 打点 + 歌 + 风格 -> 引擎的 config.yaml。只负责填表，不碰渲染
import yaml

import cards
from media import KitError

STYLES = {
    '干净': dict(特效强度=.15, 每拍脉冲=0, 闪白强度=.25, 高光力度=.7),
    '标准': dict(特效强度=.5, 每拍脉冲=.5, 闪白强度=.6, 高光力度=.7),
    '炸裂': dict(特效强度=1, 每拍脉冲=1, 闪白强度=1, 高光力度=1),
}
RATIOS = ('横版', '竖屏留边', '竖版', '方形')
DEFAULT = dict(风格='标准', 画面比例='横版', 原声=.4, 标题='')
HEAD = '# 由工具自动生成。手改过也没关系：下次生成前会先把你改的这份另存一份\n'
SLOW_ZOOM = 1.2                     # 慢动作时放大一点


def options(d):
    """检查网页传来的设置，缺的用默认值"""
    d = {**DEFAULT, **{k: v for k, v in (d or {}).items() if k in DEFAULT}}
    if d['风格'] not in STYLES or d['画面比例'] not in RATIOS:
        raise KitError('没有这个风格或画面比例。')
    v = d['原声']
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1:
        raise KitError('游戏声音要在 0 到 1 之间。')
    if not isinstance(d['标题'], str) or len(d['标题']) > 40:
        raise KitError('标题最多 40 个字。')
    d['标题'] = ' '.join(d['标题'].split())
    return d


def quiet(q, D, near):
    """开场背景：在这段录屏里找 D 秒没有击杀的画面，别提前把击杀放出来；录屏太短就没办法了"""
    H = [f / 60 for f in q['击杀帧']]; free = lambda x: 0 <= x and x + D <= q['时长'] and not any(x <= h <= x + D for h in H)
    return next((x for x in [near - D] + [h + .5 for h in reversed(H)] + [0.] if free(x)), 0.)


def shots(s, S, zoom):
    """一段 -> 引擎的“片段”。快节奏时一段有几个镜头；慢动作也要拆开：最后一杀正好是新镜头的第一帧"""
    one = lambda a, e, k, g: dict(从=a, 到=e, 拍数=k, 高光=g, 高光力度=S['高光力度'], **({'闪白': 0} if s['快'] else {}), **zoom); L = [one(*m) for m in s['镜']]
    if s['慢']:
        h = s['g'][-1]; q = L.pop(); q.update(到=round(h - 1 / 60, 4), 拍数=q['拍数'] - s['后拍'], 高光=q['高光'][:-1])      # 少一帧，免得击杀提前露出来
        L += ([q] if q['拍数'] > 1e-6 else []) + [dict(从=h, 到=s['e'], 拍数=s['后拍'], 高光=[h], 缩放=SLOW_ZOOM, **({'闪白': 0} if s['快'] else {}), **zoom)]          # 快节奏里换镜头不闪，只有击杀闪
    return L[0] if len(L) == 1 and not s['慢'] else dict(镜头=L)


def build(clips, song, opt, output='成片.mp4', saved=None):
    """clips：[{编号, 文件, 击杀帧, 时长, 有声音, 大小}]，按录屏的先后。返回 (config, 说明)"""
    T = 60 / song['BPM']; S = STYLES[opt['风格']]; note = []; saved = saved or dict(自定顺序=False, 间隔=None, 片段=[], 画面={}); segs = [s for s in cards.resolve(clips, T, saved) if s['开']]
    if not segs: raise KitError('片段全都关掉了，先去“片段”打开至少一段。')
    by = {q.get('编号', '1'): q for q in clips}; view = {k: v for k, v in saved['画面'].items() if k in by}
    zoom = lambda r: {'中心': view[r]['中心']} if r in view and view[r]['中心'] != [.5, .5] else {}
    c = {'类型': '混剪', '输出': output, '画面比例': opt['画面比例'], '宽银幕黑边': '否', '帧率': 60, '特效强度': S['特效强度'], '每拍脉冲': S['每拍脉冲'], '闪白强度': S['闪白强度'],
         '音乐': {'文件': song['文件'], '重拍在第几秒': song['重拍'], 'BPM': song['BPM']}}
    used = {s['录屏'] for s in segs}; crop = {}
    for r, v in view.items():
        if r in used and any(v['裁切']): w, h = by[r]['大小']; crop[by[r]['文件']] = [round(x * n / 2) * 2 for x, n in zip(v['裁切'], (h, h, w, w))]
    if crop: c['素材裁切'] = crop
    D = min(6 * T, song['重拍'])
    if opt['标题'] and D < .8:
        note.append('这首歌的重拍太靠前，放不下开场标题，已经跳过。'); D = 0
    if opt['标题'] and D:
        c['音乐']['从第几秒开始'] = round(song['重拍'] - D, 4); r = segs[0]['录屏']; q = by[r]
        c['开场'] = {'标题': opt['标题'], '视频': {'文件': q['文件'], '从': round(quiet(q, D, segs[0]['a']), 4), '亮度': .5, **zoom(r)}}
    else: D = 0
    c['片段'] = [{'名字': f'第 {i} 段', '文件': s['文件'], **shots(s, S, zoom(s['录屏'])), '原声': opt['原声'] if s['有声音'] else 0,
                **({'台词': s['字'], '台词从第几拍': s['字幕拍']} if s['字'] else {})} for i, s in enumerate(segs, 1)]
    return c, dict(段数=len(segs), 击杀=sum(len(s['g']) for s in segs), 时长=round(D + sum(s['拍数'] for s in segs) * T, 1), 提示=note)


class Plain(yaml.SafeDumper):
    ignore_aliases = lambda s, _: True       # 不写 &id001 这种引用，给人改起来看得懂


def text(c):
    return HEAD + yaml.dump(c, Dumper=Plain, allow_unicode=True, sort_keys=False, width=1000)
