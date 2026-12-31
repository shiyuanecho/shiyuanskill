#!/usr/bin/env python3
"""JSON 驱动的纯离线零依赖交互 SVG 动态演示生成器。

设计原则：
- 数据（JSON）与渲染模板分离：智能体只负责解题验算与输出参数 JSON，本脚本产出纯白底单文件 HTML（约 18–26 KB，零 CDN、零外部库）。
- 四大内置数学/物理引擎：
  1. function : 一次函数 / 反比例函数 / 二次函数（含交点与参数滑块）
  2. motion   : 行程相遇追及 / 数轴双动点 / 几何动点面积变化（含播放与暂停）
  3. circuit  : 串联 / 并联动态电路 + 滑动变阻器 + 欧姆定律实时电流表指针
  4. solid3d  : 纯 SVG + 原生 JS 旋转投影 3D 线框（正方体/长方体/三棱柱/四棱锥/自定义，支持拖拽旋转、三视图、辅助线/截面/外接球开关、棱上动点与实时体积）
- 内置教学设计：左步右图双栏、先猜后看预测校验、图元分层开关、多问联动高亮、拖动回原题条件亮绿勾、末尾 1 道纸上微变式题与折叠参考答案。

用法：
    python3 interactive_demo.py --spec '<JSON>' -o output.html
    python3 interactive_demo.py --spec-file spec.json -o output.html
    python3 interactive_demo.py --self-test --out-dir /tmp/demo_test
"""

import argparse
import html
import json
import pathlib
import sys

VALID_ENGINES = ("function", "motion", "circuit", "solid3d")


def esc(s: str) -> str:
    return html.escape(str(s or ""), quote=True)


