#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从独立预制内容仓 shiyuan-lessons 按年级、学科、版本按需拉取「课前预习卡 + 新课讲义」.md 并本地批量渲染 .html。

特点：
- 优先使用本地同级或指定目录的 shiyuan-lessons（零等待），否则自动从 GitHub 仓库 shiyuanecho/shiyuan-lessons（走国内镜像兜底）按需拉取；
- 只拉取匹配当前年级册次、学科与版本的轻量 .md 源稿（单册仅约 150–300 KB），落地后立即调本机 render.py 渲染为纯白底互动 A4 HTML；
- 绝不覆盖学习区里已有的同名文件，且绝不改动 档案/课时进度.md 或 掌握档位.md（保持「未学」真实状态，不污染学习进度）。

示例：
  python3 fetch_lesson_pack.py --study "<学习区>" --grade "三年级上册" --subjects "语文,数学,英语" --edition "人教版" --json
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RENDER_SCRIPT = os.path.join(SKILL_DIR, "scripts", "render.py")
REPO = "shiyuanecho/shiyuan-lessons"
RAW_MAIN = "https://raw.githubusercontent.com/%s/main/" % REPO
MIRROR_RAW = "https://gh-proxy.com/" + RAW_MAIN
JSDELIVR = "https://fastly.jsdelivr.net/gh/%s@main/" % REPO
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

GRADE_TEXT_MAP = {
    "一年级": 1, "二年级": 2, "三年级": 3, "四年级": 4, "五年级": 5, "六年级": 6,
    "七年级": 7, "初一": 7, "八年级": 8, "初二": 8, "九年级": 9, "初三": 9,
    "高一": 10, "高二": 11, "高三": 12,
}
UNIFIED_SUBS = {"语文", "道德与法治", "思想政治", "历史"}


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def find_local_repo(explicit_dir=""):
    cands = []
    if explicit_dir:
        cands.append(os.path.abspath(os.path.expanduser(explicit_dir)))
    # Try sibling of shiyuanskill repo root (skills/shiyuanskill -> ../../.. -> sibling shiyuan-lessons)
    repo_parent = os.path.dirname(os.path.dirname(os.path.dirname(SKILL_DIR)))
    cands.append(os.path.join(repo_parent, "shiyuan-lessons"))
    cands.append(os.path.expanduser("~/.shiyuanskill/shiyuan-lessons"))
    for p in cands:
        if os.path.isfile(os.path.join(p, "index.json")):
            return p
    return ""


