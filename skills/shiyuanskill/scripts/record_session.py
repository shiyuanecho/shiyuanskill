#!/usr/bin/env python3
"""
record_session.py — shiyuanskill 统一学习记录落档与近况总览刷新脚本（零外部依赖）

功能：
1. 追加本次学习/诊断/练习/错题/背诵/作文记录到 `{学习区}/档案/学习记录.md`（带去重防重复写入）；
2. 若提供了得分与满分（`--score` / `--total`），同步追加一行到 `{学习区}/档案/测验记录.md`；
3. 读取 `{学习区}/档案/` 下各份档案，自动刷新学习区外层的 `{学习区}/学习近况总览.md`（纯大白话，无内部编号）；
4. 输出一段可直接附在回复末尾的人话回执（或 `--json`）。
"""

import argparse
import datetime
import json
import os
import re
import sys


def today_str():
    return datetime.date.today().strftime('%Y-%m-%d')


def resolve_study_root(explicit=''):
    if explicit:
        return os.path.abspath(os.path.expanduser(explicit))
    cfg_path = os.path.expanduser('~/.shiyuanskill/config.json')
    if os.path.isfile(cfg_path):
        try:
            with open(cfg_path, 'r', encoding='utf-8') as f:
                cfg = json.load(f)
            if isinstance(cfg, dict):
                if cfg.get('多档案模式') or cfg.get('多位学习者模式'):
                    cur = cfg.get('当前默认') or ''
                    mapping = cfg.get('学习者目录') or cfg.get('学生目录') or {}
                    if cur and cur in mapping:
                        return os.path.abspath(os.path.expanduser(mapping[cur]))
                root = cfg.get('学习区') or ''
                if root:
                    return os.path.abspath(os.path.expanduser(root))
        except Exception:
            pass
    return os.path.abspath(os.path.expanduser('~/Desktop/学习区'))


def read_text(path):
    if not os.path.isfile(path):
        return ''
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        return f.read()


def clean_cell(val):
    s = str(val or '').strip().replace('\r', ' ').replace('\n', ' ')
    s = re.sub(r'\s+', ' ', s)
    return s.replace('|', '｜')


def parse_md_table(raw):
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip().startswith('|')]
    if len(lines) < 2:
        return [], []
    headers = [c.strip() for c in lines[0].strip('|').split('|')]
    rows = []
    for ln in lines[2:]:
        cells = [c.strip() for c in ln.strip('|').split('|')]
        if len(cells) < len(headers):
            cells += [''] * (len(headers) - len(cells))
        row = {headers[i]: cells[i] for i in range(len(headers))}
        rows.append(row)
    return headers, rows


def append_session_log(study_root, date_s, stage, subject, topic, result, next_step):
    archive_dir = os.path.join(study_root, '档案')
    os.makedirs(archive_dir, exist_ok=True)
    log_path = os.path.join(archive_dir, '学习记录.md')
    header = (
        '# 学习记录\n\n'
        '| 日期 | 环节 | 学科 | 主题与内容 | 完成与结果 | 遗留问题或下一步 |\n'
        '| --- | --- | --- | --- | --- | --- |\n'
    )
    if not os.path.isfile(log_path) or not read_text(log_path).strip():
        with open(log_path, 'w', encoding='utf-8') as f:
            f.write(header)

    raw = read_text(log_path)
    row_cells = [
        clean_cell(date_s),
        clean_cell(stage),
        clean_cell(subject),
        clean_cell(topic),
        clean_cell(result),
        clean_cell(next_step or '按计划推进'),
    ]
    new_line = '| ' + ' | '.join(row_cells) + ' |'

    # 幂等去重：同日、同环节、同学科、同主题、同结果不重复写入
    existing_lines = [ln.strip() for ln in raw.splitlines()]
    if new_line in existing_lines:
        return log_path, False

    sep = '' if raw.endswith('\n') else '\n'
    with open(log_path, 'a', encoding='utf-8') as f:
        f.write(sep + new_line + '\n')
    return log_path, True


def append_score_record(study_root, date_s, subject, title, score, total, difficulty='保持', stretch='—', note=''):
    archive_dir = os.path.join(study_root, '档案')
    os.makedirs(archive_dir, exist_ok=True)
    score_path = os.path.join(archive_dir, '测验记录.md')
    header = (
        '# 测验记录\n\n'
        '| 日期 | 学科 | 测验名称 | 得分 | 满分 | 难度变化 | 拓展题 | 备注 |\n'
        '| --- | --- | --- | --- | --- | --- | --- | --- |\n'
    )
    if not os.path.isfile(score_path) or not read_text(score_path).strip():
        with open(score_path, 'w', encoding='utf-8') as f:
            f.write(header)

    raw = read_text(score_path)
    row_cells = [
        clean_cell(date_s),
        clean_cell(subject),
        clean_cell(title),
        clean_cell(score),
        clean_cell(total),
        clean_cell(difficulty or '保持'),
        clean_cell(stretch or '—'),
        clean_cell(note or ''),
    ]
    new_line = '| ' + ' | '.join(row_cells) + ' |'
    if new_line in [ln.strip() for ln in raw.splitlines()]:
        return score_path, False

    sep = '' if raw.endswith('\n') else '\n'
    with open(score_path, 'a', encoding='utf-8') as f:
        f.write(sep + new_line + '\n')
    return score_path, True


