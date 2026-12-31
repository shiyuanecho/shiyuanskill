#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""双源 K12（小学 / 初中 / 高中 / 五·四学制）全地区电子课本 PDF 批量下载工具。

双源合并策略：
1. 第一源（优先）：NBrangerF/China-Textbook-New（一至九年级 239 册，含 2022 课标修订版与精确 SHA-256 校验）；
2. 第二源（全覆盖扩展）：TapXWorld/ChinaTextbook（内置离线索引 tapx_catalog.json，共 2,027 册，覆盖高中全九科、
   五·四学制及全国 31 省市区全部主流地方版本；超 50MB 分卷 .pdf.1/.pdf.2... 自动按顺序无损拼接为完整 PDF）。

特点：
- 零第三方依赖（仅 Python 标准库）；
- 支持 `--region 省/市` 自动按全国 31 省市区版本对照表推荐各科版本；
- 支持 `--stage 小学|初中|高中`、`--grade 1..12 / 初二 / 高一 / 二年级上册`、`--volume 上册|下册|必修|选择性必修`、`--system 六三|五四`；
- 支持 `--edition` 全局版本或分科版本（如 `数学:北师大版,英语:外研社版`）；
- 全国统编三科（语文、道德与法治、思想政治、历史）在未单独指定其他版本时自动保留统编版，避免误过滤；
- 多镜像容灾（gh-proxy.com -> fastly.jsdelivr.net -> raw.githubusercontent.com），断点续传与 PDF 文件头校验。

示例：
  python3 download_textbooks.py --study "<学习区>" --grade 二年级上册 --subjects 语文,数学,英语 --list
  python3 download_textbooks.py --study "<学习区>" --grade 8 --subjects 数学,物理,英语 --region 江苏 --list
  python3 download_textbooks.py --study "<学习区>" --stage 高中 --grade 高一 --subjects 语文,数学,英语,物理,化学 --region 浙江 --list
  python3 download_textbooks.py --study "<学习区>" --grade 7 --subjects 数学,英语,物理 --region 山东 --system 五四 --list
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TAPX_CATALOG_PATH = os.path.join(SKILL_DIR, "references", "tapx_catalog.json")
REGIONAL_EDITIONS_PATH = os.path.join(SKILL_DIR, "references", "regional_editions.json")

NEW_REPO = "NBrangerF/China-Textbook-New"
NEW_RAW = "https://raw.githubusercontent.com/%s/main/" % NEW_REPO
NEW_MIRROR = "https://gh-proxy.com/" + NEW_RAW
NEW_JSDELIVR = "https://fastly.jsdelivr.net/gh/%s@main/" % NEW_REPO

TAPX_REPO = "TapXWorld/ChinaTextbook"
TAPX_RAW = "https://raw.githubusercontent.com/%s/master/" % TAPX_REPO
TAPX_MIRROR = "https://gh-proxy.com/" + TAPX_RAW
TAPX_JSDELIVR = "https://fastly.jsdelivr.net/gh/%s@master/" % TAPX_REPO

UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}

STAGE_ORDER = {"小学": 0, "初中": 1, "高中": 2}
SUBJECT_ORDER = {
    "语文": 0, "数学": 1, "英语": 2, "物理": 3, "化学": 4, "生物学": 5,
    "历史": 6, "地理": 7, "道德与法治": 8, "思想政治": 9, "科学": 10,
    "地理图册": 11, "信息技术": 12, "通用技术": 13, "体育与健康": 14, "音乐": 15, "美术": 16,
}
VOL_ORDER = {
    "上册": 0, "下册": 1, "全一册": 2,
    "必修上册": 0, "必修下册": 1, "必修第一册": 0, "必修第二册": 1, "必修第三册": 2, "必修第四册": 3,
    "必修1": 0, "必修2": 1, "必修3": 2, "必修4": 3,
    "选择性必修上册": 4, "选择性必修中册": 5, "选择性必修下册": 6,
    "选择性必修第一册": 4, "选择性必修第二册": 5, "选择性必修第三册": 6, "选择性必修第四册": 7,
    "选择性必修1": 4, "选择性必修2": 5, "选择性必修3": 6, "选择性必修4": 7,
}