def validate_spec(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ValueError("spec 必须是 JSON 对象")
    engine = str(spec.get("engine") or "").strip().lower()
    if engine not in VALID_ENGINES:
        raise ValueError(f"engine 必须是 {VALID_ENGINES} 之一，当前为: {engine!r}")
    title = str(spec.get("title") or "").strip()
    if not title:
        raise ValueError("缺少必填字段 title")
    params = spec.get("params")
    if not isinstance(params, dict):
        raise ValueError("缺少必填对象 params")
    return spec


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__PAGE_TITLE__</title>
<style>
:root {
  --bg: #f6f8fa;
  --card: #ffffff;
  --subtle: #f3f5f8;
  --border: #e5e7eb;
  --border-strong: #d1d5db;
  --text: #111827;
  --text-2: #4b5563;
  --text-3: #6b7280;
  --blue: #0066cc;
  --blue-soft: #eff6ff;
  --blue-border: #bfdbfe;
  --green: #1e7a52;
  --green-soft: #ecfdf5;
  --green-border: #a7f3d0;
  --amber: #b45309;
  --amber-soft: #fffbeb;
  --amber-border: #fde68a;
  --red: #c63b3b;
  --red-soft: #fef2f2;
  --red-border: #fecaca;
  --font: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
  --mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
* { box-sizing: border-box; }
html, body { margin: 0; padding: 0; background: var(--bg); color: var(--text); font-family: var(--font); -webkit-font-smoothing: antialiased; }
.app {
  max-width: 1220px; margin: 0 auto; padding: 14px 16px 24px;
  display: grid; grid-template-columns: 356px minmax(0, 1fr); gap: 14px; align-items: start;
}
.col-left, .col-right { display: flex; flex-direction: column; gap: 12px; min-width: 0; }
.card {
  background: var(--card); border: 1px solid var(--border); border-radius: 14px;
  padding: 15px 17px; box-shadow: 0 1px 2px rgba(15,23,42,.04);
}
.pill {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 11.5px; font-weight: 650; padding: 2px 9px; border-radius: 99px;
  background: var(--blue-soft); color: var(--blue); border: 1px solid var(--blue-border);
}
.pill.green { background: var(--green-soft); color: var(--green); border-color: var(--green-border); }
.pill.amber { background: var(--amber-soft); color: var(--amber); border-color: var(--amber-border); }
.pill.red { background: var(--red-soft); color: var(--red); border-color: var(--red-border); }
.head-meta { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-bottom: 6px; }
.sub-txt { font-size: 12px; color: var(--text-3); }
h1 { margin: 0 0 8px; font-size: 18px; line-height: 1.35; font-weight: 700; }
.q-box {
  font-size: 13.2px; line-height: 1.65; color: var(--text-2);
  background: var(--subtle); border-radius: 10px; padding: 10px 12px;
}
.sec-title {
  font-size: 13px; font-weight: 700; color: var(--text);
  margin: 0 0 9px; display: flex; align-items: center; justify-content: space-between; gap: 8px;
}
.pred-prompt { font-size: 13.2px; color: var(--text); line-height: 1.6; margin-bottom: 9px; }
.pred-opts { display: flex; flex-wrap: wrap; gap: 7px; }
.btn {
  height: 31px; padding: 0 12px; border-radius: 9px; font-family: var(--font);
  font-size: 12.5px; font-weight: 600; cursor: pointer;
  border: 1px solid var(--border-strong); background: var(--card); color: var(--text);
  display: inline-flex; align-items: center; justify-content: center; gap: 5px;
  transition: border-color .14s, background .14s, color .14s;
}
.btn:hover { border-color: var(--blue); color: var(--blue); }
.btn.on { background: var(--text); border-color: var(--text); color: #ffffff; }
.btn.blue { background: var(--blue); border-color: var(--blue); color: #ffffff; }
.btn.ok { background: var(--green-soft); border-color: var(--green); color: var(--green); }
.btn.wrong { background: var(--red-soft); border-color: var(--red); color: var(--red); }
.btn:disabled { opacity: .4; cursor: default; }
.btn-sm { height: 27px; padding: 0 10px; font-size: 12px; border-radius: 8px; }
.pred-fb {
  margin-top: 9px; padding: 9px 11px; border-radius: 9px; font-size: 12.6px; line-height: 1.6;
  display: none;
}
.pred-fb.show { display: block; }
.pred-fb.ok { background: var(--green-soft); color: var(--green); border: 1px solid var(--green-border); }
.pred-fb.warn { background: var(--amber-soft); color: var(--amber); border: 1px solid var(--amber-border); }

.step-tabs { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.step-title { font-size: 14px; font-weight: 700; color: var(--text); margin: 0 0 6px; }
.step-body { font-size: 13.2px; line-height: 1.72; color: var(--text-2); white-space: pre-line; }
.step-nav { display: flex; justify-content: space-between; align-items: center; margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border); }

.practice-q { font-size: 13px; line-height: 1.65; color: var(--text); margin-bottom: 8px; }
details.ans { border: 1px solid var(--border); border-radius: 9px; background: var(--subtle); padding: 7px 11px; }
details.ans summary { cursor: pointer; font-size: 12.5px; font-weight: 600; color: var(--blue); user-select: none; }
details.ans .ans-txt { margin-top: 7px; font-size: 12.8px; line-height: 1.65; color: var(--text-2); white-space: pre-line; }

/* 右侧互动主画布 */
.canvas-card { padding: 0; overflow: hidden; }
.canvas-top {
  display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap;
  padding: 10px 14px; background: var(--subtle); border-bottom: 1px solid var(--border);
}
.layer-bar, .view-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.tog {
  height: 26px; padding: 0 9px; border-radius: 99px; font-size: 12px; font-weight: 600;
  font-family: var(--font); cursor: pointer;
  border: 1px solid var(--border-strong); background: var(--card); color: var(--text-2);
}
.tog.on { background: var(--blue-soft); border-color: var(--blue); color: var(--blue); }
.svg-stage {
  position: relative; background: #ffffff;
  display: flex; align-items: center; justify-content: center;
  min-height: 390px; user-select: none;
}
.svg-stage.draggable { cursor: grab; touch-action: none; }
.svg-stage.draggable:active { cursor: grabbing; }
.svg-stage svg { width: 100%; height: auto; max-height: 455px; display: block; }
.svg-stage svg text { paint-order: stroke; stroke: #ffffff; stroke-width: 3.5px; stroke-linejoin: round; }
.drag-tip {
  position: absolute; top: 10px; right: 12px;
  font-size: 11.5px; color: var(--text-3); background: rgba(255,255,255,.9);
  border: 1px solid var(--border); border-radius: 99px; padding: 2px 9px; pointer-events: none;
}
.canvas-dock {
  padding: 12px 15px 14px; border-top: 1px solid var(--border); background: #fafbfc;
  display: flex; flex-direction: column; gap: 10px;
}
.sliders-wrap { display: flex; flex-direction: column; gap: 8px; }
.slider-row {
  display: grid; grid-template-columns: 116px minmax(0, 1fr) 74px; gap: 10px; align-items: center;
}
.sl-lbl { font-size: 12.5px; font-weight: 650; color: var(--text); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.sl-val { font-size: 12.5px; font-weight: 700; font-family: var(--mono); color: var(--blue); text-align: right; }
input[type="range"] { width: 100%; accent-color: var(--blue); cursor: pointer; }
.dock-actions { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
.dock-btns { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.target-badge {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 12px; font-weight: 650; padding: 3px 10px; border-radius: 99px;
  background: var(--subtle); color: var(--text-3); border: 1px solid var(--border);
  transition: all .16s;
}
.target-badge.hit {
  background: var(--green-soft); color: var(--green); border-color: var(--green);
}
.target-badge.warn {
  background: var(--red-soft); color: var(--red); border-color: var(--red);
}
.telemetry {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(135px, 1fr)); gap: 8px;
}
.tel-box {
  background: var(--card); border: 1px solid var(--border); border-radius: 10px;
  padding: 8px 11px; min-width: 0;
}
.tel-k { font-size: 11px; color: var(--text-3); margin-bottom: 2px; }
.tel-v { font-size: 14px; font-weight: 700; font-family: var(--mono); color: var(--text); word-break: break-word; }
.tel-v.blue { color: var(--blue); }
.tel-v.green { color: var(--green); }
.tel-v.red { color: var(--red); }
.tel-v.amber { color: var(--amber); }

@media (max-width: 860px) {
  .app { grid-template-columns: 1fr; }
  .col-right { order: -1; }
}
@keyframes dashFlow {
  from { stroke-dashoffset: 24; }
  to { stroke-dashoffset: 0; }
}
.flow-anim { animation: dashFlow var(--flow-dur, 1.2s) linear infinite; }
</style>
</head>
<body>
<div class="app">
  <aside class="col-left">
    <div class="card">
      <div class="head-meta">
        <span class="pill">交互动态演示</span>
        <span class="sub-txt" id="subTitle"></span>
      </div>
      <h1 id="mainTitle"></h1>
      <div class="q-box" id="questionBox"></div>
    </div>

    <div class="card" id="predictCard" style="display:none">
      <div class="sec-title"><span>先猜后看 · 检验直觉</span><span class="pill amber">先选再验</span></div>
      <div class="pred-prompt" id="predPrompt"></div>
      <div class="pred-opts" id="predOpts"></div>
      <div class="pred-fb" id="predFb"></div>
    </div>

    <div class="card" id="stepsCard" style="display:none">
      <div class="sec-title"><span>分步联动讲解</span><span class="sub-txt" id="stepCounter"></span></div>
      <div class="step-tabs" id="stepTabs"></div>
      <div class="step-title" id="stepTitle"></div>
      <div class="step-body" id="stepBody"></div>
      <div class="step-nav">
        <button type="button" class="btn btn-sm" id="prevStepBtn">← 上一步</button>
        <button type="button" class="btn btn-sm blue" id="nextStepBtn">下一步 →</button>
      </div>
    </div>

    <div class="card" id="practiceCard" style="display:none">
      <div class="sec-title"><span>关掉动画 · 纸上做一题验收</span><span class="pill green">动笔才算会</span></div>
      <div class="practice-q" id="practiceQ"></div>
      <details class="ans">
        <summary>独立写完再点开核对参考答案</summary>
        <div class="ans-txt" id="practiceA"></div>
      </details>
    </div>
  </aside>

  <section class="col-right">
    <div class="card canvas-card">
      <div class="canvas-top">
        <div class="layer-bar" id="layerBar"></div>
        <div class="view-bar" id="viewBar"></div>
      </div>
      <div class="svg-stage" id="svgStage">
        <svg id="stageSvg" viewBox="0 0 640 420" xmlns="http://www.w3.org/2000/svg"></svg>
        <span class="drag-tip" id="dragTip" style="display:none">按住画面拖动可旋转视角</span>
      </div>
      <div class="canvas-dock">
        <div class="sliders-wrap" id="slidersWrap"></div>
        <div class="dock-actions">
          <div class="dock-btns" id="dockBtns"></div>
          <span class="target-badge" id="targetBadge" style="display:none"></span>
        </div>
        <div class="telemetry" id="telemetryBox"></div>
      </div>
    </div>
  </section>
</div>

<script>
"use strict";
const SPEC = __SPEC_JSON__;
const $ = (s) => document.querySelector(s);
const escHtml = (s) => String(s == null ? "" : s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");
const fmt = (n, d = 2) => {
  if (!Number.isFinite(n)) return "—";
  const r = Number(n.toFixed(d));
  return Object.is(r, -0) ? "0" : String(r);
};

const appState = {
  step: 0,
  layers: {},
  values: {},
  playing: false,
  rafId: 0,
  lastTs: 0,
  cam: { yaw: -0.62, pitch: 0.42 },
};

/* ---------- 左侧教学外壳渲染 ---------- */
function initShell() {
  $("#mainTitle").textContent = SPEC.title || "交互动态演示";
  $("#subTitle").textContent = SPEC.subtitle || "";
  $("#questionBox").textContent = SPEC.question || "";

  if (SPEC.predict && SPEC.predict.prompt && Array.isArray(SPEC.predict.options) && SPEC.predict.options.length) {
    $("#predictCard").style.display = "";
    $("#predPrompt").textContent = SPEC.predict.prompt;
    const optsEl = $("#predOpts");
    optsEl.innerHTML = SPEC.predict.options.map((op, i) =>
      `<button type="button" class="btn btn-sm" data-pred="${i}">${escHtml(op)}</button>`
    ).join("");
    optsEl.addEventListener("click", (e) => {
      const b = e.target.closest("[data-pred]");
      if (!b) return;
      const pick = Number(b.dataset.pred);
      const ans = Number(SPEC.predict.answerIndex);
      const ok = pick === ans;
      optsEl.querySelectorAll("[data-pred]").forEach((btn, idx) => {
        btn.classList.remove("ok", "wrong");
        if (idx === ans) btn.classList.add("ok");
        else if (idx === pick && !ok) btn.classList.add("wrong");
      });
      const fb = $("#predFb");
      fb.className = "pred-fb show " + (ok ? "ok" : "warn");
      fb.textContent = (ok ? "猜对了：" : "直觉有偏差：") + (SPEC.predict.explain || "拖动右侧滑块亲自验证一下变化过程。");
    });
  }

  if (Array.isArray(SPEC.steps) && SPEC.steps.length) {
    $("#stepsCard").style.display = "";
    const renderSteps = () => {
      const list = SPEC.steps;
      const idx = Math.max(0, Math.min(list.length - 1, appState.step));
      appState.step = idx;
      $("#stepCounter").textContent = `第 ${idx + 1} / ${list.length} 步`;
      $("#stepTabs").innerHTML = list.map((st, i) =>
        `<button type="button" class="btn btn-sm${i === idx ? " on" : ""}" data-step="${i}">${escHtml(st.label || ("步骤 " + (i + 1)))}</button>`
      ).join("");
      $("#stepTitle").textContent = list[idx].title || "";
      $("#stepBody").textContent = list[idx].body || "";
      $("#prevStepBtn").disabled = idx === 0;
      $("#nextStepBtn").disabled = idx === list.length - 1;
      renderEngine();
    };
    $("#stepTabs").addEventListener("click", (e) => {
      const b = e.target.closest("[data-step]");
      if (!b) return;
      appState.step = Number(b.dataset.step);
      renderSteps();
    });
    $("#prevStepBtn").addEventListener("click", () => { if (appState.step > 0) { appState.step--; renderSteps(); } });
    $("#nextStepBtn").addEventListener("click", () => { if (appState.step < SPEC.steps.length - 1) { appState.step++; renderSteps(); } });
    appState._renderSteps = renderSteps;
  }

  if (SPEC.practice && SPEC.practice.question) {
    $("#practiceCard").style.display = "";
    $("#practiceQ").textContent = SPEC.practice.question;
    $("#practiceA").textContent = SPEC.practice.answer || "请对照上方规律自行验算。";
  }
}

function mountLayers(defs) {
  defs.forEach((d) => { if (appState.layers[d.id] === undefined) appState.layers[d.id] = !!d.on; });
  const bar = $("#layerBar");
  const draw = () => {
    bar.innerHTML = defs.map((d) =>
      `<button type="button" class="tog${appState.layers[d.id] ? " on" : ""}" data-layer="${escHtml(d.id)}">${escHtml(d.label)}</button>`
    ).join("");
  };
  draw();
  bar.onclick = (e) => {
    const b = e.target.closest("[data-layer]");
    if (!b) return;
    appState.layers[b.dataset.layer] = !appState.layers[b.dataset.layer];
    draw();
    renderEngine();
  };
}

function mountSliders(defs, onSnapTarget, onReset, extraBtnsHtml) {
  const wrap = $("#slidersWrap");
  wrap.innerHTML = defs.map((s) =>
    `<div class="slider-row">
      <span class="sl-lbl">${escHtml(s.label)}</span>
      <input type="range" data-sl="${escHtml(s.key)}" min="${s.min}" max="${s.max}" step="${s.step}" value="${appState.values[s.key]}">
      <span class="sl-val" id="slv_${escHtml(s.key)}">${fmt(appState.values[s.key], s.digits || 2)}${escHtml(s.unit || "")}</span>
    </div>`
  ).join("");
  wrap.querySelectorAll("input[data-sl]").forEach((inp) => {
    inp.addEventListener("input", () => {
      const k = inp.dataset.sl;
      const d = defs.find((x) => x.key === k);
      appState.values[k] = Number(inp.value);
      const vEl = $("#slv_" + k);
      if (vEl) vEl.textContent = fmt(appState.values[k], (d && d.digits) || 2) + ((d && d.unit) || "");
      renderEngine();
    });
  });

  const btns = $("#dockBtns");
  btns.innerHTML = (extraBtnsHtml || "") +
    (onSnapTarget ? '<button type="button" class="btn btn-sm" id="snapTargetBtn">回到原题条件</button>' : "") +
    '<button type="button" class="btn btn-sm" id="resetBtn">重置</button>';
  if (onSnapTarget && $("#snapTargetBtn")) {
    $("#snapTargetBtn").onclick = () => { onSnapTarget(); syncSliderDom(defs); renderEngine(); };
  }
  if ($("#resetBtn")) {
    $("#resetBtn").onclick = () => { onReset(); syncSliderDom(defs); renderEngine(); };
  }
}

function syncSliderDom(defs) {
  defs.forEach((s) => {
    const inp = document.querySelector(`input[data-sl="${s.key}"]`);
    if (inp) inp.value = appState.values[s.key];
    const vEl = $("#slv_" + s.key);
    if (vEl) vEl.textContent = fmt(appState.values[s.key], s.digits || 2) + (s.unit || "");
  });
}

function setTargetBadge(text, stateCls) {
  const el = $("#targetBadge");
  if (!text) { el.style.display = "none"; return; }
  el.style.display = "inline-flex";
  el.className = "target-badge" + (stateCls ? (" " + stateCls) : "");
  el.textContent = text;
}

function setTelemetry(items) {
  $("#telemetryBox").innerHTML = items.map((it) =>
    `<div class="tel-box"><div class="tel-k">${escHtml(it.k)}</div><div class="tel-v ${escHtml(it.tone || "")}">${escHtml(it.v)}</div></div>`
  ).join("");
}

/* ============================================================ 引擎 1：函数图像与参数联动 */
function setupFunction() {
  const p = SPEC.params || {};
  const sliders = Array.isArray(p.sliders) && p.sliders.length ? p.sliders : [
    { key: "a", label: "二次项系数 a", min: -2, max: 2, step: 0.25, value: p.a ?? 1, target: p.a ?? 1 },
    { key: "b", label: "一次项系数 b", min: -6, max: 6, step: 0.5, value: p.b ?? -6, target: p.b ?? -6 },
    { key: "c", label: "常数项 c", min: -6, max: 10, step: 0.5, value: p.c ?? 8, target: p.c ?? 8 },
  ];
  sliders.forEach((s) => { appState.values[s.key] = Number(s.value); });
  mountLayers([
    { id: "grid", label: "网格刻度", on: true },
    { id: "aux", label: "对称轴/渐近线", on: false },
    { id: "labels", label: "关键点标注", on: true },
  ]);
  const hasTarget = sliders.some((s) => s.target !== undefined);
  mountSliders(
    sliders,
    hasTarget ? () => { sliders.forEach((s) => { if (s.target !== undefined) appState.values[s.key] = Number(s.target); }); } : null,
    () => { sliders.forEach((s) => { appState.values[s.key] = Number(s.value); }); }
  );
  appState._fnSliders = sliders;
}

function renderFunction() {
  const p = SPEC.params || {};
  const kind = p.kind || "quadratic";
  const v = appState.values;
  const W = 640, H = 420, pad = 42;
  const xMin = p.xMin ?? -6, xMax = p.xMax ?? 8;
  const yMin = p.yMin ?? -6, yMax = p.yMax ?? 10;
  const sx = (x) => pad + ((x - xMin) / (xMax - xMin)) * (W - pad * 2);
  const sy = (y) => H - pad - ((y - yMin) / (yMax - yMin)) * (H - pad * 2);

  const evalPrimary = (x) => {
    if (kind === "linear") return (v.k ?? p.k ?? 1) * x + (v.b ?? p.b ?? 0);
    if (kind === "inverse") {
      if (Math.abs(x) < 0.08) return NaN;
      return (v.k ?? p.k ?? 3) / x;
    }
    if (kind === "vertex") {
      const a = v.a ?? p.a ?? 1, h = v.h ?? p.h ?? 0, k = v.k ?? p.k ?? 0;
      return a * (x - h) * (x - h) + k;
    }
    const a = v.a ?? p.a ?? 1, b = v.b ?? p.b ?? 0, c = v.c ?? p.c ?? 0;
    return a * x * x + b * x + c;
  };

  let svg = `<rect x="0" y="0" width="${W}" height="${H}" fill="#ffffff"/>`;
  svg += `<defs><clipPath id="fnClip"><rect x="${pad}" y="${pad}" width="${W - pad * 2}" height="${H - pad * 2}"/></clipPath></defs>`;

  if (appState.layers.grid) {
    const gxStart = Math.ceil(xMin), gxEnd = Math.floor(xMax);
    for (let x = gxStart; x <= gxEnd; x++) {
      const px = sx(x);
      svg += `<line x1="${px}" y1="${pad}" x2="${px}" y2="${H - pad}" stroke="#f1f5f9" stroke-width="1"/>`;
    }
    const gyStart = Math.ceil(yMin), gyEnd = Math.floor(yMax);
    for (let y = gyStart; y <= gyEnd; y++) {
      const py = sy(y);
      svg += `<line x1="${pad}" y1="${py}" x2="${W - pad}" y2="${py}" stroke="#f1f5f9" stroke-width="1"/>`;
    }
  }

  // 坐标轴
  const ox = sx(0), oy = sy(0);
  if (oy >= pad && oy <= H - pad) {
    svg += `<line x1="${pad}" y1="${oy}" x2="${W - pad}" y2="${oy}" stroke="#475569" stroke-width="1.5"/>`;
    svg += `<polygon points="${W - pad},${oy} ${W - pad - 7},${oy - 4} ${W - pad - 7},${oy + 4}" fill="#475569"/>`;
    svg += `<text x="${W - pad + 8}" y="${oy + 4}" font-size="12" fill="#475569" font-weight="600">x</text>`;
    for (let x = Math.ceil(xMin); x <= Math.floor(xMax); x += Math.max(1, Math.round((xMax - xMin) / 10))) {
      if (x === 0) continue;
      svg += `<line x1="${sx(x)}" y1="${oy - 3}" x2="${sx(x)}" y2="${oy + 3}" stroke="#64748b"/>`;
      svg += `<text x="${sx(x)}" y="${oy + 15}" text-anchor="middle" font-size="10.5" fill="#64748b">${x}</text>`;
    }
  }
  if (ox >= pad && ox <= W - pad) {
    svg += `<line x1="${ox}" y1="${pad}" x2="${ox}" y2="${H - pad}" stroke="#475569" stroke-width="1.5"/>`;
    svg += `<polygon points="${ox},${pad} ${ox - 4},${pad + 7} ${ox + 4},${pad + 7}" fill="#475569"/>`;
    svg += `<text x="${ox - 12}" y="${pad - 6}" font-size="12" fill="#475569" font-weight="600">y</text>`;
    for (let y = Math.ceil(yMin); y <= Math.floor(yMax); y += Math.max(1, Math.round((yMax - yMin) / 8))) {
      if (y === 0) continue;
      svg += `<line x1="${ox - 3}" y1="${sy(y)}" x2="${ox + 3}" y2="${sy(y)}" stroke="#64748b"/>`;
      svg += `<text x="${ox - 8}" y="${sy(y) + 3.5}" text-anchor="end" font-size="10.5" fill="#64748b">${y}</text>`;
    }
  }
  if (ox >= pad && ox <= W - pad && oy >= pad && oy <= H - pad) {
    svg += `<text x="${ox - 8}" y="${oy + 14}" text-anchor="end" font-size="10.5" fill="#64748b">O</text>`;
  }

  const plotCurve = (fn, color, width = 2.6, dash = "") => {
    const N = 260;
    let seg = [], paths = [];
    for (let i = 0; i <= N; i++) {
      const x = xMin + (i / N) * (xMax - xMin);
      const y = fn(x);
      if (!Number.isFinite(y) || y < yMin - 30 || y > yMax + 30) {
        if (seg.length > 1) paths.push("M " + seg.join(" L "));
        seg = [];
      } else {
        seg.push(`${sx(x).toFixed(1)} ${sy(y).toFixed(1)}`);
      }
    }
    if (seg.length > 1) paths.push("M " + seg.join(" L "));
    return paths.map((d) => `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}"${dash ? ` stroke-dasharray="${dash}"` : ""}/>`).join("");
  };

  let inner = plotCurve(evalPrimary, "#0066cc", 2.8);
  if (p.secondary && p.secondary.kind === "linear") {
    const sk = Number(p.secondary.k ?? 1), sb = Number(p.secondary.b ?? 0);
    inner += plotCurve((x) => sk * x + sb, "#b45309", 2.2, "6 4");
  }

  const tel = [];
  const keyPts = [];
  if (kind === "quadratic" || kind === "vertex") {
    const a = v.a ?? p.a ?? 1;
    const h = kind === "vertex" ? (v.h ?? p.h ?? 0) : (Math.abs(a) > 1e-6 ? -(v.b ?? p.b ?? 0) / (2 * a) : NaN);
    const k = kind === "vertex" ? (v.k ?? p.k ?? 0) : (Number.isFinite(h) ? evalPrimary(h) : NaN);
    const bVal = kind === "vertex" ? -2 * a * h : (v.b ?? p.b ?? 0);
    const cVal = kind === "vertex" ? a * h * h + k : (v.c ?? p.c ?? 0);
    if (appState.layers.aux && Number.isFinite(h)) {
      inner += `<line x1="${sx(h)}" y1="${pad}" x2="${sx(h)}" y2="${H - pad}" stroke="#b45309" stroke-width="1.5" stroke-dasharray="5 4"/>`;
    }
    if (Number.isFinite(h) && Number.isFinite(k)) keyPts.push({ x: h, y: k, lbl: `顶点(${fmt(h)}, ${fmt(k)})`, color: "#c63b3b" });
    keyPts.push({ x: 0, y: cVal, lbl: `C(0, ${fmt(cVal)})`, color: "#1e7a52" });
    let rootsTxt = "无实根";
    if (Math.abs(a) > 1e-6) {
      const disc = bVal * bVal - 4 * a * cVal;
      if (disc >= -1e-6) {
        const sq = Math.sqrt(Math.max(0, disc));
        const r1 = (-bVal - sq) / (2 * a), r2 = (-bVal + sq) / (2 * a);
        rootsTxt = Math.abs(r1 - r2) < 1e-3 ? `x = ${fmt(r1)}` : `${fmt(r1)}, ${fmt(r2)}`;
        keyPts.push({ x: r1, y: 0, lbl: `(${fmt(r1)}, 0)`, color: "#0066cc" });
        if (Math.abs(r1 - r2) >= 1e-3) keyPts.push({ x: r2, y: 0, lbl: `(${fmt(r2)}, 0)`, color: "#0066cc" });
      }
    }
    tel.push({ k: "当前函数", v: `y = ${fmt(a)}x² ${bVal >= 0 ? "+" : "−"} ${fmt(Math.abs(bVal))}x ${cVal >= 0 ? "+" : "−"} ${fmt(Math.abs(cVal))}`, tone: "blue" });
    tel.push({ k: "顶点与对称轴", v: Number.isFinite(h) ? `(${fmt(h)}, ${fmt(k)}) · x=${fmt(h)}` : "退化为直线" });
    tel.push({ k: "与 x 轴交点", v: rootsTxt, tone: "green" });
    tel.push({ k: "开口方向", v: Math.abs(a) < 1e-6 ? "直线" : (a > 0 ? "开口向上" : "开口向下") });
  } else if (kind === "inverse") {
    const k = v.k ?? p.k ?? 3;
    tel.push({ k: "反比例函数", v: `y = ${fmt(k)} / x`, tone: "blue" });
    tel.push({ k: "所在象限", v: k > 0 ? "第一、三象限" : (k < 0 ? "第二、四象限" : "退化") });
    if (p.secondary && p.secondary.kind === "linear") {
      const sk = Number(p.secondary.k ?? 1), sb = Number(p.secondary.b ?? 0);
      const disc = sb * sb + 4 * sk * k;
      if (disc >= 0 && Math.abs(sk) > 1e-6) {
        const sq = Math.sqrt(disc);
        const x1 = (-sb + sq) / (2 * sk), x2 = (-sb - sq) / (2 * sk);
        const y1 = sk * x1 + sb, y2 = sk * x2 + sb;
        keyPts.push({ x: x1, y: y1, lbl: `A(${fmt(x1)}, ${fmt(y1)})`, color: "#c63b3b" });
        keyPts.push({ x: x2, y: y2, lbl: `B(${fmt(x2)}, ${fmt(y2)})`, color: "#c63b3b" });
        tel.push({ k: "交点 A / B", v: `(${fmt(x1)},${fmt(y1)}) · (${fmt(x2)},${fmt(y2)})`, tone: "green" });
      } else {
        tel.push({ k: "交点", v: "无交点" });
      }
    }
  } else {
    const k = v.k ?? p.k ?? 1, b = v.b ?? p.b ?? 0;
    tel.push({ k: "一次函数", v: `y = ${fmt(k)}x ${b >= 0 ? "+" : "−"} ${fmt(Math.abs(b))}`, tone: "blue" });
    tel.push({ k: "与 y 轴交点", v: `(0, ${fmt(b)})` });
    tel.push({ k: "与 x 轴交点", v: Math.abs(k) > 1e-6 ? `(${fmt(-b / k)}, 0)` : "平行 x 轴" });
    keyPts.push({ x: 0, y: b, lbl: `(0, ${fmt(b)})`, color: "#1e7a52" });
  }

  if (appState.layers.labels) {
    keyPts.forEach((pt, idx) => {
      if (pt.x < xMin || pt.x > xMax || pt.y < yMin || pt.y > yMax) return;
      const px = sx(pt.x), py = sy(pt.y);
      const dy = idx % 2 === 0 ? -10 : 16;
      inner += `<circle cx="${px}" cy="${py}" r="4.5" fill="${pt.color}" stroke="#fff" stroke-width="1.5"/>`;
      inner += `<text x="${px + 7}" y="${py + dy}" font-size="11.5" font-weight="650" fill="${pt.color}">${escHtml(pt.lbl)}</text>`;
    });
  }

  svg += `<g clip-path="url(#fnClip)">${inner}</g>`;
  $("#stageSvg").innerHTML = svg;
  setTelemetry(tel);

  const sl = appState._fnSliders || [];
  const targetSl = sl.filter((s) => s.target !== undefined);
  if (targetSl.length) {
    const hit = targetSl.every((s) => Math.abs(appState.values[s.key] - Number(s.target)) < (Number(s.step) * 0.51 || 0.05));
    setTargetBadge(hit ? ("✓ " + (p.targetLabel || "符合原题条件")) : "自由探索中（可点左侧回到原题）", hit ? "hit" : "");
  }
}

/* ============================================================ 引擎 2：动点与行程追及/相遇 */
function setupMotion() {
  const p = SPEC.params || {};
  const tMax = Number(p.tMax ?? 10);
  appState.values.t = Number(p.tInit ?? 0);
  mountLayers([
    { id: "aux", label: "路程/辅助标尺", on: true },
    { id: "labels", label: "坐标与速度标注", on: true },
  ]);
  const defs = [{ key: "t", label: "经过时间 t", min: 0, max: tMax, step: Number(p.tStep ?? 0.1), value: appState.values.t, unit: p.unitTime || "s", digits: 1 }];
  const togglePlay = () => {
    appState.playing = !appState.playing;
    const pb = $("#playMotionBtn");
    if (pb) pb.textContent = appState.playing ? "暂停" : "播放动画";
    if (appState.playing) {
      appState.lastTs = performance.now();
      const tick = (now) => {
        if (!appState.playing) return;
        const dt = (now - appState.lastTs) / 1000;
        appState.lastTs = now;
        appState.values.t += dt * (tMax / 6);
        if (appState.values.t >= tMax) { appState.values.t = tMax; appState.playing = false; if ($("#playMotionBtn")) $("#playMotionBtn").textContent = "播放动画"; }
        syncSliderDom(defs);
        renderEngine();
        if (appState.playing) appState.rafId = requestAnimationFrame(tick);
      };
      appState.rafId = requestAnimationFrame(tick);
    } else if (appState.rafId) {
      cancelAnimationFrame(appState.rafId);
    }
  };
  const snapFn = p.targetT !== undefined ? () => { appState.playing = false; appState.values.t = Number(p.targetT); if ($("#playMotionBtn")) $("#playMotionBtn").textContent = "播放动画"; } : null;
  mountSliders(
    defs,
    snapFn,
    () => { appState.playing = false; appState.values.t = Number(p.tInit ?? 0); if ($("#playMotionBtn")) $("#playMotionBtn").textContent = "播放动画"; },
    '<button type="button" class="btn btn-sm blue" id="playMotionBtn">播放动画</button>'
  );
  if ($("#playMotionBtn")) $("#playMotionBtn").onclick = togglePlay;
}

function renderMotion() {
  const p = SPEC.params || {};
  const t = Number(appState.values.t || 0);
  const mode = p.mode || "track";
  const W = 640, H = 420;
  const uD = p.unitDist || "m", uT = p.unitTime || "s";

  if (mode === "triangle_area") {
    const base = Number(p.base ?? 8), height = Number(p.height ?? 6), v = Number(p.v ?? 1);
    const xP = Math.min(base, Math.max(0, v * t));
    const area = 0.5 * xP * height;
    const ox = 56, oy = 310, sc = 260 / Math.max(base, height);
    const rw = base * sc, rh = height * sc, px = ox + xP * sc;
    let svg = `<rect x="0" y="0" width="${W}" height="${H}" fill="#ffffff"/>`;
    svg += `<rect x="${ox}" y="${oy - rh}" width="${rw}" height="${rh}" fill="#f8fafc" stroke="#334155" stroke-width="2"/>`;
    svg += `<polygon points="${ox},${oy} ${px},${oy} ${ox},${oy - rh}" fill="rgba(0,102,204,.18)" stroke="#0066cc" stroke-width="2.4"/>`;
    svg += `<circle cx="${px}" cy="${oy}" r="6" fill="#c63b3b" stroke="#fff" stroke-width="2"/>`;
    if (appState.layers.labels) {
      svg += `<text x="${ox - 12}" y="${oy + 16}" font-size="12" font-weight="700" fill="#111">A</text>`;
      svg += `<text x="${ox + rw + 6}" y="${oy + 16}" font-size="12" font-weight="700" fill="#111">B</text>`;
      svg += `<text x="${ox - 12}" y="${oy - rh - 6}" font-size="12" font-weight="700" fill="#111">D</text>`;
      svg += `<text x="${px}" y="${oy + 22}" text-anchor="middle" font-size="12" font-weight="700" fill="#c63b3b">P (${fmt(xP, 1)}${uD})</text>`;
      svg += `<text x="${ox - 18}" y="${oy - rh / 2}" text-anchor="end" font-size="11.5" fill="#475569">高 ${height}</text>`;
    }
    // 右侧同步面积-时间曲线 S(t)
    const gx = 385, gy = 310, gw = 215, gh = 200;
    const tMax = Number(p.tMax ?? (base / Math.max(v, 0.1)));
    const sMax = 0.5 * base * height;
    svg += `<line x1="${gx}" y1="${gy}" x2="${gx + gw}" y2="${gy}" stroke="#475569" stroke-width="1.4"/>`;
    svg += `<line x1="${gx}" y1="${gy}" x2="${gx}" y2="${gy - gh}" stroke="#475569" stroke-width="1.4"/>`;
    svg += `<text x="${gx + gw + 6}" y="${gy + 4}" font-size="11" fill="#475569">t</text>`;
    svg += `<text x="${gx - 6}" y="${gy - gh - 6}" font-size="11" fill="#475569">面积 S</text>`;
    const tx = gx + (Math.min(t, tMax) / tMax) * (gw - 15);
    const ty = gy - (area / Math.max(sMax, 1)) * (gh - 18);
    svg += `<line x1="${gx}" y1="${gy}" x2="${gx + gw - 15}" y2="${gy - gh + 18}" stroke="#cbd5e1" stroke-width="2" stroke-dasharray="4 4"/>`;
    svg += `<line x1="${gx}" y1="${gy}" x2="${tx}" y2="${ty}" stroke="#0066cc" stroke-width="2.6"/>`;
    svg += `<circle cx="${tx}" cy="${ty}" r="5" fill="#c63b3b"/>`;
    svg += `<text x="${gx + gw / 2}" y="${gy + 30}" text-anchor="middle" font-size="12" fill="#475569">实时面积变化 S(t)</text>`;
    $("#stageSvg").innerHTML = svg;
    setTelemetry([
      { k: "时间 t", v: `${fmt(t, 1)} ${uT}`, tone: "blue" },
      { k: "底边 AP", v: `${fmt(xP, 2)} ${uD}` },
      { k: "三角形面积 S", v: `${fmt(area, 2)} ${uD}²`, tone: "green" },
    ]);
    if (p.targetT !== undefined) {
      const hit = Math.abs(t - Number(p.targetT)) < 0.15;
      setTargetBadge(hit ? ("✓ " + (p.targetLabel || "到达原题目标时刻")) : `目标时刻 t = ${fmt(Number(p.targetT), 1)}${uT}`, hit ? "hit" : "");
    }
    return;
  }

  // track 模式（相遇 / 追及 / 数轴双动点）
  const A = p.a || { name: "甲", x0: 0, v: 60, color: "#0066cc" };
  const B = p.b || { name: "乙", x0: 600, v: -40, color: "#c63b3b" };
  const xA = Number(A.x0) + Number(A.v) * t;
  const xB = Number(B.x0) + Number(B.v) * t;
  const dist = Math.abs(xA - xB);
  const tMax = Number(p.tMax ?? 10);
  const minX = p.trackMin ?? Math.min(A.x0, B.x0, A.x0 + A.v * tMax, B.x0 + B.v * tMax);
  const maxX = p.trackMax ?? Math.max(A.x0, B.x0, A.x0 + A.v * tMax, B.x0 + B.v * tMax);
  const span = Math.max(1, maxX - minX);
  const pad = 54;
  const sx = (x) => pad + ((x - minX) / span) * (W - pad * 2);
  const yTrack = 215;

  const dv = Number(A.v) - Number(B.v);
  const tMeet = Math.abs(dv) > 1e-6 ? (Number(B.x0) - Number(A.x0)) / dv : NaN;
  const hasMeet = Number.isFinite(tMeet) && tMeet >= 0 && tMeet <= tMax;
  const xMeet = hasMeet ? (Number(A.x0) + Number(A.v) * tMeet) : NaN;

  let svg = `<rect x="0" y="0" width="${W}" height="${H}" fill="#ffffff"/>`;
  svg += `<line x1="${pad}" y1="${yTrack}" x2="${W - pad}" y2="${yTrack}" stroke="#334155" stroke-width="3" stroke-linecap="round"/>`;
  for (let i = 0; i <= 5; i++) {
    const val = minX + (span * i) / 5;
    const px = sx(val);
    svg += `<line x1="${px}" y1="${yTrack - 6}" x2="${px}" y2="${yTrack + 6}" stroke="#64748b" stroke-width="1.5"/>`;
    svg += `<text x="${px}" y="${yTrack + 24}" text-anchor="middle" font-size="11.5" fill="#64748b">${fmt(val, 0)}${uD}</text>`;
  }

  if (appState.layers.aux) {
    // 已走路程彩条
    svg += `<line x1="${sx(A.x0)}" y1="${yTrack - 32}" x2="${sx(xA)}" y2="${yTrack - 32}" stroke="${A.color || '#0066cc'}" stroke-width="4" stroke-linecap="round"/>`;
    svg += `<line x1="${sx(B.x0)}" y1="${yTrack + 48}" x2="${sx(xB)}" y2="${yTrack + 48}" stroke="${B.color || '#c63b3b'}" stroke-width="4" stroke-linecap="round"/>`;
    if (hasMeet) {
      svg += `<line x1="${sx(xMeet)}" y1="${yTrack - 70}" x2="${sx(xMeet)}" y2="${yTrack + 72}" stroke="#1e7a52" stroke-width="1.6" stroke-dasharray="5 4"/>`;
      svg += `<text x="${sx(xMeet)}" y="${yTrack - 78}" text-anchor="middle" font-size="11.5" font-weight="650" fill="#1e7a52">相遇点 (${fmt(xMeet, 1)}${uD}, t=${fmt(tMeet, 1)}${uT})</text>`;
    }
    // 实时间距括号
    if (dist > 0.01) {
      const lx = Math.min(sx(xA), sx(xB)), rx = Math.max(sx(xA), sx(xB));
      svg += `<line x1="${lx}" y1="${yTrack - 115}" x2="${rx}" y2="${yTrack - 115}" stroke="#b45309" stroke-width="1.6"/>`;
      svg += `<text x="${(lx + rx) / 2}" y="${yTrack - 123}" text-anchor="middle" font-size="12" font-weight="700" fill="#b45309">当前相距 ${fmt(dist, 1)} ${uD}</text>`;
    }
  }

  // 动点 A 与 B
  svg += `<circle cx="${sx(xA)}" cy="${yTrack - 32}" r="9" fill="${A.color || '#0066cc'}" stroke="#fff" stroke-width="2"/>`;
  svg += `<circle cx="${sx(xB)}" cy="${yTrack + 48}" r="9" fill="${B.color || '#c63b3b'}" stroke="#fff" stroke-width="2"/>`;
  if (appState.layers.labels) {
    svg += `<text x="${sx(xA)}" y="${yTrack - 48}" text-anchor="middle" font-size="12.5" font-weight="700" fill="${A.color || '#0066cc'}">${escHtml(A.name)} · ${fmt(xA, 1)}${uD}</text>`;
    svg += `<text x="${sx(xB)}" y="${yTrack + 76}" text-anchor="middle" font-size="12.5" font-weight="700" fill="${B.color || '#c63b3b'}">${escHtml(B.name)} · ${fmt(xB, 1)}${uD}</text>`;
  }

  $("#stageSvg").innerHTML = svg;
  setTelemetry([
    { k: "当前时间 t", v: `${fmt(t, 1)} ${uT}`, tone: "blue" },
    { k: `${A.name} 位置`, v: `${fmt(xA, 1)} ${uD}` },
    { k: `${B.name} 位置`, v: `${fmt(xB, 1)} ${uD}` },
    { k: "两者距离", v: `${fmt(dist, 1)} ${uD}`, tone: dist < 0.5 ? "green" : "amber" },
  ]);
  const targetT = p.targetT !== undefined ? Number(p.targetT) : (hasMeet ? tMeet : NaN);
  if (Number.isFinite(targetT)) {
    const hit = Math.abs(t - targetT) < Math.max(0.12, Number(p.tStep ?? 0.1) * 0.8);
    setTargetBadge(hit ? ("✓ " + (p.targetLabel || `到达关键时刻 t = ${fmt(targetT, 1)}${uT}`)) : `拖动时间滑块观察变化`, hit ? "hit" : "");
  }
}

/* ============================================================ 引擎 3：物理动态电路 */
function setupCircuit() {
  const p = SPEC.params || {};
  appState.values.r2 = Number(p.r2Init ?? 10);
  mountLayers([
    { id: "flow", label: "电流方向动画", on: true },
    { id: "aux", label: "接入电阻高亮", on: true },
    { id: "labels", label: "电压电流标注", on: true },
  ]);
  const defs = [{
    key: "r2", label: "滑片阻值 R₂",
    min: Number(p.r2Min ?? 1), max: Number(p.r2Max ?? 20), step: Number(p.r2Step ?? 0.5),
    value: appState.values.r2, unit: " Ω", digits: 1,
  }];
  mountSliders(
    defs,
    p.r2Target !== undefined ? () => { appState.values.r2 = Number(p.r2Target); } : null,
    () => { appState.values.r2 = Number(p.r2Init ?? 10); }
  );
}

function renderCircuit() {
  const p = SPEC.params || {};
  const topo = p.topology || "series";
  const U = Number(p.u ?? 12);
  const R1 = Number(p.r1 ?? 10);
  const R2 = Math.max(0.2, Number(appState.values.r2 ?? 10));
  const r2Max = Number(p.r2Max ?? 20);
  const iMax = Number(p.iMax ?? 2.0);
  const frac = Math.max(0, Math.min(1, R2 / Math.max(r2Max, 1)));

  let I_main = 0, I1 = 0, I2 = 0, U1 = 0, U2 = 0, R_tot = 0;
  if (topo === "parallel") {
    I1 = U / R1;
    I2 = U / R2;
    I_main = I1 + I2;
    R_tot = U / I_main;
    U1 = U; U2 = U;
  } else {
    R_tot = R1 + R2;
    I_main = U / R_tot;
    I1 = I_main; I2 = I_main;
    U1 = I_main * R1; U2 = I_main * R2;
  }
  const readingI = (topo === "parallel" && p.ammeterPlacement === "r2") ? I2 : I_main;
  const overload = readingI > iMax + 1e-6;
  const flowDur = Math.max(0.35, Math.min(2.8, 1.1 / Math.max(readingI, 0.25)));

  const W = 640, H = 420;
  let svg = `<rect x="0" y="0" width="${W}" height="${H}" fill="#ffffff"/>`;

  // 标准电路回路（左侧主区 x: 60..430, 右侧电流表表盘 x: 455..615）
  if (topo === "parallel") {
    // 干路与上下双支路
    svg += `<path d="M 90 320 L 90 95 L 390 95 L 390 320 L 90 320 Z" fill="none" stroke="#1f2937" stroke-width="2.4"/>`;
    svg += `<line x1="90" y1="205" x2="390" y2="205" stroke="#1f2937" stroke-width="2.4"/>`;
    if (appState.layers.flow) {
      svg += `<path class="flow-anim" style="--flow-dur:${flowDur.toFixed(2)}s" d="M 90 320 L 90 95 L 390 95 L 390 320 L 90 320" fill="none" stroke="#0066cc" stroke-width="3" stroke-dasharray="7 17" opacity="0.65"/>`;
      svg += `<line class="flow-anim" style="--flow-dur:${(Math.max(0.35, 1.1 / Math.max(I2, 0.25))).toFixed(2)}s" x1="90" y1="205" x2="390" y2="205" stroke="#b45309" stroke-width="3" stroke-dasharray="7 17" opacity="0.65"/>`;
    }
    // R1 上支路
    svg += `<rect x="190" y="79" width="96" height="32" rx="4" fill="#ffffff" stroke="#1f2937" stroke-width="2.2"/>`;
    svg += `<text x="238" y="100" text-anchor="middle" font-size="13" font-weight="700" fill="#111">R₁ = ${fmt(R1, 1)}Ω</text>`;
    // R2 中支路滑动变阻器
    const rx0 = 178, rw = 120, px = rx0 + frac * rw;
    svg += `<rect x="${rx0}" y="189" width="${rw}" height="32" rx="4" fill="#ffffff" stroke="#1f2937" stroke-width="2.2"/>`;
    if (appState.layers.aux) {
      svg += `<rect x="${rx0}" y="189" width="${Math.max(4, frac * rw)}" height="32" rx="3" fill="rgba(180,83,9,.22)"/>`;
    }
    svg += `<line x1="${px}" y1="166" x2="${px}" y2="188" stroke="#c63b3b" stroke-width="2.6"/>`;
    svg += `<polygon points="${px},189 ${px - 5},180 ${px + 5},180" fill="#c63b3b"/>`;
    svg += `<text x="${px}" y="159" text-anchor="middle" font-size="12" font-weight="700" fill="#c63b3b">P (${fmt(R2, 1)}Ω)</text>`;
    // 电源
    svg += `<rect x="210" y="302" width="60" height="36" fill="#ffffff"/>`;
    svg += `<line x1="226" y1="304" x2="226" y2="336" stroke="#111" stroke-width="3.5"/>`;
    svg += `<line x1="248" y1="311" x2="248" y2="329" stroke="#111" stroke-width="2"/>`;
    svg += `<text x="240" y="356" text-anchor="middle" font-size="13" font-weight="700" fill="#111">电源 U = ${fmt(U, 1)} V</text>`;
    // 电流表符号
    const ax = p.ammeterPlacement === "r2" ? 136 : 136;
    const ay = p.ammeterPlacement === "r2" ? 205 : 320;
    svg += `<circle cx="${ax}" cy="${ay}" r="18" fill="#ffffff" stroke="${overload ? '#c63b3b' : '#0066cc'}" stroke-width="2.4"/>`;
    svg += `<text x="${ax}" y="${ay + 5}" text-anchor="middle" font-size="14" font-weight="700" fill="${overload ? '#c63b3b' : '#0066cc'}">A</text>`;
  } else {
    // 串联主回路
    svg += `<rect x="82" y="108" width="320" height="205" rx="6" fill="none" stroke="#1f2937" stroke-width="2.4"/>`;
    if (appState.layers.flow) {
      svg += `<rect class="flow-anim" style="--flow-dur:${flowDur.toFixed(2)}s" x="82" y="108" width="320" height="205" rx="6" fill="none" stroke="#0066cc" stroke-width="3" stroke-dasharray="7 17" opacity="0.68"/>`;
    }
    // R1 左上
    svg += `<rect x="115" y="92" width="90" height="32" rx="4" fill="#ffffff" stroke="#1f2937" stroke-width="2.2"/>`;
    svg += `<text x="160" y="113" text-anchor="middle" font-size="12.5" font-weight="700" fill="#111">R₁=${fmt(R1, 1)}Ω</text>`;
    // R2 右上滑动变阻器
    const rx0 = 248, rw = 120, px = rx0 + frac * rw;
    svg += `<rect x="${rx0}" y="92" width="${rw}" height="32" rx="4" fill="#ffffff" stroke="#1f2937" stroke-width="2.2"/>`;
    if (appState.layers.aux) {
      svg += `<rect x="${rx0}" y="92" width="${Math.max(4, frac * rw)}" height="32" rx="3" fill="rgba(180,83,9,.24)"/>`;
    }
    svg += `<line x1="${px}" y1="68" x2="${px}" y2="91" stroke="#c63b3b" stroke-width="2.6"/>`;
    svg += `<polygon points="${px},92 ${px - 5},83 ${px + 5},83" fill="#c63b3b"/>`;
    svg += `<text x="${px}" y="61" text-anchor="middle" font-size="12" font-weight="700" fill="#c63b3b">滑片 P (${fmt(R2, 1)}Ω)</text>`;
    // 电流表
    svg += `<circle cx="82" cy="210" r="19" fill="#ffffff" stroke="${overload ? '#c63b3b' : '#0066cc'}" stroke-width="2.4"/>`;
    svg += `<text x="82" y="215" text-anchor="middle" font-size="14" font-weight="700" fill="${overload ? '#c63b3b' : '#0066cc'}">A</text>`;
    // 电源
    svg += `<rect x="214" y="295" width="56" height="36" fill="#ffffff"/>`;
    svg += `<line x1="230" y1="297" x2="230" y2="329" stroke="#111" stroke-width="3.5"/>`;
    svg += `<line x1="252" y1="304" x2="252" y2="322" stroke="#111" stroke-width="2"/>`;
    svg += `<text x="242" y="348" text-anchor="middle" font-size="13" font-weight="700" fill="#111">电源 U = ${fmt(U, 1)} V</text>`;
    if (appState.layers.labels) {
      svg += `<text x="160" y="142" text-anchor="middle" font-size="11.5" font-weight="600" fill="#0066cc">U₁ = ${fmt(U1, 2)} V</text>`;
      svg += `<text x="308" y="142" text-anchor="middle" font-size="11.5" font-weight="600" fill="#b45309">U₂ = ${fmt(U2, 2)} V</text>`;
    }
  }

  // 右侧实时模拟电流表表盘
  const gx = 532, gy = 232, gr = 74;
  const maxScale = Math.max(3, Math.ceil(iMax * 1.5));
  svg += `<rect x="444" y="102" width="176" height="214" rx="14" fill="#f8fafc" stroke="${overload ? '#c63b3b' : '#e2e8f0'}" stroke-width="1.8"/>`;
  svg += `<text x="${gx}" y="128" text-anchor="middle" font-size="12.5" font-weight="700" fill="#334155">电流表实时示数</text>`;
  svg += `<path d="M ${gx - gr} ${gy} A ${gr} ${gr} 0 0 1 ${gx + gr} ${gy}" fill="none" stroke="#cbd5e1" stroke-width="8" stroke-linecap="round"/>`;
  // 安全区与超限区
  const safeAng = Math.PI * (1 - Math.min(1, iMax / maxScale));
  const sx2 = gx + gr * Math.cos(safeAng), sy2 = gy - gr * Math.sin(safeAng);
  svg += `<path d="M ${gx - gr} ${gy} A ${gr} ${gr} 0 0 1 ${sx2.toFixed(1)} ${sy2.toFixed(1)}" fill="none" stroke="#1e7a52" stroke-width="8" stroke-linecap="round" opacity="0.35"/>`;
  const ratioI = Math.min(1.05, readingI / maxScale);
  const ang = Math.PI * (1 - ratioI);
  const nx = gx + (gr - 14) * Math.cos(ang), ny = gy - (gr - 14) * Math.sin(ang);
  svg += `<line x1="${gx}" y1="${gy}" x2="${nx.toFixed(1)}" y2="${ny.toFixed(1)}" stroke="${overload ? '#c63b3b' : '#0066cc'}" stroke-width="3.2" stroke-linecap="round"/>`;
  svg += `<circle cx="${gx}" cy="${gy}" r="5.5" fill="#1f2937"/>`;
  svg += `<text x="${gx - gr}" y="${gy + 16}" text-anchor="middle" font-size="10.5" fill="#64748b">0</text>`;
  svg += `<text x="${gx + gr}" y="${gy + 16}" text-anchor="middle" font-size="10.5" fill="#64748b">${maxScale}A</text>`;
  svg += `<text x="${gx}" y="${gy + 42}" text-anchor="middle" font-size="22" font-weight="800" font-family="var(--mono)" fill="${overload ? '#c63b3b' : '#0066cc'}">${fmt(readingI, 2)} A</text>`;
  svg += `<text x="${gx}" y="${gy + 64}" text-anchor="middle" font-size="11.5" font-weight="650" fill="${overload ? '#c63b3b' : '#1e7a52'}">${overload ? `超过允许上限 ${fmt(iMax, 1)}A！` : `安全范围 ≤ ${fmt(iMax, 1)}A`}</text>`;

  $("#stageSvg").innerHTML = svg;
  const tel = topo === "parallel"
    ? [
        { k: "接入阻值 R₂", v: `${fmt(R2, 1)} Ω`, tone: "amber" },
        { k: "支路电流 I₁ / I₂", v: `${fmt(I1, 2)}A / ${fmt(I2, 2)}A`, tone: "blue" },
        { k: "干路总电流 I总", v: `${fmt(I_main, 2)} A`, tone: overload ? "red" : "green" },
        { k: "等效总电阻", v: `${fmt(R_tot, 2)} Ω` },
      ]
    : [
        { k: "接入阻值 R₂", v: `${fmt(R2, 1)} Ω`, tone: "amber" },
        { k: "电路总电阻", v: `${fmt(R_tot, 1)} Ω` },
        { k: "电流表示数 I", v: `${fmt(I_main, 2)} A`, tone: overload ? "red" : "blue" },
        { k: "分压 U₁ / U₂", v: `${fmt(U1, 2)}V / ${fmt(U2, 2)}V`, tone: "green" },
      ];
  setTelemetry(tel);

  if (overload) {
    setTargetBadge(`⚠ 超过安全电流 ${fmt(iMax, 1)} A，注意保护电路`, "warn");
  } else if (p.r2Target !== undefined) {
    const hit = Math.abs(R2 - Number(p.r2Target)) < Math.max(0.26, Number(p.r2Step ?? 0.5) * 0.51);
    setTargetBadge(hit ? ("✓ " + (p.targetLabel || `符合原题阻值 R₂ = ${fmt(Number(p.r2Target), 1)}Ω`)) : `拖动滑片观察电流变化`, hit ? "hit" : "");
  }
}

/* ============================================================ 引擎 4：纯 SVG + JS 轻量 3D 线框 */
function solidPreset(name, size) {
  const s = Number(size || 2);
  if (name === "tri_prism") {
    return {
      vertices: { A:[0,0,0], B:[s,0,0], C:[0,s,0], A1:[0,0,s], B1:[s,0,s], C1:[0,s,s] },
      edges: [["A","B"],["B","C"],["C","A"],["A1","B1"],["B1","C1"],["C1","A1"],["A","A1"],["B","B1"],["C","C1"]],
    };
  }
  if (name === "pyramid") {
    return {
      vertices: { A:[0,0,0], B:[s,0,0], C:[s,s,0], D:[0,s,0], S:[s/2,s/2,s*1.2] },
      edges: [["A","B"],["B","C"],["C","D"],["D","A"],["S","A"],["S","B"],["S","C"],["S","D"]],
    };
  }
  const lx = s, ly = name === "cuboid" ? s * 1.3 : s, lz = s;
  return {
    vertices: { A:[0,0,0], B:[lx,0,0], C:[lx,ly,0], D:[0,ly,0], A1:[0,0,lz], B1:[lx,0,lz], C1:[lx,ly,lz], D1:[0,ly,lz] },
    edges: [["A","B"],["B","C"],["C","D"],["D","A"],["A1","B1"],["B1","C1"],["C1","D1"],["D1","A1"],["A","A1"],["B","B1"],["C","C1"],["D","D1"]],
  };
}

function setupSolid3D() {
  const p = SPEC.params || {};
  $("#svgStage").classList.add("draggable");
  $("#dragTip").style.display = "";
  const hasAux = Array.isArray(p.auxLines) && p.auxLines.length > 0;
  const hasSec = Array.isArray(p.sections) && p.sections.length > 0;
  const hasSphere = !!p.sphere;
  const layers = [{ id: "labels", label: "顶点标注", on: true }];
  if (hasAux) layers.unshift({ id: "aux", label: "辅助线", on: p.showAuxInit !== false });
  if (hasSec) layers.unshift({ id: "section", label: "截面", on: true });
  if (hasSphere) layers.push({ id: "sphere", label: "外接球", on: false });
  mountLayers(layers);

  const vbar = $("#viewBar");
  const views = [
    { id: "iso", label: "默认视角", yaw: -0.62, pitch: 0.42 },
    { id: "front", label: "正视", yaw: 0, pitch: 0.02 },
    { id: "top", label: "俯视", yaw: 0, pitch: 1.52 },
    { id: "side", label: "左视", yaw: -1.57, pitch: 0.02 },
  ];
  vbar.innerHTML = views.map((vw) => `<button type="button" class="tog" data-cam="${vw.id}">${vw.label}</button>`).join("");
  vbar.onclick = (e) => {
    const b = e.target.closest("[data-cam]");
    if (!b) return;
    const hit = views.find((x) => x.id === b.dataset.cam);
    if (hit) { appState.cam.yaw = hit.yaw; appState.cam.pitch = hit.pitch; renderEngine(); }
  };

  // 鼠标与触摸拖拽旋转
  const stEl = $("#svgStage");
  let dragging = false, lx = 0, ly = 0;
  const onDown = (x, y) => { dragging = true; lx = x; ly = y; };
  const onMove = (x, y) => {
    if (!dragging) return;
    appState.cam.yaw += (x - lx) * 0.01;
    appState.cam.pitch = Math.max(-1.55, Math.min(1.55, appState.cam.pitch + (y - ly) * 0.01));
    lx = x; ly = y;
    renderEngine();
  };
  stEl.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    if (stEl.setPointerCapture) { try { stEl.setPointerCapture(e.pointerId); } catch (_) {} }
    document.body.style.userSelect = "none";
    onDown(e.clientX, e.clientY);
  });
  stEl.addEventListener("pointermove", (e) => onMove(e.clientX, e.clientY));
  const onUp = () => { dragging = false; document.body.style.userSelect = ""; };
  stEl.addEventListener("pointerup", onUp);
  stEl.addEventListener("pointercancel", onUp);

  const mp = p.movingPoint;
  if (mp) {
    appState.values.ratio = Number(mp.ratio ?? 0.5);
    const defs = [{ key: "ratio", label: `拖动动点 ${mp.name || "P"}`, min: 0.05, max: 0.95, step: 0.05, value: appState.values.ratio, digits: 2 }];
    mountSliders(
      defs,
      mp.targetRatio !== undefined ? () => { appState.values.ratio = Number(mp.targetRatio); } : null,
      () => { appState.values.ratio = Number(mp.ratio ?? 0.5); appState.cam = { yaw: -0.62, pitch: 0.42 }; }
    );
  } else {
    mountSliders([], null, () => { appState.cam = { yaw: -0.62, pitch: 0.42 }; });
  }
}

function renderSolid3D() {
  const p = SPEC.params || {};
  const base = solidPreset(p.preset || "cube", p.size || 2);
  const verts = Object.assign({}, base.vertices, p.vertices || {});
  const edges = p.edges || base.edges;

  // 求几何中心便于围绕中心旋转
  const ptsArr = Object.values(verts);
  const cx = ptsArr.reduce((s, q) => s + q[0], 0) / ptsArr.length;
  const cy = ptsArr.reduce((s, q) => s + q[1], 0) / ptsArr.length;
  const cz = ptsArr.reduce((s, q) => s + q[2], 0) / ptsArr.length;
  const maxR = Math.max(1, ...ptsArr.map((q) => Math.hypot(q[0] - cx, q[1] - cy, q[2] - cz)));

  const W = 640, H = 420;
  const scale = 148 / maxR;
  const { yaw, pitch } = appState.cam;
  const cyaw = Math.cos(yaw), syaw = Math.sin(yaw);
  const cp = Math.cos(pitch), sp = Math.sin(pitch);

  const proj = (pt) => {
    const x = pt[0] - cx, y = pt[1] - cy, z = pt[2] - cz;
    // 绕竖轴 z 转 yaw，再绕水平轴转 pitch（z 轴向上）
    const x1 = x * cyaw - y * syaw;
    const y1 = x * syaw + y * cyaw;
    const z1 = z;
    const y2 = y1 * cp - z1 * sp;
    const z2 = y1 * sp + z1 * cp;
    return { x: W / 2 + x1 * scale, y: H / 2 - z2 * scale, depth: y2 };
  };

  // 计算动点 P 坐标
  const mp = p.movingPoint;
  let mpPos = null;
  if (mp && verts[mp.from] && verts[mp.to]) {
    const r = Number(appState.values.ratio ?? mp.ratio ?? 0.5);
    const a = verts[mp.from], b = verts[mp.to];
    mpPos = [a[0] + (b[0] - a[0]) * r, a[1] + (b[1] - a[1]) * r, a[2] + (b[2] - a[2]) * r];
    verts[mp.name || "P"] = mpPos;
  }

  const pMap = {};
  Object.entries(verts).forEach(([k, q]) => { pMap[k] = proj(q); });

  let svg = `<rect x="0" y="0" width="${W}" height="${H}" fill="#ffffff"/>`;

  // 外接球（纯 SVG 经纬圆投影）
  if (appState.layers.sphere && p.sphere) {
    const sc = p.sphere.center || [cx, cy, cz];
    const sr = Number(p.sphere.radius || maxR);
    const pc = proj(sc);
    const rPx = sr * scale;
    svg += `<circle cx="${pc.x.toFixed(1)}" cy="${pc.y.toFixed(1)}" r="${rPx.toFixed(1)}" fill="rgba(0,102,204,.04)" stroke="#93c5fd" stroke-width="1.6" stroke-dasharray="5 4"/>`;
    // 赤道椭圆
    const eqPts = [];
    for (let i = 0; i <= 48; i++) {
      const th = (i / 48) * Math.PI * 2;
      const q = proj([sc[0] + sr * Math.cos(th), sc[1] + sr * Math.sin(th), sc[2]]);
      eqPts.push(`${q.x.toFixed(1)},${q.y.toFixed(1)}`);
    }
    svg += `<polyline points="${eqPts.join(" ")}" fill="none" stroke="#93c5fd" stroke-width="1.2" stroke-dasharray="3 4"/>`;
  }

  // 截面多边形
  if (appState.layers.section && Array.isArray(p.sections)) {
    p.sections.forEach((sec) => {
      const isActive = (sec.step === undefined || sec.step === appState.step);
      const pts = (sec.points || []).map((pt) => Array.isArray(pt) ? proj(pt) : pMap[pt]).filter(Boolean);
      if (pts.length >= 3) {
        const poly = pts.map((q) => `${q.x.toFixed(1)},${q.y.toFixed(1)}`).join(" ");
        svg += `<polygon points="${poly}" fill="${isActive ? 'rgba(0,102,204,.22)' : 'rgba(0,102,204,.08)'}" stroke="${isActive ? '#0066cc' : '#93c5fd'}" stroke-width="${isActive ? 2.4 : 1.3}"/>`;
      }
    });
  }

  // 动点关联平面（如平面 APC）
  if (mp && mpPos && Array.isArray(mp.faceVerts) && mp.faceVerts.length >= 2) {
    const fPts = mp.faceVerts.map((k) => pMap[k]).concat([pMap[mp.name || "P"]]).filter(Boolean);
    if (fPts.length >= 3) {
      svg += `<polygon points="${fPts.map((q) => `${q.x.toFixed(1)},${q.y.toFixed(1)}`).join(" ")}" fill="rgba(0,102,204,.18)" stroke="#0066cc" stroke-width="2"/>`;
    }
  }

  // 主体棱线（按深度区分虚实）
  const depths = edges.map(([u, w]) => (pMap[u].depth + pMap[w].depth) / 2);
  const midDepth = depths.reduce((s, d) => s + d, 0) / Math.max(1, depths.length);
  edges.forEach(([u, w], idx) => {
    const pu = pMap[u], pw = pMap[w];
    if (!pu || !pw) return;
    const back = depths[idx] > midDepth + 0.12 * maxR;
    svg += `<line x1="${pu.x.toFixed(1)}" y1="${pu.y.toFixed(1)}" x2="${pw.x.toFixed(1)}" y2="${pw.y.toFixed(1)}" stroke="${back ? '#94a3b8' : '#1e293b'}" stroke-width="${back ? 1.5 : 2.1}"${back ? ' stroke-dasharray="5 4"' : ''}/>`;
  });

  // 辅助线（支持按 step 高亮）
  if (appState.layers.aux && Array.isArray(p.auxLines)) {
    p.auxLines.forEach((ln) => {
      const u = Array.isArray(ln) ? ln[0] : ln.from;
      const w = Array.isArray(ln) ? ln[1] : ln.to;
      const pu = Array.isArray(u) ? proj(u) : pMap[u];
      const pw = Array.isArray(w) ? proj(w) : pMap[w];
      if (!pu || !pw) return;
      const isHi = (ln.step === undefined || ln.step === appState.step);
      const col = ln.color || (isHi ? "#c63b3b" : "#cbd5e1");
      svg += `<line x1="${pu.x.toFixed(1)}" y1="${pu.y.toFixed(1)}" x2="${pw.x.toFixed(1)}" y2="${pw.y.toFixed(1)}" stroke="${col}" stroke-width="${isHi ? 2.5 : 1.3}" stroke-dasharray="${ln.solid ? '' : '6 4'}"/>`;
    });
  }

  // 动点连线
  if (mp && mpPos && Array.isArray(mp.connectTo)) {
    const pp = pMap[mp.name || "P"];
    mp.connectTo.forEach((k) => {
      const pk = pMap[k];
      if (pk) svg += `<line x1="${pp.x.toFixed(1)}" y1="${pp.y.toFixed(1)}" x2="${pk.x.toFixed(1)}" y2="${pk.y.toFixed(1)}" stroke="#b45309" stroke-width="2" stroke-dasharray="5 3"/>`;
    });
  }

  // 顶点与标注（按投影质心向外放射偏移，避免遮挡棱线）
  const pVals = Object.values(pMap);
  const scx = pVals.reduce((s, q) => s + q.x, 0) / Math.max(1, pVals.length);
  const scy = pVals.reduce((s, q) => s + q.y, 0) / Math.max(1, pVals.length);
  Object.entries(pMap).forEach(([k, q]) => {
    const isMp = mp && k === (mp.name || "P");
    svg += `<circle cx="${q.x.toFixed(1)}" cy="${q.y.toFixed(1)}" r="${isMp ? 6.5 : 3.8}" fill="${isMp ? '#c63b3b' : '#111827'}" stroke="#fff" stroke-width="1.5"/>`;
    if (appState.layers.labels) {
      let vx = q.x - scx, vy = q.y - scy;
      const len = Math.hypot(vx, vy) || 1;
      const pad = isMp ? 18 : 16;
      const lx = q.x + (vx / len) * pad;
      const ly = q.y + (vy / len) * (isMp ? 16 : 14);
      svg += `<text x="${lx.toFixed(1)}" y="${ly.toFixed(1)}" text-anchor="middle" dominant-baseline="central" font-size="${isMp ? 13 : 12}" font-weight="700" fill="${isMp ? '#c63b3b' : '#1f2937'}">${escHtml(k)}</text>`;
    }
  });

  $("#stageSvg").innerHTML = svg;

  // 实时遥测数值（如动点分段长度 + 精确三棱锥体积）
  const tel = [];
  if (mp && mpPos) {
    const a = verts[mp.from], b = verts[mp.to];
    const d1 = Math.hypot(mpPos[0] - a[0], mpPos[1] - a[1], mpPos[2] - a[2]);
    const d2 = Math.hypot(b[0] - mpPos[0], b[1] - mpPos[1], b[2] - mpPos[2]);
    tel.push({ k: `${mp.from}${mp.name || "P"} 长度`, v: fmt(d1, 3), tone: "blue" });
    tel.push({ k: `${mp.name || "P"}${mp.to} 长度`, v: fmt(d2, 3) });
    if (Array.isArray(mp.tetraVerts) && mp.tetraVerts.length === 3) {
      const [v1, v2, v3] = mp.tetraVerts.map((k) => verts[k]);
      if (v1 && v2 && v3) {
        const u = [v1[0] - mpPos[0], v1[1] - mpPos[1], v1[2] - mpPos[2]];
        const v = [v2[0] - mpPos[0], v2[1] - mpPos[1], v2[2] - mpPos[2]];
        const w = [v3[0] - mpPos[0], v3[1] - mpPos[1], v3[2] - mpPos[2]];
        const det = u[0]*(v[1]*w[2] - v[2]*w[1]) - u[1]*(v[0]*w[2] - v[2]*w[0]) + u[2]*(v[0]*w[1] - v[1]*w[0]);
        const vol = Math.abs(det) / 6;
        tel.push({ k: mp.volumeLabel || "三棱锥体积 V", v: fmt(vol, 3), tone: "green" });
      }
    }
    if (mp.targetRatio !== undefined) {
      const hit = Math.abs(Number(appState.values.ratio) - Number(mp.targetRatio)) < 0.03;
      setTargetBadge(hit ? ("✓ " + (mp.targetLabel || "符合原题动点位置")) : `拖动滑块移动动点 ${mp.name || "P"}`, hit ? "hit" : "");
    }
  } else if (Array.isArray(p.metrics)) {
    p.metrics.forEach((m) => tel.push(m));
  } else {
    tel.push({ k: "当前视角", v: `水平 ${Math.round(yaw * 57.3)}° · 俯仰 ${Math.round(pitch * 57.3)}°` });
    tel.push({ k: "几何体边长", v: fmt(Number(p.size || 2), 1), tone: "blue" });
  }
  setTelemetry(tel);
}

function renderEngine() {
  if (SPEC.engine === "function") renderFunction();
  else if (SPEC.engine === "motion") renderMotion();
  else if (SPEC.engine === "circuit") renderCircuit();
  else if (SPEC.engine === "solid3d") renderSolid3D();
}

initShell();
if (SPEC.engine === "function") setupFunction();
else if (SPEC.engine === "motion") setupMotion();
else if (SPEC.engine === "circuit") setupCircuit();
else if (SPEC.engine === "solid3d") setupSolid3D();
if (appState._renderSteps) appState._renderSteps();
else renderEngine();
</script>
</body>
</html>
"""


def build_html(spec: dict) -> str:
    validate_spec(spec)
    # 防止 </script> 注入破坏内联 JSON
    safe_json = json.dumps(spec, ensure_ascii=False).replace("</", "<\\/")
    return (
        HTML_TEMPLATE
        .replace("__PAGE_TITLE__", esc(spec["title"]))
        .replace("__SPEC_JSON__", safe_json)
    )


def sample_specs() -> list[tuple[str, dict]]:
    return [
        ("demo-function.html", {
            "engine": "function",
            "title": "抛物线解析式与顶点变化",
            "subtitle": "初中数学 · 二次函数",
            "question": "抛物线 y = ax² + bx + c 经过 (2, 0)、(4, 0) 与 C(0, 8)，拖动系数观察开口、顶点和对称轴如何变化。",
            "predict": {
                "prompt": "猜一猜：把二次项系数 a 从正数拉成负数，抛物线会怎么变？",
                "options": ["开口向下翻转", "整体向右平移", "只变胖不翻转"],
                "answerIndex": 0,
                "explain": "系数 a 的正负直接决定开口方向：a > 0 开口向上，a < 0 开口向下。"
            },
            "steps": [
                {"label": "第 (1) 问", "title": "用两根式求解析式", "body": "已知与 x 轴交于 (2,0) 和 (4,0)，设 y = a(x−2)(x−4)，代入 C(0,8) 得 8a = 8，所以 a = 1，展开得 y = x² − 6x + 8。"},
                {"label": "第 (2) 问", "title": "配方求顶点与对称轴", "body": "y = (x − 3)² − 1，顶点坐标 (3, −1)，对称轴直线 x = 3。可点上方「对称轴/渐近线」开关验证。"},
            ],
            "practice": {
                "question": "关掉动画，在纸上求过 (1, 0)、(3, 0) 和 (0, 6) 的抛物线解析式及顶点坐标。",
                "answer": "设 y = a(x−1)(x−3)，代 (0,6) 得 3a = 6 → a = 2，解析式 y = 2x² − 8x + 6，顶点 (2, −2)。"
            },
            "params": {
                "kind": "quadratic",
                "xMin": -2, "xMax": 7, "yMin": -4, "yMax": 10,
                "targetLabel": "符合原题 y = x² − 6x + 8",
                "sliders": [
                    {"key": "a", "label": "系数 a", "min": -2, "max": 2, "step": 0.5, "value": 1, "target": 1},
                    {"key": "b", "label": "系数 b", "min": -8, "max": 4, "step": 0.5, "value": -6, "target": -6},
                    {"key": "c", "label": "常数 c", "min": -2, "max": 10, "step": 1, "value": 8, "target": 8},
                ]
            }
        }),
        ("demo-motion.html", {
            "engine": "motion",
            "title": "相向而行，几秒后相遇？",
            "subtitle": "小学/初中数学 · 行程相遇",
            "question": "甲从 0 m 处以 60 m/min 向右出发，乙同时从 600 m 处以 40 m/min 相向出发，观察两人间距变化与相遇时刻。",
            "predict": {
                "prompt": "猜一猜：两人的速度和是 100 m/min，600 米路程几分钟相遇？",
                "options": ["5 分钟", "6 分钟", "10 分钟"],
                "answerIndex": 1,
                "explain": "相向而行每分钟共同缩短 60 + 40 = 100 m，600 ÷ 100 = 6 分钟相遇。"
            },
            "steps": [
                {"label": "步骤 1", "title": "看速度和", "body": "甲向右每秒走 60，乙向左每秒走 40，两人合起来每分钟把距离拉近 100 米。"},
                {"label": "步骤 2", "title": "总路程 ÷ 速度和", "body": "600 ÷ (60 + 40) = 6 分钟，此时甲走到 360 米，乙也正好走到 360 米。"},
            ],
            "practice": {
                "question": "如果把乙的速度改成 20 m/min，其余不变，几分钟后两人相距 200 米（相遇前）？",
                "answer": "共需走 600 − 200 = 400 米，速度和 60 + 20 = 80 m/min，时间 = 400 ÷ 80 = 5 分钟。"
            },
            "params": {
                "mode": "track", "tMax": 8, "tInit": 0, "tStep": 0.2, "targetT": 6,
                "unitDist": "m", "unitTime": "min", "targetLabel": "恰好相遇（t = 6 min）",
                "a": {"name": "甲", "x0": 0, "v": 60, "color": "#0066cc"},
                "b": {"name": "乙", "x0": 600, "v": -40, "color": "#c63b3b"},
            }
        }),
        ("demo-circuit.html", {
            "engine": "circuit",
            "title": "移动滑片，电流表会怎么变？",
            "subtitle": "初中物理 · 动态电路",
            "question": "串联电路中电源电压 U = 12 V 保持不变，定值电阻 R₁ = 10 Ω，滑动变阻器 R₂ 最大阻值 20 Ω（允许最大电流 1.0 A）。",
            "predict": {
                "prompt": "猜一猜：把滑片 P 向右移（接入阻值 R₂ 变大）时，电流表示数会怎么变？",
                "options": ["变大", "变小", "不变"],
                "answerIndex": 1,
                "explain": "串联总电阻 R总 = R₁ + R₂ 变大，电源电压不变，由 I = U / R总 可知电流变小。"
            },
            "steps": [
                {"label": "第 (1) 问", "title": "先判电路连接与电流表对象", "body": "R₁ 与 R₂ 串联，电流表测总电流，电压不变时只需盯住总电阻 R总 = R₁ + R₂ 的变化。"},
                {"label": "第 (2) 问", "title": "求安全范围内的最小阻值", "body": "要求电流 ≤ 1.0 A，则 R总 ≥ 12 / 1.0 = 12 Ω，所以 R₂ 至少要接入 12 − 10 = 2 Ω；向右滑到 20 Ω 时最小电流为 0.4 A。"},
            ],
            "practice": {
                "question": "关掉动画，若电源仍为 12 V、R₁ = 10 Ω，测得电流表示数为 0.6 A，求此时 R₂ 接入的阻值。",
                "answer": "R总 = 12 ÷ 0.6 = 20 Ω，所以 R₂ = 20 − 10 = 10 Ω。"
            },
            "params": {
                "topology": "series", "u": 12, "r1": 10, "r2Min": 0.5, "r2Max": 20, "r2Step": 0.5,
                "r2Init": 10, "r2Target": 10, "iMax": 1.0, "targetLabel": "符合原题 R₂ = 10 Ω（I = 0.60 A）"
            }
        }),
        ("demo-solid3d.html", {
            "engine": "solid3d",
            "title": "三棱柱动点 P 与三棱锥体积",
            "subtitle": "高中数学 · 立体几何",
            "question": "直三棱柱 ABC-A₁B₁C₁ 中，AB⊥BC，AA₁ = AB = BC = 2，动点 P 在棱 A₁C₁ 上移动。观察当 A₁P = 3PC₁ 时三棱锥 B₁-APC 的体积。",
            "predict": {
                "prompt": "猜一猜：点 P 沿着棱 A₁C₁ 左右移动时，三棱锥 B₁-APC 的体积会变吗？",
                "options": ["会变大", "会变小", "始终不变"],
                "answerIndex": 2,
                "explain": "A₁C₁ 平行于底面 AC，△APC 的底 AC 与高 AA₁ 都不变，且点 B₁ 到平面 ACC₁A₁ 的距离也不变，所以体积恒等于 4/3 ≈ 1.333！"
            },
            "steps": [
                {"label": "第 (1) 问", "title": "先拖点 P 感受不变性", "body": "拖动右侧滑块移动动点 P，观察下方实时体积：无论 P 停在 A₁C₁ 哪一点，三棱锥 B₁-APC 的体积始终是 1.333（即 4/3）。"},
                {"label": "第 (2) 问", "title": "用等体积法求高与体积", "body": "把顶点换成 B₁，底面取 △APC（面积 = ½ × AC × AA₁ = 2√2），B₁ 到平面 ACC₁A₁ 的高为 √2，故 V = ⅓ × 2√2 × √2 = 4/3。"},
            ],
            "practice": {
                "question": "如果把直三棱柱的高 AA₁ 改成 3（AB = BC = 2 不变），三棱锥 B₁-APC 的体积变成多少？",
                "answer": "底面 △APC 面积变为 ½ × 2√2 × 3 = 3√2，高仍为 √2，体积 V = ⅓ × 3√2 × √2 = 2。"
            },
            "params": {
                "preset": "tri_prism", "size": 2,
                "auxLines": [{"from": "B1", "to": [1, 1, 2], "step": 1, "color": "#c63b3b"}],
                "movingPoint": {
                    "name": "P", "from": "A1", "to": "C1",
                    "ratio": 0.75, "targetRatio": 0.75, "targetLabel": "当前位 A₁P = 3PC₁",
                    "faceVerts": ["A", "C"], "connectTo": ["A", "C", "B1"],
                    "tetraVerts": ["A", "C", "B1"], "volumeLabel": "三棱锥 B₁-APC 体积"
                }
            }
        }),
    ]


def main() -> int:
    ap = argparse.ArgumentParser(description="生成纯离线 JSON 驱动的交互 SVG 动态演示页")
    ap.add_argument("--spec", help="JSON 字符串")
    ap.add_argument("--spec-file", help="JSON 文件路径")
    ap.add_argument("-o", "--out", help="输出 .html 路径")
    ap.add_argument("--self-test", action="store_true", help="生成 4 大引擎演示样本做自检")
    ap.add_argument("--out-dir", default="/tmp/shiyuan_demo_selftest", help="self-test 输出目录")
    args = ap.parse_args()

    if args.self_test:
        out_dir = pathlib.Path(args.out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        report = []
        for fn, sp in sample_specs():
            out_p = out_dir / fn
            html_str = build_html(sp)
            out_p.write_text(html_str, encoding="utf-8")
            report.append({"engine": sp["engine"], "html": str(out_p), "bytes": len(html_str.encode("utf-8"))})
        print(json.dumps({"ok": True, "samples": report}, ensure_ascii=False, indent=2))
        return 0

    if not args.out:
        ap.error("非 self-test 模式必须指定 -o/--out")
    if args.spec_file:
        spec = json.loads(pathlib.Path(args.spec_file).read_text(encoding="utf-8"))
    elif args.spec:
        spec = json.loads(args.spec)
    else:
        ap.error("必须提供 --spec 或 --spec-file")

    html_str = build_html(spec)
    out_p = pathlib.Path(args.out)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(html_str, encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "engine": spec["engine"],
        "html": str(out_p),
        "bytes": len(html_str.encode("utf-8")),
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
