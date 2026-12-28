# 打包：.venv\Scripts\python.exe -X utf8 build.py    结果在“混剪工具”文件夹，整个文件夹可以拷给别人
import os, shutil, sys

import PyInstaller.__main__

HERE = os.path.dirname(os.path.abspath(__file__)); NAME = '混剪工具'; j = lambda *a: os.path.join(HERE, *a); tmp = j('.build')


def icon(path):
    from PIL import Image, ImageDraw
    S = 1024; im = Image.new('RGBA', (S, S)); d = ImageDraw.Draw(im); d.rounded_rectangle((32, 32, S - 32, S - 32), 120, fill='#1f2326')
    for i, h in enumerate((.20, .34, .26, .62, .44, .30, .18)):                     # 一段波形，第四根是红色的卡点
        x = 176 + i * 112; d.rectangle((x - 30, S / 2 - h * S / 2 + 40, x + 30, S / 2 + h * S / 2 + 40), fill='#e2574c' if i == 3 else '#6fa88a')
    d.polygon([(512 - 84, 112), (512 + 84, 112), (512, 212)], fill='#e2574c'); im.save(path, sizes=[(n, n) for n in (16, 24, 32, 48, 64, 128, 256)])


icon(j('app', 'icon.ico'))
PyInstaller.__main__.run([j('app', 'desktop.py'), '--name', NAME, '--windowed', '--noconfirm', '--clean', '--icon', j('app', 'icon.ico'), '--distpath', j(tmp, 'dist'), '--workpath', j(tmp, 'work'), '--specpath', tmp,
                          '--paths', j('app'), '--paths', j('tool'), *sum((['--hidden-import', m] for m in ('run', 'montage', 'grid', 'common')), []), '--python-option', 'X utf8_mode=1',
                          '--add-data', j('app', 'web') + ';web', '--add-data', j('tool', 'fonts') + ';fonts', '--add-data', j('app', 'icon.ico') + ';.', *sum((['--exclude-module', m] for m in ('tkinter', 'pytest', 'PyInstaller')), [])])
out = j(NAME)
old = j(tmp, 'old')
if os.path.isdir(out):                                                                # 只有程序文件；作品不在这里
    try: os.rename(out, old)
    except OSError: sys.exit('程序还开着，先关掉它再打包。旧版没有动。')
shutil.move(j(tmp, 'dist', NAME), out); shutil.rmtree(tmp, ignore_errors=True); print('完成：', os.path.join(out, NAME + '.exe'))