def strip_internal_terms(text):
    s = str(text or '')
    s = re.sub(r'\b(?:KN|PD|RC)-\d+\b', '', s)
    s = s.replace('（待辅导）', '').replace('（未到会变）', '').replace('档位', '掌握情况')
    s = re.sub(r'\s{2,}', ' ', s).strip(' ｜·，。')
    return s


def parse_basic_profile(study_root):
    for fn in ('学习者.md', '学生.md'):
        p = os.path.join(study_root, '档案', fn)
        raw = read_text(p)
        if not raw:
            continue
        info = {}
        for ln in raw.splitlines():
            m = re.match(r'^-\s*([^：:]+)[：:]\s*(.+)$', ln.strip())
            if m:
                info[m.group(1).strip()] = m.group(2).strip()
        if info:
            return info
    return {}


def parse_checklist_summary(study_root):
    raw = read_text(os.path.join(study_root, '档案', '自查清单.md'))
    active = []
    habits = []
    sec = ''
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith('## '):
            sec = s[3:].strip()
            continue
        if s.startswith('- '):
            item = re.sub(r'^\[[^\]]+\]\s*', '', s[2:].strip())
            item = re.sub(r'（来源[：:].*?）$', '', item).strip()
            item = strip_internal_terms(item)
            if not item:
                continue
            if '已养成习惯' in sec:
                habits.append(item)
            else:
                active.append(item)
    return active, habits


def parse_pending_mistakes(study_root):
    raw = read_text(os.path.join(study_root, '档案', '错难点台账.md'))
    if not raw:
        return [], 0
    blocks = re.split(r'(?m)^##\s+', raw)[1:]
    pending = []
    for blk in blocks:
        lines = blk.splitlines()
        kv = {}
        for ln in lines[1:]:
            m = re.match(r'^-\s*([^：:]+)[：:]\s*(.+)$', ln.strip())
            if m:
                kv[m.group(1).strip()] = m.group(2).strip()
        st = kv.get('状态', '')
        if '关闭' in st or '讲得出' in st:
            continue
        topic = strip_internal_terms(kv.get('知识点') or kv.get('题目') or lines[0].strip())
        stuck = strip_internal_terms(kv.get('卡点') or '')
        err = kv.get('错误类型', '').strip()
        desc = topic
        if stuck:
            desc += '（' + stuck + '）'
        elif err:
            desc += '（' + err + '）'
        if desc:
            pending.append(desc)

    archived_raw = read_text(os.path.join(study_root, '档案', '已掌握归档.md'))
    archived_cnt = len(re.findall(r'(?m)^##\s+', archived_raw)) if archived_raw else 0
    return pending, archived_cnt


