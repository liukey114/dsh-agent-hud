"""Render Agent HUD v3 concept sheets (static mockups only; does not touch the running HUD).

Run:  python make_mockups.py
Outputs: v3_simple_mode.png, v3_settings_mockup.png
"""
from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.dirname(os.path.abspath(__file__))
S = 2  # supersampling for smooth arcs / rounded corners

WHITE = (241, 246, 255)
MUTED = (137, 154, 177)
DIM = (99, 116, 140)
AMBER = (255, 193, 77)
AMBER_SOFT = (255, 212, 138)
CARD = (15, 21, 32)
CARD2 = (18, 25, 38)
LINE = (40, 52, 70)
BLUE = (104, 181, 255)


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "msyhbd.ttc" if bold else "msyh.ttc"
    return ImageFont.truetype(os.path.join(r"C:\Windows\Fonts", name), int(size * S))


def P(v: float) -> int:
    return int(round(v * S))


def new_canvas(w: int, h: int, top=(7, 11, 18), bottom=(13, 20, 32)) -> Image.Image:
    grad = Image.new("RGB", (1, h * S))
    px = grad.load()
    for y in range(h * S):
        t = y / max(1, h * S - 1)
        px[0, y] = (int(top[0] + (bottom[0] - top[0]) * t),
                    int(top[1] + (bottom[1] - top[1]) * t),
                    int(top[2] + (bottom[2] - top[2]) * t))
    return grad.resize((w * S, h * S), Image.BILINEAR).convert("RGBA")


def rr(img: Image.Image, box, radius: float, fill=None, outline=None, width: float = 1, alpha: int = 255) -> None:
    x0, y0, x1, y1 = [P(v) for v in box]
    if alpha >= 255:
        ImageDraw.Draw(img).rounded_rectangle(
            (x0, y0, x1, y1), radius=P(radius), fill=fill, outline=outline, width=max(1, P(width)))
        return
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    f = None if fill is None else (fill[0], fill[1], fill[2], alpha)
    o = None if outline is None else (outline[0], outline[1], outline[2], min(255, alpha))
    ImageDraw.Draw(layer).rounded_rectangle(
        (x0, y0, x1, y1), radius=P(radius), fill=f, outline=o, width=max(1, P(width)))
    img.alpha_composite(layer)


def text(img: Image.Image, xy, s: str, size: int, fill=WHITE, bold: bool = False, anchor: str = "la") -> None:
    ImageDraw.Draw(img).text((P(xy[0]), P(xy[1])), s, font=font(size, bold), fill=fill, anchor=anchor)


def soft_blob(img: Image.Image, center, radius, color, alpha: int) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    cx, cy = P(center[0]), P(center[1])
    r = P(radius)
    ImageDraw.Draw(layer).ellipse((cx - r, cy - r, cx + r, cy + r), fill=(color[0], color[1], color[2], alpha))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(P(radius * 0.45))))


def shadow_rr(img: Image.Image, box, radius: float, blur: float = 16, dy: float = 8, alpha: int = 140) -> None:
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    x0, y0, x1, y1 = [P(v) for v in box]
    ImageDraw.Draw(layer).rounded_rectangle(
        (x0, y0 + P(dy), x1, y1 + P(dy)), radius=P(radius), fill=(0, 0, 0, alpha))
    img.alpha_composite(layer.filter(ImageFilter.GaussianBlur(P(blur))))


def lerp(a, b, t: float):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


_whale_cache = None


def whale_icon() -> Image.Image:
    global _whale_cache
    if _whale_cache is None:
        _whale_cache = Image.open(os.path.join(ROOT, "assets", "deepseek-whale.png")).convert("RGBA")
    return _whale_cache


