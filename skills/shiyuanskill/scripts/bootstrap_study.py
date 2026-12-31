#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""shiyuanskill 首启一键建区与按需初始化脚本（覆盖小初高全学段与全国 31 省市区版本）。

功能：
1. 在指定路径（默认桌面 `学习区`）建立规范目录树，严格按 `<年级册次>/<学科>/` 分类原件目录；
2. 仅在缺失时初始化基础档案（`学习者.md`、`自查清单.md`、`学习记录.md`、`学习近况总览.md`），绝不覆盖已有历史记录；
3. 自动从内置已核对课本大纲库（`assets/textbook-outlines/`）复制匹配当前年级学科的骨架 `.md` 到 `档案/课本结构/`；
4. 按地区与学制解析推荐教材版本，可选一键调用 `study-textbook-download` 按需下载当前学期课本 PDF；
5. 可选一键调用 `study-question-bank` 按学段与学科下载开源结构化 JSON 题库包到 `原件/题库/`。

示例：
  # 仅建区 + 预演匹配课本清单（适合先请学习者确认地区版本）
  python3 bootstrap_study.py --study "~/Desktop/学习区" --grade "二年级上册" --subjects "语文,数学,英语" --region "北京" --skip-download --json

  # 一步建区 + 写配置 + 按需下载当期课本与对应学科题库
  python3 bootstrap_study.py --study "~/Desktop/学习区" --grade "高一" --subjects "语文,数学,英语,物理,化学" --region "浙江" --write-config --download-textbooks --download-qbank --json
