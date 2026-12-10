#!/usr/bin/env python3
"""从课本 PDF 截出原页或局部，存成 PNG（跨平台：Windows / Linux / macOS）。

用法：
    # 检查当前环境可用的 PDF 渲染后端
    python3 pdfshot.py --check

    # 整页
    python3 pdfshot.py 课本.pdf --page 8 --out /tmp/p3.png

    # 只截一块（box 是渲染后的像素坐标：左,上,右,下）
    python3 pdfshot.py 课本.pdf --page 9 --box 85,95,1000,385 --out /tmp/p4.png

后端自动探测顺序：
    1. pymupdf (fitz)      跨平台首选，pip install pymupdf
    2. pdftoppm (poppler)  Linux/macOS 常用命令行工具
    3. quartz              macOS 系统自带（/usr/bin/python3）

如果当前环境没有任何可用后端，脚本会给出安装命令；无脚本环境时直接让用户拍那一页即可。
"""

import argparse
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

QUARTZ_SNIPPET = r"""
import sys
import Quartz

path, pageno, out, scale = sys.argv[1], int(sys.argv[2]), sys.argv[3], float(sys.argv[4])
b = path.encode()
url = Quartz.CFURLCreateFromFileSystemRepresentation(None, b, len(b), False)
doc = Quartz.CGPDFDocumentCreateWithURL(url)
if not doc:
    sys.exit("打不开这个 PDF")
page = Quartz.CGPDFDocumentGetPage(doc, pageno)
if not page:
    sys.exit(f"这份 PDF 没有第 {pageno} 页")
r = Quartz.CGPDFPageGetBoxRect(page, Quartz.kCGPDFMediaBox)
w, h = int(r.size.width * scale), int(r.size.height * scale)
cs = Quartz.CGColorSpaceCreateDeviceRGB()
ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, cs, Quartz.kCGImageAlphaPremultipliedFirst)
Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1)
Quartz.CGContextFillRect(ctx, Quartz.CGBitmapContextGetClipBoundingBox(ctx))
Quartz.CGContextScaleCTM(ctx, scale, scale)
Quartz.CGContextDrawPDFPage(ctx, page)
img = Quartz.CGPDFDocumentGetPage(doc, pageno) and Quartz.CGBitmapContextCreateImage(ctx)
ob = out.encode()
durl = Quartz.CFURLCreateFromFileSystemRepresentation(None, ob, len(ob), False)
dest = Quartz.CGImageDestinationCreateWithURL(durl, "public.png", 1, None)
Quartz.CGImageDestinationAddImage(dest, img, None)
Quartz.CGImageDestinationFinalize(dest)
print(f"{w}x{h}")
"""


def has_pymupdf() -> bool:
    try:
        import fitz  # noqa: F401
        return True
    except ImportError:
        return False


def has_pdftoppm() -> bool:
    return shutil.which("pdftoppm") is not None