def paste_whale(img: Image.Image, cx: float, cy: float, width: float) -> None:
    src = whale_icon()
    w, h = P(width), P(width * src.height / src.width)
    icon = src.resize((w, h), Image.LANCZOS)
    img.alpha_composite(icon, (P(cx) - w // 2, P(cy) - h // 2 + P(1)))


def circle_badge(img: Image.Image, cx: float, cy: float, d: float, bright: bool = True) -> None:
    """Solid black whale badge with a liquid light streak flowing around its rim."""
    r = d / 2
    # soft drop shadow under the badge
    sh = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).ellipse((P(cx - r), P(cy - r + 5), P(cx + r), P(cy + r + 9)), fill=(0, 0, 0, 150))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(P(13))))

    # base ring (very subtle full circle so the rim reads even in the dark part)
    base = Image.new("RGBA", img.size, (0, 0, 0, 0))
    bd = ImageDraw.Draw(base)
    ring_r = r + 2.2
    bd.ellipse((P(cx - ring_r), P(cy - ring_r), P(cx + ring_r), P(cy + ring_r)),
               outline=(255, 193, 77, 54 if bright else 30), width=P(1.6))
    img.alpha_composite(base)

    # flowing trail: tail dim -> head bright, wrapping around the rim
    glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    crisp = Image.new("RGBA", img.size, (0, 0, 0, 0))
    gd, cd = ImageDraw.Draw(glow), ImageDraw.Draw(crisp)
    tail, head = (232, 163, 61), (255, 242, 205)
    head_ang = -62.0
    trail_len = 178.0 if bright else 128.0
    start_ang = head_ang - trail_len
    n = 84
    for i in range(n):
        t0 = i / n
        t1 = (i + 1.15) / n
        a0 = start_ang + trail_len * t0
        a1 = start_ang + trail_len * t1
        t = (t0 + t1) / 2
        col = lerp(tail, head, min(1.0, t ** 1.25))
        alpha = (18 + 232 * (t ** 1.8)) if bright else (10 + 105 * (t ** 1.6))
        width = (1.8 + 4.4 * t) if bright else (1.2 + 2.4 * t)
        bbox = (P(cx - ring_r), P(cy - ring_r), P(cx + ring_r), P(cy + ring_r))
        cd.arc(bbox, a0, a1, fill=(col[0], col[1], col[2], int(alpha)), width=max(1, P(width)))
        gd.arc(bbox, a0, a1, fill=(col[0], col[1], col[2], int(alpha * (0.55 if bright else 0.25))),
               width=max(1, P(width + 5)))
    if bright:
        img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(P(7))))
    img.alpha_composite(crisp)

    # solid black disc covering the inner half of the rim stroke
    disc = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(disc)
    dd.ellipse((P(cx - r), P(cy - r), P(cx + r), P(cy + r)), fill=(5, 6, 8, 255))
    img.alpha_composite(disc)
    # thin inner rim
    dd2 = Image.new("RGBA", img.size, (0, 0, 0, 0))
    ImageDraw.Draw(dd2).ellipse(
        (P(cx - r + 1.5), P(cy - r + 1.5), P(cx + r - 1.5), P(cy + r - 1.5)),
        outline=(255, 193, 77, 40 if bright else 22), width=P(1.0))
    img.alpha_composite(dd2)
    paste_whale(img, cx, cy, d * 0.66)


def mini_badge(img: Image.Image, cx: float, cy: float, d: float, bright: bool = True) -> None:
    """Tiny badge for use inside option cards (no heavy shadow)."""
    disc = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(disc)
    dd.ellipse((P(cx - d / 2), P(cy - d / 2), P(cx + d / 2), P(cy + d / 2)), fill=(5, 6, 8, 255),
               outline=(255, 193, 77, 190 if bright else 80), width=P(2))
    img.alpha_composite(disc)
    paste_whale(img, cx, cy, d * 0.64)


def draw_section_label(img: Image.Image, x: float, y: float, no: str, title: str, sub: str) -> None:
    rr(img, (x, y + 3, x + 5, y + 31), 2.5, fill=AMBER)
    text(img, (x + 18, y), f"{no}  {title}", 28, WHITE, bold=True)
    text(img, (x + 18, y + 40), sub, 21, MUTED)