UNIFIED_SUBJECTS = {"语文", "道德与法治", "思想政治", "历史"}

SUBJECT_ALIASES = {
    "语": ["语文"],
    "语文": ["语文"],
    "数": ["数学"],
    "数学": ["数学"],
    "英": ["英语"],
    "英语": ["英语"],
    "物": ["物理"],
    "物理": ["物理"],
    "化": ["化学"],
    "化学": ["化学"],
    "生": ["生物学"],
    "生物": ["生物学"],
    "生物学": ["生物学"],
    "史": ["历史"],
    "历史": ["历史"],
    "地": ["地理"],
    "地理": ["地理"],
    "地理图册": ["地理图册"],
    "道法": ["道德与法治"],
    "道德与法治": ["道德与法治"],
    "政治": ["道德与法治", "思想政治"],
    "思想政治": ["思想政治"],
    "科学": ["科学"],
    "信息": ["信息技术"],
    "信息技术": ["信息技术"],
    "通用技术": ["通用技术"],
    "体育": ["体育与健康"],
    "体育与健康": ["体育与健康"],
    "音乐": ["音乐"],
    "美术": ["美术"],
}

EDITION_ALIASES = {
    "部编版": "统编",
    "部编": "统编",
    "外研版": "外研",
    "外研社": "外研",
    "人教pep": "PEP",
    "pep": "PEP",
    "人教a版": "A版",
    "人教a": "A版",
    "人教b版": "B版",
    "人教b": "B版",
    "西师版": "西南",
    "西师大版": "西南",
    "华师大版": "华东师大",
    "华师版": "华东师大",
    "北师版": "北师大",
    "沪科版": "沪科技",
    "粤人版": "粤人",
    "仁爱版": "科普",
}

