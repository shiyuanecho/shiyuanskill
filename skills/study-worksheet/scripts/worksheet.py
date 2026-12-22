#!/usr/bin/env python3
"""小学课本字词与练字单 A4 打印生成器（零第三方依赖，离线可用）。

支持三种类型（通过 JSON 中的 "type" 字段指定）：
1. cn_vocab     语文字词练习单（看拼音写词语田字格 + 多音字大括号组词 + 单字扩词）
2. en_dictation 英语单词默写单（双栏 A4 自动分页 + 标准英语四线三格 + 中译英/英译中）
3. cn_copybook  同步生字描红字帖（拼音/部首/笔画数/笔顺 + 1 范字 + 3 描红 + 空白田字格）

用法：
    python3 worksheet.py input.json [-o output.html] [--pdf]
"""

import argparse
import html
import json
import pathlib
import platform
import random
import shutil
import subprocess
import sys

CN_NUMS = ["一", "二", "三", "四", "五", "六"]


def esc(s: object) -> str:
    return html.escape("" if s is None else str(s), quote=True)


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
    url = html_path.resolve().as_uri() + "?print=1"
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
                page.goto(url, wait_until="load", timeout=10000)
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

    chrome = find_system_chrome()
    if chrome:
        for flag in ("--headless=new", "--headless"):
            cmd = [
                chrome,
                flag,
                "--disable-gpu",
                "--no-pdf-header-footer",
                "--virtual-time-budget=2500",
                f"--print-to-pdf={pdf_path.resolve()}",
                url,
            ]
            r = subprocess.run(cmd, capture_output=True, text=True)
            if r.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1000:
                return True

    print(
        "[提示] 当前环境未检测到可用于自动导出 PDF 的 Chromium/Chrome，已保留可打印 HTML；"
        "用浏览器打开后点右上角「打印 / 存为 PDF」即可直接保存 A4 PDF。",
        file=sys.stderr,
    )
    return False


# ---------------------------------------------------------------------------
# 1. 语文字词练习单 (cn_vocab)
# ---------------------------------------------------------------------------