def build_simple_sheet() -> str:
    W, H = 1800, 1250
    img = new_canvas(W, H)
    soft_blob(img, (180, 160), 300, (255, 176, 80), 34)
    soft_blob(img, (1660, 760), 360, (74, 150, 255), 30)

    text(img, (92, 54), "Agent HUD · 简略版外观", 54, WHITE, bold=True)
    text(img, (94, 128), "精简后 · 只留「鲸鱼圆章 + 当前步骤小框」，其余功能全部不进简略版", 24, MUTED)
    rr(img, (1432, 58, 1708, 112), 27, fill=(24, 32, 46), outline=(63, 79, 104), width=1.4)
    text(img, (1570, 85), "v3 设计草案", 22, AMBER_SOFT, bold=True, anchor="mm")

    # ---- running ----
    draw_section_label(img, 92, 196, "01", "运行中", "画面里只有两块：实心黑鲸鱼圆章 + 当前步骤小框；流光只绕圆章边缘流动。")
    rr(img, (90, 278, 1710, 668), 34, fill=(15, 21, 33), outline=(35, 47, 66), width=1.4)
    # faux wallpaper light behind the component
    soft_blob(img, (300, 360), 280, (255, 190, 96), 20)
    soft_blob(img, (1250, 550), 360, (84, 155, 255), 18)

    d = 160
    cx, cy = 272, 462
    circle_badge(img, cx, cy, d, bright=True)
    px0, py0, pw, ph = cx + d / 2 + 30, cy - d / 2, 680, d
    shadow_rr(img, (px0, py0, px0 + pw, py0 + ph), 48, blur=18, dy=10, alpha=150)
    rr(img, (px0, py0, px0 + pw, py0 + ph), 48, fill=(18, 25, 37), outline=(66, 83, 108), width=1.6)
    ImageDraw.Draw(img).ellipse((P(px0 + 38), P(py0 + 37), P(px0 + 54), P(py0 + 53)), fill=(61, 213, 137))
    text(img, (px0 + 68, py0 + 30), "当前步骤", 21, (147, 170, 198))
    text(img, (px0 + 38, py0 + 80), "思考中 · 正在处理本轮任务", 33, WHITE, bold=True)
    text(img, (px0, py0 + ph + 30), "整个简略版只有这两块 —— 干净、不抢眼、不让你分心。", 21, DIM)

    # crossed-out feature list
    text(img, (100, 706), "已从简略版移除", 22, (179, 194, 216), bold=True)
    removed = "查看日志 · 步数 · 耗时 · Token/缓存 · 费用 · 后台/错误 · 模型选项 · 项目 · 心跳文字 · 设置齿轮"
    text(img, (292, 708), removed, 21, (105, 120, 142))
    rm_box = ImageDraw.Draw(img).textbbox((P(292), P(708)), removed, font=font(21))
    ImageDraw.Draw(img).line((rm_box[0], P(722), rm_box[2], P(722)), fill=(110, 126, 150), width=P(1.4))

    # ---- idle ----
    draw_section_label(img, 92, 800, "02", "不跑任务时", "当前步骤小框收起，只留一个鲸鱼圆章；流光仍在圆边，但变慢、变暗。")
    rr(img, (90, 884, 1710, 1118), 34, fill=(15, 21, 33), outline=(35, 47, 66), width=1.4)
    soft_blob(img, (250, 1004), 220, (255, 190, 96), 16)
    circle_badge(img, 246, 1004, 148, bright=False)
    text(img, (426, 944), "只剩鲸鱼圆章", 36, WHITE, bold=True)
    text(img, (426, 994), "步骤小框完全收起 · 外侧流光变暗 · 不显示任何统计、日志、设置按钮", 23, MUTED)
    # little annotation chip on the right
    rr(img, (1390, 972, 1670, 1036), 32, fill=(26, 35, 50), outline=(57, 74, 98), width=1.2)
    text(img, (1530, 1004), "点一下圆章 → 唤回步骤框", 20, AMBER_SOFT, bold=True, anchor="mm")
    # settings entry note (outside the on-screen component)
    rr(img, (92, 1146, 100, 1178), 4, fill=AMBER)
    text(img, (116, 1144), "设置与切换藏在右键菜单：右键圆章或步骤框 → 设置 / 切换详细版 / 退出", 22, (226, 215, 191), bold=True)
    text(img, (116, 1184), "简略版画面上不出现齿轮、日志入口和统计数字；右键菜单不占桌面空间。", 20, MUTED)
    text(img, (92, 1222), "注：此图为静态草图；流光轨迹用代表色示意，色调、尺寸、字号可按你的建议再改。", 18, DIM)

    out = os.path.join(OUT, "v3_simple_mode.png")
    img.resize((W, H), Image.LANCZOS).convert("RGB").save(out, quality=95)
    return out


