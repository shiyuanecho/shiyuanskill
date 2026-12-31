#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""中小学数学精确图形参数化生成器：按数值/三角函数计算坐标生成 SVG，并可一键转成白底 2x PNG。

为什么不让模型手写 SVG 坐标：模型手写 x/y 容易把长方形比例、角度、圆饼等分、扇形角度画歪。
本脚本所有关键坐标全部由 math 公式计算，并在 checks 里给出可复核的几何自检结果（不把自检答案写进图里）。

命令行：
  python3 math_figure.py --spec '{"type":"rect","length":5,"width":3}' --out-dir /path/card.assets --name fig1 --png
  python3 math_figure.py --spec-file params.json --out-dir /path/card.assets --name fig2 --png
输出 <name>.svg（源文件，方便改数重画）和 <name>.png（供 ![图](...) 嵌入）。

支持的 type（字段见 references/figure-drawing.md）：
  rect / square、angle、triangle、number_line、ruler、fraction、grid、bar_chart、pie_chart
"""
import argparse
import html
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from svg_to_png import svg_to_png  # noqa: E402

FONT = "PingFang SC, Hiragino Sans GB, Microsoft YaHei, Arial, sans-serif"
INK = "#1f2937"
GRAY = "#64748b"
BLUE = "#1d4ed8"
BLUE_FILL = "#dbeafe"
LIGHT_LINE = "#cbd5e1"
RED = "#dc2626"
AMBER_BG = "#fef3c7"
AMBER_LINE = "#92400e"
PALETTE = ["#bfdbfe", "#fde68a", "#bbf7d0", "#fecaca", "#ddd6fe", "#a5f3fc", "#fed7aa", "#f5d0fe", "#e2e8f0", "#c7d2fe"]


def f(n):
    if abs(n - round(n)) < 1e-9:
        return str(int(round(n)))
    return ("%.4f" % n).rstrip("0").rstrip(".")


def esc(s):
    return html.escape(str(s), quote=True)


def txt(x, y, s, size=20, color=INK, anchor="middle", weight="normal", extra=""):
    return ('<text x="%s" y="%s" font-size="%s" fill="%s" text-anchor="%s" font-weight="%s" %s>%s</text>'
            % (f(x), f(y), size, color, anchor, weight, extra, esc(s)))


def line(x1, y1, x2, y2, color=INK, w=2.5, dash=""):
    d = ' stroke-dasharray="%s"' % dash if dash else ''
    return '<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="%s" stroke-width="%s" stroke-linecap="round"%s/>' % (
        f(x1), f(y1), f(x2), f(y2), color, w, d)


def right_marker(vx, vy, ux, uy, wx, wy, size=20, color=INK):
    """任意方向两单位正交向量构成的直角符号：从 (vx,vy) 出发沿 u 走 size，再沿 w 走 size，再沿 -u 回来。"""
    p1 = (vx + ux * size, vy + uy * size)
    p2 = (p1[0] + wx * size, p1[1] + wy * size)
    p3 = (vx + wx * size, vy + wy * size)
    return '<polyline points="%s,%s %s,%s %s,%s" fill="none" stroke="%s" stroke-width="2"/>' % (
        f(p1[0]), f(p1[1]), f(p2[0]), f(p2[1]), f(p3[0]), f(p3[1]), color)


def unit_vec(x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    L = math.hypot(dx, dy)
    return (dx / L, dy / L), L


def angle_deg_between(ux, uy, wx, wy):
    cross = ux * wy - uy * wx
    dot = ux * wx + uy * wy
    return abs(math.degrees(math.atan2(cross, dot)))


def poly_arc(cx, cy, r, a0_deg, a1_deg, color=INK, w=2, steps=24):
    """按圆心角公式采样折线画圆弧（避免 SVG arc sweep 方向写反），角度制，屏幕 y 向下。"""
    pts = []
    for i in range(steps + 1):
        a = math.radians(a0_deg + (a1_deg - a0_deg) * i / steps)
        pts.append("%s,%s" % (f(cx + r * math.cos(a)), f(cy + r * math.sin(a))))
    return '<polyline points="%s" fill="none" stroke="%s" stroke-width="%s"/>' % (" ".join(pts), color, w)


def fit_shift(points, pad_x=56, pad_top=64, pad_bottom=56):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    minx, maxx = min(xs), max(xs)
    miny, maxy = min(ys), max(ys)
    ox, oy = -minx + pad_x, -miny + pad_top
    W = int(math.ceil(maxx + ox + pad_x))
    H = int(math.ceil(maxy + oy + pad_bottom))
    return ox, oy, max(W, 320), max(H, 200)


def wrap_svg(W, H, body, title_text=None):
    head = ''
    if title_text:
        head = txt(W / 2, 32, title_text, size=20, weight="600")
    return ('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
            '<rect width="100%%" height="100%%" fill="#ffffff"/>'
            '<g font-family="%s">%s%s</g></svg>') % (W, H, W, H, FONT, head, body)


# ---------------------------------------------------------------- 1. 长方形 / 正方形
def build_rect(spec):
    L = float(spec.get("length", 5))
    W_u = float(spec.get("width", L if spec.get("type") == "square" else 0))
    if L <= 0 or W_u <= 0:
        raise ValueError("rect/square 的 length 和 width 必须为正数")
    unit = str(spec.get("unit", "厘米"))
    s = float(spec.get("px_per_unit", min(480.0 / L, 280.0 / W_u)))
    Lpx, Wpx = L * s, W_u * s
    x0, y0 = 100.0, 92.0
    W = int(math.ceil(x0 + Lpx + 80))
    H = int(math.ceil(y0 + Wpx + 70))
    parts = []
    parts.append('<rect x="%s" y="%s" width="%s" height="%s" fill="%s" stroke="%s" stroke-width="3"/>'
                 % (f(x0), f(y0), f(Lpx), f(Wpx), BLUE_FILL, BLUE))
    # exact right-angle marker at bottom-left (screen vectors u=(1,0) up? bottom-left rays go right and up)
    parts.append(right_marker(x0, y0 + Wpx, 1, 0, 0, -1, size=22, color=BLUE))
    ll = spec.get("length_label", (f(L) + " " + unit) if spec.get("show_labels", True) else "")
    wl = spec.get("width_label", (f(W_u) + " " + unit) if spec.get("show_labels", True) else "")
    if ll:
        parts.append(txt(x0 + Lpx / 2, y0 - 20, ll, size=23, color=BLUE, weight="600"))
    if wl:
        cy = y0 + Wpx / 2
        parts.append(txt(x0 - 34, cy, wl, size=23, color=BLUE, weight="600",
                         extra='transform="rotate(-90 %s %s)"' % (f(x0 - 34), f(cy))))
    extra = ""
    if spec.get("grid_overlay"):
        # optional light square grid only when cell square in units (cell unit = min(L,W)/k)
        pass
    ratio_err = abs((Lpx / Wpx) - (L / W_u))
    assert ratio_err < 1e-9
    checks = ["像素长宽 = %s × %s，比例 %s:%s 精确（误差 %.2e）" % (f(Lpx), f(Wpx), f(L), f(W_u), ratio_err),
              "直角符号为标准 90° 方形角标"]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


# ---------------------------------------------------------------- 2. 角
def build_angle(spec):
    deg = float(spec.get("degrees", 60))
    if not (0 < deg <= 180):
        raise ValueError("angle 的 degrees 必须在 (0, 180] 之间")
    size = float(spec.get("ray_px", 230))
    rad = math.radians(deg)
    # 屏幕坐标：第一条边水平向右，第二条边在上方逆时针张角 deg
    vx, vy = 0.0, 0.0
    p1 = (size, 0.0)
    p2 = (size * math.cos(rad), -size * math.sin(rad))
    arc_r = 56.0
    lp = (105 * math.cos(rad / 2), -105 * math.sin(rad / 2))
    right = abs(deg - 90.0) < 1e-9
    rm_pt = (24, 0)
    rm_pt2 = (24, -24) if right else None
    pts_for_bounds = [(vx, vy), p1, p2, (lp[0], lp[1])]
    if right:
        pts_for_bounds.append(rm_pt2)
    ox, oy, W, H = fit_shift(pts_for_bounds, pad_x=64, pad_top=64, pad_bottom=60)
    vx_s, vy_s = vx + ox, vy + oy
    parts = []
    parts.append(line(vx_s, vy_s, p1[0] + ox, p1[1] + oy, color=INK, w=3.5))
    parts.append(line(vx_s, vy_s, p2[0] + ox, p2[1] + oy, color=INK, w=3.5))
    if right:
        parts.append(right_marker(vx_s, vy_s, 1, 0, 0, -1, size=28))
    else:
        parts.append(poly_arc(vx_s, vy_s, arc_r, -deg, 0, color=BLUE, w=2.5))
    lbl = spec.get("label", f(deg) + "°")
    if lbl != "":
        parts.append(txt(lp[0] + ox, lp[1] + oy + 8, lbl, size=25, color=BLUE, weight="600"))
    # exact vector check of drawn rays
    u = (1.0, 0.0)
    v = (math.cos(rad), -math.sin(rad))
    real_deg = angle_deg_between(u[0], u[1], v[0], v[1])
    assert abs(real_deg - deg) < 1e-6
    checks = ["两条射线的实际夹角 = %.6f°（目标 %s°）" % (real_deg, f(deg))]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


# ---------------------------------------------------------------- 3. 三角形（按角度正弦定理精算顶点）
def build_triangle(spec):
    base = float(spec.get("base", 5.0))
    ang = spec.get("angles", [40, 60])
    if len(ang) == 2:
        A, B = float(ang[0]), float(ang[1])
        C_ang = 180.0 - A - B
    elif len(ang) == 3:
        A, B, C_ang = float(ang[0]), float(ang[1]), float(ang[2])
        if abs(A + B + C_ang - 180.0) > 1e-6:
            raise ValueError("三角形三个内角之和必须等于 180°，当前为 %s" % (A + B + C_ang))
    else:
        raise ValueError("angles 请传 [A, B] 或 [A, B, C] 角度数值")
    if A <= 0 or B <= 0 or C_ang <= 0 or base <= 0:
        raise ValueError("三角形每个内角必须大于 0°，底边长度大于 0")
    ar, br = math.radians(A), math.radians(B)
    # A=(0,0), B=(base,0)，C 由射线交点解析求出
    Cx_u = base * math.sin(br) * math.cos(ar) / math.sin(ar + br)
    Cy_u = base * math.sin(br) * math.sin(ar) / math.sin(ar + br)  # 向上为正
    if Cy_u <= 1e-9:
        raise ValueError("按给定角度无法构成有效三角形")
    # fit scale so triangle max width <= 520, height <= 320
    max_cx = max(base, Cx_u)
    min_cx = min(0.0, Cx_u)
    tri_w = max_cx - min_cx
    scale = float(spec.get("px_per_unit", min(520.0 / tri_w, 320.0 / Cy_u)))
    A_pt = (0.0, 0.0)
    B_pt = (base * scale, 0.0)
    C_pt = (Cx_u * scale, -Cy_u * scale)
    V = {"A": A_pt, "B": B_pt, "C": C_pt}

    # label anchor points for angle arcs & side labels (for exact canvas bounds)
    verts_order = [("A", "B", "C"), ("B", "C", "A"), ("C", "A", "B")]
    lbl_pts = []
    arc_paths = []
    rm_paths = []
    target_angles = {"A": A, "B": B, "C": C_ang}
    real_angles = {}
    for vname, n1, n2 in verts_order:
        vx, vy = V[vname]
        (ux, uy), l1 = unit_vec(vx, vy, V[n1][0], V[n1][1])
        (wx, wy), l2 = unit_vec(vx, vy, V[n2][0], V[n2][1])
        real = angle_deg_between(ux, uy, wx, wy)
        real_angles[vname] = real
        ang0 = math.degrees(math.atan2(uy, ux))
        ang1 = math.degrees(math.atan2(wy, wx))
        # shortest angular sweep from ang0 to ang1 inside wedge
        diff = (ang1 - ang0) % 360.0
        if diff > 180.0:
            diff -= 360.0
        assert abs(abs(diff) - real) < 1e-6, "弧线扫掠角幅值与内角不一致"
        r = min(38.0, min(l1, l2) * 0.32)
        arc_paths.append(poly_arc(vx, vy, r, ang0, ang0 + diff, color=BLUE, w=2.2))
        if abs(real - 90.0) < 1e-6:
            rm_paths.append(right_marker(vx, vy, ux, uy, wx, wy, size=min(24, min(l1, l2) * 0.18)))
        bx, by = ux + wx, uy + wy
        bl = math.hypot(bx, by)
        bvx, bvy = bx / bl, by / bl
        label_dist = min(68.0, min(l1, l2) * 0.46)
        if label_dist < 38:
            label_dist = 38
        lbl_pts.append((vx + bvx * label_dist, vy + bvy * label_dist))

    # side label positions (outward from opposite vertex)
    side_specs = [("AB", "A", "B", "C"), ("BC", "B", "C", "A"), ("CA", "C", "A", "B")]
    side_lbl_pts = []
    for sname, p1n, p2n, oppn in side_specs:
        mx = (V[p1n][0] + V[p2n][0]) / 2
        my = (V[p1n][1] + V[p2n][1]) / 2
        ux, uy = unit_vec(V[oppn][0], V[oppn][1], mx, my)[0]
        side_lbl_pts.append((mx + ux * 34, my + uy * 34))

    ox, oy, W, H = fit_shift([A_pt, B_pt, C_pt] + lbl_pts + side_lbl_pts, pad_x=54, pad_top=68, pad_bottom=56)

    def S(pt):
        return (pt[0] + ox, pt[1] + oy)

    parts = []
    pts_str = " ".join("%s,%s" % (f(V[k][0] + ox), f(V[k][1] + oy)) for k in ("A", "B", "C"))
    fill_col = BLUE_FILL if spec.get("fill", True) else "#ffffff"
    parts.append('<polygon points="%s" fill="%s" stroke="%s" stroke-width="3" stroke-linejoin="round"/>'
                 % (pts_str, fill_col, BLUE))
    # draw arcs/rm translated
    for a in arc_paths:
        parts.append(_translate_svg(a, ox, oy))
    for rmk in rm_paths:
        parts.append(_translate_svg(rmk, ox, oy))

    alabels = spec.get("angle_labels", None)
    if alabels is None:
        alabels = {"A": f(A) + "°", "B": f(B) + "°", "C": f(C_ang) + "°"}
    for (vname, _, _), lp in zip(verts_order, lbl_pts):
        if vname in alabels and alabels[vname] != "":
            lx, ly = S(lp)
            parts.append(txt(lx, ly + 7, alabels[vname], size=21, color=BLUE, weight="600"))
        # optional vertex letter outside? keep clean unless show_vertices

    slabels = spec.get("side_labels", {}) or {}
    for (sname, _, _, _), lp in zip(side_specs, side_lbl_pts):
        if sname in slabels and slabels[sname] != "":
            lx, ly = S(lp)
            parts.append(txt(lx, ly + 7, slabels[sname], size=22, color=INK, weight="600"))

    if spec.get("show_vertices"):
        offsets = {"A": (-20, 24), "B": (20, 24), "C": (0, -22)}
        for k in ("A", "B", "C"):
            parts.append(txt(V[k][0] + ox + offsets[k][0], V[k][1] + oy + offsets[k][1], k, size=19, color=GRAY, weight="600"))

    # angle checks from actual screen vectors
    A_chk = angle_deg_between(*unit_vec(*A_pt, *B_pt)[0], *unit_vec(*A_pt, *C_pt)[0])
    B_chk = angle_deg_between(*unit_vec(*B_pt, *A_pt)[0], *unit_vec(*B_pt, *C_pt)[0])
    C_chk = angle_deg_between(*unit_vec(*C_pt, *A_pt)[0], *unit_vec(*C_pt, *B_pt)[0])
    err = max(abs(A_chk - A), abs(B_chk - B), abs(C_chk - C_ang))
    assert err < 1e-6, "三角形绘制角度误差超限：%s" % err
    checks = [
        "实际三内角 = %.4f° / %.4f° / %.4f°（目标 %s° / %s° / %s°，最大误差 %.2e°）" % (A_chk, B_chk, C_chk, f(A), f(B), f(C_ang), err),
        "底边像素长度 = %s，高像素 = %s（同一比例尺 %s px/单位）" % (f(base * scale), f(Cy_u * scale), f(scale)),
    ]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks



def _translate_svg(svg_str, ox, oy):
    """平移 polyline 或 polygon 内的坐标点（仅用于本文件内部生成的纯 polyline）。"""
    m = re.search(r'points="([^"]+)"', svg_str)
    if not m:
        return svg_str
    pts = []
    for pair in m.group(1).split():
        x, y = pair.split(",")
        pts.append("%s,%s" % (f(float(x) + ox), f(float(y) + oy)))
    return svg_str[:m.start(1)] + " ".join(pts) + svg_str[m.end(1):]


# ---------------------------------------------------------------- 4. 数轴
def build_number_line(spec):
    start = float(spec.get("start", 0))
    end = float(spec.get("end", 10))
    step = float(spec.get("step", 1))
    if end <= start or step <= 0:
        raise ValueError("number_line 需满足 end > start 且 step > 0")
    count = int(round((end - start) / step))
    if count < 2 or count > 24:
        raise ValueError("number_line 刻度个数应在 3–25 个之间（当前约 %d 个）" % (count + 1))
    if abs((count * step) - (end - start)) > 1e-6:
        raise ValueError("number_line 的 (end - start) 必须能被 step 整除")
    line_w = float(spec.get("line_px", 760))
    px_per_unit = line_w / (end - start)
    x_left = 60.0
    y_axis = 170.0
    jumps = spec.get("jumps", []) or []
    max_h = 0
    jump_elems = []
    for i, j in enumerate(jumps):
        v0, v1 = float(j["from"]), float(j["to"])
        h = 54 + (i % 4) * 34
        max_h = max(max_h, h)
        xa = x_left + (v0 - start) * px_per_unit
        xb = x_left + (v1 - start) * px_per_unit
        cx = (xa + xb) / 2
        cy_ctrl = y_axis - 2 * h  # quadratic peak at t=0.5 equals y_axis - h
        col = j.get("color", BLUE)
        jump_elems.append('<path d="M %s %s Q %s %s %s %s" fill="none" stroke="%s" stroke-width="2.6"/>' % (
            f(xa), f(y_axis - 4), f(cx), f(cy_ctrl), f(xb), f(y_axis - 4), col))
        # arrowhead near end along tangent
        ang = math.atan2((y_axis - 4) - cy_ctrl, xb - cx)
        ah = 10
        p_a = (xb - ah * math.cos(ang - 0.45), y_axis - 4 - ah * math.sin(ang - 0.45))
        p_b = (xb - ah * math.cos(ang + 0.45), y_axis - 4 - ah * math.sin(ang + 0.45))
        jump_elems.append('<polygon points="%s,%s %s,%s %s,%s" fill="%s"/>' % (
            f(xb), f(y_axis - 4), f(p_a[0]), f(p_a[1]), f(p_b[0]), f(p_b[1]), col))
        peak_y = (y_axis - 4 + 2 * cy_ctrl + (y_axis - 4)) / 4
        if j.get("label", "") != "":
            lbl = j.get("label") or ("%s%s" % ("+" if v1 > v0 else "", f(v1 - v0)))
            jump_elems.append(txt(cx, peak_y - 10, lbl, size=17, color=col, weight="600"))
    extra_top = max(0.0, (max_h + 70) - y_axis)
    dy = extra_top
    y_axis2 = y_axis + dy
    # rebuild jump elems with dy offset via translate group
    W = int(math.ceil(x_left + line_w + 90))
    H = int(math.ceil(y_axis2 + 78))
    parts = [line(x_left, y_axis2, x_left + line_w + 12, y_axis2, color=INK, w=3)]
    parts.append('<polygon points="%s,%s %s,%s %s,%s" fill="%s"/>' % (
        f(x_left + line_w + 26), f(y_axis2), f(x_left + line_w + 10), f(y_axis2 - 7),
        f(x_left + line_w + 10), f(y_axis2 + 7), INK))
    for i in range(count + 1):
        v = start + i * step
        xv = x_left + (v - start) * px_per_unit
        parts.append(line(xv, y_axis2 - 9, xv, y_axis2 + 9, color=INK, w=2))
        parts.append(txt(xv, y_axis2 + 32, f(round(v, 6)), size=19))
    for pt in (spec.get("points") or []):
        v = float(pt["value"])
        xv = x_left + (v - start) * px_per_unit
        col = pt.get("color", RED)
        parts.append('<circle cx="%s" cy="%s" r="7" fill="%s"/>' % (f(xv), f(y_axis2), col))
        if pt.get("label", "") != "":
            lbl = pt.get("label") or f(v)
            parts.append(txt(xv, y_axis2 - 20, lbl, size=21, color=col, weight="600"))
    if jump_elems:
        parts.append('<g transform="translate(0 %s)">%s</g>' % (f(dy), "".join(jump_elems)))

    spacing = line_w / count
    checks = ["刻度间距 = %s px 严格相等（%d 个间隔）" % (f(spacing), count)]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


# ---------------------------------------------------------------- 5. 直尺刻度图
def build_ruler(spec):
    left_pos = float(spec.get("left_pos", 0))
    if "right_pos" in spec:
        right_pos = float(spec["right_pos"])
        if "object_length" in spec and abs((right_pos - left_pos) - float(spec["object_length"])) > 1e-6:
            raise ValueError("left_pos、right_pos 与 object_length 不一致")
    else:
        obj_len = float(spec.get("object_length", 4))
        if obj_len <= 0:
            raise ValueError("object_length 必须为正数")
        right_pos = left_pos + obj_len
    min_cm = float(spec.get("min_cm", 0))
    max_cm = float(spec.get("max_cm", math.ceil(right_pos) + 4))
    if right_pos > max_cm or left_pos < min_cm:
        raise ValueError("物体位置超出直尺刻度范围 [%s, %s]" % (min_cm, max_cm))
    span = max_cm - min_cm
    if span <= 0 or span > 30:
        raise ValueError("直尺长度范围应在 0–30 厘米之间")
    px_cm = float(spec.get("px_per_cm", 92))
    x0 = 70.0
    obj_y = 96.0
    obj_h = 38.0
    r_y = 154.0
    r_h = 108.0
    rx1 = x0 + (right_pos - min_cm) * px_cm
    lx1 = x0 + (left_pos - min_cm) * px_cm
    pad_edge = 28.0  # 尺身边框到 0 刻度与末端刻度留空，防止数字压边框
    W = int(math.ceil(x0 + span * px_cm + 60))
    H = int(math.ceil(r_y + r_h + 52))
    parts = []
    # object bar aligned exactly to left_pos & right_pos ticks
    parts.append('<rect x="%s" y="%s" width="%s" height="%s" rx="3" fill="%s" stroke="%s" stroke-width="2.5"/>'
                 % (f(lx1), f(obj_y), f(rx1 - lx1), f(obj_h), BLUE_FILL, BLUE))
    obj_label = spec.get("object_label", "铅笔")
    if obj_label:
        parts.append(txt((lx1 + rx1) / 2, obj_y - 12, obj_label, size=19, color=BLUE, weight="600"))
    # ruler body (extends pad_edge beyond end ticks)
    parts.append('<rect x="%s" y="%s" width="%s" height="%s" rx="4" fill="%s" stroke="%s" stroke-width="2.5"/>'
                 % (f(x0 - pad_edge), f(r_y), f(span * px_cm + 2 * pad_edge), f(r_h), AMBER_BG, AMBER_LINE))
    mm_start = int(round(min_cm * 10))
    mm_end = int(round(max_cm * 10))
    for mm in range(mm_start, mm_end + 1):
        pos = mm / 10.0
        xx = x0 + (pos - min_cm) * px_cm
        if mm % 10 == 0:
            tl = 34
        elif mm % 5 == 0:
            tl = 23
        else:
            tl = 12
        parts.append(line(xx, r_y, xx, r_y + tl, color=AMBER_LINE, w=1.8 if mm % 10 == 0 else 1.2))
        if mm % 10 == 0:
            parts.append(txt(xx, r_y + 56, str(int(mm // 10)), size=18, color=AMBER_LINE, weight="600"))
    parts.append(txt(x0 + span * px_cm + pad_edge - 10, r_y - 10, spec.get("unit_label", "厘米"), size=17, color=AMBER_LINE, anchor="end"))
    if spec.get("show_align_lines", True):
        parts.append(line(lx1, obj_y + obj_h, lx1, r_y + 34, color=BLUE, w=1.5, dash="4,4"))
        parts.append(line(rx1, obj_y + obj_h, rx1, r_y + 34, color=BLUE, w=1.5, dash="4,4"))
    assert abs((rx1 - lx1) - (right_pos - left_pos) * px_cm) < 1e-6
    checks = [
        "物体左端对齐刻度 %s，右端对齐刻度 %s（像素位置严格对应）" % (f(left_pos), f(right_pos)),
        "真实长度差 = %s 厘米（自检用，未印在图上，避免泄露答案）" % (f(right_pos - left_pos)),
    ]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


# ---------------------------------------------------------------- 6. 分数（圆饼或长条，可两图对比）
def _one_fraction_group(shape, m, n, anchor_x, y_top, color, show_label, custom_label):
    parts = []
    if not (2 <= n <= 20) or not (0 <= m <= n):
        raise ValueError("分数需满足 2<=分母<=20 且 0<=分子<=分母（当前 m=%s, n=%s）" % (m, n))
    if shape == "pie":
        R = 100.0
        cy = y_top + R + 10
        parts.append('<circle cx="%s" cy="%s" r="%s" fill="#ffffff" stroke="%s" stroke-width="2.5"/>' % (f(anchor_x), f(cy), f(R), INK))
        if m == n:
            parts.append('<circle cx="%s" cy="%s" r="%s" fill="%s" opacity="0.75"/>' % (f(anchor_x), f(cy), f(R), color))
        elif m > 0:
            for i in range(m):
                a0 = -math.pi / 2 + 2 * math.pi * i / n
                a1 = -math.pi / 2 + 2 * math.pi * (i + 1) / n
                x0, y0 = anchor_x + R * math.cos(a0), cy + R * math.sin(a0)
                x1, y1 = anchor_x + R * math.cos(a1), cy + R * math.sin(a1)
                large = 1 if (2 * math.pi / n) > math.pi + 1e-9 else 0
                parts.append('<path d="M %s %s L %s %s A %s %s 0 %d 1 %s %s Z" fill="%s" opacity="0.75"/>'
                             % (f(anchor_x), f(cy), f(x0), f(y0), f(R), f(R), large, f(x1), f(y1), color))
        for k in range(n):
            ak = -math.pi / 2 + 2 * math.pi * k / n
            parts.append(line(anchor_x, cy, anchor_x + R * math.cos(ak), cy + R * math.sin(ak), color=INK, w=1.8))
        parts.append('<circle cx="%s" cy="%s" r="%s" fill="none" stroke="%s" stroke-width="2.5"/>' % (f(anchor_x), f(cy), f(R), INK))
        lbl_y = cy + R + 34
    else:
        bw, bh = 330.0, 104.0
        bx, by = anchor_x - bw / 2, y_top + 60
        for k in range(m):
            parts.append('<rect x="%s" y="%s" width="%s" height="%s" fill="%s" opacity="0.75"/>'
                         % (f(bx + k * bw / n), f(by), f(bw / n), f(bh), color))
        for k in range(n + 1):
            parts.append(line(bx + k * bw / n, by, bx + k * bw / n, by + bh, color=INK, w=1.8))
        parts.append('<rect x="%s" y="%s" width="%s" height="%s" fill="none" stroke="%s" stroke-width="2.5"/>' % (f(bx), f(by), f(bw), f(bh), INK))
        lbl_y = by + bh + 34
    if custom_label is not None:
        lbl = custom_label
    else:
        lbl = ("%d/%d" % (m, n)) if show_label else ""
    if lbl != "":
        parts.append(txt(anchor_x, lbl_y, lbl, size=23, color=INK, weight="600"))
    return "".join(parts), lbl_y


def build_fraction(spec):
    shape = spec.get("shape", "pie")
    if shape not in ("pie", "bar"):
        raise ValueError("fraction 的 shape 只能是 pie 或 bar")
    n = int(spec["n"])
    m = int(spec["m"])
    show_lbl = spec.get("show_fraction_label", True)
    second = spec.get("second")
    parts = []
    if second:
        g1, y1 = _one_fraction_group(shape, m, n, 210, 78, BLUE, show_lbl, spec.get("label"))
        g2, y2 = _one_fraction_group(shape, int(second["m"]), int(second["n"]), 570, 78, RED, show_lbl, second.get("label"))
        parts.append(g1 + g2)
        if spec.get("caption1"):
            parts.append(txt(210, 56, spec["caption1"], size=18, color=BLUE))
        if spec.get("caption2"):
            parts.append(txt(570, 56, spec["caption2"], size=18, color=RED))
        W = 780
        H = int(math.ceil(max(y1, y2) + 34))
    else:
        g1, y1 = _one_fraction_group(shape, m, n, 260 if shape == "pie" else 300, 72, BLUE, show_lbl, spec.get("label"))
        parts.append(g1)
        W = 560 if shape == "pie" else 660
        H = int(math.ceil(y1 + 32))
    checks = ["圆饼/长条严格 %d 等分，涂色 %d 份（几何等分，扇形角 = %.4f°）" % (n, m, 360.0 / n)]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


# ---------------------------------------------------------------- 7. 方格坐标图
def build_grid(spec):
    cols = int(spec.get("cols", 8))
    rows = int(spec.get("rows", 6))
    cell = float(spec.get("cell_px", 44))
    if not (1 <= cols <= 30 and 1 <= rows <= 24):
        raise ValueError("grid 网格范围应在 cols<=30、rows<=24 内")
    y_up = bool(spec.get("y_up", False))
    gx0, gy0 = 64.0, 68.0
    gw, gh = cols * cell, rows * cell
    W = int(math.ceil(gx0 + gw + (90 if y_up else 60)))
    H = int(math.ceil(gy0 + gh + 68))
    parts = []
    # square grid lines (identical cell size on both axes)
    for i in range(cols + 1):
        parts.append(line(gx0 + i * cell, gy0, gx0 + i * cell, gy0 + gh, color=LIGHT_LINE, w=1.4))
    for j in range(rows + 1):
        parts.append(line(gx0, gy0 + j * cell, gx0 + gw, gy0 + j * cell, color=LIGHT_LINE, w=1.4))
    parts.append('<rect x="%s" y="%s" width="%s" height="%s" fill="none" stroke="%s" stroke-width="2"/>'
                 % (f(gx0), f(gy0), f(gw), f(gh), GRAY))

    def gp(c, r):
        px = gx0 + c * cell
        py = (gy0 + (rows - r) * cell) if y_up else (gy0 + r * cell)
        return (px, py)

    if y_up:
        # axes arrows & numbers for 数对（列，行）
        oy_ax = gy0 + gh
        parts.append(line(gx0, oy_ax, gx0 + gw + 26, oy_ax, color=INK, w=2.5))
        parts.append(line(gx0, oy_ax, gx0, gy0 - 26, color=INK, w=2.5))
        for i in range(cols + 1):
            parts.append(txt(gx0 + i * cell, oy_ax + 24, str(i), size=16))
        for r in range(rows + 1):
            parts.append(txt(gx0 - 18, gy0 + (rows - r) * cell + 6, str(r), size=16))
        parts.append(txt(gx0 + gw + 34, oy_ax + 6, "列", size=15, anchor="start"))
        parts.append(txt(gx0, gy0 - 34, "行", size=15))

    poly_checks = []
    for idx, poly in enumerate(spec.get("polygons", []) or []):
        pts = [gp(float(p[0]), float(p[1])) for p in poly.get("points", [])]
        if len(pts) < 2:
            continue
        closed = poly.get("closed", len(pts) >= 3)
        col = poly.get("color", BLUE)
        fill_on = poly.get("fill", len(pts) >= 3)
        if closed and len(pts) >= 3:
            pstr = " ".join("%s,%s" % (f(x), f(y)) for x, y in pts)
            parts.append('<polygon points="%s" fill="%s" fill-opacity="%s" stroke="%s" stroke-width="3" stroke-linejoin="round"/>'
                         % (pstr, col, ("0.30" if fill_on else "0"), col))
            # shoelace area & perimeter in grid units
            gpts = [(float(p[0]), float(p[1])) for p in poly["points"]]
            area2 = 0.0
            perim = 0.0
            for k in range(len(gpts)):
                x1, y1 = gpts[k]
                x2, y2 = gpts[(k + 1) % len(gpts)]
                area2 += x1 * y2 - x2 * y1
                perim += math.hypot(x2 - x1, y2 - y1)
            poly_checks.append("多边形%d（网格单位自检）：面积 = %s 格²，周长 = %s 格边长（未印在图上）"
                               % (idx + 1, f(abs(area2) / 2), f(perim)))
        else:
            pstr = " ".join("%s,%s" % (f(x), f(y)) for x, y in pts)
            parts.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="3" stroke-linecap="round"/>'
                         % (pstr, col))
        for x, y in pts:
            parts.append('<circle cx="%s" cy="%s" r="4.5" fill="%s"/>' % (f(x), f(y), col))
        if poly.get("label"):
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            parts.append(txt(sum(xs) / len(xs), min(ys) - 14, poly["label"], size=18, color=col, weight="600"))
    checks = ["格子为正方形，横纵边长均为 %s px（边长比例严格 1:1）" % f(cell)] + poly_checks
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


# ---------------------------------------------------------------- 8. 条形统计图 / 饼图
def _nice_step(span):
    for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if span / s <= 6:
            return s
    return 2000


def build_bar_chart(spec):
    cats = [str(c) for c in spec.get("categories", [])]
    vals = [float(v) for v in spec.get("values", [])]
    if not cats or len(cats) != len(vals) or len(cats) > 12:
        raise ValueError("bar_chart 的 categories 与 values 数量需一致且在 1–12 项之间")
    if any(v < 0 for v in vals):
        raise ValueError("bar_chart 数值不能为负数")
    vmax = max(vals) if vals else 1
    y_step = float(spec.get("y_step", _nice_step(vmax if vmax > 0 else 1)))
    y_max = float(spec.get("y_max", math.ceil(vmax / y_step) * y_step if vmax > 0 else y_step * 4))
    if y_max <= 0:
        y_max = y_step * 4
    unit = str(spec.get("unit", ""))
    show_vals = spec.get("show_values", True)
    x0, y_base, plot_h = 110.0, 390.0, 290.0
    plot_w = max(420.0, len(cats) * 86.0)
    W = int(math.ceil(x0 + plot_w + 50))
    H = 480
    parts = []
    n_ticks = int(round(y_max / y_step))
    for i in range(n_ticks + 1):
        vv = i * y_step
        yy = y_base - (vv / y_max) * plot_h
        parts.append(line(x0, yy, x0 + plot_w, yy, color=LIGHT_LINE if i > 0 else INK, w=1.3 if i > 0 else 2.2))
        parts.append(txt(x0 - 12, yy + 6, f(vv), size=16, anchor="end"))
    if unit:
        parts.append(txt(x0 - 12, y_base - plot_h - 14, unit, size=16, anchor="end"))
    slot = plot_w / len(cats)
    bw = slot * 0.56
    for i, (c, v) in enumerate(zip(cats, vals)):
        bh = (v / y_max) * plot_h
        cx = x0 + slot * (i + 0.5)
        bx = cx - bw / 2
        col = PALETTE[i % len(PALETTE)]
        parts.append('<rect x="%s" y="%s" width="%s" height="%s" fill="%s" stroke="%s" stroke-width="1.5"/>'
                     % (f(bx), f(y_base - bh), f(bw), f(bh), col, INK))
        if show_vals:
            parts.append(txt(cx, y_base - bh - 9, f(v), size=17, weight="600"))
        parts.append(txt(cx, y_base + 28, c, size=17))
    heights = [(v / y_max) * plot_h for v in vals]
    if vmax > 0:
        for i, v in enumerate(vals):
            rel_err = abs(heights[i] / max(heights) - v / vmax)
            assert rel_err < 1e-9
    checks = ["纵轴每格代表 %s，柱高严格按 数值/%s 比例绘制（各柱高度比例误差 < 1e-9）" % (f(y_step), f(y_max))]
    return wrap_svg(W, H, "".join(parts), spec.get("title")), checks


def build_pie_chart(spec):
    cats = [str(c) for c in spec.get("categories", [])]
    vals = [float(v) for v in spec.get("values", [])]
    if not cats or len(cats) != len(vals) or len(cats) > 10:
        raise ValueError("pie_chart 的 categories 与 values 数量需一致且在 1–10 项之间")
    if any(v < 0 for v in vals):
        raise ValueError("pie_chart 数值不能为负数")
    total = sum(vals)
    if total <= 0:
        raise ValueError("pie_chart 数值总和必须大于 0")
    show_vals = spec.get("show_values", True)
    cx, cy, R = 195.0, 235.0, 135.0
    parts = []
    a = -math.pi / 2
    non_zero = [(i, c, v) for i, (c, v) in enumerate(zip(cats, vals)) if v > 0]
    if len(non_zero) == 1:
        i = non_zero[0][0]
        parts.append('<circle cx="%s" cy="%s" r="%s" fill="%s" stroke="%s" stroke-width="2"/>' % (f(cx), f(cy), f(R), PALETTE[i % len(PALETTE)], INK))
    else:
        for i, c, v in non_zero:
            sweep = 2 * math.pi * v / total
            a0, a1 = a, a + sweep
            x0, y0 = cx + R * math.cos(a0), cy + R * math.sin(a0)
            x1, y1 = cx + R * math.cos(a1), cy + R * math.sin(a1)
            large = 1 if sweep > math.pi else 0
            parts.append('<path d="M %s %s L %s %s A %s %s 0 %d 1 %s %s Z" fill="%s" stroke="%s" stroke-width="2"/>'
                         % (f(cx), f(cy), f(x0), f(y0), f(R), f(R), large, f(x1), f(y1), PALETTE[i % len(PALETTE)], INK))
            a = a1
    # legend with script-computed percentages
    lx = 390.0
    ly0 = max(95.0, cy - (len(cats) * 36) / 2)
    for i, (c, v) in enumerate(zip(cats, vals)):
        yy = ly0 + i * 36
        parts.append('<rect x="%s" y="%s" width="20" height="20" rx="3" fill="%s" stroke="%s" stroke-width="1.2"/>'
                     % (f(lx), f(yy - 15), PALETTE[i % len(PALETTE)], INK))
        pct = round(v / total * 100.0, 1)
        pct_s = f(pct)
        label = c + ("（%s%%）" % pct_s if show_vals else "")
        parts.append(txt(lx + 30, yy + 2, label, size=18, anchor="start"))
    sum_pct = sum(round(v / total * 100.0, 1) for v in vals)
    checks = ["各扇形圆心角总和 = 360°，扇形角严格按 数值/%s×360° 计算；图例百分比总和 %s%%" % (f(total), f(sum_pct))]
    return wrap_svg(W := 760, H := 470, "".join(parts), spec.get("title")), checks


BUILDERS = {
    "rect": build_rect, "square": build_rect, "angle": build_angle, "triangle": build_triangle,
    "number_line": build_number_line, "ruler": build_ruler, "fraction": build_fraction,
    "grid": build_grid, "bar_chart": build_bar_chart, "pie_chart": build_pie_chart,
}


def safe_name(name):
    s = re.sub(r'[^A-Za-z0-9_-]', '_', name or 'fig1')
    s = s.strip('_') or 'fig1'
    return s[:60]


def generate(spec, out_dir, name="fig1", make_png=True, scale=2.0):
    t = spec.get("type")
    if t not in BUILDERS:
        raise ValueError("不支持的 type：%s（可选：%s）" % (t, "、".join(sorted(BUILDERS.keys()))))
    svg_text, checks = BUILDERS[t](spec)
    os.makedirs(out_dir, exist_ok=True)
    nm = safe_name(name)
    svg_path = os.path.join(out_dir, nm + ".svg")
    with open(svg_path, "w", encoding="utf-8") as f:
        f.write(svg_text + "\n")
    result = {"ok": True, "svg": svg_path, "png": None, "pngMethod": None, "checks": checks}
    if make_png:
        png_path = os.path.join(out_dir, nm + ".png")
        r = svg_to_png(svg_path, png_path, scale=scale)
        if not r.get("ok"):
            raise RuntimeError("SVG 已生成但转 PNG 失败：%s（SVG 路径：%s）" % (r.get("error"), svg_path))
        result["png"] = png_path
        result["pngMethod"] = r.get("method")
    return result


def main():
    ap = argparse.ArgumentParser(description="按数值/几何公式生成精确 SVG 并转白底 2x PNG")
    ap.add_argument("--spec", default="", help='参数 JSON 字符串，例如 \'{"type":"rect","length":5,"width":3}\'')
    ap.add_argument("--spec-file", default="", help="参数 JSON 文件路径（UTF-8）")
    ap.add_argument("--out-dir", required=True, help="输出目录（建议用卡片同名 .assets 目录）")
    ap.add_argument("--name", default="fig1", help="文件名（只用英文字母数字下划线，默认 fig1）")
    ap.add_argument("--png", action="store_true", help="同时转成白底 2 倍 PNG（强烈建议开启）")
    ap.add_argument("--svg-only", action="store_true", help="只输出 SVG（等价于不加 --png）")
    ap.add_argument("--scale", type=float, default=2.0, help="PNG 清晰度倍数，默认 2")
    args = ap.parse_args()
    raw = args.spec
    if args.spec_file:
        with open(args.spec_file, "r", encoding="utf-8") as f:
            raw = f.read()
    if not raw:
        print(json.dumps({"ok": False, "error": "请用 --spec 或 --spec-file 提供参数 JSON"}, ensure_ascii=False))
        sys.exit(2)
    try:
        spec = json.loads(raw)
        make_png = True if not args.svg_only else False
        if args.png:
            make_png = True
        res = generate(spec, os.path.abspath(args.out_dir), safe_name(args.name), make_png, args.scale)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        sys.exit(0)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(2)


if __name__ == "__main__":
    main()