def render_cn_vocab(data: dict) -> str:
    title = data.get("title") or "语文字词练习"
    subtitle = data.get("subtitle") or ""
    show_header = data.get("show_header", True)
    pinyin_groups = data.get("pinyin_groups") or []
    polyphones = data.get("polyphones") or []
    word_building = data.get("word_building") or []

    sec_idx = 0
    sections_html = []
    answer_blocks = []

    if pinyin_groups:
        sec_num = CN_NUMS[sec_idx]
        sec_idx += 1
        groups_html = []
        ans_lines = []
        for g in pinyin_groups:
            label = g.get("label") or ""
            items = g.get("items") or []
            words_html = []
            ans_words = []
            for it in items:
                word = str(it.get("word") or "")
                pinyins = it.get("pinyin") or []
                if isinstance(pinyins, str):
                    pinyins = pinyins.split()
                n_chars = max(len(word), len(pinyins), 1)
                cells = []
                for idx in range(n_chars):
                    py = pinyins[idx] if idx < len(pinyins) else ""
                    cells.append(
                        '<div class="tz-col">'
                        f'<div class="tz-py">{esc(py)}</div>'
                        '<div class="tz-box"><span class="tz-h"></span><span class="tz-v"></span></div>'
                        "</div>"
                    )
                words_html.append(f'<div class="word-unit">{"".join(cells)}</div>')
                if word:
                    ans_words.append(f"{word}（{' '.join(pinyins)}）" if pinyins else word)
            label_html = f'<div class="group-label">{esc(label)}</div>' if label else ""
            groups_html.append(f'{label_html}<div class="word-flow">{"".join(words_html)}</div>')
            if ans_words:
                prefix = f"<strong>{esc(label)}：</strong>" if label else ""
                ans_lines.append(f"<p>{prefix}{esc('、'.join(ans_words))}</p>")

        sections_html.append(
            f'<section class="ws-sec"><h2>{sec_num}、看拼音写词语</h2>{"".join(groups_html)}</section>'
        )
        if ans_lines:
            answer_blocks.append(f"<h3>{sec_num}、看拼音写词语参考答案</h3>{''.join(ans_lines)}")

    if polyphones:
        sec_num = CN_NUMS[sec_idx]
        sec_idx += 1
        poly_cards = []
        ans_items = []
        for p in polyphones:
            ch = str(p.get("char") or "")
            readings = p.get("readings") or []
            answers = p.get("answers") or []
            rows = []
            for r in readings:
                rows.append(
                    f'<div class="poly-row"><span class="poly-py">{esc(r)}</span>'
                    '<span class="poly-paren">（<span class="poly-space"></span>）</span></div>'
                )
            poly_cards.append(
                '<div class="poly-item">'
                f'<div class="poly-char">{esc(ch)}</div>'
                '<div class="poly-brace" aria-hidden="true"></div>'
                f'<div class="poly-list">{"".join(rows)}</div>'
                "</div>"
            )
            if answers:
                pairs = [
                    f"{r}（{answers[i]}）" if i < len(answers) else f"{r}（）"
                    for i, r in enumerate(readings)
                ]
                ans_items.append(f"<span><strong>{esc(ch)}</strong>：{esc('；'.join(pairs))}</span>")
        sections_html.append(
            f'<section class="ws-sec"><h2>{sec_num}、多音字</h2>'
            f'<div class="poly-grid">{"".join(poly_cards)}</div></section>'
        )
        if ans_items:
            answer_blocks.append(
                f'<h3>{sec_num}、多音字参考组词</h3><div class="ans-flex">{"".join(ans_items)}</div>'
            )

    if word_building:
        sec_num = CN_NUMS[sec_idx]
        sec_idx += 1
        wb_cards = []
        ans_items = []
        for wb in word_building:
            ch = str(wb.get("char") or "")
            blanks = int(wb.get("blanks") or 2)
            answers = wb.get("answers") or []
            parens = "".join('<span class="wb-paren">（<span class="wb-space"></span>）</span>' for _ in range(blanks))
            wb_cards.append(f'<div class="wb-item"><span class="wb-char">{esc(ch)}</span>{parens}</div>')
            if answers:
                ans_items.append(f"<span><strong>{esc(ch)}</strong>：{esc('、'.join(answers))}</span>")
        sections_html.append(
            f'<section class="ws-sec"><h2>{sec_num}、组词模块</h2>'
            f'<div class="wb-grid">{"".join(wb_cards)}</div></section>'
        )
        if ans_items:
            answer_blocks.append(
                f'<h3>{sec_num}、组词参考答案</h3><div class="ans-flex">{"".join(ans_items)}</div>'
            )

    header_meta = (
        '<div class="info-bar">'
        '<span>班级 <span class="u-line"></span></span>'
        '<span>姓名 <span class="u-line"></span></span>'
        '<span>成绩 <span class="u-line"></span></span>'
        "</div>"
        if show_header
        else ""
    )
    sub_html = f'<div class="sub-line">{esc(subtitle)}</div>' if subtitle else ""
    ans_html = (
        f'<div class="a4-page ans-page" id="ansPage"><div class="ans-head">参考答案 · {esc(title)}</div>'
        f'{"".join(answer_blocks)}</div>'
        if answer_blocks
        else ""
    )

    toolbar_extra = (
        '<button type="button" class="tb-btn" id="toggleAnsBtn" onclick="toggleAns()">显示参考答案</button>'
        if answer_blocks
        else ""
    )

    css = """
    .page-title { text-align: center; font-size: 22px; font-weight: 700; letter-spacing: 0.08em; margin: 0 0 6px; color: #111; }
    .sub-line { text-align: center; font-size: 12px; color: #666; margin-bottom: 10px; }
    .info-bar { display: flex; justify-content: center; gap: 34px; font-size: 13px; color: #333; margin: 4px 0 18px; }
    .u-line { display: inline-block; width: 88px; border-bottom: 1px solid #444; vertical-align: -2px; }
    .ws-sec { margin-bottom: 20px; }
    .ws-sec h2 { font-size: 15.5px; font-weight: 700; color: #111; margin: 0 0 10px; }
    .group-label { font-size: 12.5px; color: #444; margin: 6px 0 8px; font-weight: 600; }
    .word-flow { display: flex; flex-wrap: wrap; gap: 14px 16px; margin-bottom: 12px; }
    .word-unit { display: inline-flex; break-inside: avoid; page-break-inside: avoid; }
    .tz-col { display: flex; flex-direction: column; align-items: center; }
    .tz-py {
      font-family: "PingFang SC", "Hiragino Sans GB", "Helvetica Neue", Arial, sans-serif;
      font-size: 12.5px; line-height: 1.35; color: #222; height: 18px;
      padding: 0 2px; white-space: nowrap;
    }
    .tz-box {
      width: 36px; height: 36px; border: 1.2px solid #333; position: relative; background: #fff;
      margin-left: -1.2px;
    }
    .tz-col:first-child .tz-box { margin-left: 0; }
    .tz-h { position: absolute; left: 0; right: 0; top: 50%; border-top: 1px dashed #c4c4c4; }
    .tz-v { position: absolute; top: 0; bottom: 0; left: 50%; border-left: 1px dashed #c4c4c4; }

    .poly-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 16px 14px; }
    .poly-item { display: flex; align-items: center; gap: 6px; break-inside: avoid; }
    .poly-char { font-size: 16px; font-weight: 600; color: #111; min-width: 20px; text-align: center; }
    .poly-brace {
      width: 9px; align-self: stretch; min-height: 44px;
      border-left: 1.5px solid #444; border-top: 1.5px solid #444; border-bottom: 1.5px solid #444;
      border-radius: 6px 0 0 6px; margin-right: 2px;
    }
    .poly-list { display: flex; flex-direction: column; gap: 5px; font-size: 13px; color: #222; }
    .poly-row { display: flex; align-items: center; gap: 4px; white-space: nowrap; }
    .poly-py { min-width: 36px; font-family: Arial, "PingFang SC", sans-serif; font-size: 12.5px; }
    .poly-space { display: inline-block; width: 42px; }

    .wb-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px 10px; }
    .wb-item { font-size: 14px; color: #111; display: flex; align-items: center; white-space: nowrap; }
    .wb-char { font-weight: 600; margin-right: 2px; }
    .wb-space { display: inline-block; width: 34px; }

    .ans-page { display: none; }
    body.show-ans .ans-page { display: block; }
    .ans-head { font-size: 16px; font-weight: 700; text-align: center; padding-bottom: 10px; margin-bottom: 14px; border-bottom: 1px solid #ddd; }
    .ans-page h3 { font-size: 13.5px; margin: 12px 0 6px; color: #0066cc; }
    .ans-page p { font-size: 12.5px; line-height: 1.75; margin: 0 0 6px; color: #333; }
    .ans-flex { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 12.5px; line-height: 1.7; color: #333; }
    """

    js = """
    function toggleAns() {
      const on = document.body.classList.toggle("show-ans");
      const btn = document.getElementById("toggleAnsBtn");
      if (btn) btn.textContent = on ? "隐藏参考答案" : "显示参考答案";
    }
    """

    body = (
        '<div class="a4-page">'
        f'<h1 class="page-title">{esc(title)}</h1>'
        f"{sub_html}{header_meta}"
        f'{"".join(sections_html)}'
        "</div>"
        f"{ans_html}"
    )
    return wrap_document(title, body, css, js, toolbar_extra)