def draw_slider(img: Image.Image, x: float, y: float, w: float, label: str, value: str, hint: str,
                frac: float, disabled: bool = False) -> None:
    text(img, (x, y), label, 21, (155, 171, 193) if disabled else (222, 232, 246), bold=True)
    text(img, (x + w, y - 2), value, 20, (116, 130, 150) if disabled else (255, 208, 128), bold=True, anchor="ra")
    track_y = y + 38
    rr(img, (x, track_y, x + w, track_y + 8), 4, fill=(35, 47, 66))
    if not disabled:
        rr(img, (x, track_y, x + max(9, w * frac), track_y + 8), 4, fill=(90, 170, 255))
    tx = x + w * frac
    ImageDraw.Draw(img).ellipse((P(tx - 11), P(track_y + 4 - 11), P(tx + 11), P(track_y + 4 + 11)),
                                fill=(116, 127, 145) if disabled else (147, 206, 255),
                                outline=(20, 29, 43), width=P(3))
    text(img, (x, y + 57), hint, 17, DIM)


def mini_detail_icon(img: Image.Image, x: float, y: float) -> None:
    rr(img, (x, y, x + 196, y + 28), 14, fill=(31, 41, 58), outline=(71, 90, 118), width=1.0)
    rr(img, (x + 8, y + 9, x + 28, y + 19), 5, fill=BLUE)
    rr(img, (x + 36, y + 10, x + 100, y + 18), 4, fill=(160, 190, 225))
    rr(img, (x + 12, y + 36, x + 184, y + 78), 16, fill=(25, 34, 50), outline=(71, 90, 118), width=1.0)
    rr(img, (x + 24, y + 47, x + 58, y + 55), 4, fill=(157, 176, 204))
    rr(img, (x + 24, y + 61, x + 125, y + 67), 3, fill=(223, 232, 245))
    rr(img, (x + 142, y + 47, x + 162, y + 56), 4, fill=AMBER)
    rr(img, (x + 142, y + 62, x + 168, y + 67), 3, fill=(90, 196, 145))


def mini_simple_icon(img: Image.Image, x: float, y: float) -> None:
    mini_badge(img, x + 24, y + 32, 44)
    rr(img, (x + 56, y + 15, x + 196, y + 62), 18, fill=(28, 38, 55), outline=(94, 112, 138), width=1.0)
    rr(img, (x + 72, y + 27, x + 112, y + 34), 3, fill=(130, 152, 180))
    rr(img, (x + 72, y + 41, x + 168, y + 49), 4, fill=(227, 237, 250))