def fetch_remote_bytes(rel_path, timeout=30):
    enc = urllib.parse.quote(rel_path.lstrip("/"))
    urls = [MIRROR_RAW + enc, JSDELIVR + enc, RAW_MAIN + enc]
    last_err = None
    for u in urls:
        try:
            req = urllib.request.Request(u, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError("远程拉取失败 (%s): %s" % (rel_path, last_err))


def read_repo_bytes(local_dir, rel_path):
    if local_dir:
        fp = os.path.join(local_dir, *rel_path.split("/"))
        with open(fp, "rb") as f:
            return f.read()
    return fetch_remote_bytes(rel_path)


def parse_grade_vol(raw_grade, explicit_vol=""):
    s = (raw_grade or "").strip()
    vol = (explicit_vol or "").strip()
    for v in ("上册", "下册", "全一册", "必修第一册", "必修第二册", "选择性必修"):
        if v in s:
            if not vol:
                vol = v
            s = s.replace(v, "").strip()
            break
    g = 0
    if s.isdigit():
        g = int(s)
    else:
        for k, num in GRADE_TEXT_MAP.items():
            if k in s:
                g = num
                break
    return g, vol


def edition_ok(pack_ed, subj, edition_filter):
    if not edition_filter:
        return True
    if subj in UNIFIED_SUBS and "统编" in pack_ed:
        return True
    toks = [x.strip() for x in re.split(r"[,，/|]", edition_filter) if x.strip()]
    # Support per-subject format: 数学:人教版,英语:人教PEP
    sub_toks = []
    global_toks = []
    for t in toks:
        if ":" in t or "：" in t:
            sep = ":" if ":" in t else "："
            su, ed = t.split(sep, 1)
            if su.strip() == subj:
                sub_toks.append(ed.strip())
        else:
            global_toks.append(t)
    use_toks = sub_toks or global_toks
    if not use_toks:
        return True
    pe = pack_ed.lower().replace("（", "(").replace("）", ")")
    for tk in use_toks:
        t = tk.lower().replace("（", "(").replace("）", ")")
        if t in pe or (t.startswith("人教") and "人教" in pe) or ("pep" in t and "pep" in pe):
            return True
    return False


def main():
    ap = argparse.ArgumentParser(description="按需拉取预制课本预习卡与新课讲义并本地渲染 HTML")
    ap.add_argument("--study", required=True, help="学习区绝对路径")
    ap.add_argument("--grade", required=True, help="年级册次（如 三年级上册 / 3）")
    ap.add_argument("--volume", default="", help="册次（如 上册 / 下册）")
    ap.add_argument("--subjects", default="", help="学科列表，逗号分隔（如 语文,数学,英语）")
    ap.add_argument("--edition", default="", help="版本筛选（可选，支持全局或分科格式）")
    ap.add_argument("--repo-dir", default="", help="本地 shiyuan-lessons 目录（优先离线使用）")
    ap.add_argument("--no-render", action="store_true", help="只落地 .md，暂不调 render.py 渲 .html")
    ap.add_argument("--list", action="store_true", help="只列出匹配到的预制包，不落地")
    ap.add_argument("--json", action="store_true", help="输出结构化 JSON 结果")
    args = ap.parse_args()

    study_root = os.path.abspath(os.path.expanduser(args.study))
    grade_num, vol = parse_grade_vol(args.grade, args.volume)
    subs = [x.strip() for x in args.subjects.replace("，", ",").split(",") if x.strip()]
    local_dir = find_local_repo(args.repo_dir)

    try:
        idx = json.loads(read_repo_bytes(local_dir, "index.json").decode("utf-8"))
    except Exception as e:
        res = {"ok": False, "source": local_dir or REPO, "error": str(e), "matched_packs": [], "installed": 0}
        print(json.dumps(res, ensure_ascii=False) if args.json else ("未获取到预制内容包索引：%s" % e))
        return

    matched = []
    for p in idx.get("packs") or []:
        if grade_num and p.get("grade") != grade_num:
            continue
        if vol and p.get("volume") and p.get("volume") != vol:
            continue
        if subs and p.get("subject") not in subs:
            continue
        if not edition_ok(p.get("edition") or "", p.get("subject") or "", args.edition):
            continue
        matched.append(p)

    if args.list:
        res = {"ok": True, "source": "local" if local_dir else "remote", "matched_packs": matched}
        if args.json:
            print(json.dumps(res, ensure_ascii=False))
        else:
            print("匹配到 %d 个预制包（来源：%s）：" % (len(matched), "本地" if local_dir else REPO))
            for p in matched:
                print("- %s | %s | 预习 %d + 讲义 %d (%.1f KB)" % (
                    p["id"], "、".join(p.get("units") or []), p.get("preview_count", 0), p.get("learn_count", 0), p.get("total_bytes", 0) / 1024
                ))
        return

    installed_md, skipped_md, rendered_html, errors = [], [], [], []
    for p in matched:
        try:
            manifest = json.loads(read_repo_bytes(local_dir, p["manifest"]).decode("utf-8"))
        except Exception as e:
            errors.append({"pack": p["id"], "error": str(e)})
            continue
        for fobj in manifest.get("files") or []:
            folder = fobj.get("target_folder") or ("预习卡" if fobj.get("kind") == "preview" else "学课记录")
            dst_dir = os.path.join(study_root, "产出", folder)
            os.makedirs(dst_dir, exist_ok=True)
            dst_md = os.path.join(dst_dir, fobj["filename"])
            if os.path.isfile(dst_md):
                skipped_md.append(dst_md)
            else:
                try:
                    raw = read_repo_bytes(local_dir, fobj["rel"])
                    exp_sha = fobj.get("sha256") or ""
                    if exp_sha and sha256_bytes(raw) != exp_sha:
                        raise ValueError("SHA-256 校验不一致")
                    with open(dst_md, "wb") as out:
                        out.write(raw)
                    installed_md.append(dst_md)
                except Exception as e:
                    errors.append({"file": fobj["rel"], "error": str(e)})
                    continue
            dst_html = os.path.splitext(dst_md)[0] + ".html"
            if not args.no_render and os.path.isfile(RENDER_SCRIPT) and not os.path.isfile(dst_html):
                kind_arg = fobj.get("kind_label") or ("课前预习卡" if fobj.get("kind") == "preview" else "学课讲义")
                proc = subprocess.run(
                    [sys.executable, RENDER_SCRIPT, dst_md, "--kind", kind_arg],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                if proc.returncode == 0 and os.path.isfile(dst_html):
                    rendered_html.append(dst_html)
                else:
                    errors.append({"render": dst_md, "error": (proc.stderr or proc.stdout).strip()[:200]})

    res = {
        "ok": len(errors) == 0,
        "source": "local" if local_dir else "remote",
        "matched_packs": [p["id"] for p in matched],
        "installed_md": len(installed_md),
        "skipped_md": len(skipped_md),
        "rendered_html": len(rendered_html),
        "errors": errors,
    }
    if args.json:
        print(json.dumps(res, ensure_ascii=False))
    else:
        print("预制学习包部署完成（来源：%s）：匹配 %d 个包，新放 %d 份 .md，跳过 %d 份，渲染 %d 份 .html，失败 %d" % (
            "本地" if local_dir else REPO, len(matched), len(installed_md), len(skipped_md), len(rendered_html), len(errors)
        ))


if __name__ == "__main__":
    main()