# ---------------------------------------------------------------------------
# 2. 英语单词默写单 (en_dictation)
# ---------------------------------------------------------------------------

def render_en_dictation(data: dict) -> str:
    brand = data.get("brand") or "拾元学习单 · 单词默写"
    title = data.get("title") or "英语单词默写单"
    mode = data.get("mode") or "zh2en"
    show_header = data.get("show_header", True)
    items = list(data.get("items") or [])
    if data.get("shuffle"):
        random.shuffle(items)

    mode_label = "中译英 · 单词默写" if mode == "zh2en" else "英译中 · 单词默写"
    total = len(items)
    per_page = 20
    pages = [items[i : i + per_page] for i in range(0, max(total, 1), per_page)]
    total_pages = len(pages)

    pages_html = []
    for p_idx, chunk in enumerate(pages, 1):
        cards = []
        base_no = (p_idx - 1) * per_page
        for idx, it in enumerate(chunk, 1):
            no = base_no + idx
            en = str(it.get("en") or "")
            zh = str(it.get("zh") or "")
            prompt = zh if mode == "zh2en" else en
            ans = en if mode == "zh2en" else zh
            safe_en = html.escape(en, quote=True)
            tts_html = (
                f'<button type="button" class="tts-btn" data-speak="{safe_en}" '
                'onclick="speakUS(this.dataset.speak, this)" title="点击听标准美音发音">美音</button>'
                if en
                else ""
            )
            cards.append(
                '<div class="en-item">'
                f'<div class="en-prompt"><span class="en-no">{no}.</span> '
                f'<span class="en-txt">{esc(prompt)}</span>'
                f'{tts_html}'
                f'<span class="en-ans-inline">{esc(ans)}</span></div>'
                '<div class="four-lines">'
                '<span class="fl-1"></span><span class="fl-2"></span>'
                '<span class="fl-3"></span><span class="fl-4"></span>'
                "</div>"
                "</div>"
            )
        header_meta = (
            '<div class="en-info">'
            '<span>姓名 <span class="en-u"></span></span>'
            '<span>班级 <span class="en-u"></span></span>'
            '<span>日期 <span class="en-u"></span></span>'
            '<span>得分 <span class="en-u"></span></span>'
            "</div>"
            if show_header and p_idx == 1
            else ""
        )
        pages_html.append(
            '<div class="a4-page en-page">'
            '<div class="en-head">'
            f'<div class="en-brand">{esc(brand)}</div>'
            f'<h1 class="en-title">{esc(title)}</h1>'
            f'<div class="en-sub">{esc(mode_label)} · 共 {total} 词</div>'
            f"{header_meta}"
            "</div>"
            f'<div class="en-grid">{"".join(cards)}</div>'
            '<div class="en-footer">'
            f'<span>{esc(brand)}</span><span>{p_idx}/{total_pages}</span>'
            "</div>"
            "</div>"
        )

    items_json = json.dumps(items, ensure_ascii=False)
    toolbar_extra = (
        '<button type="button" class="tb-btn" id="ttsRateBtn" onclick="toggleTtsRate(this)">美音：正常</button>'
        '<button type="button" class="tb-btn" id="autoDictBtn" onclick="toggleAutoDictate(this)">自动听写</button>'
        '<button type="button" class="tb-btn" onclick="shuffleWords()">打乱顺序</button>'
        '<button type="button" class="tb-btn" id="toggleEnAnsBtn" onclick="toggleEnAns()">显示参考答案</button>'
    )

    css = """
    .en-page { display: flex; flex-direction: column; min-height: 277mm; }
    .en-head { margin-bottom: 14px; padding-bottom: 10px; border-bottom: 1px solid #e2e4e8; }
    .en-brand { font-size: 11px; color: #8c929c; letter-spacing: 0.06em; margin-bottom: 6px; }
    .en-title { font-size: 19px; font-weight: 700; color: #111; margin: 0 0 4px; }
    .en-sub { font-size: 12px; color: #666; margin-bottom: 10px; }
    .en-info { display: flex; flex-wrap: wrap; gap: 22px; font-size: 12.5px; color: #333; margin-top: 8px; }
    .en-u { display: inline-block; width: 76px; border-bottom: 1px solid #888; vertical-align: -2px; }

    .en-grid {
      display: grid; grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 16px 28px; align-content: start; flex: 1;
    }
    .en-item { break-inside: avoid; page-break-inside: avoid; }
    .en-prompt { font-size: 12.5px; color: #222; margin-bottom: 8px; line-height: 1.4; display: flex; align-items: baseline; gap: 4px; flex-wrap: wrap; }
    .en-no { color: #777; font-size: 11.5px; font-weight: 600; }
    .en-ans-inline { display: none; margin-left: auto; color: #0066cc; font-weight: 600; font-family: Arial, sans-serif; font-size: 12.5px; }
    body.show-ans .en-ans-inline { display: inline; }
    .tts-btn {
      margin-left: 4px; padding: 1px 7px; border-radius: 999px;
      border: 1px solid #c2dcf7; background: #f2f8ff; color: #0066cc;
      font-size: 11px; font-weight: 600; cursor: pointer;
    }
    .tts-btn:hover { background: #0066cc; color: #fff; border-color: #0066cc; }
    .tts-btn.speaking { background: #1e7a52; color: #fff; border-color: #1e7a52; }
    .en-item.tts-active { background: #f2f8ff; border-radius: 6px; padding: 3px 5px; margin: -3px -5px; }
    @media print { .tts-btn { display: none !important; } }

    /* 标准英语四线三格：3 等分 27px 高度 */
    .four-lines { position: relative; height: 27px; width: 100%; }
    .fl-1, .fl-2, .fl-3, .fl-4 { position: absolute; left: 0; right: 0; height: 0; }
    .fl-1 { top: 0; border-top: 1px solid #d4d7dd; }
    .fl-2 { top: 9px; border-top: 1px dashed #c8ccd4; }
    .fl-3 { top: 18px; border-top: 1.15px solid #9aa0aa; }
    .fl-4 { top: 27px; border-top: 1px solid #d4d7dd; }

    .en-footer {
      margin-top: auto; padding-top: 10px; border-top: 1px solid #eceef2;
      display: flex; justify-content: space-between; font-size: 11px; color: #8c929c;
    }
    """

    js = f"""
    const RAW_ITEMS = {items_json};
    const MODE = {json.dumps(mode)};
    let ttsRate = Number(localStorage.getItem("shiyuanskill::ttsRate") || "1");
    if (!Number.isFinite(ttsRate) || ttsRate < 0.5 || ttsRate > 1.5) ttsRate = 1;
    let usVoice = null;
    let curAudio = null;
    let autoTimer = null;
    let autoRunning = false;

    function pickUsVoice() {{
      if (!("speechSynthesis" in window)) return null;
      const voices = window.speechSynthesis.getVoices() || [];
      const us = voices.filter((v) => /^en[-_]US$/i.test(v.lang || ""));
      const prefer = ["Samantha", "Google US English", "Microsoft Aria", "Microsoft Jenny", "Alex", "Allison", "Ava", "Zoe", "Siri"];
      for (const name of prefer) {{
        const hit = us.find((v) => (v.name || "").indexOf(name) !== -1);
        if (hit) return hit;
      }}
      return us[0] || voices.find((v) => /^en/i.test(v.lang || "")) || null;
    }}
    if ("speechSynthesis" in window) {{
      usVoice = pickUsVoice();
      window.speechSynthesis.onvoiceschanged = () => {{ usVoice = pickUsVoice(); }};
    }}
    (function initRateBtn() {{
      const b = document.getElementById("ttsRateBtn");
      if (b) b.textContent = ttsRate < 0.9 ? "美音：慢速" : "美音：正常";
    }})();

    function toggleTtsRate(btn) {{
      ttsRate = ttsRate < 0.9 ? 1.0 : 0.78;
      try {{ localStorage.setItem("shiyuanskill::ttsRate", String(ttsRate)); }} catch (e) {{}}
      btn.textContent = ttsRate < 0.9 ? "美音：慢速" : "美音：正常";
    }}

    function speakFallbackLocal(text, btn, onEnd) {{
      if (!("speechSynthesis" in window)) {{
        if (btn) btn.classList.remove("speaking");
        if (onEnd) onEnd();
        return;
      }}
      window.speechSynthesis.cancel();
      const u = new SpeechSynthesisUtterance(text);
      u.lang = "en-US";
      u.rate = ttsRate;
      const v = usVoice || pickUsVoice();
      if (v) u.voice = v;
      u.onend = u.onerror = () => {{ if (btn) btn.classList.remove("speaking"); if (onEnd) onEnd(); }};
      window.speechSynthesis.speak(u);
    }}

    function speakUS(text, btn, onEnd) {{
      if (!text) return;
      if (curAudio) {{ try {{ curAudio.pause(); }} catch (e) {{}} curAudio = null; }}
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      document.querySelectorAll(".tts-btn.speaking").forEach((b) => b.classList.remove("speaking"));
      if (btn) btn.classList.add("speaking");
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
          if (onEnd) onEnd();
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
    }}

    function stopAutoDictate() {{
      autoRunning = false;
      if (autoTimer) {{ clearTimeout(autoTimer); autoTimer = null; }}
      if (curAudio) {{ try {{ curAudio.pause(); }} catch (e) {{}} curAudio = null; }}
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      document.querySelectorAll(".en-item.tts-active").forEach((el) => el.classList.remove("tts-active"));
      const b = document.getElementById("autoDictBtn");
      if (b) b.textContent = "自动听写";
    }}

    function toggleAutoDictate(btn) {{
      if (autoRunning) {{ stopAutoDictate(); return; }}
      const btns = Array.from(document.querySelectorAll(".en-item .tts-btn"));
      if (!btns.length) return;
      autoRunning = true;
      btn.textContent = "停止听写";
      let idx = 0;
      const runNext = () => {{
        if (!autoRunning || idx >= btns.length) {{ stopAutoDictate(); return; }}
        const cur = btns[idx];
        const card = cur.closest(".en-item");
        document.querySelectorAll(".en-item.tts-active").forEach((el) => el.classList.remove("tts-active"));
        if (card) {{ card.classList.add("tts-active"); card.scrollIntoView({{ block: "nearest", behavior: "smooth" }}); }}
        const word = cur.dataset.speak;
        speakUS(word, cur, () => {{
          if (!autoRunning) return;
          autoTimer = setTimeout(() => {{
            if (!autoRunning) return;
            speakUS(word, cur, () => {{
              if (!autoRunning) return;
              idx += 1;
              autoTimer = setTimeout(runNext, 2600);
            }});
          }}, 900);
        }});
      }};
      runNext();
    }}

    function toggleEnAns() {{
      const on = document.body.classList.toggle("show-ans");
      const btn = document.getElementById("toggleEnAnsBtn");
      if (btn) btn.textContent = on ? "隐藏参考答案" : "显示参考答案";
    }}
    function shuffleWords() {{
      stopAutoDictate();
      const arr = RAW_ITEMS.slice();
      for (let i = arr.length - 1; i > 0; i--) {{
        const j = Math.floor(Math.random() * (i + 1));
        [arr[i], arr[j]] = [arr[j], arr[i]];
      }}
      const nodes = document.querySelectorAll(".en-item");
      nodes.forEach((node, idx) => {{
        const it = arr[idx];
        if (!it) return;
        const prompt = MODE === "zh2en" ? it.zh : it.en;
        const ans = MODE === "zh2en" ? it.en : it.zh;
        node.querySelector(".en-txt").textContent = prompt || "";
        node.querySelector(".en-ans-inline").textContent = ans || "";
        const tb = node.querySelector(".tts-btn");
        if (tb) tb.dataset.speak = it.en || "";
      }});
    }}
    """

    return wrap_document(title, "".join(pages_html), css, js, toolbar_extra)


