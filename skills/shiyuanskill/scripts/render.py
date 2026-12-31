#!/usr/bin/env python3
"""把学习区里的 Markdown 产出渲染成护眼白底、屏幕可互动、且支持一键导出 A4 PDF 的专属学习卡。

用法：
    # 生成屏幕可互动 HTML
    python3 render.py <input.md> [-o output.html] [--kind 课前预习卡]

    # 同时生成 HTML + A4 打印版 PDF
    python3 render.py <input.md> --kind 课前预习卡 --pdf

设计系统：
- 护眼纯白纸底，主色为苹果蓝（#0066cc），三个语义辅助色分工清晰：
  - 暖橙（#b45309）：步骤引导、例题徽章、思考与防崩提醒
  - 柔和红（#c63b3b）：易错反例、当时错法、停止做、高危避坑
  - 清雅绿（#1e7a52）：正确做法、开始做、可追回分、自评与打卡
- 统一原创抬头：左上角卡片类型小徽章 + 正中间大号课题 + 正下方居中一行浅灰小字
- 屏幕互动：所有 ☐ 小方块可点击打勾、手写横线与填空下划线可直接打字填写、进度自动本地保存；
  右上角带「打印 / 存为 PDF」与「清空重做」按钮（打印时自动隐藏）
"""

import argparse
import html
import pathlib
import platform
import re
import shutil
import subprocess
import sys

VALID_TONES = {"blue", "amber", "red", "green"}


def esc(s: str) -> str:
    return html.escape(s, quote=False)


def sanitize_svg(raw: str) -> str:
    s = re.sub(r"(?is)<script.*?>.*?</script>", "", raw)
    s = re.sub(r"(?i)\son[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*')", "", s)
    return s.strip()


def render_math_expr(expr: str) -> str:
    """零依赖、100% 离线可用的中小学数学公式 HTML 渲染器（分数、根号、上下标、常用符号）。"""
    s = expr.strip()

    def split_braced(text: str, pos: int) -> tuple[str, int]:
        if pos < len(text) and text[pos] == "{":
            depth = 0
            start = pos + 1
            i = pos
            while i < len(text):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        return text[start:i], i + 1
                i += 1
            return text[start:], len(text)
        if pos < len(text):
            return text[pos], pos + 1
        return "", pos

    def convert(t: str) -> str:
        # 1. \text{...} / \mathrm{...}
        out = []
        i = 0
        n = len(t)
        while i < n:
            if t.startswith(r"\frac", i):
                num, i2 = split_braced(t, i + 5)
                den, i3 = split_braced(t, i2)
                out.append(
                    f'<span class="m-frac"><span class="m-num">{convert(num)}</span>'
                    f'<span class="m-den">{convert(den)}</span></span>'
                )
                i = i3
            elif t.startswith(r"\sqrt", i):
                inner, i2 = split_braced(t, i + 5)
                out.append(f'<span class="m-sqrt"><span class="m-rad">√</span><span class="m-radbody">{convert(inner)}</span></span>')
                i = i2
            elif t.startswith(r"\text", i):
                inner, i2 = split_braced(t, i + 5)
                out.append(f'<span class="m-text">{esc(inner)}</span>')
                i = i2
            elif t.startswith(r"\mathbb", i):
                inner, i2 = split_braced(t, i + 7)
                bb_map = {"R": "ℝ", "Z": "ℤ", "N": "ℕ", "Q": "ℚ"}
                out.append(bb_map.get(inner.strip(), esc(inner)))
                i = i2
            elif t[i] in ("^", "_") and i + 1 < n:
                tag = "sup" if t[i] == "^" else "sub"
                inner, i2 = split_braced(t, i + 1)
                out.append(f"<{tag}>{convert(inner)}</{tag}>")
                i = i2
            else:
                # 收集普通字符直到下一个特殊结构
                j = i + 1
                while j < n and not (
                    t.startswith(r"\frac", j)
                    or t.startswith(r"\sqrt", j)
                    or t.startswith(r"\text", j)
                    or t.startswith(r"\mathbb", j)
                    or t[j] in ("^", "_")
                ):
                    j += 1
                seg = t[i:j]
                repls = [
                    (r"\implies", " ⇒ "),
                    (r"\Rightarrow", " ⇒ "),
                    (r"\rightarrow", " → "),
                    (r"\to", " → "),
                    (r"\times", " × "),
                    (r"\cdot", " · "),
                    (r"\div", " ÷ "),
                    (r"\pm", " ± "),
                    (r"\leq", " ≤ "),
                    (r"\le", " ≤ "),
                    (r"\geq", " ≥ "),
                    (r"\ge", " ≥ "),
                    (r"\neq", " ≠ "),
                    (r"\ne", " ≠ "),
                    (r"\approx", " ≈ "),
                    (r"\Delta", "Δ"),
                    (r"\pi", "π"),
                    (r"\infty", "∞"),
                    (r"\circ", "°"),
                    (r"\angle", "∠"),
                    (r"\perp", "⊥"),
                    (r"\parallel", "∥"),
                    (r"\because", "∵ "),
                    (r"\therefore", "∴ "),
                    (r"\,", " "),
                    (r"\;", " "),
                    (r"\quad", "  "),
                ]
                for k, v in repls:
                    seg = seg.replace(k, v)
                seg = esc(seg)
                seg = re.sub(r"\s{2,}", " ", seg)
                out.append(seg)
                i = j
        return "".join(out)

    return convert(s)


def inline(s: str) -> str:
    """行内元素解析：先保护代码和数学公式，再处理图片、粗体、填空线、行内可点勾选框、链接。"""
    tokens: list[str] = []

    def stash(html_chunk: str) -> str:
        idx = len(tokens)
        tokens.append(html_chunk)
        return f"\x00TOK{idx}\x00"

    s = re.sub(r"`([^`]+)`", lambda m: stash(f"<code>{esc(m.group(1))}</code>"), s)
    s = re.sub(
        r"\\\((.+?)\\\)",
        lambda m: stash(f'<span class="math-inline">{render_math_expr(m.group(1))}</span>'),
        s,
    )
    s = re.sub(
        r"(?<!\\)\$(?!\s|\$)([^$\n]+?)(?<!\s)\$",
        lambda m: stash(f'<span class="math-inline">{render_math_expr(m.group(1))}</span>'),
        s,
    )

    s = esc(s)
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r'<img src="\2" alt="\1" loading="lazy">', s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', s)
    s = re.sub(
        r"_{3,}",
        lambda m: (
            f'<span class="blank" contenteditable="true" spellcheck="false" '
            f'style="min-width:{min(max(len(m.group(0)) * 12, 56), 180)}px"></span>'
        ),
        s,
    )
    # 行内 ☐ 选项（如「☐ 确定会」「☐ 不确定」）转成可点击打勾控件
    s = re.sub(
        r"☐\s*([^\s☐☑　，。；、）)]+)",
        r'<span class="inline-cb" role="checkbox" aria-checked="false" tabindex="0">'
        r'<span class="icb-box">☐</span><span class="icb-txt">\1</span></span>',
        s,
    )

    for idx, chunk in enumerate(tokens):
        s = s.replace(f"\x00TOK{idx}\x00", chunk)
    return s


def parse_frontmatter(md: str) -> tuple[dict[str, str], str]:
    lines = md.split("\n")
    if len(lines) >= 3 and lines[0].strip() == "---":
        meta: dict[str, str] = {}
        end = -1
        for idx in range(1, min(len(lines), 30)):
            if lines[idx].strip() == "---":
                end = idx
                break
            m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", lines[idx].strip())
            if m:
                meta[m.group(1).strip().lower()] = m.group(2).strip()
        if end != -1:
            return meta, "\n".join(lines[end + 1:])

    # 容错：若文件开头漏写 ---，但连续出现已知元信息键（kind/meta/subtitle/footer-*），也正常解析
    known_keys = {"kind", "meta", "subtitle", "footer-left", "footer-right"}
    meta = {}
    idx = 0
    while idx < min(len(lines), 10):
        s = lines[idx].strip()
        if not s:
            break
        m = re.match(r"^([A-Za-z0-9_-]+)\s*:\s*(.*)$", s)
        if m and m.group(1).strip().lower() in known_keys:
            meta[m.group(1).strip().lower()] = m.group(2).strip()
            idx += 1
        else:
            break
    if meta:
        return meta, "\n".join(lines[idx:]).lstrip("\n")
    return {}, md