"""
import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys

SKILL_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS_PARENT = os.path.dirname(SKILL_DIR)
OUTLINES_DIR = os.path.join(SKILL_DIR, "assets", "textbook-outlines")
CONFIG_PATH = os.path.expanduser("~/.shiyuanskill/config.json")

GRADE_TEXT_MAP = {
    "一年级": 1, "小一": 1,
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
GRADE_CN_LABEL = {
    1: "一年级", 2: "二年级", 3: "三年级", 4: "四年级", 5: "五年级", 6: "六年级",
    7: "七年级", 8: "八年级", 9: "九年级", 10: "高一", 11: "高二", 12: "高三",
}
SUBJECT_ALIAS = {
    "语": "语文", "语文": "语文",
    "数": "数学", "数学": "数学",
    "英": "英语", "英语": "英语",
    "物": "物理", "物理": "物理",
    "化": "化学", "化学": "化学",
    "生": "生物", "生物": "生物", "生物学": "生物",
    "史": "历史", "历史": "历史",
    "地": "地理", "地理": "地理",
    "道法": "道德与法治", "道德与法治": "道德与法治",
    "政": "政治", "政治": "政治", "思想政治": "政治",
    "科学": "科学",
}


def find_sibling_script(skill_name, rel_script):
    """兼容两种安装方式：同仓 skills/<name>/... 或宿主的 ~/.agents/skills/<name>/..."""
    candidates = [
        os.path.join(SKILLS_PARENT, skill_name, rel_script),
        os.path.expanduser(os.path.join("~/.agents/skills", skill_name, rel_script)),
        os.path.expanduser(os.path.join("~/.claude/skills", skill_name, rel_script)),
    ]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return ""


def parse_grade_spec(raw_grade, explicit_vol=""):
    s = (raw_grade or "").strip()
    vol = (explicit_vol or "").strip()
    for v in ("上册", "下册", "全一册", "必修第一册", "必修第二册", "必修上册", "必修下册", "选择性必修", "必修"):
        if v in s:
            if not vol:
                vol = v
            s = s.replace(v, "").strip()
            break
    if not vol and len(s) >= 2:
        if s.endswith("上"):
            vol = "上册"
            s = s[:-1].strip()
        elif s.endswith("下"):
            vol = "下册"
            s = s[:-1].strip()
    grade_num = 0
    if s.isdigit():
        grade_num = int(s)
    elif s in GRADE_TEXT_MAP:
        grade_num = GRADE_TEXT_MAP[s]
    else:
        for k, num in GRADE_TEXT_MAP.items():
            if k in s:
                grade_num = num
                break
    if grade_num <= 0:
        raise ValueError("无法识别年级：%s（请传入如 二年级上册 / 初二上册 / 高一 / 1-12）" % raw_grade)
    if 1 <= grade_num <= 6:
        stage = "小学"
    elif 7 <= grade_num <= 9:
        stage = "初中"
    else:
        stage = "高中"
    grade_label = GRADE_CN_LABEL.get(grade_num, "%d年级" % grade_num)
    if stage == "高中":
        folder_grade = grade_label + (vol if vol in ("必修", "选择性必修") else "")
    else:
        folder_grade = grade_label + (vol if vol in ("上册", "下册") else "上册")
    return {
        "grade": grade_num,
        "grade_label": grade_label,
        "stage": stage,
        "volume": vol,
        "folder_grade": folder_grade,
    }


def parse_subjects(raw_subjects, stage, grade_num):
    if raw_subjects:
        out = []
        for x in str(raw_subjects).replace("，", ",").replace("、", ",").split(","):
            t = x.strip()
            if not t:
                continue
            canon = SUBJECT_ALIAS.get(t, t)
            if canon not in out:
                out.append(canon)
        if out:
            return out
    if stage == "小学":
        return ["语文", "数学"] if grade_num <= 2 else ["语文", "数学", "英语"]
    if stage == "初中":
        return ["语文", "数学", "英语", "物理"] if grade_num >= 8 else ["语文", "数学", "英语"]
    return ["语文", "数学", "英语", "物理", "化学"]


def load_regional_info(region_name):
    tb_script = find_sibling_script("study-textbook-download", "scripts/download_textbooks.py")
    if not tb_script:
        return "", {}, None
    reg_path = os.path.join(os.path.dirname(os.path.dirname(tb_script)), "references", "regional_editions.json")
    if not os.path.isfile(reg_path):
        return "", {}, tb_script
    try:
        cfg = json.load(open(reg_path, encoding="utf-8"))
    except Exception:
        return "", {}, tb_script
    clean = (region_name or "").strip()
    if not clean:
        return "", {}, tb_script
    for suffix in ("省", "市", "自治区", "壮族自治区", "回族自治区", "维吾尔自治区"):
        if clean.endswith(suffix) and len(clean) > len(suffix):
            clean = clean[:-len(suffix)]
    provs = cfg.get("provinces") or {}
    aliases = cfg.get("city_aliases") or {}
    if clean in provs:
        return clean, provs[clean], tb_script
    if clean in aliases and aliases[clean] in provs:
        p = aliases[clean]
        return p, provs[p], tb_script
    for k in provs:
        if k in clean or clean in k:
            return k, provs[k], tb_script
    for k, v in aliases.items():
        if k in clean and v in provs:
            return v, provs[v], tb_script
    return "", {}, tb_script


def init_directories(study_root, folder_grade, subjects):
    created = []
    dirs = [
        os.path.join(study_root, "档案"),
        os.path.join(study_root, "档案", "课本结构"),
        os.path.join(study_root, "原件", "题库"),
        os.path.join(study_root, "产出", "预习卡"),
        os.path.join(study_root, "产出", "学课记录"),
        os.path.join(study_root, "产出", "练习记录"),
        os.path.join(study_root, "产出", "诊断报告"),
        os.path.join(study_root, "产出", "试卷分析"),
        os.path.join(study_root, "产出", "实操简报"),
    ]
    for kind in ("课本", "试卷", "错题"):
        for sub in subjects:
            dirs.append(os.path.join(study_root, "原件", kind, folder_grade, sub))
    for d in dirs:
        if not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
            created.append(os.path.relpath(d, study_root))
    return created


def init_baseline_files(study_root, ginfo, subjects, region_prov, system, edition_note, nickname):
    today = datetime.date.today().isoformat()
    created_files = []

    profile_new = os.path.join(study_root, "档案", "学习者.md")
    profile_old = os.path.join(study_root, "档案", "学生.md")
    if not os.path.isfile(profile_new) and not os.path.isfile(profile_old):
        content = (
            "# 学习者档案\n\n"
            "## 基本情况\n"
            "- 称呼：%s\n"
            "- 年级：%s（%s，%s学制）\n"
            "- 地区：%s\n"
            "- 学习范围：%s\n"
            "- 教材版本备注：%s\n\n"
            "## 习惯与优势\n"
            "- 待观察\n\n"
            "## 常见失分习惯\n"
            "- 待观察\n\n"
            "## 约束\n"
            "- 考试时间：\n"
            "- 目标分 / 目标档：\n"
            "- 每周可用时间：\n"
            "- 单次可用时长：\n\n"
            "## 更新日志\n"
            "- %s 初始化学习区与档案\n"
        ) % (
            nickname or "学习者",
            ginfo["folder_grade"],
            ginfo["stage"],
            system,
            region_prov or "未指定",
            "、".join(subjects),
            edition_note or "以学校课本封面为准",
            today,
        )
        with open(profile_new, "w", encoding="utf-8") as f:
            f.write(content)
        created_files.append("档案/学习者.md")

    checklist = os.path.join(study_root, "档案", "自查清单.md")
    if not os.path.isfile(checklist):
        with open(checklist, "w", encoding="utf-8") as f:
            f.write("# 个人自查清单\n\n（同一类问题反复出错两次及以上后，会自动整理成动笔前检查项；连续三次自己避开后自动划掉。）\n")
        created_files.append("档案/自查清单.md")

    log_file = os.path.join(study_root, "档案", "学习记录.md")
    if not os.path.isfile(log_file):
        with open(log_file, "w", encoding="utf-8") as f:
            f.write(
                "# 学习记录\n\n"
                "| 日期 | 环节 | 学科 | 主题与内容 | 完成与结果 | 遗留问题或下一步 |\n"
                "| --- | --- | --- | --- | --- | --- |\n"
                "| %s | 建档 | 全部 | 初始化学习区（%s） | 已建立目录与档案 | 可开始预习、学课、练习或试卷诊断 |\n"
                % (today, ginfo["folder_grade"])
            )
        created_files.append("档案/学习记录.md")

    overview = os.path.join(study_root, "学习近况总览.md")
    if not os.path.isfile(overview):
        with open(overview, "w", encoding="utf-8") as f:
            f.write(
                "# 学习近况总览（最后更新：%s）\n\n"
                "- 基本情况：%s / %s\n"
                "- 最近完成：%s 已初始化学习区，准备好原件与档案目录\n"
                "- 已经攻克划掉的易错点：暂无\n"
                "- 待巩固的题：暂无\n"
                "- 当前动笔前提醒：刚开始积累记录，后续做完作业、练习或试卷会自动更新\n"
                % (today, ginfo["folder_grade"], "、".join(subjects), today)
            )
        created_files.append("学习近况总览.md")

    return created_files


def seed_builtin_outlines(study_root, ginfo, subjects, edition_hint=""):
    idx_path = os.path.join(OUTLINES_DIR, "index.json")
    if not os.path.isfile(idx_path):
        return [], []
    try:
        idx = json.load(open(idx_path, encoding="utf-8"))
    except Exception:
        return [], []
    dst_dir = os.path.join(study_root, "档案", "课本结构")
    os.makedirs(dst_dir, exist_ok=True)
    copied, skipped = [], []
    for item in idx.get("outlines") or []:
        if item.get("grade") != ginfo["grade"]:
            continue
        if ginfo["volume"] and ginfo["volume"] in ("上册", "下册") and item.get("volume") != ginfo["volume"]:
            continue
        if subjects and item.get("subject") not in subjects:
            continue
        if edition_hint and item.get("subject") not in ("语文", "道德与法治", "思想政治", "历史"):
            # Only skip built-in outline if caller explicitly requested a different edition for this subject
            ed_low = (item.get("edition") or "").lower()
            hint_low = edition_hint.lower()
            if not any(tok in ed_low for tok in ("人教", "pep")) and ("北师" in hint_low or "苏教" in hint_low or "浙教" in hint_low or "沪教" in hint_low or "译林" in hint_low or "外研" in hint_low):
                continue
            if ("人教" in ed_low or "pep" in ed_low) and any(k in hint_low for k in ("苏教", "苏科", "浙教", "北师", "沪教", "译林", "外研", "鲁教", "青岛", "冀教", "湘教")) and "人教" not in hint_low:
                continue
        src = os.path.join(OUTLINES_DIR, item["file"])
        dst = os.path.join(dst_dir, item["file"])
        if not os.path.isfile(src):
            continue
        if os.path.isfile(dst):
            skipped.append(item["file"])
        else:
            shutil.copy2(src, dst)
            copied.append(item["file"])
    return copied, skipped


def run_json_subprocess(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out_lines = [l for l in (p.stdout or "").splitlines() if l.strip()]
    parsed = None
    for line in reversed(out_lines):
        if line.startswith("{") and line.endswith("}"):
            try:
                parsed = json.loads(line)
                break
            except Exception:
                pass
    return {
        "returncode": p.returncode,
        "data": parsed,
        "stderr": (p.stderr or "").strip()[-800:],
    }


def write_global_config(study_root, force=False):
    os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
    existing = {}
    if os.path.isfile(CONFIG_PATH):
        try:
            existing = json.load(open(CONFIG_PATH, encoding="utf-8"))
        except Exception:
            existing = {}
    if existing.get("学习区") and not force:
        return False, existing.get("学习区")
    existing["学习区"] = study_root
    with open(CONFIG_PATH, "w", encoding="utf-8") as f:
        json.dump(existing, f, ensure_ascii=False, indent=2)
    return True, study_root


def main():
    ap = argparse.ArgumentParser(description="shiyuanskill 首启一键建区与按需下载初始化")
    ap.add_argument("--study", default="", help="学习区绝对路径（默认读取配置或 ~/Desktop/学习区）")
    ap.add_argument("--grade", required=True, help="当前年级（如 二年级上册 / 初二上册 / 高一 / 1-12）")
    ap.add_argument("--volume", default="", help="册次（如 上册 / 下册 / 必修 / 必修第一册 / 选择性必修）")
    ap.add_argument("--subjects", default="", help="学科列表，逗号分隔（如 语文,数学,英语,物理）")
    ap.add_argument("--region", default="", help="所在省或主要城市（如 江苏 / 杭州 / 山东 / 北京），自动匹配当地版本")
    ap.add_argument("--editions", default="", help="手动指定版本（如 人教版 或 数学:北师大版,英语:外研社版）")
    ap.add_argument("--system", default="", choices=["", "六三", "五四"], help="学制（默认按地区或六三学制）")
    ap.add_argument("--name", default="", help="学习者称呼（可选）")
    ap.add_argument("--write-config", action="store_true", help="将学习区路径写入 ~/.shiyuanskill/config.json")
    ap.add_argument("--force-config", action="store_true", help="强制覆盖已有 ~/.shiyuanskill/config.json 的学习区路径")
    ap.add_argument("--download-textbooks", action="store_true", help="按当前年级学科地区直接下载对应课本 PDF")
    ap.add_argument("--download-qbank", action="store_true", help="按当前学段学科直接下载对应开源 JSON 题库包")
    ap.add_argument("--download-lessons", action="store_true", help="按当前年级学科版本从预制内容仓拉取预习卡与新课讲义并渲染 HTML")
    ap.add_argument("--skip-download", action="store_true", help="只建区、复制内置大纲并列出待下载清单，不实际下载")
    ap.add_argument("--json", action="store_true", help="输出结构化 JSON 结果")
    args = ap.parse_args()

    # Resolve study root
    study_root = args.study
    if not study_root and os.path.isfile(CONFIG_PATH):
        try:
            study_root = json.load(open(CONFIG_PATH, encoding="utf-8")).get("学习区") or ""
        except Exception:
            study_root = ""
    if not study_root:
        study_root = "~/Desktop/学习区"
    study_root = os.path.abspath(os.path.expanduser(study_root))
    os.makedirs(study_root, exist_ok=True)

    ginfo = parse_grade_spec(args.grade, args.volume)
    subjects = parse_subjects(args.subjects, ginfo["stage"], ginfo["grade"])
    prov_name, prov_info, tb_script = load_regional_info(args.region)
    system = args.system or (prov_info.get("system") if prov_info else "六三") or "六三"
    if system == "五四" and ginfo["grade"] == 6:
        ginfo["stage"] = "初中"

    # Summarize recommended editions for learner profile
    rec_notes = []
    if args.editions:
        rec_notes.append("指定版本：%s" % args.editions)
    elif prov_name and prov_info:
        st_map = prov_info.get(ginfo["stage"]) or {}
        pairs = []
        for s in subjects:
            su_lookup = "生物学" if s == "生物" else ("思想政治" if (s == "政治" and ginfo["stage"] == "高中") else ("道德与法治" if s == "政治" else s))
            if su_lookup in ("语文", "道德与法治", "思想政治", "历史"):
                pairs.append("%s:统编版" % s)
            elif su_lookup in st_map and st_map[su_lookup]:
                pairs.append("%s:%s" % (s, st_map[su_lookup][0]))
        if pairs:
            rec_notes.append("%s推荐（%s）" % (prov_name, " / ".join(pairs)))
    edition_note = "；".join(rec_notes)

    created_dirs = init_directories(study_root, ginfo["folder_grade"], subjects)
    created_files = init_baseline_files(study_root, ginfo, subjects, prov_name, system, edition_note, args.name)
    outlines_copied, outlines_skipped = seed_builtin_outlines(
        study_root, ginfo, subjects, edition_hint=args.editions or edition_note
    )

    cfg_written, cfg_path_val = (False, "")
    if args.write_config or args.force_config:
        cfg_written, cfg_path_val = write_global_config(study_root, force=args.force_config)

    # Textbooks step
    tb_result = None
    if tb_script:
        tb_subjects = ",".join("生物学" if s == "生物" else s for s in subjects)
        tb_cmd = [
            sys.executable, tb_script,
            "--study", study_root,
            "--stage", ginfo["stage"],
            "--grade", str(ginfo["grade"]),
            "--subjects", tb_subjects,
            "--system", system,
            "--json",
        ]
        if ginfo["volume"]:
            tb_cmd.extend(["--volume", ginfo["volume"]])
        if args.region:
            tb_cmd.extend(["--region", args.region])
        if args.editions:
            tb_cmd.extend(["--edition", args.editions])
        if args.download_textbooks and not args.skip_download:
            tb_result = run_json_subprocess(tb_cmd)
        else:
            tb_cmd.extend(["--list", "--offline-list"])
            tb_result = run_json_subprocess(tb_cmd)

    # Question bank step
    qb_script = find_sibling_script("study-question-bank", "scripts/question_bank.py")
    qb_result = None
    if qb_script and args.download_qbank and not args.skip_download:
        qb_cmd = [
            sys.executable, qb_script,
            "--study", study_root,
            "--download",
            "--stage", ginfo["stage"],
            "--grade", str(ginfo["grade"]),
            "--subjects", ",".join(subjects),
            "--json",
        ]
        qb_result = run_json_subprocess(qb_cmd)

    # Lesson packs step (prebuilt preview cards + study guides, never overwrites or alters progress)
    lp_script = os.path.join(SKILL_DIR, "scripts", "fetch_lesson_pack.py")
    lp_result = None
    if os.path.isfile(lp_script) and (args.download_lessons or args.download_textbooks) and not args.skip_download:
        lp_cmd = [
            sys.executable, lp_script,
            "--study", study_root,
            "--grade", ginfo["folder_grade"],
            "--subjects", ",".join(subjects),
            "--json",
        ]
        if args.editions:
            lp_cmd.extend(["--edition", args.editions])
        lp_result = run_json_subprocess(lp_cmd)

    summary = {
        "ok": True,
        "study_root": study_root,
        "config_written": cfg_written,
        "config_study_root": cfg_path_val,
        "grade_info": ginfo,
        "region": prov_name,
        "region_note": (prov_info or {}).get("note", ""),
        "system": system,
        "subjects": subjects,
        "edition_note": edition_note,
        "created_dirs_count": len(created_dirs),
        "created_dirs": created_dirs,
        "created_files": created_files,
        "outlines_copied": outlines_copied,
        "outlines_skipped": outlines_skipped,
        "textbooks": tb_result,
        "question_bank": qb_result,
        "lesson_packs": lp_result,
    }

    if args.json:
        print(json.dumps(summary, ensure_ascii=False))
        return

    print("学习区初始化完成：%s" % study_root)
    print("学段年级：%s · %s（%s学制）| 学科：%s" % (ginfo["stage"], ginfo["folder_grade"], system, "、".join(subjects)))
    if prov_name:
        print("地区匹配：%s（%s）" % (prov_name, (prov_info or {}).get("note", "")))
    print("新建目录：%d 个 | 初始化基础档案：%s" % (len(created_dirs), "、".join(created_files) or "已有跳过"))
    if outlines_copied or outlines_skipped:
        print("内置已核对课本大纲：新复制 %d 份，已有跳过 %d 份" % (len(outlines_copied), len(outlines_skipped)))
    if tb_result and tb_result.get("data"):
        d = tb_result["data"]
        if d.get("list"):
            print("匹配课本清单（未下载，加 --download-textbooks 可一键下载）：共 %d 册" % d.get("count", 0))
            for b in d.get("books") or []:
                print("  - %s %s %s | %s" % (b.get("subject"), b.get("volume"), b.get("edition"), b.get("path")))
        else:
            print("课本下载结果：新下 %d，跳过 %d，失败 %d" % (d.get("ok_count", 0), d.get("skip_count", 0), d.get("fail_count", 0)))
    if qb_result and qb_result.get("data"):
        qd = qb_result["data"]
        print("题库下载结果：新下 %d 包，跳过 %d 包，失败 %d 包" % (
            len(qd.get("ok_files") or []), len(qd.get("skipped_files") or []), len(qd.get("failed") or [])
        ))


if __name__ == "__main__":
    main()
