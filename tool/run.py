# 总入口：拖配置文件到 run.bat 上，或直接双击后选项目
import os, sys, glob, traceback
from common import *

def main():
    a = [x for x in sys.argv[1:] if not x.startswith('--')]; pv = '--preview' in sys.argv; root = os.path.dirname(HERE)
    if a: p = a[0]; p = os.path.join(p, 'config.yaml') if os.path.isdir(p) else p
    else:
        L = sorted(glob.glob(os.path.join(root, 'projects', '*', 'config.yaml')))
        if not L: raise KitError('projects 文件夹里还没有项目。')
        print('选一个项目：\n'); [print(f'  {i}. {os.path.basename(os.path.dirname(x))}') for i, x in enumerate(L, 1)]
        k = input('\n输入数字，回车（数字后面加 p 是快速预览，比如 1p）：').strip().lower(); pv = pv or k.endswith('p'); k = k.rstrip('p').strip()
        if not k.isdigit() or not 1 <= int(k) <= len(L): raise KitError('没有这个编号。')
        p = L[int(k) - 1]
    if not os.path.isfile(p): raise KitError(f'找不到配置：{p}')
    kind = load_yaml(p).get('类型')
    if kind == '九宫格': import grid; grid.main(p)
    elif kind == '混剪': import montage; montage.main(p, pv)
    else: raise KitError('配置第一行要写“类型: 混剪”或“类型: 九宫格”。')

if __name__ == '__main__':
    try: main()
    except KitError as e: print(f'\n[出错了] {e}'); sys.exit(1)
    except KeyboardInterrupt: print('\n已取消')
    except Exception as e: traceback.print_exc(); print('\n[程序出错] 多半是某一项填的格式不对（比如该填数字的填了文字）。把上面这几行发给 AI 看，或对照示例检查。'); sys.exit(1)