# ---------------------------------------------------------------------------
# 3. 同步生字描红字帖 (cn_copybook)
# ---------------------------------------------------------------------------

def render_cn_copybook(data: dict) -> str:
    title = data.get("title") or "同步生字练字帖"
    theme = data.get("theme") or "green"
    trace_count = int(data.get("trace_count", 3))
    total_cells = int(data.get("total_cells", 11))
    chars = data.get("chars") or []

    per_page = 9
    pages = [chars[i : i + per_page] for i in range(0, max(len(chars), 1), per_page)]
    total_pages = len(pages)

    pages_html = []
    for p_idx, chunk in enumerate(pages, 1):
        rows_html = []
        for item in chunk:
            ch = str(item.get("char") or "")
            py = str(item.get("pinyin") or "")
            rad = str(item.get("radical") or "")
            strokes = item.get("strokes", "")
            order = item.get("stroke_order") or []
            if isinstance(order, str):
                order_str = order
            else:
                order_str = " ".join(str(x) for x in order)

            cells_html = []
            for c_idx in range(total_cells):
                if c_idx == 0:
                    py_cls = "cb-py-txt is-demo"
                    ch_cls = "cb-ch is-demo"
                    py_val = py
                    ch_val = ch
                elif c_idx <= trace_count:
                    py_cls = "cb-py-txt is-trace"
                    ch_cls = "cb-ch is-trace"
                    py_val = py
                    ch_val = ch
                else:
                    py_cls = "cb-py-txt"
                    ch_cls = "cb-ch"
                    py_val = ""
                    ch_val = ""
                cells_html.append(
                    '<div class="cb-cell">'
                    '<div class="cb-py-box">'
                    '<span class="py-l1"></span><span class="py-l2"></span>'
                    f'<span class="{py_cls}">{esc(py_val)}</span>'
                    "</div>"
                    '<div class="cb-tz-box">'
                    '<span class="cb-h"></span><span class="cb-v"></span>'
                    f'<span class="{ch_cls}">{esc(ch_val)}</span>'
                    "</div>"
                    "</div>"
                )

            rows_html.append(
                '<div class="cb-row">'
                '<div class="cb-meta">'
                f'<div class="cb-meta-left">'
                f'<span><b>拼音</b> {esc(py)}</span>'
                f'<span><b>部首</b> {esc(rad)}</span>'
                f'<span><b>笔画</b> {esc(strokes)}</span>'
                "</div>"
                f'<div class="cb-meta-right"><b>笔顺：</b><span class="cb-order">{esc(order_str)}</span></div>'
                "</div>"
                f'<div class="cb-grid" style="--cells:{total_cells}">{"".join(cells_html)}</div>'
                "</div>"
            )

        pages_html.append(
            f'<div class="a4-page cb-page">'
            f'<h1 class="cb-title">{esc(title)}</h1>'
            f'<div class="cb-rows">{"".join(rows_html)}</div>'
            f'<div class="cb-footer"><span></span><span>{p_idx}/{total_pages}</span></div>'
            "</div>"
        )

    toolbar_extra = (
        '<button type="button" class="tb-btn" id="themeBtn" onclick="toggleTheme()">切换经典黑框</button>'
        '<button type="button" class="tb-btn" id="shadeBtn" onclick="cycleShade()">描红深浅：适中</button>'
    )

    body_cls = "theme-black" if theme == "black" else "theme-green"

    css = """
    body.theme-green {
      --cb-border: #5da678;
      --cb-dash: #b5ddc3;
      --cb-bg: #f3faf5;
      --cb-meta: #3d7553;
    }
    body.theme-black {
      --cb-border: #444444;
      --cb-dash: #c2c2c2;
      --cb-bg: #f6f6f6;
      --cb-meta: #444444;
    }
    body { --trace-alpha: 0.28; }
    body.shade-light { --trace-alpha: 0.18; }
    body.shade-dark { --trace-alpha: 0.42; }

    .cb-page { display: flex; flex-direction: column; min-height: 277mm; }
    .cb-title {
      text-align: center; font-size: 19px; font-weight: 700; color: #111;
      font-family: "Songti SC", "SimSun", "STSong", serif;
      margin: 0 0 12px; letter-spacing: 0.06em;
    }
    .cb-rows { display: flex; flex-direction: column; gap: 7px; flex: 1; }
    .cb-row { break-inside: avoid; page-break-inside: avoid; border: 1.2px solid var(--cb-border); }

    .cb-meta {
      display: flex; align-items: center; justify-content: space-between; gap: 10px;
      background: var(--cb-bg); border-bottom: 1px solid var(--cb-border);
      padding: 2.5px 8px; font-size: 10.5px; color: var(--cb-meta); line-height: 1.3;
    }
    .cb-meta-left { display: flex; gap: 10px; flex-shrink: 0; }
    .cb-meta-left b, .cb-meta-right b { font-weight: 600; opacity: 0.85; }
    .cb-meta-right { flex: 1; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; text-align: left; border-left: 1px solid var(--cb-dash); padding-left: 8px; }
    .cb-order { letter-spacing: 0.08em; color: #333; font-size: 11px; }

    .cb-grid { display: grid; grid-template-columns: repeat(var(--cells, 11), minmax(0, 1fr)); }
    .cb-cell { border-right: 1px solid var(--cb-border); }
    .cb-cell:last-child { border-right: none; }

    .cb-py-box {
      position: relative; height: 18px; border-bottom: 1px solid var(--cb-border);
      display: flex; align-items: center; justify-content: center; overflow: hidden;
    }
    .py-l1 { position: absolute; left: 0; right: 0; top: 6px; border-top: 0.6px dashed var(--cb-dash); }
    .py-l2 { position: absolute; left: 0; right: 0; top: 12px; border-top: 0.6px dashed var(--cb-dash); }
    .cb-py-txt {
      position: relative; z-index: 1; font-size: 11.5px; line-height: 1;
      font-family: "PingFang SC", Arial, sans-serif;
    }
    .cb-py-txt.is-demo { color: #1a1a1a; }
    .cb-py-txt.is-trace { color: rgba(26, 26, 26, var(--trace-alpha)); }

    .cb-tz-box {
      position: relative; aspect-ratio: 1 / 1; width: 100%;
      display: flex; align-items: center; justify-content: center; background: #fff;
    }
    .cb-h { position: absolute; left: 0; right: 0; top: 50%; border-top: 0.8px dashed var(--cb-dash); }
    .cb-v { position: absolute; top: 0; bottom: 0; left: 50%; border-left: 0.8px dashed var(--cb-dash); }
    .cb-ch {
      position: relative; z-index: 1;
      font-family: "Kaiti SC", "STKaiti", "KaiTi", "BiauKai", "DFKai-SB", "AR PL UKai CN", serif;
      font-size: 36px; line-height: 1; font-weight: 400;
    }
    .cb-ch.is-demo { color: #111111; }
    .cb-ch.is-trace { color: rgba(17, 17, 17, var(--trace-alpha)); }

    .cb-footer {
      margin-top: auto; padding-top: 6px; display: flex; justify-content: space-between;
      font-size: 11px; color: #777;
    }
    """

    js = """
    function toggleTheme() {
      const isBlack = document.body.classList.toggle("theme-black");
      document.body.classList.toggle("theme-green", !isBlack);
      const btn = document.getElementById("themeBtn");
      if (btn) btn.textContent = isBlack ? "切换护眼绿框" : "切换经典黑框";
    }
    const SHADES = [
      { cls: "", label: "描红深浅：适中" },
      { cls: "shade-light", label: "描红深浅：偏浅" },
      { cls: "shade-dark", label: "描红深浅：偏深" },
    ];
    let shadeIdx = 0;
    function cycleShade() {
      shadeIdx = (shadeIdx + 1) % SHADES.length;
      document.body.classList.remove("shade-light", "shade-dark");
      if (SHADES[shadeIdx].cls) document.body.classList.add(SHADES[shadeIdx].cls);
      const btn = document.getElementById("shadeBtn");
      if (btn) btn.textContent = SHADES[shadeIdx].label;
    }
    """

    return wrap_document(title, "".join(pages_html), css, js, toolbar_extra, body_cls)