def refresh_overview(study_root, date_s=None):
    date_s = date_s or today_str()
    profile = parse_basic_profile(study_root)
    _, log_rows = parse_md_table(read_text(os.path.join(study_root, '档案', '学习记录.md')))
    _, score_rows = parse_md_table(read_text(os.path.join(study_root, '档案', '测验记录.md')))
    active_ck, habits_ck = parse_checklist_summary(study_root)
    pending_err, archived_cnt = parse_pending_mistakes(study_root)

    grade = profile.get('年级', '').strip()
    scope = profile.get('学习范围', '').strip()
    basic_str = ' / '.join([x for x in (grade, scope) if x and '待确认' not in x]) or '按当前课本推进中'

    recent_items = []
    for r in reversed(log_rows[-5:]):
        parts = [r.get('日期', ''), r.get('环节', ''), r.get('学科', ''), r.get('主题与内容', '')]
        head = ' · '.join([x for x in parts if x])
        res = r.get('完成与结果', '')
        recent_items.append(head + ('：' + res if res else ''))

    score_line = ''
    if score_rows:
        last_sc = score_rows[-1]
        score_line = '%s %s %s：%s/%s' % (
            last_sc.get('日期', ''),
            last_sc.get('学科', ''),
            last_sc.get('测验名称', ''),
            last_sc.get('得分', ''),
            last_sc.get('满分', ''),
        )

    lines = [
        '# 学习近况总览（最后更新：%s）' % date_s,
        '',
        '- **基本情况**：%s' % basic_str,
    ]
    if recent_items:
        lines.append('- **最近完成**：')
        for item in recent_items[:4]:
            lines.append('  - %s' % strip_internal_terms(item))
    else:
        lines.append('- **最近完成**：暂无学习流水记录，完成任意一轮学习、练习或试卷诊断后会自动更新')

    if score_line:
        lines.append('- **最近一次测验 / 诊断得分**：%s（累计 %d 次记录）' % (score_line.strip(), len(score_rows)))

    if habits_ck or archived_cnt:
        parts = []
        if habits_ck:
            parts.append('已划掉 %d 条易错习惯（%s）' % (len(habits_ck), '；'.join(habits_ck[:3])))
        if archived_cnt:
            parts.append('已彻底攻克 %d 道历史错题' % archived_cnt)
        lines.append('- **已经攻克与进步**：' + '；'.join(parts))
    else:
        lines.append('- **已经攻克与进步**：继续积累中，连续 3 次避开同类错因或复测过关后会记在这里')

    if pending_err:
        lines.append('- **当前待巩固的重点（共 %d 项）**：%s' % (len(pending_err), '；'.join(pending_err[:3])))
    else:
        lines.append('- **当前待巩固的重点**：暂无待巩固错题')

    if active_ck:
        lines.append('- **动笔前提醒**：' + '；'.join(active_ck[:3]))
    else:
        lines.append('- **动笔前提醒**：暂无高频易错项，同一错因出现 2 次会自动生成提醒')

    overview_path = os.path.join(study_root, '学习近况总览.md')
    os.makedirs(study_root, exist_ok=True)
    with open(overview_path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines) + '\n')
    return overview_path


def main():
    parser = argparse.ArgumentParser(description='追加学习记录并自动刷新学习近况总览')
    parser.add_argument('--study', default='', help='学习区路径，默认读取 ~/.shiyuanskill/config.json')
    parser.add_argument('--date', default='', help='日期 YYYY-MM-DD，默认今天')
    parser.add_argument('--stage', default='', help='环节：预习/学习/练习/诊断/错题/背诵/作文/规划/复盘')
    parser.add_argument('--subject', default='', help='学科：数学/语文/英语/物理等')
    parser.add_argument('--topic', default='', help='本次主题或课时/试卷名')
    parser.add_argument('--result', default='', help='完成情况与结果简述')
    parser.add_argument('--next', dest='next_step', default='', help='遗留问题或下一步')
    parser.add_argument('--score', default='', help='可选：测验或试卷得分')
    parser.add_argument('--total', default='', help='可选：测验或试卷满分')
    parser.add_argument('--score-title', default='', help='可选：测验名称，默认同 --topic')
    parser.add_argument('--difficulty', default='保持', help='可选：难度变化（保持/提升/降低）')
    parser.add_argument('--stretch', default='—', help='可选：拓展题情况')
    parser.add_argument('--refresh-only', action='store_true', help='仅刷新学习近况总览.md，不追加新记录')
    parser.add_argument('--json', action='store_true', help='输出 JSON 格式')
    args = parser.parse_args()

    study_root = resolve_study_root(args.study)
    date_s = args.date.strip() or today_str()

    log_added = False
    log_path = os.path.join(study_root, '档案', '学习记录.md')
    score_added = False
    score_path = ''

    if not args.refresh_only:
        if not args.stage or not args.topic:
            parser.error('非 --refresh-only 模式必须提供 --stage 和 --topic')
        log_path, log_added = append_session_log(
            study_root, date_s, args.stage, args.subject, args.topic, args.result, args.next_step
        )
        if args.score and args.total:
            score_path, score_added = append_score_record(
                study_root,
                date_s,
                args.subject,
                args.score_title or args.topic,
                args.score,
                args.total,
                difficulty=args.difficulty,
                stretch=args.stretch,
                note=args.result,
            )

    overview_path = refresh_overview(study_root, date_s)

    receipt = ''
    if not args.refresh_only:
        parts = [args.stage + '「' + args.topic + '」']
        if args.result:
            parts.append(args.result)
        if args.next_step:
            parts.append('下一步：' + args.next_step)
        receipt = '已记入个人档案：' + '，'.join(parts) + '（可在学习工作台「个人档案」随时查看）。'

    out = {
        'ok': True,
        'studyRoot': study_root,
        'logPath': log_path,
        'logAdded': log_added,
        'scorePath': score_path,
        'scoreAdded': score_added,
        'overviewPath': overview_path,
        'receipt': receipt,
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(receipt or ('已刷新学习近况总览：' + overview_path))


if __name__ == '__main__':
    main()
