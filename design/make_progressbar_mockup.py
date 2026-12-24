"""Static concept sheet: a non-animated glow progress bar above the simple-mode step capsule."""
from __future__ import annotations

import os
import sys

from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_mockups import (  # noqa: E402
    AMBER, AMBER_SOFT, DIM, MUTED, OUT, P, S, WHITE, circle_badge, draw_section_label,
    lerp, new_canvas, rr, shadow_rr, soft_blob, text,
)


def draw_progress(img: Image.Image, x: float, y: float, w: float, h: float, pct: float, bright: bool = True) -> None:
    """Static (not animated) amber-to-cream gradient bar with a soft glow."""
    pct = max(0.0, min(1.0, pct))
    # recessed track
    rr(img, (x, y, x + w, y + h), h / 2, fill=(24, 30, 44), outline=(58, 70, 94), width=1.1)
    if pct <= 0.0:
        return
    fw = max(h, w * pct)
    tail, head = (232, 163, 61), (255, 240, 196)
    pw, ph = P(fw), P(h)
    # horizontal gradient tail -> head
    grad = Image.new("RGBA", (max(1, pw), max(1, ph)), (0, 0, 0, 0))
    gpx = grad.load()
    for ix in range(max(1, pw)):
        t = ix / max(1, pw - 1)
        c = lerp(tail, head, t ** 1.15)
        a = (150 + 100 * min(1.0, t / 0.85)) if bright else (60 + 105 * t)
        for iy in range(max(1, ph)):
            gpx[ix, iy] = (c[0], c[1], c[2], int(a))
    mask = Image.new("L", (max(1, pw), max(1, ph)), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=ph // 2, fill=255)
    grad.putalpha(Image.composite(grad.getchannel("A"), Image.new("L", grad.size, 0), mask))
    # glow: blurred copy (kept subtle if idle/dim)
    if bright:
        glow = grad.filter(ImageFilter.GaussianBlur(P(6)))
        # expand glow slightly so it reads around the bar
        gcanvas = Image.new("RGBA", img.size, (0, 0, 0, 0))
        gcanvas.alpha_composite(glow, (P(x), P(y)))
        img.alpha_composite(gcanvas)
    img.alpha_composite(grad, (P(x), P(y)))
    # tiny crisp top highlight for a glossy "light" feel without any motion
    hl = Image.new("RGBA", img.size, (0, 0, 0, 0))
    hx0, hy0, hx1, hy1 = P(x + h * 0.55), P(y + h * 0.20), P(x + fw - h * 0.55), P(y + h * 0.44)
    if hx1 > hx0:
        ImageDraw.Draw(hl).line((hx0, hy0, hx1, hy1), fill=(255, 255, 255, 52 if bright else 22), width=max(1, P(0.9)))
    img.alpha_composite(hl)


def compose_case(title: str, pct: float, bright: bool = True) -> Image.Image:
    w, h = 1800, 1480
    img = new_canvas(w, h)
    soft_blob(img, (170, 140), 300, (255, 176, 80), 30)
    soft_blob(img, (1640, 700), 360, (74, 150, 255), 26)
    text(img, (92, 50), "Agent HUD · 简略版 + 静态流光进度条", 52, WHITE, bold=True)
    text(img, (94, 124), "在鲸鱼圆章右边、当前步骤小框的上方，放一条和流光是同一套配色的细进度条；它只表示进度，不流动。", 23, MUTED)
    rr(img, (1440, 54, 1708, 108), 27, fill=(24, 32, 46), outline=(63, 79, 104), width=1.4)
    text(img, (1574, 81), "v3 布局草案 B", 21, AMBER_SOFT, bold=True, anchor="mm")

    # ---- running mockup ----
    draw_section_label(img, 92, 190, "01", "运行中", "右侧分成很小的两层：上面是一条细进度条，下面是原来的步骤小框；圆章本身大小不变。")
    rr(img, (90, 272, 1710, 690), 34, fill=(15, 21, 33), outline=(35, 47, 66), width=1.4)
    soft_blob(img, (310, 380), 280, (255, 190, 96), 20)
    soft_blob(img, (1280, 640), 360, (84, 155, 255), 18)
    d = 160
    cx = 272
    px0, pw, ph = cx + d / 2 + 30, 680, d
    bar_h, bar_gap = 8.0, 15.0
    py0 = 481 - (bar_h + bar_gap + ph) / 2 + bar_h + bar_gap  # center the whole right stack on the badge
    cy = py0 + ph / 2
    bar_y = py0 - bar_gap - bar_h
    circle_badge(img, cx, cy, d, bright=bright)
    shadow_rr(img, (px0, py0, px0 + pw, py0 + ph), 48, blur=18, dy=10, alpha=150)
    rr(img, (px0, py0, px0 + pw, py0 + ph), 48, fill=(18, 25, 37), outline=(66, 83, 108), width=1.6)
    ImageDraw.Draw(img).ellipse((P(px0 + 38), P(py0 + 37), P(px0 + 54), P(py0 + 53)), fill=(61, 213, 137))
    text(img, (px0 + 68, py0 + 30), "当前步骤", 21, (147, 170, 198))
    text(img, (px0 + 38, py0 + 80), "思考中 · 正在处理本轮任务", 33, WHITE, bold=True)
    draw_progress(img, px0, bar_y, pw, bar_h, pct, bright=bright)
    # tiny out-of-component annotations (not part of the widget)
    text(img, (px0 + pw + 24, bar_y + bar_h / 2), "静态进度条（示意图中为 71%）", 20, AMBER_SOFT, anchor="lm")
    text(img, (108, 648), "进度条与步骤小框左右对齐、同宽；高度约 8px，铺满部分用 尾部琥珀 → 头部亮金 的渐变 + 轻微外发光，整条静止不偏移。", 20, MUTED)

    # ---- four stages ----
    draw_section_label(img, 92, 742, "02", "不同进度时", "进度变化只改变渐变条的填充长度，不加百分比数字、不加步数文字，保持简略版干净。")
    stages = [(0.0, "刚开始 · 0%"), (0.36, "36%"), (0.71, "71%"), (1.0, "全部完成 · 100%")]
    for i, (p, label) in enumerate(stages):
        x = 120 + i * 405
        rr(img, (x, 836, x + 380, 1016), 26, fill=(17, 24, 37), outline=(43, 56, 78), width=1.2)
        text(img, (x + 34, 856), "进度条", 15, DIM)
        draw_progress(img, x + 34, 900, 312, 8, p, bright=True)
        text(img, (x + 190, 924), label, 19, MUTED, anchor="mm")
        rr(img, (x + 34, 956, x + 346, 996), 14, fill=(27, 35, 51), outline=(52, 65, 88), width=1)
        text(img, (x + 190, 976), "当前步骤小框（不变）", 17, (143, 160, 186), anchor="mm")

    # ---- idle ----
    draw_section_label(img, 92, 1060, "03", "不跑任务时", "进度条、步骤框一起收起，只剩一个暗下来的鲸鱼圆章（和现在一样）。")
    rr(img, (90, 1138, 1710, 1392), 34, fill=(15, 21, 33), outline=(35, 47, 66), width=1.4)
    soft_blob(img, (250, 1265), 220, (255, 190, 96), 14)
    circle_badge(img, 246, 1265, 128, bright=False)
    text(img, (420, 1208), "只剩鲸鱼圆章", 34, WHITE, bold=True)
    text(img, (420, 1264), "静态进度条和步骤小框完全收起 · 点一下圆章唤回", 22, MUTED)
    text(img, (92, 1426), "注：静态草图；进度条与步骤框属于同一个简略版组件，不增加文字、不额外占一行高度。", 18, DIM)

    out = os.path.join(OUT, "v3_simple_progress_mockup.png")
    img.resize((w, h), Image.LANCZOS).convert("RGB").save(out, quality=95)
    return out


if __name__ == "__main__":
    print(compose_case("static", 0.71))
