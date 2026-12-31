#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从开源题库仓库 margrop/wrong-notebook-question-bank 下载与本地检索 K12 结构化题库。

特点：
- 零第三方依赖（仅 Python 标准库）；
- 支持按学段、年级、学科、来源集筛选题库包，先 `--list` 看目录再 `--download` 下载；
- 每包按 index.json 核对字节数与 SHA-256，不符自动切换国内镜像重试，支持断点续传（已存在且校验通过则跳过）；
- 下载到本地 `{学习区}/原件/题库/` 后，可用 `--query` 按年级、上下册、学科、知识点关键词、题型秒级本地抽题，直接供出练习卷、摸底测验或变式原题使用。

示例：
  python3 question_bank.py --study "<学习区>" --list --stage 小学
  python3 question_bank.py --study "<学习区>" --download --stage 小学 --subjects 数学,语文
  python3 question_bank.py --study "<学习区>" --query --grade 3 --semester 下 --subjects 数学 --keyword 面积 --limit 5
"""
import argparse
import hashlib
import json
import os
import random
import sys
import urllib.error
import urllib.parse
import urllib.request

REPO = "margrop/wrong-notebook-question-bank"
RAW_MAIN = "https://raw.githubusercontent.com/%s/main/" % REPO
MIRROR_RAW = "https://gh-proxy.com/" + RAW_MAIN
JSDELIVR = "https://fastly.jsdelivr.net/gh/%s@main/" % REPO
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

STAGE_MAP = {
    "小学": "primary", "primary": "primary",
    "初中": "junior_high", "junior": "junior_high", "junior_high": "junior_high",
    "高中": "senior_high", "senior": "senior_high", "senior_high": "senior_high",
}
STAGE_CN = {"primary": "小学", "junior_high": "初中", "senior_high": "高中"}

SUBJECT_MAP = {
    "数学": "math", "math": "math",
    "语文": "chinese", "chinese": "chinese",
    "英语": "english", "english": "english",
    "物理": "physics", "physics": "physics",
    "化学": "chemistry", "chemistry": "chemistry",
    "生物": "biology", "生物学": "biology", "biology": "biology",
    "历史": "history", "history": "history",
    "地理": "geography", "geography": "geography",
    "政治": "politics", "道法": "politics", "道德与法治": "politics", "politics": "politics",
    "科学": "science", "science": "science",
}
SUBJECT_CN = {
    "math": "数学", "chinese": "语文", "english": "英语", "physics": "物理",
    "chemistry": "化学", "biology": "生物", "history": "历史", "geography": "地理",
    "politics": "政治", "science": "科学",
}

_json_mode = False


def log(msg):
    stream = sys.stderr if _json_mode else sys.stdout
    print(msg, file=stream, flush=True)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def urlopen_bytes(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def mirror_urls(rel_path):
    enc = urllib.parse.quote(rel_path.lstrip("/"))
    return [
        MIRROR_RAW + enc,
        JSDELIVR + enc,
        RAW_MAIN + enc,
    ]


def load_index(cache_path, refresh=False):
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    if not refresh and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("packages"), list) and data["packages"]:
                return data
        except Exception:
            pass
    log("正在获取题库总索引 index.json …")
    last_err = None
    for url in mirror_urls("index.json"):
        try:
            raw = urlopen_bytes(url)
            parsed = json.loads(raw.decode("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("packages"), list):
                with open(cache_path, "wb") as f:
                    f.write(raw)
                return parsed
        except Exception as e:  # noqa: BLE001
            last_err = e
    raise RuntimeError("index.json 获取失败：%s" % last_err)


def parse_csv_set(raw, mapper=None):
    if not raw:
        return set()
    out = set()
    for part in str(raw).replace("，", ",").split(","):
        p = part.strip()
        if not p:
            continue
        out.add(mapper.get(p.lower(), mapper.get(p, p)) if mapper else p)
    return out


def parse_grades(raw):
    if not raw:
        return set()
    out = set()
    for part in str(raw).replace("，", ",").split(","):
        p = part.strip()
        if p.isdigit():
            out.add(int(p))
    return out


def filter_packages(packages, stages, grades, subjects, collections, pkg_ids):
    res = []
    for p in packages:
        if pkg_ids and p.get("id") not in pkg_ids:
            continue
        if stages and p.get("stage") not in stages:
            continue
        if subjects and p.get("subject") not in subjects:
            continue
        if collections and p.get("collection") not in collections:
            continue
        if grades:
            p_grades = set(p.get("grades") or [])
            if p_grades and not (p_grades & grades):
                continue
            if not p_grades:
                stage = p.get("stage")
                inferred = (
                    set(range(1, 7)) if stage == "primary" else
                    set(range(7, 10)) if stage == "junior_high" else
                    set(range(10, 13)) if stage == "senior_high" else set()
                )
                if inferred and not (inferred & grades):
                    continue
        res.append(p)
    order = {"primary": 0, "junior_high": 1, "senior_high": 2}
    res.sort(key=lambda x: (order.get(x.get("stage"), 9), x.get("subject", ""), x.get("collection", ""), x.get("id", "")))
    return res


def local_pkg_path(out_dir, pkg):
    col = pkg.get("collection") or "other"
    pid = pkg.get("id") or os.path.splitext(os.path.basename(pkg.get("file", "bank.json")))[0]
    return os.path.join(out_dir, col, pid + ".json")


def is_valid_local(path, pkg):
    if not os.path.isfile(path):
        return False
    exp_size = pkg.get("sizeBytes")
    if exp_size and os.path.getsize(path) != exp_size:
        return False
    exp_sha = (pkg.get("sha256") or "").lower()
    if exp_sha and sha256_file(path).lower() != exp_sha:
        return False
    return True


def download_package(pkg, out_dir):
    dest = local_pkg_path(out_dir, pkg)
    if is_valid_local(dest, pkg):
        return "skipped", dest, ""
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    rel = pkg.get("file") or ""
    if not rel:
        return "failed", dest, "索引缺少 file 路径"
    tmp = dest + ".downloading"
    last_err = ""
    exp_sha = (pkg.get("sha256") or "").lower()
    exp_size = pkg.get("sizeBytes")
    for url in mirror_urls(rel):
        try:
            raw = urlopen_bytes(url, timeout=60)
            if exp_size and len(raw) != exp_size:
                last_err = "大小不符(%d!=%d)" % (len(raw), exp_size)
                continue
            if exp_sha:
                got = hashlib.sha256(raw).hexdigest().lower()
                if got != exp_sha:
                    last_err = "SHA-256 校验失败"
                    continue
            with open(tmp, "wb") as f:
                f.write(raw)
            os.replace(tmp, dest)
            return "ok", dest, ""
        except Exception as e:  # noqa: BLE001
            last_err = str(e)
            if os.path.exists(tmp):
                try:
                    os.remove(tmp)
                except OSError:
                    pass
    return "failed", dest, last_err or "所有镜像均失败"


def human_kb(n):
    if not n:
        return "0 KB"
    if n >= 1024 * 1024:
        return "%.2f MB" % (n / (1024 * 1024))
    return "%d KB" % max(1, round(n / 1024))


def query_local(out_dir, stages, grades, semester, subjects, collections, keyword, qtype, difficulty, limit, shuffle, seed):
    if not os.path.isdir(out_dir):
        return [], 0
    matched = []
    scanned_files = 0
    kw = (keyword or "").strip().lower()
    sem = (semester or "").strip().replace("册", "")
    for root, _, files in os.walk(out_dir):
        for fn in sorted(files):
            if not fn.endswith(".json") or fn.startswith("."):
                continue
            fp = os.path.join(root, fn)
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue
            if not isinstance(data, dict) or not isinstance(data.get("questions"), list):
                continue
            meta = data.get("meta") or {}
            col = os.path.basename(root)
            if collections and col not in collections and meta.get("collection") not in collections:
                continue
            if stages and meta.get("stage") not in stages:
                continue
            if subjects and meta.get("subject") not in subjects:
                continue
            scanned_files += 1
            for q in data["questions"]:
                if not isinstance(q, dict):
                    continue
                if grades and q.get("grade") not in grades:
                    continue
                if sem:
                    qsem = str(q.get("semester") or "").replace("册", "")
                    if qsem != sem:
                        continue
                if qtype and q.get("questionType") != qtype:
                    continue
                if difficulty is not None and q.get("difficultyStars") != difficulty:
                    continue
                if kw:
                    hay = " ".join([
                        str(q.get("text") or ""),
                        str(q.get("source") or ""),
                        " ".join(str(x) for x in (q.get("knowledgePoints") or [])),
                    ]).lower()
                    if kw not in hay:
                        continue
                matched.append({
                    "bankId": meta.get("id") or os.path.splitext(fn)[0],
                    "bankTitle": meta.get("title") or "",
                    "license": meta.get("license") or "",
                    "id": q.get("id"),
                    "stage": q.get("stage") or meta.get("stage"),
                    "subject": SUBJECT_CN.get(q.get("subjectKey") or meta.get("subject"), q.get("subjectKey") or meta.get("subject")),
                    "grade": q.get("grade"),
                    "semester": q.get("semester"),
                    "questionType": q.get("questionType"),
                    "difficultyStars": q.get("difficultyStars"),
                    "text": q.get("text"),
                    "options": q.get("options"),
                    "answer": q.get("answer"),
                    "analysis": q.get("analysis"),
                    "knowledgePoints": q.get("knowledgePoints") or [],
                    "source": q.get("source") or "",
                })
    total_matched = len(matched)
    if shuffle:
        rng = random.Random(seed)
        rng.shuffle(matched)
    return matched[:limit], {"scanned_files": scanned_files, "total_matched": total_matched}


def main():
    global _json_mode
    ap = argparse.ArgumentParser(description="下载与检索开源 K12 结构化题库（margrop/wrong-notebook-question-bank）")
    ap.add_argument("--study", help="学习区根目录（默认存到 <学习区>/原件/题库）")
    ap.add_argument("--out", help="自定义题库存放目录（优先级高于 --study）")
    ap.add_argument("--list", action="store_true", help="只列出符合条件的远程题库包清单，不下载")
    ap.add_argument("--download", action="store_true", help="下载符合条件的题库包到本地")
    ap.add_argument("--query", action="store_true", help="从本地已下载题库中按条件抽题")
    ap.add_argument("--refresh", action="store_true", help="强制刷新远程 index.json")
    ap.add_argument("--stage", help="学段：小学 / 初中 / 高中（可逗号分隔）")
    ap.add_argument("--grade", help="年级数字：1-12（可逗号分隔）")
    ap.add_argument("--semester", help="册次（仅 --query）：上 / 下")
    ap.add_argument("--subjects", help="学科：数学,语文,英语,物理,化学,生物,历史,地理,政治,科学")
    ap.add_argument("--collection", help="来源集：gaokao / tal-scq5k / cmath / taxonomy / ai-math-thinking")
    ap.add_argument("--id", help="指定题库包 id（可逗号分隔）")
    ap.add_argument("--keyword", help="关键词（仅 --query，匹配知识点/出处/题干）")
    ap.add_argument("--type", dest="qtype", help="题型（仅 --query）：fill_blank / single_choice / multiple_choice / solution")
    ap.add_argument("--difficulty", type=int, help="难度星级 1-5（仅 --query）")
    ap.add_argument("--limit", type=int, default=10, help="抽题条数上限（默认 10）")
    ap.add_argument("--shuffle", action="store_true", help="打乱抽题顺序")
    ap.add_argument("--seed", type=int, default=None, help="随机种子（配合 --shuffle）")
    ap.add_argument("--json", action="store_true", help="以 JSON 格式输出结果")
    args = ap.parse_args()
    _json_mode = args.json

    if args.out:
        out_dir = os.path.expanduser(args.out)
    elif args.study:
        out_dir = os.path.join(os.path.expanduser(args.study), "原件", "题库")
    else:
        cfg = os.path.expanduser("~/.shiyuanskill/config.json")
        study_root = ""
        if os.path.isfile(cfg):
            try:
                c = json.loads(open(cfg, encoding="utf-8").read())
                study_root = c.get("学习区") or ""
            except Exception:
                pass
        out_dir = os.path.join(os.path.expanduser(study_root or "~/Desktop/学习区"), "原件", "题库")

    stages = parse_csv_set(args.stage, STAGE_MAP)
    grades = parse_grades(args.grade)
    subjects = parse_csv_set(args.subjects, SUBJECT_MAP)
    collections = parse_csv_set(args.collection)
    pkg_ids = parse_csv_set(args.id)

    if args.query:
        items, stats = query_local(
            out_dir, stages, grades, args.semester, subjects, collections,
            args.keyword, args.qtype, args.difficulty, max(1, args.limit), args.shuffle, args.seed,
        )
        if args.json:
            print(json.dumps({"ok": True, "out_dir": out_dir, "stats": stats, "count": len(items), "questions": items}, ensure_ascii=False))
            return
        print("扫描本地题库 %d 个，命中 %d 题，返回 %d 题（目录：%s）" % (stats["scanned_files"], stats["total_matched"], len(items), out_dir))
        for i, q in enumerate(items, 1):
            print("\n%d. [%s · %s年级%s · %s] %s" % (
                i, q["subject"], q["grade"] or "—", q["semester"] or "",
                q["bankTitle"] or q["bankId"], q["text"],
            ))
            if isinstance(q.get("options"), dict):
                for k, v in q["options"].items():
                    print("   %s. %s" % (k, v))
            if q.get("knowledgePoints"):
                print("   知识点：%s" % "、".join(q["knowledgePoints"]))
            print("   参考答案：%s" % (q.get("answer") or "—"))
            if q.get("analysis"):
                print("   参考解析：%s" % q["analysis"])
        return

    cache_path = os.path.join(out_dir, ".index.json")
    idx = load_index(cache_path, refresh=args.refresh)
    pkgs = filter_packages(idx.get("packages") or [], stages, grades, subjects, collections, pkg_ids)

    if args.list or not args.download:
        total_q = sum(p.get("count", 0) for p in pkgs)
        total_bytes = sum(p.get("sizeBytes", 0) for p in pkgs)
        if args.json:
            print(json.dumps({
                "ok": True, "repo": REPO, "updatedAt": idx.get("updatedAt"),
                "count": len(pkgs), "totalQuestions": total_q, "totalBytes": total_bytes,
                "packages": pkgs,
            }, ensure_ascii=False))
            return
        print("共匹配 %d 个题库包，%d 道题，总计 %s（索引更新：%s）\n" % (len(pkgs), total_q, human_kb(total_bytes), idx.get("updatedAt") or "—"))
        for p in pkgs:
            st_cn = STAGE_CN.get(p.get("stage"), p.get("stage"))
            sub_cn = SUBJECT_CN.get(p.get("subject"), p.get("subject"))
            g_str = ",".join(str(g) for g in (p.get("grades") or [])) or "—"
            mark = "已下载" if is_valid_local(local_pkg_path(out_dir, p), p) else "未下载"
            print("- %s | %s · %s | 年级:%s | %d题 | %s | %s | %s" % (
                p.get("id"), st_cn, sub_cn, g_str, p.get("count", 0),
                p.get("license", ""), human_kb(p.get("sizeBytes", 0)), mark,
            ))
        return

    ok_files, skipped_files, failed = [], [], []
    for p in pkgs:
        log("处理 %s（%s，%d 题）…" % (p.get("id"), p.get("title"), p.get("count", 0)))
        status, dest, err = download_package(p, out_dir)
        if status == "ok":
            ok_files.append(dest)
        elif status == "skipped":
            skipped_files.append(dest)
        else:
            failed.append({"id": p.get("id"), "error": err})
    if args.json:
        print(json.dumps({
            "ok": len(failed) == 0,
            "out_dir": out_dir,
            "ok_files": ok_files,
            "skipped_files": skipped_files,
            "failed": failed,
        }, ensure_ascii=False))
    else:
        print("\n完成：新下 %d 个，已存在跳过 %d 个，失败 %d 个（目录：%s）" % (len(ok_files), len(skipped_files), len(failed), out_dir))
        for f in failed:
            print("  失败：%s -> %s" % (f["id"], f["error"]))


if __name__ == "__main__":
    main()