def build_settings_sheet() -> str:
    W, H = 1800, 1680
    img = new_canvas(W, H)
    soft_blob(img, (190, 190), 340, (255, 176, 80), 32)
    soft_blob(img, (1660, 1200), 360, (74, 150, 255), 26)
    text(img, (98, 50), "Agent HUD · 设置面板概念图", 52, WHITE, bold=True)
    text(img, (100, 122), "被吞掉的个性化选项搬回齿轮设置窗，同时加入「详细版 / 简略版」外观模式切换。", 24, MUTED)

    # window frame
    wx0, wy0, wx1, wy1 = 140, 190, 1660, 1608
    shadow_rr(img, (wx0, wy0, wx1, wy1), 38, blur=34, dy=18, alpha=190)
    rr(img, (wx0, wy0, wx1, wy1), 38, fill=(15, 21, 32), outline=(49, 65, 88), width=1.8)
    # title bar
    ImageDraw.Draw(img).line((P(wx0 + 28), P(wy0 + 94), P(wx1 - 28), P(wy0 + 94)), fill=(39, 52, 72), width=P(1))
    mini_badge(img, wx0 + 58, wy0 + 47, 46)
    text(img, (wx0 + 98, wy0 + 26), "Agent HUD 设置", 33, WHITE, bold=True)
    # close button
    rr(img, (wx1 - 86, wy0 + 26, wx1 - 44, wy0 + 68), 22, fill=(27, 36, 52))
    text(img, (wx1 - 65, wy0 + 46), "×", 30, (173, 190, 214), anchor="mm")

    left = wx0 + 58
    right = wx1 - 58
    # ---- 1 appearance mode ----
    draw_section_label(img, left, 304, "01", "外观模式", "决定悬浮窗出现时的结构；随时可切换。")
    cw = (right - left - 26) / 2
    cy0, ch = 392, 166
    # detailed card
    ax0 = left
    rr(img, (ax0, cy0, ax0 + cw, cy0 + ch), 26, fill=(19, 27, 42), outline=(49, 66, 90), width=1.4)
    ImageDraw.Draw(img).ellipse((P(ax0 + 30), P(cy0 + 33), P(ax0 + 56), P(cy0 + 59)), outline=(98, 121, 153), width=P(2))
    text(img, (ax0 + 72, cy0 + 24), "详细版", 28, WHITE, bold=True)
    text(img, (ax0 + 32, cy0 + 92), "双胶囊 · 步数 / Token / 费用 / 缓存全部展开", 21, MUTED)
    mini_detail_icon(img, ax0 + cw - 246, cy0 + 28)
    # simple card selected
    bx0 = left + cw + 26
    rr(img, (bx0, cy0, bx0 + cw, cy0 + ch), 26, fill=(24, 29, 39), outline=AMBER, width=2.2)
    ImageDraw.Draw(img).ellipse((P(bx0 + 30), P(cy0 + 33), P(bx0 + 56), P(cy0 + 59)), fill=AMBER)
    ImageDraw.Draw(img).ellipse((P(bx0 + 37), P(cy0 + 40), P(bx0 + 49), P(cy0 + 52)), fill=(24, 29, 39))
    text(img, (bx0 + 72, cy0 + 24), "简略版", 28, WHITE, bold=True)
    rr(img, (bx0 + 204, cy0 + 29, bx0 + 306, cy0 + 61), 16, fill=(49, 39, 22), outline=(143, 108, 49), width=1.0)
    text(img, (bx0 + 255, cy0 + 45), "推荐新默认", 17, AMBER_SOFT, bold=True, anchor="mm")
    text(img, (bx0 + 32, cy0 + 92), "鲸鱼圆章 + 当前步骤小框；安静后只留圆章", 21, MUTED)
    mini_simple_icon(img, bx0 + cw - 246, cy0 + 28)

    # ---- 2 personalization ----
    draw_section_label(img, left, 596, "02", "个性化 · 流光", "配色、速度、拖尾长度都回到这里；拖动时同步预览，松手自动保存并实时生效。")
    pc0, pc1 = 684, 1188
    rr(img, (left, pc0, right, pc1), 28, fill=(18, 25, 39), outline=(43, 58, 82), width=1.4)
    ix = left + 34
    iw = right - left - 68
    # presets row
    text(img, (ix, pc0 + 27), "配色预设", 22, (187, 203, 225), bold=True)
    presets = [("琥珀金", (255, 193, 77), (232, 163, 61), True), ("冰川蓝", (216, 244, 255), (88, 184, 255), False),
               ("星云紫", (244, 201, 255), (157, 116, 255), False), ("薄荷青", (207, 255, 240), (61, 220, 160), False)]
    px = ix + 152
    for name, c1, c2, sel in presets:
        rr(img, (px, pc0 + 18, px + 152, pc0 + 64), 23, fill=(28, 38, 56), outline=AMBER if sel else (58, 76, 102), width=2 if sel else 1.2)
        ImageDraw.Draw(img).ellipse((P(px + 16), P(pc0 + 30), P(px + 38), P(pc0 + 52)), fill=c1)
        text(img, (px + 48, pc0 + 28), name, 20, WHITE if sel else (190, 205, 225), bold=sel)
        px += 168
    # color fields
    fx = [ix, ix + (iw - 24) / 2 + 12]
    labels = ["头部亮色", "尾部拖色"]
    hexes = ["#FFF0C4", "#E8A33D"]
    cols = [(255, 240, 196), (232, 163, 61)]
    fw = (iw - 24) / 2
    for k in range(2):
        y = pc0 + 92
        rr(img, (fx[k], y, fx[k] + fw, y + 62), 16, fill=(10, 15, 25), outline=(38, 53, 75), width=1.2)
        text(img, (fx[k] + 20, y + 19), labels[k], 21, (159, 178, 202))
        # swatch
        rr(img, (fx[k] + 138, y + 11, fx[k] + 178, y + 51), 11, fill=cols[k])
        text(img, (fx[k] + 196, y + 18), hexes[k], 21, WHITE, bold=True)

    # sliders row 1
    sw = (iw - 48) / 3
    draw_slider(img, ix, pc0 + 186, sw, "流动速度 · 滑动变阻器", "1.00× · 一圈 4.6 秒",
                "慢 0.3× ─────── 快 3.0×", 0.38)
    draw_slider(img, ix + sw + 24, pc0 + 186, sw, "拖尾长度 · 拽尾", "62%",
                "6% ─────── 85%，数值越大尾巴越长", 0.70)
    draw_slider(img, ix + 2 * (sw + 24), pc0 + 186, sw - 2, "动画帧率", "15 fps",
                "8 ─────── 24 fps", 0.44)
    # sliders row 2
    draw_slider(img, ix, pc0 + 310, sw, "线条粗细", "3.0 px", "1.4 ─── 5.0 px", 0.44)
    draw_slider(img, ix + sw + 24, pc0 + 310, sw, "线条亮度", "95%", "30% ─── 100%", 0.92)

    # ---- 3 quiet behavior ----
    draw_section_label(img, left, 1224, "03", "安静行为", "任务跑完不立刻消失：先原样停留，时间到了再一次性淡化或收起（不是渐变）。")
    qc0, qc1 = 1310, 1494
    rr(img, (left, qc0, right, qc1), 28, fill=(18, 25, 39), outline=(43, 58, 82), width=1.4)
    text(img, (ix, qc0 + 28), "安静时", 22, (187, 203, 225), bold=True)
    opts = [("淡化", False, False), ("隐藏（收成圆章）", True, True), ("始终显示", False, False)]
    ox = ix + 112
    for name, sel, _ in opts:
        wopt = 118 if name == "淡化" else (232 if "隐藏" in name else 146)
        rr(img, (ox, qc0 + 18, ox + wopt, qc0 + 62), 22, fill=(38, 31, 20) if sel else (25, 34, 50),
           outline=AMBER if sel else (56, 73, 99), width=2 if sel else 1.2)
        text(img, (ox + wopt / 2, qc0 + 40), name, 20, AMBER_SOFT if sel else (187, 203, 225), bold=sel, anchor="mm")
        ox += wopt + 14
    draw_slider(img, ix, qc0 + 92, sw, "任务结束后停留", "8.0 秒", "0 ─── 30 秒（默认 8 秒）", 0.27)
    draw_slider(img, ix + sw + 24, qc0 + 92, sw, "淡化程度", "21%", "隐藏模式下灰显，仅淡化模式生效", 0.21, disabled=True)
    draw_slider(img, ix + 2 * (sw + 24), qc0 + 92, sw - 2, "整体不透明度", "100%", "50% ─── 100%", 0.93)

    # footer buttons inside window
    by = 1524
    rr(img, (right - 208, by, right, by + 56), 20, fill=AMBER)
    text(img, (right - 104, by + 28), "保存并应用", 23, (30, 23, 10), bold=True, anchor="mm")
    rr(img, (right - 344, by, right - 228, by + 56), 20, fill=(25, 35, 51), outline=(62, 81, 110), width=1.2)
    text(img, (right - 286, by + 28), "恢复默认", 21, (187, 203, 225), anchor="mm")
    rr(img, (right - 452, by, right - 364, by + 56), 20, fill=(25, 35, 51), outline=(62, 81, 110), width=1.2)
    text(img, (right - 408, by + 28), "取消", 21, (187, 203, 225), anchor="mm")
    text(img, (left, by + 16), "设置会写入同一份 config.json，悬浮窗实时热更新", 19, DIM)

    text(img, (100, 1638), "草图：所有控件仅为外观示意，具体默认值与范围可按你的意见改；当前正式版尚未改动。", 19, DIM)
    out = os.path.join(OUT, "v3_settings_mockup.png")
    img.resize((W, H), Image.LANCZOS).convert("RGB").save(out, quality=95)
    return out


if __name__ == "__main__":
    print(build_simple_sheet())
    print(build_settings_sheet())
