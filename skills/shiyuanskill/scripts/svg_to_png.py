#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 SVG 矢量图转成白底高清 PNG（供 Markdown 以 ![图](...) 图片方式嵌入，打印不受内联 SVG 108px 高度限制）。

纯 Python 标准库，不装第三方库、不花 API 费用：
- 优先用本机已装的 Chrome/Chromium 无头模式按 --force-device-scale-factor=2（默认 2 倍）渲染截图，矢量线条与中文最清晰；
- 找不到 Chrome 时自动退回 macOS 自带 `sips`；
- 自动在 SVG 最底层补一层白色背景矩形，避免透明底在深色主题或打印时黑字看不见；
- 临时 HTML 和独立浏览器配置目录用完自动清理，支持并发调用不串文件。

命令行：
  python3 svg_to_png.py input.svg -o output.png [--scale 2]
也可在其它脚本里 import：from svg_to_png import svg_to_png
"""
import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.parse


def _find_chrome():
    candidates = [
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        '/Applications/Chromium.app/Contents/MacOS/Chromium',
        '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
    ]
    for c in candidates:
        if os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    for name in ('google-chrome', 'chromium', 'chromium-browser'):
        p = shutil.which(name)
        if p:
            return p
    return ''


def _svg_box(svg_text):
    m = re.search(r'<svg\b[^>]*>', svg_text, re.I)
    if not m:
        raise ValueError('内容里找不到 <svg> 根标签')
    tag = m.group(0)

    def attr(name):
        am = re.search(r'\b' + name + r'\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        return am.group(1).strip() if am else ''

    def num(s):
        nm = re.search(r'-?\d+(?:\.\d+)?', s or '')
        return float(nm.group(0)) if nm else None

    vb = attr('viewBox')
    minx, miny, vw, vh = 0.0, 0.0, None, None
    if vb:
        parts = [float(x) for x in re.split(r'[\s,]+', vb.strip()) if x]
        if len(parts) == 4:
            minx, miny, vw, vh = parts
    w = num(attr('width'))
    h = num(attr('height'))
    if w is None and vw:
        w = vw
    if h is None and vh:
        h = vh
    if vw is None:
        vw = w
    if vh is None:
        vh = h
    if w is None or h is None or w <= 0 or h <= 0 or vw is None or vh is None:
        raise ValueError('无法确定 SVG 宽高（请给 width/height 或 viewBox）')
    return w, h, minx, miny, vw, vh, m.start(), m.end()


def _ensure_white_bg(svg_text):
    w, h, minx, miny, vw, vh, s0, s1 = _svg_box(svg_text)
    bg = '<rect x="%s" y="%s" width="%s" height="%s" fill="#ffffff"/>' % (minx, miny, vw, vh)
    # Ensure root svg explicit pixel width/height and viewBox so both renderers agree
    tag = svg_text[s0:s1]
    if 'viewBox' not in tag:
        tag = tag[:-1] + ' viewBox="%s %s %s %s">' % (minx, miny, vw, vh)
    if not re.search(r'\bwidth\s*=', tag):
        tag = tag[:-1] + ' width="%s">' % w
    if not re.search(r'\bheight\s*=', tag):
        tag = tag[:-1] + ' height="%s">' % h
    return svg_text[:s0] + tag + bg + svg_text[s1:]


def svg_to_png(svg_path, out_png, scale=2.0):
    svg_path = os.path.abspath(svg_path)
    out_png = os.path.abspath(out_png)
    if not os.path.isfile(svg_path):
        raise FileNotFoundError('找不到 SVG 文件：%s' % svg_path)
    os.makedirs(os.path.dirname(out_png), exist_ok=True)
    with open(svg_path, 'r', encoding='utf-8') as f:
        raw = f.read()
    svg_clean = _ensure_white_bg(raw)
    w, h = _svg_box(svg_clean)[:2]

    chrome = _find_chrome()
    chrome_err = ''
    if chrome:
        with tempfile.TemporaryDirectory(prefix='svg2png_') as td:
            html_path = os.path.join(td, 'fig.html')
            prof_dir = os.path.join(td, 'profile')
            wrapper = (
                '<!DOCTYPE html><html><head><meta charset="utf-8">'
                '<style>html,body{margin:0;padding:0;background:#ffffff;overflow:hidden;}'
                'svg{display:block;width:%spx;height:%spx;}</style></head><body>%s</body></html>'
            ) % (w, h, svg_clean)
            with open(html_path, 'w', encoding='utf-8') as f:
                f.write(wrapper)
            cmd = [
                chrome, '--headless=new', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage',
                '--hide-scrollbars', '--no-first-run', '--disable-extensions',
                '--force-device-scale-factor=%s' % scale,
                '--window-size=%d,%d' % (int(math.ceil(w)), int(math.ceil(h))),
                '--user-data-dir=' + prof_dir,
                '--screenshot=' + out_png,
                'file://' + urllib.parse.quote(html_path),
            ]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=50)
                if r.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 100:
                    return {'ok': True, 'png': out_png, 'method': 'chrome', 'scale': scale}
                chrome_err = (r.stderr or r.stdout or '')[-200:]
            except Exception as e:
                chrome_err = str(e)[:200]

    # Fallback: macOS native sips
    sips = '/usr/bin/sips' if os.path.isfile('/usr/bin/sips') else shutil.which('sips')
    if sips:
        try:
            r = subprocess.run([sips, '-s', 'format', 'png', svg_path, '--out', out_png],
                               capture_output=True, text=True, timeout=30)
            if r.returncode == 0 and os.path.isfile(out_png) and os.path.getsize(out_png) > 100:
                return {'ok': True, 'png': out_png, 'method': 'sips', 'scale': 1}
            return {'ok': False, 'error': 'sips 转换失败：%s；chrome：%s' % ((r.stderr or r.stdout)[-120:], chrome_err)}
        except Exception as e:
            return {'ok': False, 'error': 'sips 异常：%s；chrome：%s' % (str(e), chrome_err)}
    return {'ok': False, 'error': '本机未找到 Chrome/Chromium 或 sips，无法自动转 PNG；chrome：%s' % chrome_err}


def main():
    ap = argparse.ArgumentParser(description='把 SVG 转成白底高清 PNG（优先 Chrome 2x，兜底 sips）')
    ap.add_argument('svg', help='输入 SVG 文件路径')
    ap.add_argument('-o', '--out', required=True, help='输出 PNG 文件路径')
    ap.add_argument('--scale', type=float, default=2.0, help='清晰度倍数，默认 2（仅 Chrome 路线生效）')
    args = ap.parse_args()
    res = svg_to_png(args.svg, args.out, args.scale)
    print(json.dumps(res, ensure_ascii=False))
    sys.exit(0 if res.get('ok') else 2)


if __name__ == '__main__':
    main()