def parse_table(lines: list[str]) -> str:
    rows = [[c.strip() for c in ln.strip().strip("|").split("|")] for ln in lines]
    if len(rows) >= 2 and all(re.fullmatch(r":?-{2,}:?", c) for c in rows[1]):
        head, body = rows[0], rows[2:]
    else:
        head, body = None, rows

    check_cols: set[int] = set()
    compact_cols: set[int] = set()
    short_heads = ("题号", "分值", "满分", "得分", "失分", "扣分", "得分率", "题数", "对错", "状态", "分钟", "日期", "选项", "数值", "档位", "结果")
    ncols = max((len(r) for r in ([head] if head else []) + body), default=0)
    if head:
        for ci, h in enumerate(head):
            if any(k in h for k in ("完成", "打卡", "是否", "勾选")):
                check_cols.add(ci)
            if any(k in h for k in short_heads):
                compact_cols.add(ci)
    for ci in range(ncols):
        if ci in compact_cols or ci in check_cols:
            continue
        col_vals = [r[ci] for r in body if ci < len(r) and r[ci].strip()]
        if col_vals and all(len(re.sub(r"[`*_\[\]]", "", v)) <= 8 for v in col_vals):
            compact_cols.add(ci)

    out = ['<div class="tw"><table>']
    if head:
        ths = []
        for ci, c in enumerate(head):
            cls = ' class="col-c"' if (ci in compact_cols or ci in check_cols) else ' class="col-l"'
            ths.append(f"<th{cls}>{inline(c)}</th>")
        out.append("<thead><tr>" + "".join(ths) + "</tr></thead>")
    out.append("<tbody>")
    for r in body:
        has_empty = any(c == "" for c in r[1:]) if len(r) > 1 else False
        cls = ' class="write-row"' if has_empty else ""
        cells = []
        for ci, c in enumerate(r):
            c_cls = ' class="col-c"' if (ci in compact_cols or ci in check_cols) else ' class="col-l"'
            if c:
                cells.append(f"<td{c_cls}>{inline(c)}</td>")
            elif ci in check_cols:
                cells.append('<td class="check-cell col-c" role="checkbox" aria-checked="false" tabindex="0">☐</td>')
            else:
                cells.append(f'<td class="edit-cell{(" col-c" if ci in compact_cols else " col-l")}" contenteditable="true" spellcheck="false"></td>')
        out.append(f"<tr{cls}>{''.join(cells)}</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def render_qcard(buf: list[str], arg: str) -> str:
    """逐题深度拆解卡：把长解法与多问从窄表格解放成高可读性卡片。
    语法：:::qcard 题号｜扣分/分值｜错因标签｜知识点
    正文每行 `- 标签：内容`，缩进子行或紧跟的 `（1）` 子步自动换行对齐展示。
    """
    sep = "｜" if "｜" in arg else ("|" if "|" in arg else "")
    parts = [p.strip() for p in arg.split(sep)] if sep else ([arg.strip()] if arg.strip() else [])
    q_num = parts[0] if len(parts) >= 1 else "错题拆解"
    q_score = parts[1] if len(parts) >= 2 else ""
    q_tag = parts[2] if len(parts) >= 3 else ""
    q_topic = parts[3] if len(parts) >= 4 else ""

    rows: list[tuple[str, list[str]]] = []
    for raw in buf:
        stripped = raw.strip()
        if not stripped:
            continue
        is_sub = raw.startswith("  ") or raw.startswith("\t")
        if not is_sub and re.match(r"^[-*]\s+", stripped):
            item = re.sub(r"^[-*]\s+", "", stripped)
            m = re.match(r"^([^：:]{1,10})[：:]\s*(.*)$", item)
            if m:
                rows.append((m.group(1).strip(), [m.group(2).strip()] if m.group(2).strip() else []))
            else:
                rows.append(("", [item]))
        else:
            sub_txt = re.sub(r"^[-*]\s+", "", stripped)
            if rows:
                rows[-1][1].append(sub_txt)
            else:
                rows.append(("", [sub_txt]))

    head_bits = [f'<span class="qc-num">{inline(q_num)}</span>']
    if q_score:
        head_bits.append(f'<span class="qc-score">{inline(q_score)}</span>')
    if q_tag:
        head_bits.append(f'<span class="qc-tag">{inline(q_tag)}</span>')
    if q_topic:
        head_bits.append(f'<span class="qc-topic">{inline(q_topic)}</span>')

    body_html = []
    for k, vals in rows:
        lines_html = "".join(f'<div class="qc-line">{inline(v)}</div>' for v in vals if v)
        if k:
            body_html.append(f'<div class="qc-row"><div class="qc-k">{esc(k)}</div><div class="qc-v">{lines_html}</div></div>')
        else:
            body_html.append(f'<div class="qc-row qc-row-plain"><div class="qc-v">{lines_html}</div></div>')

    return (
        '<div class="qcard">'
        f'<div class="qc-head">{"".join(head_bits)}</div>'
        f'<div class="qc-body">{"".join(body_html)}</div>'
        '</div>'
    )


def render_steps(buf: list[str]) -> str:
    items = []
    for raw in buf:
        s = re.sub(r"^[-*]\s+", "", raw.strip())
        if not s:
            continue
        sep = "｜" if "｜" in s else ("|" if "|" in s else "")
        if sep:
            k, v = [p.strip() for p in s.split(sep, 1)]
        else:
            k, v = "", s
        items.append(
            f'<div class="step-item">'
            f'{f"<div class=step-k>{inline(k)}</div>" if k else ""}'
            f'<div class="step-v">{inline(v)}</div></div>'
        )
    cols = max(1, min(len(items), 4))
    return f'<div class="steps" style="--cols:{cols}">{"".join(items)}</div>'


def render_def(buf: list[str]) -> str:
    body_lines = []
    tags: list[str] = []
    for raw in buf:
        s = raw.strip()
        if not s:
            continue
        m = re.match(r"^(?:tags|关键词)\s*[:：]\s*(.+)$", s, re.I)
        if m:
            tags.extend([t.strip() for t in re.split(r"[,，、|｜]", m.group(1)) if t.strip()])
        else:
            body_lines.append(f"<p>{inline(s)}</p>")
    tags_html = ""
    if tags:
        tags_html = '<div class="def-tags">' + "".join(f"<span>{inline(t)}</span>" for t in tags) + "</div>"
    return f'<div class="def-box">{"".join(body_lines)}{tags_html}</div>'


def render_example(buf: list[str]) -> str:
    top_lines: list[str] = []
    note_lines: list[str] = []
    in_note = False
    for raw in buf:
        if re.fullmatch(r"[-*_]{3,}", raw.strip()):
            in_note = True
            continue
        (note_lines if in_note else top_lines).append(raw.strip())

    main_html = []
    sol_lines = []
    q_line = ""
    badge = "例"
    for ln in top_lines:
        if not ln:
            continue
        if not q_line:
            m_b = re.match(r"^(?:\*\*)?(例|题|练|补全)(?:\*\*)?\s*[:：]?\s*(.*)$", ln)
            if m_b:
                badge = m_b.group(1)
                q_line = m_b.group(2).strip()
            else:
                q_line = ln
        else:
            sol_lines.append(ln)
    if q_line:
        b_cls = "ex-badge fade" if badge == "补全" else "ex-badge"
        main_html.append(f'<div class="ex-q"><span class="{b_cls}">{esc(badge)}</span><span>{inline(q_line)}</span></div>')
    if sol_lines:
        main_html.append('<div class="ex-sol">' + "".join(f"<p>{inline(x)}</p>" for x in sol_lines) + "</div>")

    notes = [x for x in note_lines if x]
    note_html = '<div class="ex-note">' + "".join(f"<p>{inline(x)}</p>" for x in notes) + "</div>" if notes else ""
    return f'<div class="ex-box">{"".join(main_html)}{note_html}</div>'


def _parse_block_cards(buf: list[str]) -> list[tuple[str, list[str]]]:
    """同时支持两种写法：① 多行 `### 标题` + 正文块；② 单行 `- **标题**：内容` / `标题｜内容`。"""
    has_h3 = any(re.match(r"^#{2,4}\s+", ln.strip()) for ln in buf)
    if has_h3:
        groups: list[tuple[str, list[str]]] = []
        cur_title = ""
        cur_lines: list[str] = []
        for raw in buf:
            s = raw.strip()
            if not s:
                continue
            mh = re.match(r"^#{2,4}\s+(.+)$", s)
            if mh:
                if cur_title or cur_lines:
                    groups.append((cur_title, cur_lines))
                cur_title = mh.group(1).strip()
                cur_lines = []
            else:
                cur_lines.append(s)
        if cur_title or cur_lines:
            groups.append((cur_title, cur_lines))
        return groups

    groups = []
    for raw in buf:
        s = re.sub(r"^[-*]\s+", "", raw.strip())
        if not s:
            continue
        m = re.match(r"^\*\*([^*]+)\*\*\s*[:：]?\s*(.*)$", s)
        if m:
            title, desc = m.group(1).strip(), m.group(2).strip()
        elif "｜" in s:
            title, desc = [p.strip() for p in s.split("｜", 1)]
        elif "：" in s:
            title, desc = [p.strip() for p in s.split("：", 1)]
        else:
            title, desc = "", s
        groups.append((title, [desc] if desc else []))
    return groups


def _render_cell_lines(lines: list[str]) -> str:
    if not lines:
        return ""
    stripped = [re.sub(r"^[-*]\s+", "", ln) for ln in lines]
    if all(re.match(r"^[-*]\s+", ln) for ln in lines):
        items = "".join(f"<li>{inline(x)}</li>" for x in stripped)
        return f'<ul class="cell-list">{items}</ul>'
    return "".join(f"<p>{inline(x)}</p>" for x in stripped)


def render_grid(buf: list[str], tone: str = "blue") -> str:
    tone = tone if tone in VALID_TONES else "blue"
    cards = []
    for title, lines in _parse_block_cards(buf):
        body_html = _render_cell_lines(lines)
        cards.append(
            f'<div class="grid-card tone-{tone}">'
            f'{f"<h4>{inline(title)}</h4>" if title else ""}'
            f"{body_html}"
            "</div>"
        )
    return f'<div class="grid-2">{"".join(cards)}</div>'


def render_frayer(buf: list[str]) -> str:
    default_tones = ["blue", "green", "blue", "amber"]
    cards = []
    for idx, (raw_title, lines) in enumerate(_parse_block_cards(buf)):
        tone = default_tones[idx % 4]
        title = raw_title
        mt = re.match(r"^\[(blue|green|amber|red)\]\s*(.*)$", title, re.I)
        if mt:
            tone = mt.group(1).lower()
            title = mt.group(2).strip()
        if not title:
            title = f"要点 {idx + 1}"
        body_html = _render_cell_lines(lines)
        cards.append(
            f'<div class="frayer-cell tone-{tone}">'
            f'<div class="frayer-tag">{inline(title)}</div>'
            f'<div class="frayer-body">{body_html}</div>'
            "</div>"
        )
    return f'<div class="frayer">{"".join(cards)}</div>'


def render_compare(buf: list[str]) -> str:
    default_tones = ["red", "green"]
    cols = []
    idx = 0
    for raw in buf:
        s = re.sub(r"^[-*]\s+", "", raw.strip())
        if not s:
            continue
        tone = default_tones[idx % 2]
        mt = re.match(r"^\[(blue|green|amber|red)\]\s*(.*)$", s, re.I)
        if mt:
            tone = mt.group(1).lower()
            s = mt.group(2).strip()
        if "｜" in s:
            title, desc = [p.strip() for p in s.split("｜", 1)]
        elif "：" in s:
            title, desc = [p.strip() for p in s.split("：", 1)]
        else:
            title, desc = "", s
        cols.append(
            f'<div class="cmp-col tone-{tone}">'
            f'{f"<div class=cmp-title>{inline(title)}</div>" if title else ""}'
            f'<div class="cmp-body">{inline(desc)}</div>'
            "</div>"
        )
        idx += 1
    return f'<div class="cmp-grid">{"".join(cols)}</div>'


def render_kpi(buf: list[str]) -> str:
    items = []
    for raw in buf:
        s = re.sub(r"^[-*]\s+", "", raw.strip())
        if not s:
            continue
        parts = [p.strip() for p in re.split(r"[｜|]", s)]
        val = parts[0] if len(parts) > 0 else ""
        label = parts[1] if len(parts) > 1 else ""
        tone = parts[2].lower() if len(parts) > 2 and parts[2].lower() in VALID_TONES else "blue"
        items.append(
            f'<div class="kpi-card tone-{tone}">'
            f'<div class="kpi-val">{inline(val)}</div>'
            f'<div class="kpi-label">{inline(label)}</div>'
            "</div>"
        )
    cols = max(1, min(len(items), 4))
    return f'<div class="kpi-row" style="--cols:{cols}">{"".join(items)}</div>'


def extract_en_speak_text(ans: str, prompt: str) -> str:
    """从听写/默写行中提取适合美音 TTS 朗读的纯英文词句（去掉音标和中文注释）。"""
    for cand in (ans, prompt):
        if not cand or not re.search(r"[A-Za-z]{2,}", cand):
            continue
        cleaned = re.sub(r"/[^/]{1,40}/", " ", cand)
        cleaned = re.sub(r"\[[^\]]{1,40}\]", " ", cleaned)
        cleaned = re.sub(r"（[^）]*）|\([^)]*\)", " ", cleaned)
        # 取连续英文词组（含常见撇号、连字符、空格和句末标点）
        segs = re.findall(r"[A-Za-z][A-Za-z'\-.,?!\s]*[A-Za-z.?!]|[A-Za-z]{2,}", cleaned)
        joined = " ".join(s.strip() for s in segs if s.strip())
        joined = re.sub(r"\s+", " ", joined).strip()
        if len(joined) >= 2:
            return joined
    return ""


def render_fold(buf: list[str]) -> str:
    rows = []
    has_en_tts = False
    for i, raw in enumerate(buf, 1):
        s = re.sub(r"^[-*]\s+", "", raw.strip())
        if not s:
            continue
        parts = [p.strip() for p in re.split(r"[｜|]", s)]
        prompt = parts[0] if len(parts) > 0 else ""
        ans = parts[1] if len(parts) > 1 else ""
        tip = parts[2] if len(parts) > 2 else ""
        tip_html = f'<div class="fold-tip">{inline(tip)}</div>' if tip else ""
        en_text = extract_en_speak_text(ans, prompt)
        tts_html = ""
        if en_text:
            has_en_tts = True
            safe_attr = html.escape(en_text, quote=True)
            tts_html = (
                f' <button type="button" class="tts-btn" data-speak="{safe_attr}" '
                'onclick="speakUS(this.dataset.speak, this)" title="点击听标准美音发音">美音</button>'
            )
        rows.append(
            "<tr>"
            f'<td class="fold-num">{i}</td>'
            f'<td class="fold-prompt">{inline(prompt)}{tts_html}</td>'
            '<td class="fold-write edit-cell" contenteditable="true" spellcheck="false"></td>'
            f'<td class="fold-ans"><div class="fold-word">{inline(ans)}</div>{tip_html}'
            '<div class="leitner">'
            '<span class="inline-cb" role="checkbox" aria-checked="false" tabindex="0"><span class="icb-box">☐</span><span class="icb-txt">明天</span></span>'
            '<span class="inline-cb" role="checkbox" aria-checked="false" tabindex="0"><span class="icb-box">☐</span><span class="icb-txt">3天</span></span>'
            '<span class="inline-cb" role="checkbox" aria-checked="false" tabindex="0"><span class="icb-box">☐</span><span class="icb-txt">记牢了</span></span>'
            "</div></td>"
            "</tr>"
        )
    auto_dict_btn = (
        '<button type="button" class="fold-toggle tts-ctrl" onclick="toggleAutoDictate(this)">连续听写</button>'
        if has_en_tts
        else ""
    )
    return (
        '<div class="fold-wrap">'
        '<div class="fold-hint">打印用法：沿右侧虚线向后折遮住答案，在中间空白栏手写默写。屏幕用法：点「遮住/显示答案列」按钮，直接点中间格子打字默写；英文词句可点「美音」免费听标准美式发音。'
        f'{auto_dict_btn}'
        '<button type="button" class="fold-toggle" onclick="toggleFoldAns(this)">先遮住答案列</button></div>'
        '<table class="fold-table"><thead><tr>'
        '<th class="fold-num">#</th><th>线索提示</th><th>遮盖默写区（可手写/打字）</th>'
        '<th class="fold-ans-th">✂ 沿虚线向后折 · 核对与进度</th>'
        "</tr></thead><tbody>"
        + "".join(rows)
        + "</tbody></table></div>"
    )


def render_callout(buf: list[str], tone: str, title: str) -> str:
    tone = tone if tone in VALID_TONES else "blue"
    inner_html, _ = render_blocks(buf)
    t_html = f'<div class="callout-title">{inline(title)}</div>' if title else ""
    return f'<div class="callout tone-{tone}">{t_html}<div class="callout-body">{inner_html}</div></div>'


def render_lines(count: int) -> str:
    count = max(1, min(count, 12))
    return (
        '<div class="write-lines">'
        + "".join('<div class="wline" contenteditable="true" spellcheck="false"></div>' for _ in range(count))
        + "</div>"
    )


def render_blocks(lines: list[str]) -> tuple[str, bool]:
    n = len(lines)
    i = 0
    out: list[str] = []
    has_math = False

    def put(chunk: str):
        nonlocal has_math
        if "math-inline" in chunk or "math-block" in chunk:
            has_math = True
        out.append(chunk)

    while i < n:
        s = lines[i].strip()
        if not s:
            i += 1
            continue

        if s.startswith(":::"):
            header = s[3:].strip()
            parts = header.split(None, 1)
            kind = parts[0].lower() if parts else ""
            arg = parts[1].strip() if len(parts) > 1 else ""

            if kind == "pagebreak":
                put('<div class="page-break"><span>翻面 · 第 2 页</span></div>')
                i += 1
                continue
            if kind == "lines":
                cnt = int(arg) if arg.isdigit() else 3
                put(render_lines(cnt))
                i += 1
                continue

            i += 1
            buf = []
            while i < n and lines[i].strip() != ":::":
                buf.append(lines[i])
                i += 1
            if i < n and lines[i].strip() == ":::":
                i += 1

            if kind == "steps":
                put(render_steps(buf))
            elif kind == "def":
                put(render_def(buf))
            elif kind == "example":
                put(render_example(buf))
            elif kind == "grid":
                put(render_grid(buf, arg.lower() if arg else "blue"))
            elif kind == "frayer":
                put(render_frayer(buf))
            elif kind == "compare":
                put(render_compare(buf))
            elif kind == "kpi":
                put(render_kpi(buf))
            elif kind == "fold":
                put(render_fold(buf))
            elif kind == "qcard":
                put(render_qcard(buf, arg))
            elif kind == "callout":
                cparts = arg.split(None, 1)
                if cparts and cparts[0].lower() in VALID_TONES:
                    ctone = cparts[0].lower()
                    ctitle = cparts[1].strip() if len(cparts) > 1 else ""
                else:
                    ctone, ctitle = "blue", arg
                put(render_callout(buf, ctone, ctitle))
            elif kind == "answer":
                inner_html, inner_math = render_blocks(buf)
                if inner_math:
                    has_math = True
                label = arg or "做完再翻开核对答案"
                put(
                    f'<details class="ans-box"><summary>{inline(label)}</summary>'
                    f'<div class="ans-body">{inner_html}</div></details>'
                )
            else:
                inner_html, inner_math = render_blocks(buf)
                if inner_math:
                    has_math = True
                put(f'<div class="plain-box">{inner_html}</div>')
            continue

        if s.startswith("$$") or s.startswith("\\["):
            delim_end = "$$" if s.startswith("$$") else "\\]"
            delim_start = "$$" if s.startswith("$$") else "\\["
            if s.endswith(delim_end) and len(s) > len(delim_start) + len(delim_end):
                expr = s[len(delim_start):-len(delim_end)].strip()
                i += 1
            else:
                buf = [s[len(delim_start):]]
                i += 1
                while i < n and not lines[i].strip().endswith(delim_end):
                    buf.append(lines[i])
                    i += 1
                if i < n:
                    tail = lines[i].strip()[:-len(delim_end)]
                    if tail:
                        buf.append(tail)
                    i += 1
                expr = "\n".join(buf).strip()
            put(f'<div class="math-block">{render_math_expr(expr)}</div>')
            continue

        if s.startswith("```"):
            lang = s[3:].strip().lower()
            i += 1
            buf = []
            while i < n and not lines[i].strip().startswith("```"):
                buf.append(lines[i])
                i += 1
            i += 1
            raw_code = "\n".join(buf)
            if lang == "svg" and "<svg" in raw_code.lower():
                put(f'<figure class="svg-wrap">{sanitize_svg(raw_code)}</figure>')
            else:
                put("<pre><code>" + esc(raw_code) + "</code></pre>")
            continue

        m = re.match(r"^(#{2,4})\s+(.*)$", s)
        if m:
            lvl, txt = len(m.group(1)), m.group(2).strip()
            if lvl == 2:
                nm = re.match(r"^(\d{2})\s+(.*)$", txt)
                if nm:
                    put(f'<h2 class="sec-num"><span class="num">{esc(nm.group(1))}</span><span>{inline(nm.group(2))}</span></h2>')
                else:
                    put(f'<h2 class="sec-plain">{inline(txt)}</h2>')
            else:
                put(f"<h{lvl}>{inline(txt)}</h{lvl}>")
            i += 1
            continue

        if re.fullmatch(r"[-*_]{3,}", s):
            put("<hr>")
            i += 1
            continue

        if s.startswith("|") and i + 1 < n and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
            buf = []
            while i < n and lines[i].strip().startswith("|"):
                buf.append(lines[i])
                i += 1
            put(parse_table(buf))
            continue

        if s.startswith(">"):
            buf = []
            while i < n and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            put("<blockquote>" + "".join(f"<p>{inline(x)}</p>" for x in buf if x) + "</blockquote>")
            continue

        if re.match(r"^[-*]\s+\[[ xX]\]\s+", s):
            items = []
            while i < n and re.match(r"^[-*]\s+\[[ xX]\]\s+", lines[i].strip()):
                m_cb = re.match(r"^[-*]\s+\[([ xX])\]\s+(.*)$", lines[i].strip())
                checked = m_cb.group(1).lower() == "x"
                box = "☑" if checked else "☐"
                cls = "cb-item is-checked" if checked else "cb-item"
                ac = "true" if checked else "false"
                items.append(
                    f'<div class="{cls}" role="checkbox" aria-checked="{ac}" tabindex="0">'
                    f'<span class="cb-box">{box}</span><span class="cb-txt">{inline(m_cb.group(2))}</span></div>'
                )
                i += 1
            put(f'<div class="cb-grid">{"".join(items)}</div>')
            continue

        if re.match(r"^\d+\.\s+", s):
            buf = []
            while i < n and re.match(r"^\d+\.\s+", lines[i].strip()):
                buf.append(re.sub(r"^\d+\.\s+", "", lines[i].strip()))
                i += 1
            put("<ol>" + "".join(f"<li>{inline(x)}</li>" for x in buf) + "</ol>")
            continue

        if re.match(r"^[-*]\s+", s):
            buf = []
            while i < n and re.match(r"^[-*]\s+", lines[i].strip()):
                buf.append(re.sub(r"^[-*]\s+", "", lines[i].strip()))
                i += 1
            put("<ul>" + "".join(f"<li>{inline(x)}</li>" for x in buf) + "</ul>")
            continue

        buf = []
        while i < n and lines[i].strip() and not re.match(
            r"^(#{2,4}\s|\||>|```|:::|\$\$|\\\[|[-*]\s|\d+\.\s|[-*_]{3,}$)", lines[i].strip()
        ):
            buf.append(lines[i].strip())
            i += 1
        put(f"<p>{inline(''.join(buf))}</p>")

    return "\n".join(out), has_math


def render(md: str, kind: str = "") -> str:
    meta, body_md = parse_frontmatter(md)
    lines = body_md.split("\n")

    title = kind or "学习卡"
    rest_lines = []
    found_h1 = False
    for ln in lines:
        m = re.match(r"^#\s+(.*)$", ln.strip())
        if m and not found_h1:
            title = m.group(1).strip()
            found_h1 = True
        else:
            rest_lines.append(ln)

    body_html, has_math = render_blocks(rest_lines)

    card_kind = meta.get("kind") or kind or ""
    sub_parts = []
    if meta.get("meta"):
        sub_parts.append(meta["meta"])
    if meta.get("subtitle"):
        sub_parts.append(meta["subtitle"])
    subtitle = " · ".join(sub_parts)

    badge_html = f'<span class="kind-pill">{esc(card_kind)}</span>' if card_kind else '<span></span>'
    sub_html = f'<div class="subtitle">{inline(subtitle)}</div>' if subtitle else ""

    fl = meta.get("footer-left", "")
    fr = meta.get("footer-right", "")
    footer_html = f'<footer class="doc-footer"><span>{esc(fl)}</span><span>{esc(fr)}</span></footer>' if (fl or fr) else ""

    return TEMPLATE.format(
        title=esc(title),
        badge=badge_html,
        subtitle=sub_html,
        body=body_html,
        footer=footer_html,
        math_assets="",
    )


def find_system_chrome() -> str:
    candidates = []
    sysname = platform.system()
    if sysname == "Darwin":
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    elif sysname == "Windows":
        candidates = [
            r"C:\Program Files\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
            r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        ]
    for p in candidates:
        if pathlib.Path(p).exists():
            return p
    for name in ("google-chrome", "chromium", "chromium-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def export_pdf(html_path: pathlib.Path, pdf_path: pathlib.Path) -> bool:
    """将 HTML 导出为保留背景色与双面分页的 A4 正式打印 PDF。
    自动探测：Playwright → 本机 Chrome/Edge Headless。失败时不崩流程，提示用页面按钮打印。
    """
    url = html_path.resolve().as_uri() + "?print=1"

    # 1. 优先尝试 Playwright（对 KaTeX、A4 分页和背景色支持最精准）
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser = None
            for launch_kw in (
                {"headless": True},
                {"headless": True, "channel": "chrome"},
                {"headless": True, "channel": "msedge"},
            ):
                try:
                    browser = p.chromium.launch(**launch_kw)
                    break
                except Exception:
                    continue
            if browser is not None:
                page = browser.new_page()
                try:
                    page.goto(url, wait_until="networkidle", timeout=8000)
                except Exception:
                    page.goto(url, wait_until="load", timeout=8000)
                page.evaluate(
                    "document.querySelectorAll('details.ans-box').forEach(d => d.open = true);"
                )
                page.pdf(
                    path=str(pdf_path),
                    format="A4",
                    print_background=True,
                    prefer_css_page_size=True,
                )
                browser.close()
                return True
    except Exception:
        pass

    # 2. 回退到本机 Chrome / Edge 命令行无头打印（零 Python 依赖）
    chrome = find_system_chrome()
    if chrome:
        for flag in ("--headless=new", "--headless"):
            cmd = [
                chrome,
                flag,
                "--disable-gpu",
                "--no-pdf-header-footer",
                "--virtual-time-budget=3000",
                f"--print-to-pdf={pdf_path.resolve()}",
                url,
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1000:
                return True

    print(
        "[提示] 当前环境未检测到可用于自动导出的 Chromium/Chrome，已保留互动 HTML；"
        "用浏览器打开后点右上角「打印 / 存为 PDF」即可直接保存 A4 PDF。",
        file=sys.stderr,
    )
    return False


KATEX_ASSETS = """
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.css" crossorigin="anonymous">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/katex.min.js" crossorigin="anonymous"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.11/dist/contrib/auto-render.min.js" crossorigin="anonymous"
  onload="renderMathInElement(document.body, {delimiters: [{left: '\\\\[', right: '\\\\]', display: true}, {left: '\\\\(', right: '\\\\)', display: false}], throwOnError: false});"></script>
"""


TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{title}</title>{math_assets}
<style>
:root {{
  color-scheme: light;
  --bg: #ffffff;
  --surface: #f5f6f8;
  --text: #1d1d1f;
  --muted: #6e6e73;
  --line: #e4e6eb;
  --line-strong: #c9ced6;

  --blue: #0066cc;
  --blue-soft: #eef5fc;
  --blue-border: #c4def7;

  --amber: #b45309;
  --amber-soft: #fff8ed;
  --amber-border: #f3d6a4;

  --red: #c63b3b;
  --red-soft: #fef3f2;
  --red-border: #f5c6c4;

  --green: #1e7a52;
  --green-soft: #eef8f3;
  --green-border: #bde2d0;
}}
* {{ box-sizing: border-box; }}
html {{ -webkit-text-size-adjust: 100%; background: #f2f3f6; }}
body {{
  margin: 0;
  color: var(--text);
  font: 15px/1.68 -apple-system, BlinkMacSystemFont, "PingFang SC",
        "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  -webkit-font-smoothing: antialiased;
}}
main {{
  max-width: 794px;
  margin: 22px auto;
  background: var(--bg);
  padding: 28px 44px 44px;
  border-radius: 12px;
  box-shadow: 0 2px 18px rgba(0, 0, 0, .055);
}}

.tone-blue {{ --c: var(--blue); --c-soft: var(--blue-soft); --c-border: var(--blue-border); }}
.tone-amber {{ --c: var(--amber); --c-soft: var(--amber-soft); --c-border: var(--amber-border); }}
.tone-red {{ --c: var(--red); --c-soft: var(--red-soft); --c-border: var(--red-border); }}
.tone-green {{ --c: var(--green); --c-soft: var(--green-soft); --c-border: var(--green-border); }}

/* 原创居中抬头 + 右上角极轻操作按钮（打印时自动隐藏） */
.doc-head {{
  padding-bottom: 18px;
  margin-bottom: 20px;
  border-bottom: 1.5px solid var(--line);
}}
.head-bar {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}}
.kind-pill {{
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: .04em;
  color: var(--blue);
  background: var(--blue-soft);
  border: 1px solid var(--blue-border);
  border-radius: 100px;
  padding: 3px 12px;
}}
.kind-pill::before {{
  content: "";
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--blue);
}}
.tool-bar {{
  display: flex;
  align-items: center;
  gap: 8px;
}}
.tool-btn {{
  appearance: none;
  border: 1px solid var(--line-strong);
  background: #ffffff;
  color: var(--muted);
  font-size: 12px;
  font-weight: 500;
  padding: 4px 10px;
  border-radius: 6px;
  cursor: pointer;
  transition: all .15s ease;
}}
.tool-btn:hover {{ border-color: var(--blue); color: var(--blue); background: var(--blue-soft); }}
.tool-btn.primary {{ border-color: var(--blue-border); background: var(--blue-soft); color: var(--blue); font-weight: 600; }}
.tool-btn.primary:hover {{ background: var(--blue); color: #ffffff; }}
.tool-btn.copied {{ border-color: var(--green-border); background: var(--green-soft); color: var(--green); font-weight: 600; }}

.head-center {{ text-align: center; }}
h1 {{
  font-size: 29px;
  font-weight: 700;
  line-height: 1.25;
  letter-spacing: -.018em;
  margin: 0 0 7px;
  color: #111418;
}}
.subtitle {{ font-size: 13.5px; color: var(--muted); line-height: 1.5; }}

.steps {{
  display: grid;
  grid-template-columns: repeat(var(--cols, 4), minmax(0, 1fr));
  gap: 10px;
  margin: 0 0 22px;
}}
.step-item {{
  background: var(--surface);
  border-top: 2px solid var(--blue-border);
  border-radius: 6px;
  padding: 9px 11px;
}}
.step-k {{ font-size: 12px; font-weight: 700; color: var(--blue); margin-bottom: 2px; }}
.step-v {{ font-size: 12.5px; color: var(--muted); line-height: 1.45; }}

h2.sec-num {{
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 16px;
  font-weight: 700;
  color: #14181f;
  margin: 22px 0 11px;
}}
h2.sec-num .num {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 26px;
  height: 22px;
  padding: 0 6px;
  border-radius: 5px;
  background: var(--blue);
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
}}
h2.sec-plain {{
  font-size: 16px;
  font-weight: 700;
  color: var(--blue);
  margin: 22px 0 10px;
  padding-left: 10px;
  border-left: 3px solid var(--blue);
}}
h3, h4 {{ font-size: 14.5px; font-weight: 700; color: #182026; margin: 14px 0 6px; }}

.def-box {{
  background: var(--blue-soft);
  border-left: 4px solid var(--blue);
  border-radius: 8px;
  padding: 13px 16px;
  margin: 0 0 14px;
}}
.def-box p {{ margin: 0 0 8px; font-size: 15.5px; line-height: 1.65; }}
.def-box p:last-child {{ margin-bottom: 0; }}
.def-tags {{ display: flex; flex-wrap: wrap; gap: 7px; margin-top: 8px; }}
.def-tags span {{
  display: inline-block;
  background: #ffffff;
  border: 1px solid var(--blue-border);
  color: var(--blue);
  font-size: 12px;
  font-weight: 600;
  padding: 2px 10px;
  border-radius: 100px;
}}

.ex-box {{
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 14px 16px;
  margin: 0 0 14px;
  background: #ffffff;
}}
.ex-q {{ display: flex; align-items: baseline; gap: 8px; font-weight: 600; margin-bottom: 10px; }}
.ex-badge {{
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 24px;
  height: 22px;
  padding: 0 6px;
  border-radius: 5px;
  background: var(--amber-soft);
  border: 1px solid var(--amber-border);
  color: var(--amber);
  font-size: 12px;
  font-weight: 700;
  flex-shrink: 0;
}}
.ex-badge.fade {{ background: var(--green-soft); border-color: var(--green-border); color: var(--green); }}
.ex-sol {{ padding-left: 12px; border-left: 2px solid var(--line-strong); margin: 0 0 10px; }}
.ex-sol p {{ margin: 0 0 5px; }}
.ex-sol p:last-child {{ margin-bottom: 0; }}
.ex-note {{ background: var(--surface); border-radius: 6px; padding: 10px 12px; font-size: 13.5px; color: #363c44; }}
.ex-note p {{ margin: 0 0 4px; }}
.ex-note p:last-child {{ margin-bottom: 0; }}

.grid-2 {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px 16px; margin: 0 0 16px; }}
.grid-card {{
  border: 1px solid var(--line-strong);
  background: #ffffff;
  border-radius: 8px;
  padding: 12px 14px;
}}
.grid-card h4 {{ margin: 0 0 6px; font-size: 14.5px; font-weight: 700; color: #111827; }}
.grid-card p {{ margin: 0; font-size: 13.5px; line-height: 1.65; color: #374151; }}
.cell-list {{ margin: 0; padding-left: 18px; font-size: 13.5px; line-height: 1.65; color: #374151; }}
.cell-list li {{ margin-bottom: 4px; }}
.cell-list li:last-child {{ margin-bottom: 0; }}

.frayer {{
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  border: 1.5px solid var(--line-strong);
  border-radius: 10px;
  overflow: hidden;
  margin: 0 0 16px;
}}
.frayer-cell {{
  padding: 13px 15px;
  background: #ffffff;
  border-right: 1px solid var(--line);
  border-bottom: 1px solid var(--line);
}}
.frayer-cell:nth-child(2n) {{ border-right: none; }}
.frayer-cell:nth-last-child(-n+2) {{ border-bottom: none; }}
.frayer-tag {{
  display: inline-block;
  font-size: 12px;
  font-weight: 700;
  color: var(--c, var(--blue));
  background: var(--c-soft, var(--blue-soft));
  border: 1px solid var(--c-border, var(--blue-border));
  border-radius: 100px;
  padding: 1px 10px;
  margin-bottom: 8px;
}}
.frayer-body {{ font-size: 13.8px; line-height: 1.6; color: var(--text); }}

.cmp-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px; margin: 0 0 16px; }}
.cmp-col {{
  background: var(--c-soft, var(--surface));
  border: 1px solid var(--c-border, var(--line));
  border-left: 4px solid var(--c, var(--blue));
  border-radius: 8px;
  padding: 13px 15px;
}}
.cmp-title {{ font-size: 14px; font-weight: 700; color: var(--c, var(--blue)); margin-bottom: 6px; }}
.cmp-body {{ font-size: 14px; line-height: 1.65; color: var(--text); }}

.kpi-row {{ display: grid; grid-template-columns: repeat(var(--cols, 3), minmax(0, 1fr)); gap: 12px; margin: 0 0 18px; }}
.kpi-card {{
  background: var(--c-soft, var(--blue-soft));
  border: 1px solid var(--c-border, var(--blue-border));
  border-radius: 10px;
  padding: 14px 12px;
  text-align: center;
}}
.kpi-val {{ font-size: 24px; font-weight: 700; line-height: 1.2; color: var(--c, var(--blue)); margin-bottom: 4px; }}
.kpi-label {{ font-size: 12.5px; color: var(--muted); }}

.callout {{
  background: var(--c-soft, var(--blue-soft));
  border: 1px solid var(--c-border, var(--blue-border));
  border-left: 4px solid var(--c, var(--blue));
  border-radius: 8px;
  padding: 12px 15px;
  margin: 10px 0 16px;
}}
.callout-title {{ font-size: 14px; font-weight: 700; color: var(--c, var(--blue)); margin-bottom: 5px; }}
.callout-body p {{ margin: 0 0 6px; font-size: 14px; }}
.callout-body p:last-child {{ margin-bottom: 0; }}

/* 对折遮盖默写表 */
.fold-wrap {{ margin: 10px 0 16px; }}
.fold-hint {{
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  font-size: 12.5px;
  color: var(--blue);
  background: var(--blue-soft);
  border-radius: 6px;
  padding: 8px 12px;
  margin-bottom: 10px;
}}
.fold-toggle {{
  flex-shrink: 0;
  border: 1px solid var(--blue-border);
  background: #ffffff;
  color: var(--blue);
  font-size: 12px;
  font-weight: 600;
  padding: 3px 10px;
  border-radius: 5px;
  cursor: pointer;
}}
.fold-toggle:hover {{ background: var(--blue); color: #ffffff; }}
.fold-table {{
  width: 100%;
  border-collapse: collapse;
  font-size: 13.8px;
  border: 1px solid var(--line-strong);
}}
.fold-table th, .fold-table td {{
  padding: 8px 10px;
  border: 1px solid var(--line);
  text-align: left;
  vertical-align: middle;
}}
.fold-table th {{ background: var(--surface); font-weight: 600; color: #262c34; }}
.fold-num {{ width: 34px; text-align: center !important; color: var(--muted); }}
.fold-prompt {{ width: 28%; font-weight: 500; }}
.fold-write {{ width: 32%; height: 42px; background: #ffffff; }}
.fold-ans-th, .fold-ans {{
  width: 35%;
  border-left: 2px dashed var(--blue) !important;
  background: #fafcff;
}}
.fold-wrap.hide-ans .fold-word,
.fold-wrap.hide-ans .fold-tip {{
  filter: blur(6px);
  opacity: .22;
  user-select: none;
}}
.fold-word {{ font-weight: 700; color: var(--blue); font-size: 14.5px; transition: filter .15s; }}
.tts-btn {{
  display: inline-flex; align-items: center; gap: 3px;
  margin-left: 6px; padding: 1px 7px; border-radius: 999px;
  border: 1px solid var(--blue-bd); background: var(--blue-bg); color: var(--blue);
  font-size: 11px; font-weight: 600; cursor: pointer; vertical-align: 1px;
  transition: all .15s;
}}
.tts-btn:hover {{ background: var(--blue); color: #fff; border-color: var(--blue); }}
.tts-btn.speaking {{ background: var(--green); color: #fff; border-color: var(--green); }}
tr.tts-active td {{ background: #eef6ff !important; }}
.fold-tip {{ font-size: 12px; color: var(--muted); margin-top: 2px; transition: filter .15s; }}
.leitner {{ display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; font-size: 11.5px; }}

/* 可填写手写横线 & 行内填空线 & 表格单元格 */
.write-lines {{ margin: 8px 0 14px; }}
.wline {{
  min-height: 30px;
  padding: 4px 4px 2px;
  border-bottom: 1px solid var(--line-strong);
  outline: none;
  color: var(--blue);
}}
.wline:focus {{ border-bottom-color: var(--blue); background: #fafcff; }}
.blank {{
  display: inline-block;
  border-bottom: 1.5px solid #454d58;
  min-height: 1.25em;
  padding: 0 5px;
  vertical-align: -2px;
  margin: 0 3px;
  outline: none;
  color: var(--blue);
  font-weight: 600;
  text-align: center;
}}
.blank:focus {{ border-bottom-color: var(--blue); background: var(--blue-soft); border-radius: 3px 3px 0 0; }}
.edit-cell {{ outline: none; color: var(--blue); font-weight: 600; }}
.edit-cell:focus {{ background: var(--blue-soft); }}
.check-cell {{
  cursor: pointer;
  user-select: none;
  font-size: 17px;
  color: var(--muted);
  transition: all .12s;
}}
.check-cell:hover {{ background: var(--green-soft); color: var(--green); }}
.check-cell.is-checked {{ color: var(--green); font-weight: 700; background: var(--green-soft); }}

/* 可点击 2 列自评框 & 行内小勾选框 */
.cb-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px 16px; margin: 10px 0 14px; }}
.cb-item {{
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 14px;
  padding: 5px 8px;
  border-radius: 6px;
  cursor: pointer;
  user-select: none;
  transition: background .12s;
}}
.cb-item:hover {{ background: var(--green-soft); }}
.cb-item.is-checked {{ background: var(--green-soft); }}
.cb-item.is-checked .cb-txt {{ color: var(--green); }}
.cb-box {{ font-size: 16px; line-height: 1.3; color: var(--green); flex-shrink: 0; }}

.inline-cb {{
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 1px 6px;
  border-radius: 5px;
  cursor: pointer;
  user-select: none;
  font-style: normal;
  font-size: 12.5px;
  color: var(--muted);
  transition: all .12s;
}}
.inline-cb:hover {{ background: var(--green-soft); color: var(--green); }}
.inline-cb.is-checked {{ background: var(--green-soft); color: var(--green); font-weight: 600; }}
.icb-box {{ font-size: 14px; line-height: 1; }}

/* 折叠答案区 */
.ans-box {{
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 10px 14px;
  margin: 12px 0 14px;
}}
.ans-box summary {{ cursor: pointer; font-size: 13.5px; font-weight: 600; color: var(--muted); user-select: none; }}
.ans-body {{ margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--line-strong); font-size: 13.5px; color: #2e343c; }}
.ans-body p {{ margin: 0 0 6px; }}
.ans-body ol, .ans-body ul {{ margin: 0; padding-left: 18px; }}

p {{ margin: 0 0 9px; }}
ul, ol {{ margin: 0 0 12px; padding-left: 20px; }}
li {{ margin: 5px 0; }}
li::marker {{ color: var(--blue); font-weight: 600; }}
strong {{ font-weight: 600; color: #11151c; }}

code {{
  background: var(--surface); border-radius: 4px; padding: 1px 5px; font-size: .9em;
  font-family: "SF Mono", ui-monospace, Menlo, Consolas, monospace;
}}
pre {{ background: var(--surface); padding: 12px 14px; border-radius: 8px; overflow-x: auto; }}
pre code {{ background: none; padding: 0; }}

.math-inline {{
  font-family: "STIX Two Math", "Cambria Math", Georgia, "Times New Roman", serif;
  font-size: 1.03em;
}}
.math-block {{
  margin: 10px 0; padding: 9px 14px;
  background: var(--surface); border-radius: 8px;
  text-align: center; overflow-x: auto;
  font-family: "STIX Two Math", "Cambria Math", Georgia, "Times New Roman", serif;
  font-size: 1.08em;
}}
.m-frac {{
  display: inline-flex;
  flex-direction: column;
  align-items: center;
  vertical-align: -0.35em;
  margin: 0 2px;
  font-size: 0.88em;
  line-height: 1.1;
}}
.m-num {{ padding: 0 3px 1px; border-bottom: 1px solid currentColor; }}
.m-den {{ padding: 1px 3px 0; }}
.m-sqrt {{ display: inline-flex; align-items: baseline; }}
.m-rad {{ font-size: 1.05em; margin-right: 1px; }}
.m-radbody {{ border-top: 1px solid currentColor; padding: 0 2px; }}
.m-text {{ font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", sans-serif; font-size: 0.92em; }}

blockquote {{
  margin: 8px 0 12px;
  padding: 9px 14px;
  background: var(--amber-soft);
  border-left: 3.5px solid var(--amber);
  border-radius: 6px;
  color: #7c3807;
  font-size: 14px;
}}
blockquote p {{ margin: 0 0 4px; }}
blockquote p:last-child {{ margin-bottom: 0; }}

figure {{ margin: 12px 0; }}
img {{ display: block; width: 100%; height: auto; border-radius: 8px; border: 1px solid var(--line); background: #fff; }}
.svg-wrap {{
  background: #ffffff;
  border: 1px solid var(--line);
  border-radius: 8px;
  padding: 12px;
  text-align: center;
  overflow-x: auto;
}}
.svg-wrap svg {{ max-width: 100%; height: auto; display: inline-block; }}

.tw {{
  overflow-x: auto;
  margin: 12px 0 16px;
  border: 1px solid var(--line-strong);
  border-radius: 10px;
  background: #ffffff;
}}
table:not(.fold-table) {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
table:not(.fold-table) th, table:not(.fold-table) td {{
  text-align: left;
  padding: 10px 13px;
  border-bottom: 1px solid var(--line);
  border-right: 1px solid var(--line);
  vertical-align: top;
  line-height: 1.65;
  word-break: break-word;
}}
table:not(.fold-table) th:last-child, table:not(.fold-table) td:last-child {{ border-right: none; }}
table:not(.fold-table) tbody tr:last-child td {{ border-bottom: none; }}
table:not(.fold-table) tbody tr:nth-child(even) td {{ background: #fafbfc; }}
table:not(.fold-table) th {{
  background: var(--surface);
  font-weight: 650;
  color: #1f2937;
  font-size: 13px;
  white-space: nowrap;
}}
table:not(.fold-table) th.col-c, table:not(.fold-table) td.col-c {{
  text-align: center;
  white-space: nowrap;
  width: 1%;
}}
table:not(.fold-table) td.col-l {{ min-width: 110px; }}
table:not(.fold-table) code {{
  background: #f3f5f8;
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12.8px;
}}
tr.write-row td {{ height: 34px; }}

/* 逐题深度拆解卡（替代宽表格塞长解法） */
.qcard {{
  margin: 12px 0;
  border: 1px solid var(--line-strong);
  border-left: 3.5px solid var(--red);
  border-radius: 10px;
  background: #ffffff;
  overflow: hidden;
  break-inside: avoid;
}}
.qc-head {{
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 15px;
  background: #fafafa;
  border-bottom: 1px solid var(--line);
}}
.qc-num {{ font-size: 14.5px; font-weight: 700; color: #111827; }}
.qc-score {{
  font-size: 12px; font-weight: 650;
  padding: 2px 8px; border-radius: 99px;
  background: #fef2f2; color: var(--red); border: 1px solid #fecaca;
}}
.qc-tag {{
  font-size: 12px; font-weight: 600;
  padding: 2px 8px; border-radius: 99px;
  background: #eff6ff; color: var(--blue); border: 1px solid #bfdbfe;
}}
.qc-topic {{ font-size: 13.5px; font-weight: 600; color: #374151; }}
.qc-body {{ padding: 11px 15px 12px; display: flex; flex-direction: column; gap: 8px; }}
.qc-row {{ display: flex; align-items: baseline; gap: 12px; }}
.qc-k {{
  flex: 0 0 74px;
  font-size: 12.5px; font-weight: 650; color: var(--muted);
  text-align: left;
}}
.qc-v {{ flex: 1; min-width: 0; font-size: 13.8px; line-height: 1.7; color: #1f2937; }}
.qc-line + .qc-line {{ margin-top: 4px; }}

hr {{ border: none; border-top: 1px solid var(--line); margin: 18px 0; }}

.page-break {{ margin: 26px 0; text-align: center; border-top: 1.5px dashed var(--line-strong); position: relative; }}
.page-break span {{
  position: relative;
  top: -11px;
  background: var(--bg);
  padding: 0 12px;
  font-size: 12px;
  color: var(--muted);
}}

.doc-footer {{
  margin-top: 22px;
  padding-top: 10px;
  border-top: 1px solid var(--line);
  display: flex;
  justify-content: space-between;
  gap: 12px;
  font-size: 12px;
  color: var(--muted);
}}

@media (max-width: 640px) {{
  html {{ background: #ffffff; }}
  main {{ margin: 0; padding: 18px 16px 40px; box-shadow: none; border-radius: 0; }}
  .head-bar {{ flex-wrap: wrap; }}
  .steps {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
  .grid-2, .cb-grid, .frayer, .cmp-grid, .kpi-row {{ grid-template-columns: 1fr; }}
  .frayer-cell {{ border-right: none; }}
  .fold-hint {{ flex-direction: column; align-items: flex-start; }}
  .doc-footer {{ flex-direction: column; gap: 4px; }}
}}

@page {{ size: A4; margin: 10mm 12mm 9mm; }}
@media print {{
  html {{ background: #ffffff; }}
  body {{ font-size: 11.8px; line-height: 1.48; }}
  main {{ max-width: 100%; margin: 0; padding: 0; box-shadow: none; border-radius: 0; }}
  .tool-bar, .fold-toggle {{ display: none !important; }}
  .fold-wrap.hide-ans .fold-word, .fold-wrap.hide-ans .fold-tip {{ filter: none; opacity: 1; }}
  .tts-btn, .tts-ctrl {{ display: none !important; }}

  .doc-head {{ padding-bottom: 9px; margin-bottom: 11px; }}
  .head-bar {{ margin-bottom: 4px; }}
  .kind-pill {{ font-size: 10.5px; padding: 2px 9px; }}
  h1 {{ font-size: 21px; margin: 0 0 3px; }}
  .subtitle {{ font-size: 11.5px; }}

  .steps {{ gap: 7px; margin-bottom: 11px; }}
  .step-item {{ padding: 6px 8px; }}
  .step-k {{ font-size: 11px; }}
  .step-v {{ font-size: 10.8px; line-height: 1.35; }}

  h2.sec-num, h2.sec-plain {{ font-size: 13.5px; margin: 12px 0 6px; }}
  h2.sec-num .num {{ min-width: 22px; height: 18px; font-size: 10.5px; }}
  p {{ margin: 0 0 5px; }}
  ul, ol {{ margin: 0 0 7px; }}
  li {{ margin: 2.5px 0; }}

  .def-box {{ padding: 8px 12px; margin-bottom: 8px; }}
  .def-box p {{ font-size: 12.2px; margin-bottom: 4px; }}
  .def-tags {{ margin-top: 5px; gap: 5px; }}
  .def-tags span {{ font-size: 10.5px; padding: 1px 8px; }}

  .ex-box {{ padding: 9px 12px; margin-bottom: 8px; }}
  .ex-q {{ margin-bottom: 6px; }}
  .ex-sol {{ margin-bottom: 6px; }}
  .ex-note {{ padding: 6px 9px; font-size: 11.2px; }}

  .grid-2 {{ gap: 8px 11px; margin-bottom: 10px; }}
  .grid-card {{ padding: 7px 10px; }}
  .grid-card h4 {{ font-size: 12px; margin-bottom: 3px; }}
  .grid-card p {{ font-size: 11.2px; line-height: 1.45; }}

  .frayer {{ margin-bottom: 10px; }}
  .frayer-cell {{ padding: 8px 11px; }}
  .frayer-body {{ font-size: 11.5px; line-height: 1.45; }}

  .cmp-grid {{ gap: 10px; margin-bottom: 10px; }}
  .cmp-col {{ padding: 9px 11px; }}
  .cmp-body {{ font-size: 11.5px; line-height: 1.48; }}

  .kpi-row {{ gap: 9px; margin-bottom: 11px; }}
  .kpi-card {{ padding: 9px 8px; }}
  .kpi-val {{ font-size: 19px; }}
  .kpi-label {{ font-size: 11px; }}

  .callout {{ padding: 8px 11px; margin: 6px 0 9px; }}
  .callout-title {{ font-size: 12px; margin-bottom: 3px; }}
  .callout-body p {{ font-size: 11.5px; margin-bottom: 3px; }}

  .svg-wrap {{ padding: 6px; margin: 7px 0; }}
  .svg-wrap svg {{ max-height: 220px; width: auto; }}

  .tw {{ margin: 6px 0 9px; }}
  table:not(.fold-table) {{ font-size: 11.5px; }}
  table:not(.fold-table) th, table:not(.fold-table) td {{ padding: 5px 7px; }}
  tr.write-row td {{ height: 24px; }}

  .fold-hint {{ padding: 5px 9px; font-size: 11px; margin-bottom: 6px; }}
  .fold-table {{ font-size: 11.5px; }}
  .fold-table th, .fold-table td {{ padding: 5px 7px; }}
  .fold-write {{ height: 30px; }}
  .fold-word {{ font-size: 12px; }}
  .fold-tip {{ font-size: 10.5px; }}
  .leitner {{ font-size: 10px; margin-top: 3px; gap: 4px; }}

  .write-lines {{ margin: 4px 0 8px; }}
  .wline {{ min-height: 21px; padding: 2px; }}

  .ans-box {{ padding: 7px 10px; margin: 8px 0 9px; }}
  .ans-box summary {{ list-style: none; font-size: 11.5px; }}
  .ans-body {{ margin-top: 6px; padding-top: 6px; font-size: 11.2px; }}
  .ans-body p {{ margin-bottom: 3px; }}

  .cb-grid {{ gap: 4px 12px; margin: 6px 0 8px; }}
  .cb-item {{ font-size: 11.5px; padding: 2px 4px; }}
  .cb-box {{ font-size: 13px; }}

  .doc-footer {{ margin-top: 10px; padding-top: 6px; font-size: 10.5px; }}

  .page-break {{ border: none; margin: 0; break-before: page; page-break-before: always; }}
  .page-break span {{ display: none; }}
  .def-box, .ex-box, .grid-2, .grid-card, .frayer, .cmp-grid, .kpi-row, .callout, figure, .tw, .ans-box, .cb-grid {{
    break-inside: avoid;
    page-break-inside: avoid;
  }}
}}
</style>
</head>
<body>
<main>
<header class="doc-head">
  <div class="head-bar">
    {badge}
    <div class="tool-bar">
      <button type="button" class="tool-btn tts-ctrl" id="ttsRateBtn" style="display:none" onclick="toggleTtsRate(this)">美音：正常</button>
    </div>
  </div>
  <div class="head-center">
    <h1>{title}</h1>
    {subtitle}
  </div>
</header>
{body}
{footer}
</main>
<script>
(function () {{
  const STORE_KEY = "shiyuanskill::" + (location.pathname || document.title);

  function loadState() {{
    try {{ return JSON.parse(localStorage.getItem(STORE_KEY) || "{{}}"); }}
    catch (e) {{ return {{}}; }}
  }}
  function saveState(st) {{
    try {{ localStorage.setItem(STORE_KEY, JSON.stringify(st)); }} catch (e) {{}}
  }}

  const state = loadState();
  const cbs = Array.from(document.querySelectorAll(".cb-item, .inline-cb, .check-cell"));
  const edits = Array.from(document.querySelectorAll("[contenteditable='true']"));

  function applyCheck(el, checked) {{
    el.classList.toggle("is-checked", checked);
    el.setAttribute("aria-checked", checked ? "true" : "false");
    if (el.classList.contains("cb-item")) {{
      el.querySelector(".cb-box").textContent = checked ? "☑" : "☐";
    }} else if (el.classList.contains("inline-cb")) {{
      el.querySelector(".icb-box").textContent = checked ? "☑" : "☐";
    }} else if (el.classList.contains("check-cell")) {{
      el.textContent = checked ? "☑" : "☐";
    }}
  }}

  cbs.forEach((el, idx) => {{
    const key = "cb_" + idx;
    if (typeof state[key] === "boolean") applyCheck(el, state[key]);
    const toggle = () => {{
      const next = el.getAttribute("aria-checked") !== "true";
      applyCheck(el, next);
      state[key] = next;
      saveState(state);
    }};
    el.addEventListener("click", toggle);
    el.addEventListener("keydown", (e) => {{
      if (e.key === " " || e.key === "Enter") {{ e.preventDefault(); toggle(); }}
    }});
  }});

  edits.forEach((el, idx) => {{
    const key = "ed_" + idx;
    if (typeof state[key] === "string") el.textContent = state[key];
    el.addEventListener("input", () => {{
      state[key] = el.textContent;
      saveState(state);
    }});
  }});

  window.resetCardState = function () {{
    cbs.forEach((el) => applyCheck(el, false));
    edits.forEach((el) => {{ el.textContent = ""; }});
    try {{ localStorage.removeItem(STORE_KEY); }} catch (e) {{}}
  }};

  window.toggleFoldAns = function (btn) {{
    const wrap = btn.closest(".fold-wrap");
    if (!wrap) return;
    const hidden = wrap.classList.toggle("hide-ans");
    btn.textContent = hidden ? "显示答案核对" : "先遮住答案列";
  }};

  /* ---- 免费美音发音：优先有道真人美音（en-US，零密钥），离线自动降级浏览器原生美音 ---- */
  let ttsRate = Number(localStorage.getItem("shiyuanskill::ttsRate") || "1");
  if (!Number.isFinite(ttsRate) || ttsRate < 0.5 || ttsRate > 1.5) ttsRate = 1;
  let usVoice = null;
  let curAudio = null;
  let autoDictTimer = null;
  let autoDictBtn = null;

  function pickUsVoice() {{
    if (!("speechSynthesis" in window)) return null;
    const voices = window.speechSynthesis.getVoices() || [];
    const usVoices = voices.filter((v) => /^en[-_]US$/i.test(v.lang || ""));
    const prefer = ["Samantha", "Google US English", "Microsoft Aria", "Microsoft Jenny", "Alex", "Allison", "Ava", "Zoe", "Siri"];
    for (const name of prefer) {{
      const hit = usVoices.find((v) => (v.name || "").indexOf(name) !== -1);
      if (hit) return hit;
    }}
    return usVoices[0] || voices.find((v) => /^en/i.test(v.lang || "")) || null;
  }}

  if ("speechSynthesis" in window) {{
    usVoice = pickUsVoice();
    window.speechSynthesis.onvoiceschanged = () => {{ usVoice = pickUsVoice(); }};
  }}

  const rateBtn = document.getElementById("ttsRateBtn");
  if (rateBtn && document.querySelector(".tts-btn")) {{
    rateBtn.style.display = "inline-block";
    rateBtn.textContent = ttsRate < 0.9 ? "美音：慢速" : "美音：正常";
  }}

  window.toggleTtsRate = function (btn) {{
    ttsRate = ttsRate < 0.9 ? 1.0 : 0.78;
    try {{ localStorage.setItem("shiyuanskill::ttsRate", String(ttsRate)); }} catch (e) {{}}
    btn.textContent = ttsRate < 0.9 ? "美音：慢速" : "美音：正常";
  }};

  function speakFallbackLocal(text, btn, onEnd) {{
    if (!("speechSynthesis" in window)) {{
      if (btn) btn.classList.remove("speaking");
      if (typeof onEnd === "function") onEnd();
      return;
    }}
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    u.lang = "en-US";
    u.rate = ttsRate;
    const v = usVoice || pickUsVoice();
    if (v) u.voice = v;
    u.onend = u.onerror = () => {{
      if (btn) btn.classList.remove("speaking");
      if (typeof onEnd === "function") onEnd();
    }};
    window.speechSynthesis.speak(u);
  }}

  window.speakUS = function (text, btn, onEnd) {{
    if (!text) return;
    if (curAudio) {{ try {{ curAudio.pause(); }} catch (e) {{}} curAudio = null; }}
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    document.querySelectorAll(".tts-btn.speaking").forEach((b) => b.classList.remove("speaking"));
    if (btn) btn.classList.add("speaking");

    // 联网优先播有道真人美音（type=2），失败或离线自动无缝降级浏览器原生美音
    try {{
      const a = new Audio("https://dict.youdao.com/dictvoice?audio=" + encodeURIComponent(text) + "&type=2");
      a.playbackRate = ttsRate;
      curAudio = a;
      let settled = false;
      const finish = () => {{
        if (settled) return;
        settled = true;
        if (curAudio === a) curAudio = null;
        if (btn) btn.classList.remove("speaking");
        if (typeof onEnd === "function") onEnd();
      }};
      const fallback = () => {{
        if (settled) return;
        settled = true;
        if (curAudio === a) curAudio = null;
        speakFallbackLocal(text, btn, onEnd);
      }};
      a.onended = finish;
      a.onerror = fallback;
      const p = a.play();
      if (p && typeof p.catch === "function") p.catch(fallback);
    }} catch (e) {{
      speakFallbackLocal(text, btn, onEnd);
    }}
  }};

  function stopAutoDictate() {{
    if (autoDictTimer) {{ clearTimeout(autoDictTimer); autoDictTimer = null; }}
    if (curAudio) {{ try {{ curAudio.pause(); }} catch (e) {{}} curAudio = null; }}
    if ("speechSynthesis" in window) window.speechSynthesis.cancel();
    document.querySelectorAll("tr.tts-active").forEach((r) => r.classList.remove("tts-active"));
    if (autoDictBtn) {{ autoDictBtn.textContent = "连续听写"; autoDictBtn = null; }}
  }}

  window.toggleAutoDictate = function (btn) {{
    if (autoDictBtn === btn) {{ stopAutoDictate(); return; }}
    stopAutoDictate();
    const wrap = btn.closest(".fold-wrap");
    if (!wrap) return;
    const btns = Array.from(wrap.querySelectorAll(".tts-btn"));
    if (!btns.length) return;
    autoDictBtn = btn;
    btn.textContent = "停止听写";
    let idx = 0;
    const runNext = () => {{
      if (autoDictBtn !== btn || idx >= btns.length) {{ stopAutoDictate(); return; }}
      const curBtn = btns[idx];
      const tr = curBtn.closest("tr");
      document.querySelectorAll("tr.tts-active").forEach((r) => r.classList.remove("tts-active"));
      if (tr) {{ tr.classList.add("tts-active"); tr.scrollIntoView({{ block: "nearest", behavior: "smooth" }}); }}
      const word = curBtn.dataset.speak;
      window.speakUS(word, curBtn, () => {{
        if (autoDictBtn !== btn) return;
        autoDictTimer = setTimeout(() => {{
          if (autoDictBtn !== btn) return;
          window.speakUS(word, curBtn, () => {{
            if (autoDictBtn !== btn) return;
            idx += 1;
            autoDictTimer = setTimeout(runNext, 2600);
          }});
        }}, 900);
      }});
    }};
    runNext();
  }};

  function nearestSection(el) {{
    let cur = el;
    while (cur && cur !== document.body) {{
      let prev = cur.previousElementSibling;
      while (prev) {{
        if (/^H2$/i.test(prev.tagName)) return prev.textContent.replace(/\s+/g, " ").trim();
        prev = prev.previousElementSibling;
      }}
      cur = cur.parentElement;
    }}
    return "正文";
  }}

  window.copyResultForAI = function (btn) {{
    const kindEl = document.querySelector(".kind-pill");
    const kind = kindEl ? kindEl.textContent.trim() : "学习卡";
    const title = (document.querySelector("h1") || {{ textContent: document.title }}).textContent.trim();
    const lines = ["【学习卡完成反馈】" + kind + "｜" + title];

    // 1. 自评复选框
    const cbItems = Array.from(document.querySelectorAll(".cb-item"));
    if (cbItems.length) {{
      const done = [], todo = [];
      cbItems.forEach((el) => {{
        const txt = (el.querySelector(".cb-txt") || el).textContent.trim();
        (el.getAttribute("aria-checked") === "true" ? done : todo).push(txt);
      }});
      lines.push("- 自评已勾（" + done.length + "/" + cbItems.length + "）：" + (done.length ? done.join("；") : "暂无"));
      if (todo.length) lines.push("- 尚未勾选：" + todo.join("；"));
    }}

    // 2. 打卡表格勾选
    const checkCells = Array.from(document.querySelectorAll(".check-cell"));
    if (checkCells.length) {{
      const doneRows = [], todoRows = [];
      checkCells.forEach((td) => {{
        const tr = td.closest("tr");
        const label = tr ? Array.from(tr.cells).slice(0, 2).map((c) => c.textContent.trim()).filter(Boolean).join(" ") : "任务";
        (td.getAttribute("aria-checked") === "true" ? doneRows : todoRows).push(label);
      }});
      lines.push("- 打卡已完成：" + (doneRows.length ? doneRows.join("、") : "暂无"));
      if (todoRows.length) lines.push("- 打卡未完成：" + todoRows.join("、"));
    }}

    // 3. 行内小勾选（信心校准 / 听写熟练度）
    const inlineChecked = Array.from(document.querySelectorAll(".inline-cb[aria-checked='true']"));
    if (inlineChecked.length) {{
      const marks = inlineChecked.map((el) => {{
        const tr = el.closest("tr");
        const ctx = tr
          ? (tr.querySelector(".fold-prompt") || tr.cells[0]).textContent.trim()
          : (el.closest("p, li") ? el.closest("p, li").textContent.replace(/☐|☑/g, "").trim().slice(0, 22) : "");
        const val = (el.querySelector(".icb-txt") || el).textContent.trim();
        return (ctx ? ctx + " → " : "") + val;
      }});
      lines.push("- 标记状态：" + marks.join("；"));
    }}

    // 4. 填写的答案与疑问（按所在小节归组）
    const filledBySec = {{}};
    edits.forEach((el) => {{
      const val = el.textContent.replace(/\s+/g, " ").trim();
      if (!val) return;
      const sec = nearestSection(el);
      if (!filledBySec[sec]) filledBySec[sec] = [];
      filledBySec[sec].push(val);
    }});
    Object.keys(filledBySec).forEach((sec) => {{
      lines.push("- 填写内容（" + sec + "）：" + filledBySec[sec].join(" ｜ "));
    }});

    lines.push("请根据上面这些情况帮我核对并更新学习记录。");
    const payload = lines.join("\\n");

    const doneTip = () => {{
      const old = btn.textContent;
      btn.textContent = "已复制，去粘贴给 AI";
      btn.classList.add("copied");
      setTimeout(() => {{ btn.textContent = old; btn.classList.remove("copied"); }}, 2200);
    }};
    const fallbackCopy = () => {{
      const ta = document.createElement("textarea");
      ta.value = payload;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {{ document.execCommand("copy"); }} catch (e) {{}}
      document.body.removeChild(ta);
      doneTip();
    }};
    if (navigator.clipboard && navigator.clipboard.writeText) {{
      navigator.clipboard.writeText(payload).then(doneTip).catch(fallbackCopy);
    }} else {{
      fallbackCopy();
    }}
  }};

  if (location.search.indexOf("print=1") !== -1) {{
    document.querySelectorAll("details.ans-box").forEach((d) => {{ d.open = true; }});
  }}
  window.addEventListener("beforeprint", () => {{
    document.querySelectorAll("details.ans-box").forEach((d) => {{
      d.dataset.wasOpen = d.open ? "1" : "0";
      d.open = true;
    }});
  }});
  window.addEventListener("afterprint", () => {{
    document.querySelectorAll("details.ans-box").forEach((d) => {{
      if (d.dataset.wasOpen === "0") d.open = false;
    }});
  }});
}})();
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="把 Markdown 产出渲染成屏幕可互动 HTML，并可选一键导出 A4 PDF")
    ap.add_argument("input")
    ap.add_argument("-o", "--out", default="")
    ap.add_argument("--kind", default="", help="左上角卡片类型徽章，如「课前预习卡」")
    ap.add_argument("--pdf", action="store_true", help="同时导出 A4 正式打印版 PDF")
    ap.add_argument("--pdf-out", default="", help="指定 PDF 输出路径（设置后自动开启导出）")
    a = ap.parse_args()

    src = pathlib.Path(a.input)
    if not src.exists():
        sys.exit(f"找不到 {src}")
    md = src.read_text(encoding="utf-8")

    out = pathlib.Path(a.out) if a.out else src.with_suffix(".html")
    out.write_text(render(md, a.kind), encoding="utf-8")
    print(out)

    if a.pdf or a.pdf_out:
        pdf_out = pathlib.Path(a.pdf_out) if a.pdf_out else out.with_suffix(".pdf")
        if export_pdf(out, pdf_out):
            print(pdf_out)


if __name__ == "__main__":
    main()