# ---------------------------------------------------------------------------
# 通用 A4 外壳模板
# ---------------------------------------------------------------------------

def wrap_document(
    title: str,
    body_html: str,
    extra_css: str,
    extra_js: str,
    toolbar_extra: str = "",
    body_cls: str = "",
) -> str:
    cls_attr = f' class="{body_cls}"' if body_cls else ""
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<style>
* {{ box-sizing: border-box; }}
html {{ background: #eef0f4; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
body {{
  margin: 0;
  color: #1d1d1f;
  font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  -webkit-font-smoothing: antialiased;
}}
.top-bar {{
  position: sticky; top: 0; z-index: 20;
  display: flex; justify-content: center; align-items: center; gap: 10px;
  padding: 10px 16px; background: rgba(255,255,255,0.92);
  backdrop-filter: blur(8px); border-bottom: 1px solid #e2e5ea;
}}
.tb-btn {{
  appearance: none; border: 1px solid #cfd4dc; background: #fff; color: #333;
  font-size: 13px; font-weight: 500; padding: 6px 13px; border-radius: 7px; cursor: pointer;
  transition: all 0.15s ease;
}}
.tb-btn:hover {{ border-color: #0066cc; color: #0066cc; background: #eef5fc; }}
.tb-btn.primary {{ background: #0066cc; border-color: #0066cc; color: #fff; font-weight: 600; }}
.tb-btn.primary:hover {{ background: #0052a3; color: #fff; }}

.pages-wrap {{ padding: 20px 12px 40px; display: flex; flex-direction: column; align-items: center; gap: 20px; }}
.a4-page {{
  width: 210mm; min-height: 297mm; background: #ffffff;
  padding: 13mm 15mm 12mm;
  box-shadow: 0 3px 18px rgba(0, 0, 0, 0.08);
  border-radius: 4px;
}}

{extra_css}

@page {{ size: A4 portrait; margin: 10mm 12mm 10mm; }}
@media print {{
  html, body {{ background: #ffffff; }}
  .top-bar {{ display: none !important; }}
  .pages-wrap {{ padding: 0; gap: 0; display: block; }}
  .a4-page {{
    width: auto; min-height: 0; margin: 0; padding: 0;
    box-shadow: none; border-radius: 0;
    break-after: page; page-break-after: always;
  }}
  .a4-page:last-child {{ break-after: auto; page-break-after: auto; }}
  .en-page, .cb-page {{ min-height: 274mm; }}
}}
</style>
</head>
<body{cls_attr}>
<div class="top-bar">
  {toolbar_extra}
  <button type="button" class="tb-btn primary" onclick="window.print()">打印 / 存为 PDF</button>
</div>
<div class="pages-wrap">
{body_html}
</div>
<script>
{extra_js}
</script>
</body>
</html>
"""


def main():
    ap = argparse.ArgumentParser(description="将小学课本词语表/单词表/生字表 JSON 渲染为 A4 打印版 HTML（及可选 PDF）")
    ap.add_argument("input", help="输入 JSON 文件路径")
    ap.add_argument("-o", "--out", default="", help="输出 HTML 路径")
    ap.add_argument("--pdf", action="store_true", help="同时导出 A4 PDF")
    ap.add_argument("--pdf-out", default="", help="指定 PDF 输出路径")
    a = ap.parse_args()

    src = pathlib.Path(a.input)
    if not src.exists():
        sys.exit(f"找不到输入文件：{src}")

    data = json.loads(src.read_text(encoding="utf-8"))
    ws_type = (data.get("type") or "").strip().lower()
    if ws_type == "cn_vocab":
        html_text = render_cn_vocab(data)
    elif ws_type == "en_dictation":
        html_text = render_en_dictation(data)
    elif ws_type == "cn_copybook":
        html_text = render_cn_copybook(data)
    else:
        sys.exit(f"不支持的练习单类型：{ws_type}（仅支持 cn_vocab / en_dictation / cn_copybook）")

    out = pathlib.Path(a.out) if a.out else src.with_suffix(".html")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_text, encoding="utf-8")
    print(out)

    if a.pdf or a.pdf_out:
        pdf_out = pathlib.Path(a.pdf_out) if a.pdf_out else out.with_suffix(".pdf")
        if export_pdf(out, pdf_out):
            print(pdf_out)


if __name__ == "__main__":
    main()