def has_quartz() -> bool:
    if platform.system() != "Darwin" or not Path("/usr/bin/python3").exists():
        return False
    r = subprocess.run(
        ["/usr/bin/python3", "-c", "import Quartz"],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0


def detect_backends() -> list[str]:
    avail = []
    if has_pymupdf():
        avail.append("pymupdf")
    if has_pdftoppm():
        avail.append("pdftoppm")
    if has_quartz():
        avail.append("quartz")
    return avail


def render_pymupdf(pdf: str, page: int, out: Path, scale: float) -> None:
    import fitz

    doc = fitz.open(pdf)
    if page < 1 or page > len(doc):
        sys.exit(f"这份 PDF 共 {len(doc)} 页，没有第 {page} 页")
    pg = doc.load_page(page - 1)
    pix = pg.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
    pix.save(str(out))


def render_pdftoppm(pdf: str, page: int, out: Path, scale: float) -> None:
    dpi = max(72, int(round(72 * scale)))
    with tempfile.TemporaryDirectory() as td:
        prefix = str(Path(td) / "pg")
        cmd = [
            "pdftoppm",
            "-png",
            "-r",
            str(dpi),
            "-f",
            str(page),
            "-l",
            str(page),
            "-singlefile",
            pdf,
            prefix,
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            sys.exit(r.stderr.strip() or "pdftoppm 渲染失败")
        generated = Path(prefix + ".png")
        if not generated.exists():
            sys.exit(f"未生成第 {page} 页图片，请检查页码范围")
        shutil.copyfile(generated, out)


def render_quartz(pdf: str, page: int, out: Path, scale: float) -> None:
    cmd = ["/usr/bin/python3", "-c", QUARTZ_SNIPPET, pdf, str(page), str(out), str(scale)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(r.stderr.strip() or "Quartz 渲染失败")


def render_page(pdf: str, page: int, out: Path, scale: float, backend: str) -> str:
    avail = detect_backends()
    if backend == "auto":
        if not avail:
            sys.exit(
                "当前环境没有可用的 PDF 渲染后端。\n"
                "安装任意一种即可：pip install pymupdf pillow（跨平台推荐），或安装 poppler（提供 pdftoppm）。\n"
                "如果不装，直接让用户拍那一页课本照片即可。"
            )
        chosen = avail[0]
    else:
        if backend not in avail:
            sys.exit(f"指定后端 {backend} 不可用；当前可用后端：{', '.join(avail) or '无'}")
        chosen = backend

    if chosen == "pymupdf":
        render_pymupdf(pdf, page, out, scale)
    elif chosen == "pdftoppm":
        render_pdftoppm(pdf, page, out, scale)
    elif chosen == "quartz":
        render_quartz(pdf, page, out, scale)
    return chosen


def main() -> None:
    ap = argparse.ArgumentParser(description="从课本 PDF 截图（跨平台）")
    ap.add_argument("pdf", nargs="?", default="", help="PDF 文件路径")
    ap.add_argument("--page", type=int, help="PDF 页码，从 1 开始（不是课本印的页码）")
    ap.add_argument("--out", default="", help="输出 PNG 路径")
    ap.add_argument("--box", default="", help="左,上,右,下，渲染后的像素坐标；不填就整页")
    ap.add_argument("--scale", type=float, default=2.0, help="缩放倍数，默认 2.0（约 144 DPI）")
    ap.add_argument("--backend", choices=["auto", "pymupdf", "pdftoppm", "quartz"], default="auto")
    ap.add_argument("--check", action="store_true", help="只检查当前系统可用的渲染后端")
    a = ap.parse_args()

    if a.check:
        avail = detect_backends()
        try:
            import PIL  # noqa: F401
            pil_ok = True
        except ImportError:
            pil_ok = False
        print(f"系统：{platform.system()} ({platform.machine()})")
        print(f"PDF 渲染后端：{', '.join(avail) if avail else '无（可运行 pip install pymupdf）'}")
        print(f"裁图支持（Pillow）：{'可用' if pil_ok else '未安装（整页可用，裁图需 pip install pillow）'}")
        sys.exit(0 if avail else 1)

    if not a.pdf or not a.page or not a.out:
        ap.error("需要提供 pdf、--page 和 --out（或使用 --check 检查环境）")

    if not Path(a.pdf).exists():
        sys.exit(f"找不到 {a.pdf}")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)

    tmp = out.with_name(out.stem + ".full.png")
    render_page(a.pdf, a.page, tmp, a.scale, a.backend)

    if a.box:
        try:
            from PIL import Image
        except ImportError:
            tmp.unlink(missing_ok=True)
            sys.exit("裁图需要 Pillow：pip install pillow")
        x0, y0, x1, y1 = [int(v.strip()) for v in a.box.split(",")]
        im = Image.open(tmp)
        W, H = im.size
        if not (0 <= x0 < x1 <= W and 0 <= y0 < y1 <= H):
            tmp.unlink(missing_ok=True)
            sys.exit(f"box 超出页面范围，整页是 {W}x{H}")
        im.crop((x0, y0, x1, y1)).save(out, optimize=True)
        tmp.unlink()
        print(out)
    else:
        tmp.replace(out)
        print(out)


if __name__ == "__main__":
    main()
