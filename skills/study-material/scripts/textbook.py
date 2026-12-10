#!/usr/bin/env python3
"""人教社电子教材获取器（FreePEP 薄封装）

底层调用开源项目 FreePEP（原作者：siknet，https://github.com/siknet/FreePEP，MIT License）。

用法：
  python3 textbook.py doctor
  python3 textbook.py list --xd 初中 --xk 数学
  python3 textbook.py list --search "必修"
  python3 textbook.py get --id 1221001101241 --out ~/学习/教材
  python3 textbook.py get --xd 初中 --xk 数学 --nj 七年级 --out ~/学习/教材
  python3 textbook.py get ... --hd          # 高清模式，体积约 3 倍
  python3 textbook.py refresh               # 强制重拉官方目录

设计约束：
- 不把 FreePEP 源码 vendored 进仓库，首次运行 clone 到缓存目录，可随时删除
- 只负责取书，不解析；解析交给 shiyuanskill
- 依赖缺失时给出可执行的安装命令，不静默失败
- 上游把义务教育整体标成「小学（六三学制）」，本脚本按年级还原真实学段
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_URL = "https://github.com/siknet/FreePEP.git"
CACHE_DIR = Path(os.environ.get("STUDY_SKILL_CACHE", Path.home() / ".cache" / "study-skill")) / "FreePEP"

DEPS = [("playwright", "playwright"), ("PIL", "Pillow"), ("cryptography", "cryptography")]

JUNIOR_GRADES = {"六年级", "七年级", "八年级", "九年级"}
PRIMARY_GRADES = {"一年级", "二年级", "三年级", "四年级", "五年级", "六年级"}


def die(msg: str, hint: str = "") -> None:
    print(f"[错误] {msg}", file=sys.stderr)
    if hint:
        print(hint, file=sys.stderr)
    sys.exit(1)


def check_deps() -> list:
    missing = []
    for mod, pkg in DEPS:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    return missing


def ensure_repo(quiet: bool = False) -> Path:
    if (CACHE_DIR / "pep_core.py").exists():
        return CACHE_DIR
    if shutil.which("git") is None:
        die("本机没有 git，无法获取下载引擎。",
            "改用本地导入：把 PDF 或照片放进学习目录，由 shiyuanskill 直接读取。")
    CACHE_DIR.parent.mkdir(parents=True, exist_ok=True)
    if not quiet:
        print(f"[准备] 首次使用，正在获取下载引擎到 {CACHE_DIR} ...", file=sys.stderr)
    proc = subprocess.run(["git", "clone", "--depth", "1", REPO_URL, str(CACHE_DIR)],
                          capture_output=True, text=True)
    if proc.returncode != 0:
        die(f"获取下载引擎失败：{proc.stderr.strip()[:400]}",
            "检查网络后重试；或改用本地导入路径。")
    return CACHE_DIR


def load_core(quiet: bool = False):
    missing = check_deps()
    if missing:
        die("缺少 Python 依赖：" + ", ".join(missing),
            "安装命令：\n  python3 -m pip install " + " ".join(missing)
            + "\n首次还需安装浏览器内核：\n  python3 -m playwright install chromium")
    repo = ensure_repo(quiet=quiet)
    sys.path.insert(0, str(repo))
    os.chdir(repo)
    import pep_core  # noqa: E402
    return pep_core


def stage_of(book: dict) -> str:
    """还原真实学段。上游把六三制初中也标成「小学（六三学制）」。"""
    xd, nj = book.get("xd", ""), book.get("nj", "")
    if "高中" in xd:
        return "高中"
    if any(k in xd for k in ("培智", "聋校", "盲校")):
        return "特教"
    if "五四" in xd or "五·四" in xd:
        return "初中" if nj in JUNIOR_GRADES else "小学"
    return "初中" if nj in {"七年级", "八年级", "九年级"} else "小学"


def select(books: list, xd=None, xk=None, nj=None, keyword=None) -> list:
    out = books
    if xd and xd not in ("全部", "all"):
        want = xd.replace("（六三学制）", "").replace("（五四学制）", "").replace("（五·四学制）", "").strip()
        if want in ("小学", "初中", "高中", "特教", "培智学校", "聋校", "盲校"):
            if want == "特教":
                out = [b for b in out if stage_of(b) == "特教"]
            elif want == "初中":
                out = [b for b in out if stage_of(b) == "初中"]
                if "六三" in xd:
                    out = [b for b in out if "六三" in b["xd"]]
                if "五四" in xd or "五·四" in xd:
                    out = [b for b in out if "五四" in b["xd"] or "五·四" in b["xd"]]
            elif want == "小学":
                out = [b for b in out if stage_of(b) == "小学"]
                if "六三" in xd:
                    out = [b for b in out if "六三" in b["xd"]]
                if "五四" in xd:
                    out = [b for b in out if "五四" in b["xd"] or "五·四" in b["xd"]]
            else:
                out = [b for b in out if want in b["xd"]]
        else:
            out = [b for b in out if b["xd"] == xd]
    if xk and xk != "全部":
        out = [b for b in out if b["xk"] == xk]
    if nj and nj != "全部":
        out = [b for b in out if b["nj"] == nj]
    if keyword:
        kw = keyword.strip().lower()
        out = [b for b in out
               if kw in f"{b.get('title','')} {b.get('xd','')} {b.get('xk','')} {b.get('nj','')} {b.get('cc','')}".lower()]
    return out


def pdf_title(book: dict) -> str:
    if "高中" in book["xd"]:
        return book["title"].replace("普通高中教科书", "").strip()
    return f"{book['xk']} {book['nj']}{book['cc']}"


def fmt(book: dict) -> str:
    return f"  {book['id']}  [{stage_of(book)}] {book['xd']} / {book['nj']}{book['cc']} / {book['xk']}  {book['title']}"


def cmd_doctor(_args) -> int:
    print(f"缓存目录：{CACHE_DIR}  {'已就绪' if (CACHE_DIR / 'pep_core.py').exists() else '未获取'}")
    missing = check_deps()
    print(f"Python 依赖：{'齐全' if not missing else '缺少 ' + ', '.join(missing)}")
    if not missing:
        try:
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                b = p.chromium.launch(headless=True)
                b.close()
            print("浏览器内核：可用")
        except Exception as exc:
            print(f"浏览器内核：不可用（{type(exc).__name__}）")
            print("  修复：python3 -m playwright install chromium")
    catalog = CACHE_DIR / "pep_catalog.json"
    if catalog.exists():
        try:
            print(f"教材目录：{len(json.loads(catalog.read_text(encoding='utf-8')))} 本（本地缓存）")
        except Exception:
            print("教材目录：缓存文件损坏")
    else:
        print("教材目录：尚未生成，首次 list 会自动拉取")
    return 0


def cmd_refresh(args) -> int:
    core = load_core()
    books = core.PepCatalog.fetch_and_decrypt_all(force_refresh=True)
    print(f"已从官方服务器重拉：{len(books)} 本")
    if args.json:
        print(json.dumps(books, ensure_ascii=False, indent=2))
    return 0


def cmd_list(args) -> int:
    core = load_core(quiet=args.quiet)
    books = select(core.PepCatalog.fetch_and_decrypt_all(),
                   xd=args.xd, xk=args.xk, nj=args.nj, keyword=args.search)
    if args.json:
        print(json.dumps(books, ensure_ascii=False, indent=2))
        return 0
    if not books:
        print("没有匹配的教材。去掉一两个条件再试。", file=sys.stderr)
        return 1
    print(f"共 {len(books)} 本：")
    for b in books:
        print(fmt(b))
    return 0


def cmd_get(args) -> int:
    core = load_core(quiet=args.quiet)
    out = Path(args.out).expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    all_books = core.PepCatalog.fetch_and_decrypt_all()
    if args.id:
        targets = [b for b in all_books if b["id"] == args.id]
        if not targets:
            die(f"目录里没有 id={args.id} 这本教材。先用 list 查准确 id。")
    else:
        targets = select(all_books, xd=args.xd, xk=args.xk, nj=args.nj, keyword=args.search)
        if not targets:
            die("没有匹配的教材。去掉一两个条件再试。")
        if not args.yes:
            print(f"将下载 {len(targets)} 本到 {out}：")
            for b in targets:
                print(f"  - {b['title']}")
            if input("继续？[y/N] ").strip().lower() not in ("y", "yes"):
                print("已取消。")
                return 1

    downloader = core.PepDownloader(headless=True, output_dir=str(out))
    ok, failed = [], []
    for i, b in enumerate(targets, 1):
        sub = os.path.join(stage_of(b), b["nj"] + b["cc"])
        print(f"[{i}/{len(targets)}] {b['title']}", file=sys.stderr)
        try:
            path = downloader.download_book(
                b["id"], custom_title=pdf_title(b), sub_dir=sub,
                quiet=True, clean_temp=True, high_res=args.hd,
                log_cb=lambda s: print("    " + s, file=sys.stderr))
            if path:
                ok.append(path)
                print(f"  完成：{path}", file=sys.stderr)
            else:
                failed.append((b["title"], "未返回文件"))
        except Exception as exc:
            failed.append((b["title"], f"{type(exc).__name__}: {exc}"))
            print(f"  失败：{exc}", file=sys.stderr)

    print(json.dumps({"download_dir": str(out), "ok": ok,
                      "failed": [{"title": t, "reason": r} for t, r in failed]},
                     ensure_ascii=False, indent=2))
    return 0 if not failed else 2


def main() -> int:
    parser = argparse.ArgumentParser(description="人教社电子教材获取器")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("doctor", help="检查环境是否可用")
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("refresh", help="强制重拉官方教材目录")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_refresh)

    p = sub.add_parser("list", help="列出可下载的教材")
    p.add_argument("--xd", help="学段：小学 / 初中 / 高中 / 特教，可加（六三学制）限定")
    p.add_argument("--xk", help="学科，如 语文/数学/英语/物理")
    p.add_argument("--nj", help="年级，如 一年级/七年级/必修")
    p.add_argument("--search", "-s", help="关键词全局搜索")
    p.add_argument("--json", action="store_true", help="输出 JSON")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("get", help="下载并合成 PDF")
    p.add_argument("--id", help="教材 id（精确下载单本）")
    p.add_argument("--xd")
    p.add_argument("--xk")
    p.add_argument("--nj")
    p.add_argument("--search", "-s")
    p.add_argument("--out", "-o", required=True, help="PDF 保存目录")
    p.add_argument("--hd", action="store_true", help="高清模式，体积约 3 倍")
    p.add_argument("--yes", "-y", action="store_true", help="跳过确认")
    p.add_argument("--quiet", action="store_true")
    p.set_defaults(func=cmd_get)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