GRADE_TEXT_MAP = {
    "一年级": 1, "一小": 1, "小一": 1,
    "二年级": 2, "小二": 2,
    "三年级": 3, "小三": 3,
    "四年级": 4, "小四": 4,
    "五年级": 5, "小五": 5,
    "六年级": 6, "小六": 6,
    "七年级": 7, "初一": 7,
    "八年级": 8, "初二": 8,
    "九年级": 9, "初三": 9,
    "高一": 10, "十年级": 10,
    "高二": 11, "十一年级": 11,
    "高三": 12, "十二年级": 12,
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


def is_valid_pdf_file(path):
    if not os.path.isfile(path) or os.path.getsize(path) < 10240:
        return False
    try:
        with open(path, "rb") as f:
            head = f.read(16)
        return b"%PDF-" in head
    except OSError:
        return False


def urlopen_bytes(url, timeout=45):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def load_regional_config():
    if not os.path.isfile(REGIONAL_EDITIONS_PATH):
        return {}
    try:
        with open(REGIONAL_EDITIONS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def resolve_region(region_name, cfg):
    if not region_name or not cfg:
        return None, None
    clean = region_name.strip()
    for suffix in ("省", "市", "自治区", "壮族自治区", "回族自治区", "维吾尔自治区"):
        if clean.endswith(suffix) and len(clean) > len(suffix):
            clean = clean[:-len(suffix)]
    provs = cfg.get("provinces") or {}
    if clean in provs:
        return clean, provs[clean]
    aliases = cfg.get("city_aliases") or {}
    if clean in aliases and aliases[clean] in provs:
        p = aliases[clean]
        return p, provs[p]
    # Substring match fallback
    for k in provs:
        if k in clean or clean in k:
            return k, provs[k]
    for k, v in aliases.items():
        if k in clean and v in provs:
            return v, provs[v]
    return None, None


def load_new_catalog(cache_path, refresh=False, allow_network=True):
    """加载 NBrangerF/China-Textbook-New 目录（2022 课标优先）。"""
    os.makedirs(os.path.dirname(cache_path), exist_ok=True)
    raw_books = None
    if not refresh and os.path.isfile(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("books"), list) and data["books"]:
                raw_books = data["books"]
        except Exception:
            raw_books = None
    if raw_books is None and allow_network:
        urls = [NEW_MIRROR + "catalog.json", NEW_JSDELIVR + "catalog.json", NEW_RAW + "catalog.json"]
        for u in urls:
            try:
                raw = urlopen_bytes(u, timeout=20)
                parsed = json.loads(raw.decode("utf-8"))
                if isinstance(parsed, dict) and parsed.get("books"):
                    with open(cache_path, "wb") as f:
                        f.write(raw)
                    raw_books = parsed["books"]
                    break
            except Exception:
                continue
    if not raw_books:
        return []
    out = []
    for b in raw_books:
        ed = b.get("edition") or ""
        sys_type = "五四" if "五四" in ed or "五•四" in ed else "六三"
        g = b.get("grade") or 0
        out.append({
            "source": "new",
            "stage": b.get("stage") or "",
            "system": sys_type,
            "subject": b.get("subject") or "",
            "edition": ed,
            "edition_raw": ed,
            "grade": g,
            "grades": [g] if g else [],
            "volume": b.get("volume") or "",
            "status": b.get("status") or "2022课标",
            "bytes": b.get("bytes") or 0,
            "sha256": b.get("sha256") or "",
            "path": b.get("path") or "",
            "parts": [b.get("path") or ""],
            "download_url": b.get("download_url") or "",
            "release_asset": b.get("release_asset") or "",
        })
    return out


def load_tapx_catalog():
    """加载内置 TapXWorld/ChinaTextbook 离线目录（2,027 册，覆盖高中 + 五四 + 全国地方版）。"""
    if not os.path.isfile(TAPX_CATALOG_PATH):
        return []
    with open(TAPX_CATALOG_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    out = []
    for b in data.get("books") or []:
        g = b.get("g", 0)
        gs = b.get("gs") or ([g] if g else [])
        ed = b.get("ed") or ""
        er = b.get("er") or ed
        path = b.get("p") or ""
        pts = b.get("pts") or [path]
        out.append({
            "source": "tapx",
            "stage": b.get("st") or "",
            "system": b.get("sy") or "六三",
            "subject": b.get("su") or "",
            "edition": ed,
            "edition_raw": er,
            "grade": g,
            "grades": gs,
            "volume": b.get("v") or "",
            "status": "全国全版本库" + (("(%d分卷自动拼)" % len(pts)) if len(pts) > 1 else ""),
            "bytes": 0,
            "sha256": "",
            "path": path,
            "parts": pts,
            "download_url": "",
            "release_asset": "",
        })
    return out


def canonical_ed_key(ed):
    s = (ed or "").replace("（", "(").replace("）", ")").replace(" ", "")
    s = re.sub(r"\(主编:[^)]+\)", "", s)
    s = s.replace("(五四学制)", "").replace("(五•四学制)", "")
    if "PEP" in s.upper():
        return "人教PEP"
    if "统编" in s:
        return "统编版"
    if "北师大" in s:
        return "北师大版"
    if "苏教" in s:
        return "苏教版"
    if "苏科" in s:
        return "苏科版"
    if "浙教" in s:
        return "浙教版"
    if "译林" in s:
        return "译林版"
    if "北京" in s:
        return "北京版"
    if "沪教" in s:
        return "沪教版"
    if "人教" in s and "A版" not in s and "B版" not in s and "一年级起点" not in s and "精通" not in s and "鄂教" not in s:
        return "人教版"
    return s


def load_merged_catalog(cache_path, source_mode="auto", refresh=False, allow_network=True):
    new_books = []
    tapx_books = []
    if source_mode in ("auto", "new"):
        new_books = load_new_catalog(cache_path, refresh=refresh, allow_network=allow_network)
    if source_mode in ("auto", "tapx"):
        tapx_books = load_tapx_catalog()
    if source_mode == "new":
        return new_books
    if source_mode == "tapx":
        return tapx_books

    # Merge: prefer China-Textbook-New (2022 new curriculum + SHA-256) when exact book matches
    seen = set()
    merged = []
    for b in new_books:
        key = (b["stage"], b["system"], b["subject"], b["grade"], b["volume"], canonical_ed_key(b["edition"]))
        seen.add(key)
        merged.append(b)
    for b in tapx_books:
        key = (b["stage"], b["system"], b["subject"], b["grade"], b["volume"], canonical_ed_key(b["edition"]))
        if key in seen:
            continue
        merged.append(b)
    return merged


def normalize_edition_token(tok):
    t = tok.strip()
    low = t.lower()
    if low in EDITION_ALIASES:
        return EDITION_ALIASES[low]
    return t


def edition_matches(book, tokens):
    if not tokens:
        return True
    hay = (book.get("edition") or "") + "|" + (book.get("edition_raw") or "") + "|" + (book.get("path") or "")
    hay_low = hay.lower()
    for raw_t in tokens:
        t = normalize_edition_token(raw_t)
        if not t:
            continue
        # Special guard: "人教版" should match "人教版" / "人教版（A版）" etc., and "人教版（PEP）" matches "PEP"
        if t.lower() in hay_low:
            return True
        if t == "人教版（PEP）" and "pep" in hay_low:
            return True
        if t == "人教版（A版）" and ("a版" in hay_low and "人教" in hay_low):
            return True
        if t == "人教版（B版）" and ("b版" in hay_low and "人教" in hay_low):
            return True
        if t == "西南大学版" and ("西南大学" in hay or "西南师大" in hay):
            return True
        if t == "沪教版" and ("沪教" in hay):
            return True
        if t == "外研社版" and ("外研" in hay):
            return True
        if t == "粤教粤人版" and ("粤人" in hay or "粤教" in hay):
            return True
        if t == "译林版" and "译林" in hay:
            return True
        if t == "冀教版（三年级起点）" and ("冀教" in hay and "三年级起点" in hay):
            return True
    return False


def parse_csv(s):
    if not s:
        return []
    return [x.strip() for x in str(s).replace("，", ",").split(",") if x.strip()]


def parse_grades_and_inline_volume(raw):
    """支持 `3`、`1,3`、`初二`、`高一`、`二年级上册` 等格式，返回 (grades_set, inline_volumes_list, inferred_stages_set)。"""
    grades = set()
    vols = []
    stages = set()
    for item in parse_csv(raw):
        s = item
        for v in ("上册", "下册", "全一册", "必修第一册", "必修第二册", "必修上册", "必修下册", "选择性必修"):
            if v in s:
                vols.append(v)
                s = s.replace(v, "").strip()
        if s.endswith("上") and len(s) >= 2:
            vols.append("上册")
            s = s[:-1].strip()
        elif s.endswith("下") and len(s) >= 2:
            vols.append("下册")
            s = s[:-1].strip()
        if s.isdigit():
            g = int(s)
            grades.add(g)
        elif s in GRADE_TEXT_MAP:
            grades.add(GRADE_TEXT_MAP[s])
        else:
            for k, g in GRADE_TEXT_MAP.items():
                if k in s:
                    grades.add(g)
                    break
    for g in grades:
        if 1 <= g <= 6:
            stages.add("小学")
        elif 7 <= g <= 9:
            stages.add("初中")
        elif 10 <= g <= 12:
            stages.add("高中")
    return grades, vols, stages


def parse_subjects(raw):
    out = set()
    for item in parse_csv(raw):
        if item in SUBJECT_ALIASES:
            out.update(SUBJECT_ALIASES[item])
        else:
            out.add(item)
    return out


def parse_edition_spec(raw):
    """支持全局版本 `人教版,北师大版` 或分科版本 `数学:北师大版,英语:外研社版`。"""
    global_eds = []
    per_subject = {}
    for item in parse_csv(raw):
        if ":" in item or "：" in item:
            sep = ":" if ":" in item else "："
            sub_raw, ed_raw = item.split(sep, 1)
            subs = SUBJECT_ALIASES.get(sub_raw.strip(), [sub_raw.strip()])
            ed_toks = [x.strip() for x in re.split(r"[/|]", ed_raw) if x.strip()]
            for su in subs:
                per_subject.setdefault(su, []).extend(ed_toks)
        else:
            global_eds.append(item)
    return global_eds, per_subject


def sort_key(b):
    src_rank = 0 if b.get("source") == "new" else 1
    ed = b.get("edition") or ""
    ed_rank = 0 if ("统编" in ed or ed.startswith("人教版")) else 1
    return (
        STAGE_ORDER.get(b.get("stage", ""), 9),
        b.get("grade", 0),
        SUBJECT_ORDER.get(b.get("subject", ""), 50),
        src_rank,
        ed_rank,
        VOL_ORDER.get(b.get("volume", ""), 20),
        b.get("path", ""),
    )


def new_source_urls(b):
    raw_path = urllib.parse.quote(b["path"])
    if b.get("download_url") or b.get("release_asset"):
        rel = b.get("download_url") or (
            "https://github.com/%s/releases/download/big-files/%s" % (NEW_REPO, b["release_asset"])
        )
        return ["https://gh-proxy.com/" + rel, rel]
    out = [NEW_MIRROR + raw_path]
    if b.get("bytes", 0) and b.get("bytes", 0) < 20 * 1024 * 1024:
        out.append(NEW_JSDELIVR + raw_path)
    out.append(NEW_RAW + raw_path)
    return out


def tapx_part_urls(part_path):
    enc = urllib.parse.quote(part_path.lstrip("/"))
    return [
        TAPX_MIRROR + enc,
        TAPX_JSDELIVR + enc,
        TAPX_RAW + enc,
    ]


def download_stream_to(urls, out_fp, timeout=60):
    errs = []
    for url in urls:
        host = urllib.parse.urlparse(url).netloc
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                written = 0
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    out_fp.write(chunk)
                    written += len(chunk)
                if written <= 0:
                    raise ValueError("空响应")
                return host, written, ""
        except Exception as e:  # noqa: BLE001
            errs.append("%s: %s" % (host, str(e)[:80]))
            out_fp.seek(0)
            out_fp.truncate(0)
    return "", 0, " | ".join(errs)


def download_one_new(b, out_root):
    dst = os.path.join(out_root, *b["path"].split("/"))
    expect_size = b["bytes"]
    expect_sha = b["sha256"]
    if os.path.isfile(dst) and expect_size and os.path.getsize(dst) == expect_size:
        if not expect_sha or sha256_file(dst) == expect_sha:
            return "skip", "", dst, 0.0, expect_size
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    part = dst + ".part"
    errs = []
    for url in new_source_urls(b):
        host = urllib.parse.urlparse(url).netloc
        t0 = time.time()
        try:
            if os.path.exists(part):
                os.remove(part)
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                while True:
                    chunk = r.read(256 * 1024)
                    if not chunk:
                        break
                    f.write(chunk)
            got = os.path.getsize(part)
            if expect_size and got != expect_size:
                raise ValueError("大小不符 %s != %s" % (got, expect_size))
            if expect_sha and sha256_file(part) != expect_sha:
                raise ValueError("sha256 不符")
            os.replace(part, dst)
            return "ok(%s)" % host, "", dst, time.time() - t0, got
        except Exception as e:  # noqa: BLE001
            errs.append("%s: %s" % (host, str(e)[:80]))
            if os.path.exists(part):
                try:
                    os.remove(part)
                except OSError:
                    pass
    return "FAIL", " | ".join(errs), dst, 0.0, 0


def download_one_tapx(b, out_root):
    dst = os.path.join(out_root, *b["path"].split("/"))
    if is_valid_pdf_file(dst):
        return "skip", "", dst, 0.0, os.path.getsize(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    parts = b.get("parts") or [b["path"]]
    merged_tmp = dst + ".part"
    t0 = time.time()
    last_host = ""
    try:
        with open(merged_tmp, "wb") as out_f:
            for idx, rel in enumerate(parts, 1):
                if len(parts) > 1:
                    log("   下载分卷 %d/%d: %s" % (idx, len(parts), os.path.basename(rel)))
                part_tmp = dst + ".chunk%d" % idx
                try:
                    with open(part_tmp, "wb") as pf:
                        host, nbytes, err = download_stream_to(tapx_part_urls(rel), pf, timeout=60)
                    if err or nbytes <= 0:
                        raise RuntimeError("分卷%d失败: %s" % (idx, err))
                    last_host = host
                    with open(part_tmp, "rb") as pf:
                        while True:
                            buf = pf.read(512 * 1024)
                            if not buf:
                                break
                            out_f.write(buf)
                finally:
                    if os.path.exists(part_tmp):
                        try:
                            os.remove(part_tmp)
                        except OSError:
                            pass
        if not is_valid_pdf_file(merged_tmp):
            raise ValueError("下载文件不是有效 PDF（文件头校验未通过）")
        got = os.path.getsize(merged_tmp)
        os.replace(merged_tmp, dst)
        tag = "ok(%s%s)" % (last_host, ",%d分卷拼合" % len(parts) if len(parts) > 1 else "")
        return tag, "", dst, time.time() - t0, got
    except Exception as e:  # noqa: BLE001
        if os.path.exists(merged_tmp):
            try:
                os.remove(merged_tmp)
            except OSError:
                pass
        return "FAIL", str(e)[:180], dst, 0.0, 0


def download_one(b, out_root):
    if b.get("source") == "new":
        return download_one_new(b, out_root)
    return download_one_tapx(b, out_root)


def main():
    ap = argparse.ArgumentParser(description="下载全国小初高（含五·四学制与各省地方版本）电子课本 PDF")
    ap.add_argument("--study", default="", help="学习区目录绝对路径；默认下载到 <学习区>/原件/课本/教材库")
    ap.add_argument("--out", default="", help="直接指定下载根目录（优先级高于 --study）")
    ap.add_argument("--stage", default="", help="学段：小学 / 初中 / 高中（可逗号分隔）")
    ap.add_argument("--grade", default="", help="年级：1-12、一年级-九年级、初一-初三、高一-高三，支持带册次如 二年级上册")
    ap.add_argument("--volume", default="", help="册次关键词：上册 / 下册 / 全一册 / 必修 / 必修第一册 / 选择性必修")
    ap.add_argument("--subjects", default="", help="科目，逗号分隔，如 语文,数学,英语,物理,化学")
    ap.add_argument("--edition", default="", help="版本筛选，支持全局（人教版）或分科（数学:北师大版,英语:外研社版）")
    ap.add_argument("--region", default="", help="地区（省或主要城市，如 江苏 / 杭州 / 山东），自动匹配当地主流版本")
    ap.add_argument("--system", default="", choices=["", "六三", "五四", "all"], help="学制：六三 / 五四 / all（默认六三，五四地区自动切换）")
    ap.add_argument("--source", default="auto", choices=["auto", "new", "tapx"], help="书源：auto(双源合并优先2022新版) / new / tapx")
    ap.add_argument("--list", action="store_true", help="只列出筛选后的课本清单，不下载")
    ap.add_argument("--limit", type=int, default=0, help="最多下载前 N 本（试跑用）")
    ap.add_argument("--refresh-catalog", action="store_true", help="强制重新拉取第一源 catalog.json")
    ap.add_argument("--offline-list", action="store_true", help="列出清单时不联网刷新第一源目录")
    ap.add_argument("--json", action="store_true", help="最后一行输出 JSON 汇总（日志走 stderr）")
    args = ap.parse_args()

    global _json_mode
    _json_mode = args.json

    out_root = args.out
    if not out_root and args.study:
        out_root = os.path.join(args.study, "原件", "课本", "教材库")
    if not out_root and args.list:
        out_root = os.path.join(os.path.expanduser("~"), ".shiyuanskill", "cache")
    if not out_root:
        ap.error("请指定 --out 或 --study 来告诉我要存到哪个文件夹")
    out_root = os.path.abspath(os.path.expanduser(out_root))
    os.makedirs(out_root, exist_ok=True)

    # Region auto-resolution
    reg_cfg = load_regional_config()
    prov_name, prov_info = resolve_region(args.region, reg_cfg)
    if args.region and not prov_name:
        log("提示：未在 31 省市区表中识别到地区「%s」，将按通用筛选处理。" % args.region)
    elif prov_name:
        log("地区匹配：%s（学制：%s）— %s" % (prov_name, prov_info.get("system", "六三"), prov_info.get("note", "")))

    # Parse filters
    grades, inline_vols, inferred_stages = parse_grades_and_inline_volume(args.grade)
    stages = set(parse_csv(args.stage))
    if not stages and inferred_stages:
        stages = inferred_stages
    # Handle 五四学制 6年级属于初中!
    effective_system = args.system
    if not effective_system:
        if prov_info and prov_info.get("system") == "五四":
            effective_system = "五四"
        elif any(k in (args.edition or "") for k in ("五四", "鲁教", "鲁科")):
            effective_system = "all"
        else:
            effective_system = "六三"
    if effective_system == "五四" and 6 in grades:
        stages.discard("小学")
        stages.add("初中")

    volumes = parse_csv(args.volume) + [v for v in inline_vols if v not in parse_csv(args.volume)]
    subs = parse_subjects(args.subjects)
    global_eds, per_sub_eds = parse_edition_spec(args.edition)

    # Load merged catalog
    catalog_file = os.path.join(out_root, ".catalog.json")
    books = load_merged_catalog(
        catalog_file,
        source_mode=args.source,
        refresh=args.refresh_catalog,
        allow_network=not args.offline_list,
    )

    # Build region-recommended per-subject primary edition fallback when user gave --region
    region_sub_eds = {}
    if prov_info:
        target_stages = stages or {"小学", "初中", "高中"}
        for st in target_stages:
            st_map = prov_info.get(st) or {}
            for su, ed_list in st_map.items():
                if su not in per_sub_eds and ed_list:
                    # Use the top recommended edition first; if none matches in catalog, fallback to remaining list
                    region_sub_eds[(st, su)] = ed_list

    # First pass filter (stage, system, grade, volume, subject)
    base_candidates = []
    for b in books:
        st = b.get("stage", "")
        if stages and st not in stages:
            continue
        if effective_system != "all" and st != "高中":
            # In 五四 regions (like Shanghai/Heilongjiang), some subjects like 语文/道法/历史 only exist under 六三统编
            if effective_system == "五四":
                if b.get("system") != "五四" and b.get("subject") not in UNIFIED_SUBJECTS and not (prov_name == "上海" and "沪" in (b.get("edition") or "")):
                    # Keep 六三 as fallback only if no 五四 exists for that (stage, subject, grade)
                    pass
            elif b.get("system") == "五四":
                continue
        if grades:
            b_grades = set(b.get("grades") or ([b["grade"]] if b.get("grade") else []))
            if b_grades and not (b_grades & grades):
                continue
            if not b_grades:
                continue
        if subs and b.get("subject") not in subs:
            continue
        if volumes:
            v_hay = (b.get("volume") or "") + "|" + os.path.basename(b.get("path") or "")
            if not any(v in v_hay for v in volumes):
                continue
        base_candidates.append(b)

    # If 五四 requested, prefer 五四 records per (stage, subject, grade, volume) and fallback to 六三 when 五四 lacks that subject
    if effective_system == "五四":
        has_54 = set()
        for b in base_candidates:
            if b.get("system") == "五四" or (prov_name == "上海" and "沪" in (b.get("edition") or "")):
                has_54.add((b.get("stage"), b.get("subject"), b.get("grade"), b.get("volume")))
        sys_filtered = []
        for b in base_candidates:
            if b.get("stage") == "高中" or b.get("subject") in UNIFIED_SUBJECTS:
                sys_filtered.append(b)
            elif b.get("system") == "五四" or (prov_name == "上海" and "沪" in (b.get("edition") or "")):
                sys_filtered.append(b)
            elif (b.get("stage"), b.get("subject"), b.get("grade"), b.get("volume")) not in has_54:
                sys_filtered.append(b)
        base_candidates = sys_filtered

    # Apply edition filters (explicit per-subject > explicit global > region default)
    filtered = []
    # Group by (stage, subject) so region fallback can try primary edition first, then secondary
    by_st_su = {}
    for b in base_candidates:
        by_st_su.setdefault((b.get("stage"), b.get("subject")), []).append(b)

    for (st, su), group in by_st_su.items():
        if su in per_sub_eds:
            matched = [b for b in group if edition_matches(b, per_sub_eds[su])]
            filtered.extend(matched)
        elif global_eds:
            if su in UNIFIED_SUBJECTS:
                # Never accidentally exclude 统编版 for 语文/道法/思想政治/历史 when user passes --edition 人教版
                matched = [b for b in group if edition_matches(b, global_eds + ["统编"])]
            else:
                matched = [b for b in group if edition_matches(b, global_eds)]
            filtered.extend(matched)
        elif (st, su) in region_sub_eds:
            ed_priority = region_sub_eds[(st, su)]
            chosen = []
            for ed_tok in ed_priority:
                chosen = [b for b in group if edition_matches(b, [ed_tok])]
                if chosen:
                    break
            filtered.extend(chosen if chosen else group)
        else:
            filtered.extend(group)

    filtered.sort(key=sort_key)

    if args.list:
        rows = []
        for i, b in enumerate(filtered, 1):
            mb = round(b["bytes"] / 1048576, 1) if b.get("bytes") else None
            mb_str = ("%.1f MB" % mb) if mb is not None else "按需拉取"
            g_str = ("高%s" % ({10: "一", 11: "二", 12: "三"}.get(b["grade"], ""))) if b.get("stage") == "高中" else ("年级%d" % b.get("grade", 0))
            sys_tag = "[五四]" if b.get("system") == "五四" else ""
            line = "[%d] %s%s %s %s %s | %s | %s | %s" % (
                i, b.get("stage", ""), sys_tag, g_str, b.get("subject", ""), b.get("volume", ""),
                b.get("edition", ""), mb_str, b.get("status", ""),
            )
            log(line)
            rows.append({
                "index": i,
                "source": b.get("source"),
                "stage": b.get("stage"),
                "system": b.get("system"),
                "grade": b.get("grade"),
                "subject": b.get("subject"),
                "edition": b.get("edition"),
                "volume": b.get("volume"),
                "mb": mb,
                "parts": len(b.get("parts") or [1]),
                "path": b.get("path"),
            })
        if args.json:
            known_mb = round(sum(r["mb"] for r in rows if r["mb"] is not None), 1)
            print(json.dumps({
                "list": True,
                "region": prov_name or "",
                "region_note": (prov_info or {}).get("note", ""),
                "system": effective_system,
                "count": len(rows),
                "known_mb": known_mb,
                "books": rows,
            }, ensure_ascii=False))
        return

    pending = filtered[: args.limit] if args.limit else filtered
    log("开始下载 %d 册到 %s（本次筛选共 %d 册）" % (len(pending), out_root, len(filtered)))
    t0 = time.time()
    ok_paths, skip_paths, failures = [], [], []
    for i, b in enumerate(pending, 1):
        status, err, dst, dt, got_bytes = download_one(b, out_root)
        mb = got_bytes / 1048576 if got_bytes else 0.0
        if status == "skip":
            skip_paths.append(dst)
            log("[%d/%d] 已有且有效，跳过：%s" % (i, len(pending), b["path"]))
        elif status.startswith("ok"):
            ok_paths.append(dst)
            log("[%d/%d] 完成 %s (%.1f MB, %.0fs, %s)" % (i, len(pending), b["path"], mb, dt, status))
        else:
            failures.append({"path": b["path"], "source": b.get("source"), "error": err, "dest": dst})
            log("[%d/%d] 失败 %s：%s" % (i, len(pending), b["path"], err))

    elapsed = round(time.time() - t0, 1)
    log("下载结束：新下 %d，跳过 %d，失败 %d，用时 %.1f 秒" % (len(ok_paths), len(skip_paths), len(failures), elapsed))
    if args.json:
        print(json.dumps({
            "ok_count": len(ok_paths),
            "skip_count": len(skip_paths),
            "fail_count": len(failures),
            "elapsed_sec": elapsed,
            "region": prov_name or "",
            "region_note": (prov_info or {}).get("note", ""),
            "out_root": out_root,
            "ok_files": ok_paths,
            "skipped_files": skip_paths,
            "failed": failures,
        }, ensure_ascii=False))


if __name__ == "__main__":
    main()
