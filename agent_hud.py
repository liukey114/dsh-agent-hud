#!/usr/bin/env python3
"""Agent HUD — 本地桌面悬浮任务进度胶囊（Windows 11 / Tkinter + Pillow）。

单文件主程序，只依赖 Python 标准库与 Pillow。数据来自 progress.json（每 1 秒
读一次）；写入端见配套 progress_writer.py / demo_progress.py。

    python agent_hud.py
    python agent_hud.py --workspace D:\\我的项目
    python agent_hud.py --progress D:\\tmp\\progress.json
"""

from __future__ import annotations

import argparse
import copy
import ctypes
import hashlib
import io
import json
import math
import os
import queue
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from ctypes import wintypes
from functools import lru_cache
from pathlib import Path
from typing import Any

import tkinter as tk
from tkinter import colorchooser, font as tkfont

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageTk

APP_NAME = "AgentHUD"
VERSION = "0.2.0"
IS_WINDOWS = os.name == "nt"
_SINGLE_INSTANCE_HANDLE: int | None = None

# ───────────────────────────── 尺寸（逻辑像素 @96dpi） ─────────────────────────────
EXPANDED_W, EXPANDED_H = 768, 180
TASK_COL_W, TASK_COL_GAP = 288.0, 12.0
COLLAPSED_W, COLLAPSED_H = 96, 96
TOP_RECT = (18.0, 13.0, 750.0, 79.0)
BOTTOM_RECT = (18.0, 93.0, 750.0, 159.0)
TOP_RADIUS = 26.0
BOTTOM_RADIUS = 22.0
COLLAPSED_RECT = (18.0, 13.0, 78.0, 73.0)
COLLAPSED_RADIUS = 30.0
STATS_RECT = (384.0, 101.0, 740.0, 151.0)
SUMMARY_AREA = (26.0, 98.0, 376.0, 156.0)
SUMMARY_LABEL_RIGHT = 368.0
COLLAPSE_BTN = (711.0, 30.0, 743.0, 62.0)
MENU_BTN = (671.0, 31.0, 701.0, 61.0)
KEY_COLOR = "#010203"
POPUP_W, POPUP_H = 660, 400
# v3 compact ("simple") layout, logical pixels @96 DPI.
SIMPLE_W, SIMPLE_H = 520, 124
SIMPLE_CIRCLE_RECT = (24.0, 22.0, 104.0, 102.0)
SIMPLE_BOX_RECT = (134.0, 28.0, 496.0, 108.0)
SIMPLE_BAR_RECT = (134.0, 16.25, 496.0, 20.75)
SIMPLE_CIRCLE_RADIUS = 40.0
SIMPLE_BOX_RADIUS = 32.0
# v3 directory task list shown above the detailed capsules.
TASK_PANEL_PAD = 18.0
TASK_PANEL_HEADER_H = 38.0
TASK_ROW_H = 27.0
TASK_PANEL_MAX_ROWS = 8
# v3.3 subagent rows under the detailed bottom capsule.
SUBAGENT_GAP = 10.0
SUBAGENT_PAD_TOP = 10.0
SUBAGENT_PAD_BOTTOM = 10.0
SUBAGENT_HEADER_H = 24.0
SUBAGENT_ROW_H = 25.0
SUBAGENT_MAX_ROWS = 3


def _set_anim_timer_precision(enable: bool) -> None:
    """Ask Windows for 1 ms timers while the flow animates, then restore.

    Tk's ``after`` is otherwise rounded to the 15.6 ms system tick, which makes
    a 15 fps animation alternate between short and long frames (visible jitter).
    """
    if not IS_WINDOWS:
        return
    held = bool(getattr(_set_anim_timer_precision, "_held", False))
    if enable == held:
        return
    try:
        winmm = ctypes.windll.winmm
        if enable:
            winmm.timeBeginPeriod(1)
        else:
            winmm.timeEndPeriod(1)
        _set_anim_timer_precision._held = enable  # type: ignore[attr-defined]
    except Exception:
        pass
STALE_AFTER = 10.0
POLL_MS = 1000
SUPERSAMPLE = 2
# Shake-to-hide gesture (logical pixels / seconds). The pointer must enter a
# small halo around the HUD and reverse direction twice quickly; a straight
# pass-by or a slow move never triggers it.
SHAKE_MONITOR_MS = 50
SHAKE_MARGIN = 32.0
SHAKE_WINDOW_SEC = 0.50
SHAKE_MIN_LEG = 16.0
SHAKE_REVERSALS = 2
SHAKE_MAX_SAMPLE_GAP = 0.18

FONT_UI_NAME = "Microsoft YaHei UI"
FONT_REGULAR = "Microsoft YaHei UI"
FONT_BOLD = "Microsoft YaHei UI"
FLOW_NONE = None

FLOW_STYLES: dict[str, dict[str, Any] | None] = {
    # v2.1 "liquid light": longer silky ribbons, slower glide, soft head/tail.
    "running": dict(fps=15, period=4.6, trail=0.62, alpha=0.95, width=(1.6, 3.0), head=(255, 240, 196), tail=(232, 163, 61), speed_boost=0),
    "thinking": dict(fps=15, period=4.6, trail=0.62, alpha=0.95, width=(1.6, 3.0), head=(255, 240, 196), tail=(232, 163, 61), speed_boost=0),
    "waiting_background": dict(fps=10, period=9.0, trail=0.40, alpha=0.72, width=(1.3, 2.4), head=(236, 194, 110), tail=(180, 137, 72), speed_boost=0),
    # Heartbeat timeout: no moving light — a steady dim amber rim (drawn in the
    # base image) reads as "paused" instead of a stray highlight stuck at one edge.
    "stale": None,
    "error": dict(fps=15, period=2.4, trail=0.55, alpha=1.0, width=(1.8, 3.2), head=(255, 138, 128), tail=(255, 176, 84), speed_boost=0),
    "idle": None,
    "done": None,
    "offline": None,
}

STATUS_LABELS = {
    "running": "执行中",
    "thinking": "思考中",
    "waiting_background": "等待后台",
    "idle": "空闲休眠",
    "done": "已完成",
    "error": "报错",
    "stale": "心跳超时",
    "offline": "未连接",
}

DOT_COLORS = {
    "running": (71, 224, 143),
    "thinking": (71, 224, 143),
    "waiting_background": (245, 196, 81),
    "idle": (225, 181, 96),
    "done": (117, 129, 151),
    "error": (255, 93, 98),
    "stale": (204, 158, 72),
    "offline": (99, 110, 132),
}

TOP_BORDER_BASE = {
    "active": (90, 79, 52),
    "waiting": (74, 67, 50),
    "stale": (146, 116, 62),
    "error": (126, 58, 65),
    "none": (54, 63, 84),
}

ALLOWED_STATUSES = (
    "running",
    "thinking",
    "waiting_background",
    "done",
    "error",
    "idle",
)

DEFAULT_CONFIG: dict[str, Any] = {
    "progress_path": "",
    "opacity": 1.0,
    "log_lines": 200,
    "summary_mode": "local",
    # v3: detailed = two full capsules; simple = whale badge + current-step card.
    # show_tasks controls the directory tree panel above the detailed capsules.
    "appearance": {"mode": "simple", "show_tasks": True, "tasks_collapsed": True},
    # 任务结束/空闲后先维持全亮一段时间，再淡化或收起（不是透明度渐变）。
    "quiet": {"mode": "hide", "fade_opacity": 0.20, "delay_sec": 8.0},
    # 鼠标在 HUD 附近快速反向晃动两下可临时隐藏；移动幅度/时间窗/外扩边距可调。
    "shake": {"enabled": True, "leg_px": 16.0, "window_sec": 0.50, "margin_px": 32.0},
    "flash": {
        "enabled": False,
        "api_key": "",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "timeout_sec": 10.0,
        "min_interval_sec": 8.0,
        "max_chars": 1200,
    },
    "window": {"x": None, "y": None, "collapsed": False},
    "popup": {"width": 640, "height": 380},
    "theme": {
        "preset": "amber",
        "running": {"head": "#FFF0C4", "tail": "#E8A33D", "fps": 15, "period": 4.6, "trail": 0.62, "width": 3.0, "alpha": 0.95},
        "waiting": {"head": "#ECC26E", "tail": "#B48948", "fps": 10, "period": 9.0, "trail": 0.40, "width": 2.4, "alpha": 0.72},
        "error": {"head": "#FF8A80", "tail": "#FFB054", "fps": 15, "period": 2.4, "trail": 0.55, "width": 3.2, "alpha": 1.0},
    },
}

FLOW_THEME_LIMITS: dict[str, dict[str, tuple[float, float]]] = {
    "running": {"fps": (8, 24), "period": (0.8, 16.0), "trail": (0.06, 0.85), "width": (1.4, 5.0), "alpha": (0.30, 1.0)},
    "waiting": {"fps": (6, 20), "period": (2.0, 15.0), "trail": (0.06, 0.85), "width": (1.2, 4.5), "alpha": (0.30, 1.0)},
    "error": {"fps": (8, 24), "period": (0.6, 5.0), "trail": (0.08, 0.85), "width": (1.4, 5.0), "alpha": (0.40, 1.0)},
}


def normalize_theme(raw: Any) -> dict[str, Any]:
    """Tolerant, strict-range theme normalizer shared with the sidebar console contract."""
    theme = copy.deepcopy(DEFAULT_CONFIG["theme"])
    if not isinstance(raw, dict):
        return theme
    if isinstance(raw.get("preset"), str):
        theme["preset"] = raw["preset"][:32]
    for mode, limits in FLOW_THEME_LIMITS.items():
        src = raw.get(mode)
        if not isinstance(src, dict):
            continue
        dst = theme[mode]
        for key in ("head", "tail"):
            value = src.get(key)
            if isinstance(value, str) and len(value.strip()) == 7 and value.strip().startswith("#"):
                try:
                    int(value.strip()[1:], 16)
                    dst[key] = value.strip().upper()
                except ValueError:
                    pass
        for key, (lo, hi) in limits.items():
            value = _as_number(src.get(key)) if "_as_number" in globals() else None
            if value is None:
                try:
                    value = float(src.get(key))
                except (TypeError, ValueError):
                    value = None
                if value is not None and not math.isfinite(value):
                    value = None
            if value is not None:
                dst[key] = int(round(max(lo, min(hi, value)))) if key == "fps" else round(max(lo, min(hi, value)), 3)
    return theme


def _hex_rgb(value: str) -> tuple[int, int, int]:
    s = value.strip().lstrip("#")
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def normalize_hex_color(value: Any) -> str | None:
    """Return a canonical #RRGGBB color, or None when the text is not a full hex color."""
    s = str(value or "").strip().lstrip("#")
    if len(s) != 6 or any(c not in "0123456789abcdefABCDEF" for c in s):
        return None
    return "#" + s.upper()


def flow_style_from_theme(theme: dict[str, Any], status: str) -> dict[str, Any] | None:
    """Resolve a status to a drawable flow style, honoring sidebar theme values."""
    mode = None
    if status in ("running", "thinking"):
        mode = "running"
    elif status == "waiting_background":
        mode = "waiting"
    elif status == "error":
        mode = "error"
    if mode is None:
        return None
    theme = normalize_theme(theme)
    spec = theme[mode]
    w = float(spec["width"])
    return {
        "fps": int(round(float(spec["fps"]))),
        "period": float(spec["period"]),
        "trail": float(spec["trail"]),
        "alpha": float(spec["alpha"]),
        "width": (max(0.9, w * 0.48), w),
        "head": _hex_rgb(str(spec["head"])),
        "tail": _hex_rgb(str(spec["tail"])),
    }

COLORS = {
    "title": (236, 241, 251, 255),
    "heartbeat": (158, 170, 193, 255),
    "heartbeat_warn": (224, 183, 100, 255),
    "muted": (143, 154, 177, 255),
    "summary": (242, 246, 255, 255),
    "label": (140, 152, 177, 255),
    "value": (236, 242, 253, 255),
    "value_amber": (246, 205, 118, 255),
    "value_green": (142, 224, 176, 255),
    "link": (150, 180, 255, 255),
    "link_hover": (190, 212, 255, 255),
    "error": (255, 126, 130, 255),
    "error_bg": (255, 82, 90, 40),
}


# ───────────────────────────── DPI / Win32 ─────────────────────────────
def enable_dpi_awareness() -> None:
    """Call before creating Tk so geometry is in physical pixels on every monitor."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.WinDLL("user32").SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.WinDLL("user32").SetProcessDPIAware()
    except Exception:
        pass


if IS_WINDOWS:
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _LRESULT = ctypes.c_ssize_t
    _user32.GetParent.argtypes = [wintypes.HWND]
    _user32.GetParent.restype = wintypes.HWND
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = _LRESULT
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, _LRESULT]
    _user32.SetWindowLongPtrW.restype = _LRESULT
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HANDLE
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HANDLE]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    _user32.GetDpiForWindow.restype = wintypes.UINT
    _user32.GetDpiForSystem.restype = wintypes.UINT
    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HANDLE
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HANDLE
    _user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.SystemParametersInfoW.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    _user32.SystemParametersInfoW.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetClientRect.restype = wintypes.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HANDLE, ctypes.POINTER(wintypes.POINT),
        ctypes.POINTER(wintypes.SIZE), wintypes.HANDLE, ctypes.POINTER(wintypes.POINT),
        wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
    ]
    _user32.UpdateLayeredWindow.restype = wintypes.BOOL
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HANDLE]
    _gdi32.CreateCompatibleDC.restype = wintypes.HANDLE
    _gdi32.CreateDIBSection.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    _gdi32.CreateDIBSection.restype = wintypes.HANDLE
    _gdi32.SelectObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _gdi32.SelectObject.restype = wintypes.HANDLE
    _gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.DeleteDC.argtypes = [wintypes.HANDLE]
    _gdi32.DeleteDC.restype = wintypes.BOOL


GWL_EXSTYLE = -20
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_APPWINDOW = 0x00040000
WS_EX_TRANSPARENT = 0x00000020
HWND_TOPMOST = wintypes.HWND(-1) if IS_WINDOWS else None
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_NOOWNERZORDER = 0x0200
ULW_ALPHA = 2
AC_SRC_OVER = 0
AC_SRC_ALPHA = 1
MONITOR_DEFAULTTONEAREST = 2
SPI_GETWORKAREA = 48
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class _RGBQUAD(ctypes.Structure):
    _fields_ = [("rgbBlue", wintypes.BYTE), ("rgbGreen", wintypes.BYTE),
                ("rgbRed", wintypes.BYTE), ("rgbReserved", wintypes.BYTE)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", _BITMAPINFOHEADER), ("bmiColors", _RGBQUAD * 1)]


class _BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", wintypes.BYTE),
        ("BlendFlags", wintypes.BYTE),
        ("SourceConstantAlpha", wintypes.BYTE),
        ("AlphaFormat", wintypes.BYTE),
    ]


def widget_hwnd(widget: tk.Misc) -> int:
    if not IS_WINDOWS:
        return 0
    try:
        inner = widget.winfo_id()
    except tk.TclError:
        return 0
    parent = _user32.GetParent(inner)
    return int(parent or inner or 0)


def set_exstyle(hwnd: int, add: int = 0, remove: int = 0, *, frame_changed: bool = True) -> None:
    if not IS_WINDOWS or not hwnd:
        return
    style = int(_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
    new_style = ((style | add) & ~remove) & 0xFFFFFFFFFFFFFFFF
    if new_style != style:
        _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, _LRESULT(new_style))
    if frame_changed:
        _user32.SetWindowPos(
            hwnd, None, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )


def make_noactivate_tool(window: tk.Misc, *, topmost: bool = True) -> None:
    """Keep helper windows out of Alt+Tab and (for tooltips/HUD) prevent focus theft."""
    if not IS_WINDOWS:
        return
    hwnd = widget_hwnd(window)
    if hwnd:
        add = WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | (WS_EX_TOPMOST if topmost else 0)
        set_exstyle(hwnd, add=add, remove=WS_EX_APPWINDOW, frame_changed=False)


def raise_own_popup_menus() -> int:
    """Tk's native popup menus (#32768) are not topmost, so our always-on-top HUD
    would draw over its own right-click menu. Promote every visible menu owned by
    this process to the top of the topmost band (works for cascades/submenus too).
    """
    if not IS_WINDOWS:
        return 0
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.EnumWindows.argtypes = [ctypes.c_void_p, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    found: list[int] = []
    pid = os.getpid()

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _cb(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd):
            return True
        owner = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid:
            return True
        cls = ctypes.create_unicode_buffer(32)
        _user32.GetClassNameW(hwnd, cls, 32)
        if cls.value == "#32768":
            found.append(int(hwnd or 0))
        return True

    _user32.EnumWindows(_cb, 0)
    for hwnd in found:
        style = int(_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        if style & WS_EX_TOPMOST:
            continue
        set_exstyle(hwnd, add=WS_EX_TOPMOST, frame_changed=False)
        _user32.SetWindowPos(
            hwnd, HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | 0x0040,
        )
    return len(found)


def get_dpi_scale(hwnd: int = 0) -> float:
    env = os.environ.get("AGENT_HUD_FORCE_SCALE")
    if env:
        try:
            value = float(env)
            if 0.5 <= value <= 4.0:
                return value
        except ValueError:
            pass
    if not IS_WINDOWS:
        return 1.0
    try:
        dpi = int(_user32.GetDpiForWindow(hwnd)) if hwnd else 0
    except Exception:
        dpi = 0
    if not dpi:
        try:
            dpi = int(_user32.GetDpiForSystem())
        except Exception:
            dpi = 96
    return max(0.75, min(4.0, dpi / 96.0))


def primary_work_area() -> tuple[int, int, int, int]:
    if IS_WINDOWS:
        rect = wintypes.RECT()
        if _user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            return (rect.left, rect.top, rect.right, rect.bottom)
    return (0, 0, 1920, 1080)


def work_area_for_point(x: int, y: int) -> tuple[int, int, int, int]:
    """Work area (taskbar excluded) of the monitor nearest to a screen point."""
    if IS_WINDOWS:
        try:
            handle = _user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), MONITOR_DEFAULTTONEAREST)
            info = _MONITORINFO()
            info.cbSize = ctypes.sizeof(_MONITORINFO)
            if handle and _user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                r = info.rcWork
                return (int(r.left), int(r.top), int(r.right), int(r.bottom))
        except Exception:
            pass
    return primary_work_area()


def virtual_screen_rect() -> tuple[int, int, int, int]:
    if IS_WINDOWS:
        try:
            left = int(_user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
            top = int(_user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
            width = int(_user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
            height = int(_user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
            if width > 0 and height > 0:
                return (left, top, left + width, top + height)
        except Exception:
            pass
    return (0, 0, 1920, 1080)


def work_area_for_window(x: int, y: int, w: int, h: int) -> tuple[int, int, int, int]:
    return work_area_for_point(x + w // 2, y + h // 2)


def clamp_into_work_area(
    x: int, y: int, w: int, h: int, work_area: tuple[int, int, int, int] | None = None,
) -> tuple[int, int, tuple[int, int, int, int]]:
    left, top, right, bottom = work_area if work_area is not None else work_area_for_window(x, y, w, h)
    max_x = max(left, right - w)
    max_y = max(top, bottom - h)
    return (max(left, min(x, max_x)), max(top, min(y, max_y)), (left, top, right, bottom))


def monitor_work_area_at(x: int, y: int) -> tuple[int, int, int, int]:
    return work_area_for_point(x, y)


class LayeredWindow:
    """Per-pixel-alpha borderless window surface via GDI + UpdateLayeredWindow."""

    def __init__(self, hwnd: int) -> None:
        self.hwnd = hwnd
        self.screen_dc = _user32.GetDC(None)
        self.mem_dc = _gdi32.CreateCompatibleDC(self.screen_dc)
        self.hbitmap: int | None = None
        self.old_bitmap: int | None = None
        self.bits: ctypes.c_void_p | None = None
        self.width = 0
        self.height = 0
        if not self.screen_dc or not self.mem_dc:
            raise OSError("cannot create layered DC")

    def _ensure_dib(self, width: int, height: int) -> None:
        if self.hbitmap is not None and self.width == width and self.height == height:
            return
        if self.old_bitmap is not None and self.mem_dc:
            _gdi32.SelectObject(self.mem_dc, self.old_bitmap)
            self.old_bitmap = None
        if self.hbitmap is not None:
            _gdi32.DeleteObject(self.hbitmap)
            self.hbitmap = None
        bmi = _BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = width
        bmi.bmiHeader.biHeight = -height  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        bits = ctypes.c_void_p()
        hbitmap = _gdi32.CreateDIBSection(
            self.screen_dc, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0,
        )
        if not hbitmap:
            raise OSError(f"CreateDIBSection failed: {ctypes.get_last_error()}")
        self.hbitmap = int(hbitmap)
        self.bits = bits
        self.old_bitmap = int(_gdi32.SelectObject(self.mem_dc, self.hbitmap))
        self.width, self.height = width, height

    def update(self, image: Image.Image, opacity: float = 1.0) -> None:
        """Push a premultiplied RGBA frame; opacity scales the whole HUD."""
        rgba = image if image.mode == "RGBA" else image.convert("RGBA")
        width, height = rgba.size
        self._ensure_dib(width, height)
        red, green, blue, alpha = rgba.split()
        opacity = max(0.05, min(1.0, float(opacity)))
        if opacity < 0.999:
            alpha = alpha.point(lambda value: int(value * opacity + 0.5))
        red = ImageChops.multiply(red, alpha)
        green = ImageChops.multiply(green, alpha)
        blue = ImageChops.multiply(blue, alpha)
        # BGRA byte order, channels already premultiplied by alpha.
        data = Image.merge("RGBA", (blue, green, red, alpha)).tobytes("raw", "RGBA")
        ctypes.memmove(self.bits, data, len(data))
        blend = _BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        # Some Windows 11 builds treat a NULL pptDst/psize as an empty surface (the
        # call still returns TRUE, but the window stays invisible). Always pass
        # the current window rectangle and an explicit source origin.
        rect = wintypes.RECT()
        _user32.GetWindowRect(self.hwnd, ctypes.byref(rect))
        pt_dst = wintypes.POINT(rect.left, rect.top)
        size = wintypes.SIZE(width, height)
        pt_src = wintypes.POINT(0, 0)
        ok = _user32.UpdateLayeredWindow(
            self.hwnd, self.screen_dc, ctypes.byref(pt_dst), ctypes.byref(size),
            self.mem_dc, ctypes.byref(pt_src), 0,
            ctypes.byref(blend), ULW_ALPHA,
        )
        if not ok:
            raise OSError(f"UpdateLayeredWindow failed: {ctypes.get_last_error()}")

    def close(self) -> None:
        try:
            if self.old_bitmap is not None and self.mem_dc:
                _gdi32.SelectObject(self.mem_dc, self.old_bitmap)
                self.old_bitmap = None
            if self.hbitmap is not None:
                _gdi32.DeleteObject(self.hbitmap)
                self.hbitmap = None
            if self.mem_dc:
                _gdi32.DeleteDC(self.mem_dc)
                self.mem_dc = None
            if self.screen_dc:
                _user32.ReleaseDC(None, self.screen_dc)
                self.screen_dc = None
        except Exception:
            pass


# ───────────────────────────── 配置 / 路径 / 快照 ─────────────────────────────
def appdata_dir() -> Path:
    appdata = os.environ.get("APPDATA")
    root = Path(appdata) if appdata else Path.home() / ".config"
    return root / APP_NAME


def resolve_config_path(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env = os.environ.get("AGENT_HUD_CONFIG")
    if env:
        return Path(env).expanduser()
    return appdata_dir() / "config.json"


def _as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        try:
            number = float(value.strip())
            return number if math.isfinite(number) else None
        except ValueError:
            return None
    return None


def _as_int(value: Any, default: int = 0) -> int:
    number = _as_number(value)
    return default if number is None else max(0, int(number))


def _as_float(value: Any, default: float = 0.0, *, minimum: float = 0.0) -> float:
    number = _as_number(value)
    return default if number is None else max(minimum, number)


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _clean_line(value: Any) -> str:
    return " ".join(str(value).split())


def load_config(config_path: Path) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return cfg
    if not isinstance(raw, dict):
        return cfg
    for key in ("progress_path", "summary_mode"):
        if isinstance(raw.get(key), str):
            cfg[key] = raw[key]
    if cfg["summary_mode"] not in ("local", "flash"):
        cfg["summary_mode"] = "local"
    opacity = _as_number(raw.get("opacity"))
    if opacity is not None:
        cfg["opacity"] = round(max(0.35, min(1.0, opacity)), 2)
    logs = _as_number(raw.get("log_lines"))
    if logs is not None and int(logs) > 0:
        cfg["log_lines"] = max(20, min(1000, int(logs)))
    flash_raw = raw.get("flash")
    if isinstance(flash_raw, dict):
        f = cfg["flash"]
        if isinstance(flash_raw.get("enabled"), bool):
            f["enabled"] = flash_raw["enabled"]
        for key in ("api_key", "base_url", "model"):
            if isinstance(flash_raw.get(key), str):
                f[key] = flash_raw[key]
        timeout = _as_number(flash_raw.get("timeout_sec"))
        if timeout is not None:
            f["timeout_sec"] = max(2.0, min(30.0, timeout))
        interval = _as_number(flash_raw.get("min_interval_sec"))
        if interval is not None:
            f["min_interval_sec"] = max(3.0, min(300.0, interval))
        max_chars = _as_number(flash_raw.get("max_chars"))
        if max_chars is not None:
            f["max_chars"] = max(200, min(4000, int(max_chars)))
    window_raw = raw.get("window")
    if isinstance(window_raw, dict):
        w = cfg["window"]
        for axis in ("x", "y"):
            value = _as_number(window_raw.get(axis))
            w[axis] = int(value) if value is not None else None
        w["collapsed"] = bool(window_raw.get("collapsed", False))
    popup_raw = raw.get("popup")
    if isinstance(popup_raw, dict):
        p = cfg["popup"]
        width = _as_number(popup_raw.get("width"))
        if width is not None:
            p["width"] = max(430, min(1100, int(width)))
        height = _as_number(popup_raw.get("height"))
        if height is not None:
            p["height"] = max(290, min(640, int(height)))
    if isinstance(raw.get("theme"), dict):
        cfg["theme"] = normalize_theme(raw["theme"])
    quiet_raw = raw.get("quiet")
    if isinstance(quiet_raw, dict):
        q = cfg["quiet"]
        if quiet_raw.get("mode") in ("fade", "hide", "off"):
            q["mode"] = quiet_raw["mode"]
        fade = _as_number(quiet_raw.get("fade_opacity"))
        if fade is not None:
            q["fade_opacity"] = round(max(0.06, min(0.75, fade)), 2)
        delay = _as_number(quiet_raw.get("delay_sec"))
        if delay is not None:
            q["delay_sec"] = round(max(0.0, min(30.0, delay)), 1)
    appearance_raw = raw.get("appearance")
    if isinstance(appearance_raw, dict):
        a = cfg["appearance"]
        if appearance_raw.get("mode") in ("detailed", "simple"):
            a["mode"] = appearance_raw["mode"]
        for key in ("show_tasks", "tasks_collapsed"):
            if isinstance(appearance_raw.get(key), bool):
                a[key] = appearance_raw[key]
    shake_raw = raw.get("shake")
    if isinstance(shake_raw, dict):
        s = cfg["shake"]
        if isinstance(shake_raw.get("enabled"), bool):
            s["enabled"] = shake_raw["enabled"]
        for key, lo, hi in (("leg_px", 8.0, 40.0), ("window_sec", 0.3, 1.0), ("margin_px", 8.0, 80.0)):
            value = _as_number(shake_raw.get(key))
            if value is not None:
                s[key] = round(max(lo, min(hi, value)), 2)
    return cfg


def save_config(path: Path, cfg: dict[str, Any]) -> bool:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(cfg, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        tmp = path.parent / f".{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        return True
    except (OSError, ValueError):
        return False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if IS_WINDOWS:
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5  # access denied still means it exists
        try:
            code = wintypes.DWORD()
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code)) and code.value == 259)
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_pid_file(pid_path: Path) -> int:
    try:
        return int(pid_path.read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0


def resolve_progress_path(
    explicit: str | None,
    config_path: Path,
    cfg: dict[str, Any],
    workspace: str | None = None,
) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    if workspace:
        return Path(workspace).expanduser() / "progress.json"
    env = os.environ.get("AGENT_HUD_PROGRESS")
    if env:
        return Path(os.path.expandvars(env)).expanduser()
    configured = str(cfg.get("progress_path") or "").strip()
    if configured:
        candidate = Path(os.path.expandvars(configured)).expanduser()
        if not candidate.is_absolute():
            candidate = config_path.parent / candidate
        return candidate
    return config_path.parent / "progress.json"


def normalize_snapshot(raw: dict[str, Any], *, file_mtime: float = 0.0, log_limit: int = 200) -> dict[str, Any]:
    """Tolerant reader: bad individual fields fall back to defaults, never raises."""
    status = raw.get("status")
    if status not in ALLOWED_STATUSES:
        status = "idle"
    logs_raw = raw.get("logs")
    lines: list[str] = []
    if isinstance(logs_raw, str):
        logs_raw = logs_raw.splitlines()
    if isinstance(logs_raw, list):
        for item in logs_raw:
            if item is None:
                continue
            text = item if isinstance(item, str) else str(item)
            for line in text.splitlines():
                line = line.rstrip()
                if line.strip():
                    lines.append(line[:4000])
    updated = _as_number(raw.get("updated_at"))
    if updated is None or updated <= 0:
        updated = file_mtime
    cache = _as_float(raw.get("cache_hit_pct"), 0.0)
    return {
        "status": status,
        "summary": _as_text(raw.get("summary")).strip(),
        "step": _as_int(raw.get("step")),
        "total_steps": _as_int(raw.get("total_steps")),
        "project": _as_text(raw.get("project")).strip(),
        "model": _as_text(raw.get("model")).strip(),
        "elapsed_sec": _as_float(raw.get("elapsed_sec"), 0.0),
        "tokens": _as_int(raw.get("tokens")),
        "cache_hit_pct": max(0.0, min(100.0, cache)),
        "cost": _as_float(raw.get("cost"), 0.0),
        "background_tasks": _as_int(raw.get("background_tasks")),
        "updated_at": float(updated),
        "error": _as_text(raw.get("error")).strip(),
        "logs": lines[-max(1, int(log_limit)):],
        "tree": normalize_tree(raw.get("tree")),
        "subagents": normalize_subagents(raw.get("subagents")),
    }


def normalize_tree(raw: Any) -> dict[str, Any] | None:
    """Optional task directory (from DSH timeline) shown above the HUD."""
    if not isinstance(raw, dict):
        return None
    tasks: list[dict[str, Any]] = []
    seen: set[str] = set()
    allowed = {"pending", "active", "done", "blocked", "paused", "retired"}
    for idx, item in enumerate(raw.get("tasks") or []):
        if not isinstance(item, dict):
            continue
        title = _clean_line(item.get("title") or "")
        if not title:
            continue
        tid = str(item.get("id") or f"t{idx}")[:64]
        if tid in seen:
            continue
        seen.add(tid)
        status = item.get("status") if item.get("status") in allowed else "pending"
        parent = item.get("parent")
        tasks.append({
            "id": tid, "title": title[:120], "status": status,
            "parent": str(parent)[:64] if parent else "",
        })
    if not tasks:
        return None
    return {
        "id": str(raw.get("id") or "")[:80],
        "title": _clean_line(raw.get("title") or "任务目录")[:100],
        "tasks": tasks[:80],
    }


def normalize_subagents(raw: Any) -> list[dict[str, Any]]:
    """Optional child-agent rows projected from DSH session logs (max 8)."""
    if not isinstance(raw, list):
        return []
    allowed = {"running", "thinking", "waiting_background", "done", "error", "idle", "starting"}
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or f"s{idx}")[:80]
        if sid in seen:
            continue
        seen.add(sid)
        name = _clean_line(item.get("name") or "")[:40]
        label = _clean_line(item.get("label") or "")[:80]
        summary = _clean_line(item.get("summary") or "")
        if not summary and not label and not name:
            continue
        st = item.get("status")
        if st not in allowed:
            st = "idle"
        rows.append({
            "id": sid, "name": name, "label": label,
            "status": st, "summary": summary[:160],
            "steps": max(0, _as_int(item.get("steps"))),
            "elapsed_sec": max(0.0, _as_float(item.get("elapsed_sec"), 0.0)),
        })
    return rows[:8]


def read_progress_snapshot(path: Path, log_limit: int = 200) -> dict[str, Any] | None:
    """Return normalized snapshot, or None when missing / unreadable / malformed."""
    try:
        stat = path.stat()
        if stat.st_size > 16 * 1024 * 1024:
            return None
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeError):
        return None
    if not isinstance(raw, dict):
        return None
    snapshot = normalize_snapshot(raw, file_mtime=stat.st_mtime, log_limit=log_limit)
    snapshot["_signature"] = hashlib.sha1(
        json.dumps(raw, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()
    return snapshot


def visual_state(snapshot: dict[str, Any] | None, now: float) -> tuple[str, float, bool]:
    """Return (visual status, age seconds, stale)."""
    if snapshot is None:
        return ("offline", 0.0, False)
    age = max(0.0, now - float(snapshot.get("updated_at") or 0.0))
    stale = age > STALE_AFTER
    raw_status = snapshot.get("status", "idle")
    if raw_status == "error":
        return ("error", age, stale)
    if stale:
        return ("stale", age, True)
    return (raw_status if raw_status in STATUS_LABELS else "idle", age, False)


def read_alert_state(path: Path, now: float | None = None, *, max_age: float = 900.0) -> dict[str, Any] | None:
    """Read the tiny reminder file written by the DSH sound-alert bundle.

    The bundle writes only on real reminders (`done` / `ask`) or when a reminder
    is acknowledged / a new turn starts (`clear`). Missing, half-written, stale
    or malformed files are ignored silently, just like progress.json.
    """
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "")
    if kind not in ("done", "ask"):
        return None
    at = _as_number(raw.get("at"))
    if at is None:
        return None
    current = time.time() if now is None else float(now)
    age = current - at
    if age < -5.0 or age > max_age:
        return None
    ident = str(raw.get("id") or "").strip() or f"{kind}:{at:.3f}"
    return {
        "kind": kind,
        "id": ident[:80],
        "title": _clean_line(raw.get("title") or "")[:80],
        "message": _clean_line(raw.get("message") or "")[:120],
        "at": at,
    }


# ───────────────────────────── 本地摘要 / 格式化 ─────────────────────────────
SUMMARY_KEYWORDS = (
    "正在", "完成", "失败", "错误", "步骤", "导出", "写入", "等待", "思考",
    "运行", "生成", "整理", "扫描", "校验", "执行", "读取", "保存", "构建", "测试",
)
SUMMARY_FALLBACKS = {
    "running": "正在执行任务",
    "thinking": "正在思考下一步",
    "waiting_background": "等待后台任务返回",
    "done": "任务已完成",
    "error": "任务执行出错",
    "idle": "当前没有运行中的任务",
}


def _truncate_chars(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    limit = max(1, max_chars)
    if limit == 1:
        return "…"
    window = text[: limit - 1]
    cut = -1
    for i in range(len(window) - 1, int(len(window) * 0.55) - 1, -1):
        if window[i] in "，,、；;：: ":
            cut = i
            break
    if cut > 0:
        return window[:cut].rstrip("，,、；;：: ") + "…"
    return window.rstrip() + "…"


def local_summarize(raw_summary: str, status: str, logs: list[str], max_chars: int = 64) -> str:
    """零 Token 的本地摘要：清洗 → 选关键句 → 句读处截断。"""
    text = _clean_line(raw_summary)
    if not text:
        for line in reversed(logs or []):
            candidate = _clean_line(line)
            if candidate:
                text = candidate
                break
    if not text:
        return SUMMARY_FALLBACKS.get(status, "等待任务数据…")
    # 按句子边界切分，优先取含进度关键词的关键句。
    sentences: list[str] = []
    buf = ""
    for ch in text:
        buf += ch
        if ch in "。！？!?；;":
            if buf.strip():
                sentences.append(buf.strip())
            buf = ""
    if buf.strip():
        sentences.append(buf.strip())
    chosen = sentences[0] if sentences else text
    for sentence in sentences[:4]:
        if any(word in sentence for word in SUMMARY_KEYWORDS):
            chosen = sentence
            break
    chosen = chosen.rstrip("。！？!?；;")
    return _truncate_chars(chosen, max_chars)


def format_elapsed(seconds: float) -> str:
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    minutes, sec = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m{sec:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def format_elapsed_long(seconds: float) -> str:
    total = max(0, int(seconds))
    hours, rem = divmod(total, 3600)
    minutes, sec = divmod(rem, 60)
    parts = []
    if hours:
        parts.append(f"{hours} 小时")
    if minutes or hours:
        parts.append(f"{minutes} 分")
    parts.append(f"{sec} 秒")
    return " ".join(parts)


def format_tokens(tokens: int) -> str:
    n = max(0, int(tokens))
    if n < 1000:
        return str(n)
    if n < 1_000_000:
        return f"{n / 1000:.1f}k"
    if 100_000_000 <= n < 1_000_000_000:
        # Keep the compact three-character style (e.g. 137M) so the stats
        # column never falls back to an ellipsis for long sessions.
        return f"{n / 1_000_000:.0f}M"
    if n < 1_000_000_000:
        return f"{n / 1_000_000:.2f}M"
    return f"{n / 1_000_000_000:.2f}B"


def format_cost(cost: float) -> str:
    value = max(0.0, float(cost))
    if value and value < 0.01:
        return f"{value:.4f}"
    return f"{value:,.2f}"


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def mix(a: tuple[int, ...], b: tuple[int, ...], t: float) -> tuple[int, int, int]:
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))  # type: ignore[return-value]


def _rgba(color: tuple[int, int, int], alpha: int = 255) -> tuple[int, int, int, int]:
    return (color[0], color[1], color[2], alpha)


# ───────────────────────────── 鲸鱼图标（Pillow 矢量绘制） ─────────────────────────────
def _rot_ellipse_points(cx: float, cy: float, rx: float, ry: float, angle_deg: float, scale: float, n: int = 40):
    angle = math.radians(angle_deg)
    cos_a, sin_a = math.cos(angle), math.sin(angle)
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x = rx * math.cos(t)
        y = ry * math.sin(t)
        pts.append(((cx + x * cos_a - y * sin_a) * scale, (cy + x * sin_a + y * cos_a) * scale))
    return pts


_WHALE_CACHE: dict[int, Image.Image] = {}
_WHALE_SOURCE: Image.Image | None = None
_WHALE_SOURCE_TRIED = False


def whale_asset_candidates() -> list[Path]:
    """Look for the bundled official DeepSeek whale artwork (no network, no runtime drawing)."""
    here = Path(__file__).resolve().parent
    candidates: list[Path] = []
    env_dir = os.environ.get("AGENT_HUD_ASSET_DIR")
    if env_dir:
        candidates.append(Path(env_dir) / "deepseek-whale.png")
    candidates.append(here / "assets" / "deepseek-whale.png")
    candidates.append(here.parent / "assets" / "deepseek-whale.png")
    return candidates


def _load_whale_source() -> Image.Image | None:
    """Load the official FishLogo silhouette raster once and trim its transparent padding."""
    global _WHALE_SOURCE, _WHALE_SOURCE_TRIED
    if _WHALE_SOURCE_TRIED:
        return _WHALE_SOURCE
    _WHALE_SOURCE_TRIED = True
    for path in whale_asset_candidates():
        try:
            with Image.open(path) as opened:
                image = opened.convert("RGBA")
            bbox = image.getchannel("A").getbbox()
            if bbox is None:
                continue
            _WHALE_SOURCE = image.crop(bbox)
            return _WHALE_SOURCE
        except (OSError, ValueError):
            continue
    return None


def make_whale_icon(width_px: int) -> Image.Image:
    """High-resolution official DeepSeek whale mark, rendered from the bundled PNG asset.

    The artwork comes from DSH's own FishLogo vector geometry (see assets/README.md);
    it is never assembled from ellipses or polygons at runtime. A faint blue halo is
    baked into the cached icon so it sits naturally on the dark glass capsule.
    """
    width_px = max(12, int(width_px))
    cached = _WHALE_CACHE.get(width_px)
    if cached is not None:
        return cached
    source = _load_whale_source()
    if source is None:
        result = Image.new("RGBA", (width_px, max(1, int(round(width_px * 0.7)))), (0, 0, 0, 0))
        _WHALE_CACHE[width_px] = result
        return result
    height_px = max(1, int(round(width_px * source.height / source.width)))
    whale = source.resize((width_px, height_px), Image.Resampling.LANCZOS)
    pad = max(2, int(round(width_px * 0.085)))
    canvas = Image.new("RGBA", (width_px + pad * 2, height_px + pad * 2), (0, 0, 0, 0))
    alpha = whale.getchannel("A")
    glow_alpha = alpha.filter(ImageFilter.GaussianBlur(max(1.0, width_px * 0.035)))
    glow_alpha = glow_alpha.point(lambda value: int(value * 0.34))
    glow = Image.new("RGBA", (width_px, height_px), (70, 170, 255, 0))
    glow.putalpha(glow_alpha)
    canvas.alpha_composite(glow, (pad, pad))
    canvas.alpha_composite(whale, (pad, pad))
    _WHALE_CACHE[width_px] = canvas
    return canvas


# ───────────────────────────── 可选：Flash 摘要（联网，失败回退 local） ─────────────────────────────
class FlashSummarizer:
    """Single-flight background summarizer with a hard local fallback.

    The worker is a daemon thread; it never touches Tk. Results come back via
    a queue drained on the HUD's 1-second tick. At most one request per
    min_interval_sec, and the same log fingerprint is not retried in a loop.
    """

    SYSTEM_PROMPT = (
        "你是桌面进度组件的一句话摘要器。请用不超过 36 个汉字概括任务当前正在做的事，"
        "只输出一句话，不要引号、不要 Markdown、不要解释。"
    )

    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg
        self._queue: "queue.Queue[tuple[str, str, str]]" = queue.Queue()
        self._busy = False
        self._attempted_key: str | None = None
        self._last_call = 0.0
        self._result_text: str | None = None
        self._result_key: str | None = None
        self._error: str = ""
        self._lock = threading.Lock()

    @staticmethod
    def fingerprint(logs: list[str]) -> str:
        lines = logs[-40:]
        digest = hashlib.sha1("\n".join(lines).encode("utf-8", errors="replace")).hexdigest()
        return digest[:16]

    def config_ready(self) -> bool:
        f = self.cfg.get("flash") or {}
        return bool(f.get("enabled") and str(f.get("api_key") or "").strip())

    def reset_attempt(self) -> None:
        with self._lock:
            self._attempted_key = None
            self._error = ""

    def clear_result(self) -> None:
        with self._lock:
            self._result_text = None
            self._result_key = None
            self._error = ""

    @property
    def error_text(self) -> str:
        return self._error

    def visible_text(self, key: str) -> str | None:
        if self._result_key == key and self._result_text:
            return self._result_text
        return None

    def drain(self) -> bool:
        changed = False
        while True:
            try:
                kind, key, payload = self._queue.get_nowait()
            except queue.Empty:
                break
            self._busy = False
            changed = True
            if kind == "ok":
                self._result_text = payload
                self._result_key = key
                self._error = ""
            else:
                if key == self._attempted_key:
                    self._result_text = None
                    self._result_key = None
                    self._error = payload[:240] or "请求失败"
        return changed

    def maybe_request(self, snapshot: dict[str, Any] | None, logs_key: str, now: float) -> float:
        """Start a request if due. Returns seconds until a cooldown retry is needed (0 = none)."""
        self.drain()
        f = self.cfg.get("flash") or {}
        if not snapshot or not self.config_ready():
            return 0.0
        logs = snapshot.get("logs") or []
        if not logs:
            return 0.0
        if self._busy:
            return 0.0
        if self._attempted_key == logs_key:
            return 0.0
        interval = max(3.0, min(300.0, _as_float(f.get("min_interval_sec"), 8.0, minimum=3.0)))
        remaining = self._last_call + interval - now
        if self._last_call > 0 and remaining > 0.05:
            return remaining
        self._start_request(snapshot, logs_key, f, now)
        return 0.0

    def _start_request(self, snapshot: dict[str, Any], logs_key: str, f: dict[str, Any], now: float) -> None:
        self._attempted_key = logs_key
        self._last_call = now
        self._busy = True
        self._error = ""
        self._result_text = None
        self._result_key = None
        api_key = str(f.get("api_key") or "").strip()
        base_url = str(f.get("base_url") or "https://api.deepseek.com").strip().rstrip("/")
        if base_url.endswith("/chat/completions"):
            url = base_url
        else:
            url = base_url + "/chat/completions"
        model = str(f.get("model") or "deepseek-chat").strip()
        timeout = max(2.0, min(30.0, _as_float(f.get("timeout_sec"), 10.0, minimum=2.0)))
        max_chars = max(200, min(4000, int(_as_float(f.get("max_chars"), 1200, minimum=200.0))))
        logs = list(snapshot.get("logs") or [])[-40:]
        joined = "\n".join(str(line) for line in logs)
        if len(joined) > max_chars:
            joined = joined[-max_chars:]
        status_label = STATUS_LABELS.get(str(snapshot.get("status")), str(snapshot.get("status")))
        user_prompt = (
            f"任务状态：{status_label}\n"
            f"步骤：{snapshot.get('step', 0)}/{snapshot.get('total_steps', 0)}\n"
            f"当前步骤原文：{_clean_line(snapshot.get('summary') or '')[:300]}\n"
            f"最近日志（按时间从旧到新）：\n{joined}\n"
            "请概括当前正在做什么："
        )
        worker = threading.Thread(
            target=self._worker,
            args=(url, model, api_key, user_prompt, timeout, logs_key),
            name="hud-flash-summary",
            daemon=True,
        )
        worker.start()

    def _worker(self, url: str, model: str, api_key: str, user_prompt: str, timeout: float, key: str) -> None:
        try:
            body = {
                "model": model,
                "messages": [
                    {"role": "system", "content": self.SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": 0.2,
                "max_tokens": 96,
                "stream": False,
            }
            request = urllib.request.Request(
                url,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "AgentHUD/0.1",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(512 * 1024)
            data = json.loads(raw.decode("utf-8", errors="replace"))
            content = data["choices"][0]["message"]["content"]
            if not isinstance(content, str):
                raise ValueError("返回内容不是文本")
            clean = _clean_line(content).strip("\"'“”‘’` ")
            if not clean:
                raise ValueError("返回了空摘要")
            summary = _truncate_chars(clean, 48)
            self._queue.put(("ok", key, summary))
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read(600).decode("utf-8", errors="replace")
                parsed = json.loads(detail)
                message = parsed.get("error", {}).get("message") if isinstance(parsed, dict) else ""
                detail = _clean_line(message) if message else _clean_line(detail)
            except Exception:
                detail = ""
            self._queue.put(("err", key, f"HTTP {exc.code}" + (f"：{detail[:120]}" if detail else "")))
        except urllib.error.URLError as exc:
            self._queue.put(("err", key, f"网络不可用：{_clean_line(getattr(exc, 'reason', exc))[:120]}"))
        except Exception as exc:  # timeout, bad JSON, missing key…
            self._queue.put(("err", key, f"{type(exc).__name__}：{_clean_line(exc)[:100]}"))


def _get_cursor_pos() -> tuple[int, int] | None:
    """Return the global cursor position in physical desktop pixels."""
    if not IS_WINDOWS:
        return None
    try:
        point = wintypes.POINT()
        if _user32.GetCursorPos(ctypes.byref(point)):
            return int(point.x), int(point.y)
    except Exception:
        pass
    return None


class ShakeDetector:
    """Pure, time-driven detector for a quick back-and-forth pointer wiggle.

    Feed it cursor samples in logical pixels only while the pointer is inside
    the HUD's monitoring halo. Every confirmed reversal needs a real sweep of
    at least ``min_leg`` pixels in the new direction; two confirmed reversals
    inside ``window_sec`` mean "shake". Passing straight through the halo,
    hovering with small jitter, or shaking very slowly never triggers it.
    """

    def __init__(
        self,
        margin: float = SHAKE_MARGIN,
        window_sec: float = SHAKE_WINDOW_SEC,
        min_leg: float = SHAKE_MIN_LEG,
        reversals: int = SHAKE_REVERSALS,
        max_gap: float = SHAKE_MAX_SAMPLE_GAP,
    ) -> None:
        self.margin = float(margin)
        self.window_sec = float(window_sec)
        self.min_leg = float(min_leg)
        self.reversals = max(1, int(reversals))
        self.max_gap = float(max_gap)
        self.reset()

    def reset(self) -> None:
        self._anchor: tuple[float, float] | None = None
        self._direction: tuple[float, float] | None = None
        self._extreme_proj = 0.0
        self._last_t: float | None = None
        self._confirm_times: list[float] = []

    def update(self, x: float, y: float, now: float) -> bool:
        if self._anchor is None or self._last_t is None or (now - self._last_t) > self.max_gap:
            self.reset()
            self._anchor = (float(x), float(y))
            self._last_t = float(now)
            return False
        self._last_t = float(now)
        ax, ay = self._anchor
        dx, dy = float(x) - ax, float(y) - ay
        if self._direction is None:
            dist = math.hypot(dx, dy)
            if dist < self.min_leg:
                return False
            self._direction = (dx / dist, dy / dist)
            self._extreme_proj = dist
            return False
        ux, uy = self._direction
        proj = dx * ux + dy * uy
        if proj > self._extreme_proj:
            self._extreme_proj = proj
            return False
        retrace = self._extreme_proj - proj
        if retrace < self.min_leg:
            return False
        # The previous leg peaked at ``extreme``; use that turning point as the
        # origin of the next leg, already headed the opposite way by retrace px.
        ex = ax + ux * self._extreme_proj
        ey = ay + uy * self._extreme_proj
        nx, ny = float(x) - ex, float(y) - ey
        nd = math.hypot(nx, ny)
        if nd < 1e-6:
            return False
        self._anchor = (ex, ey)
        self._direction = (nx / nd, ny / nd)
        self._extreme_proj = nd
        self._confirm_times = [t for t in self._confirm_times if (now - t) <= self.window_sec]
        self._confirm_times.append(float(now))
        return len(self._confirm_times) >= self.reversals


# ───────────────────────────── 主窗口 ─────────────────────────────
class AgentHUD:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args = args
        self.config_path = resolve_config_path(args.config)
        self.cfg = load_config(self.config_path)
        self.progress_path = resolve_progress_path(args.progress, self.config_path, self.cfg, args.workspace)
        self._pid_path = self.config_path.parent / "hud.pid"
        self._alert_path = self.config_path.parent / "alert.json"
        self._alert: dict[str, Any] | None = None
        self._alert_dismissed_id: str | None = None
        self._config_stamp_last = self._config_stamp()
        self._config_job: str | None = None
        self._opacity = float(self.cfg.get("opacity", 1.0))
        self._effective_opacity = self._opacity
        self._quiet_dim = False
        self._quiet_hidden = False
        self._quiet_since: float | None = None
        self._quiet_docked = False
        self._quiet_restore_collapsed = False
        self._shake_hidden = False
        self._shake_hide_rect: tuple[float, float, float, float] | None = None
        self._shake_zone_ref: tuple[int, int, int, int] | None = None
        self._shake_detector = ShakeDetector()
        self._shake_enabled = True
        self._shake_margin = SHAKE_MARGIN
        self._shake_leg = SHAKE_MIN_LEG
        self._shake_window = SHAKE_WINDOW_SEC
        self._apply_shake_config()
        self._shake_job: str | None = None
        self._settings_dialog: tk.Toplevel | None = None
        self._log_lines = int(self.cfg.get("log_lines", 200))
        self._summary_mode = str(self.cfg.get("summary_mode", "local"))
        self._flash = FlashSummarizer(self.cfg)
        self._flash_job: str | None = None
        self._flash_hint = ""
        self._flash_logs_key = ""
        self._pending_flash_key: str | None = None

        self._closing = False
        appearance = self.cfg.get("appearance") or {}
        self._appearance_mode = "simple" if appearance.get("mode") == "simple" else "detailed"
        self._show_tasks = bool(appearance.get("show_tasks", True))
        self._tasks_collapsed = bool(appearance.get("tasks_collapsed", True))
        self._collapsed = bool(self.cfg.get("window", {}).get("collapsed", False))
        if self._appearance_mode == "simple":
            # v3 default: inactive = just the dim whale badge; an active task
            # automatically wakes it into the compact step card.
            self._collapsed = True
            self._quiet_docked = True
            self._quiet_restore_collapsed = False
            self._quiet_since = time.time() - 3600.0
        self._snapshot: dict[str, Any] | None = None
        self._data_changed_at = time.monotonic()
        self._vstatus = "offline"
        self._age = 0.0
        self._stale = False
        self._heartbeat = "等待任务数据…"
        self._raw_summary = ""
        self._display_summary = "等待任务数据…"
        self._local_summary = "等待任务数据…"
        self._phase = 0.0
        self._anim_job: str | None = None
        self._last_frame_time = 0.0
        self._flow_paths: list[dict[str, Any]] = []
        # One animation cycle is pre-rendered by a separate renderer process
        # and streamed over an anonymous pipe as tiny RGBA glow patches. No
        # temporary files are written: the rasterizer shares neither the GIL
        # nor the heap with Tk, and the main thread only pastes a few already
        # compressed patches onto the cached base before swapping the bitmap.
        self._flow_frame_cache: dict[int, list[tuple[int, int, bytes]]] = {}
        self._flow_packet_queue: queue.Queue[tuple[int, int, int, int, bytes]] = queue.Queue()
        self._flow_style_key: tuple[Any, ...] | None = None
        self._flow_frame_count = 0
        self._flow_render_token = 0
        self._flow_render_proc: subprocess.Popen[bytes] | None = None
        self._flow_worker_failed = False

        self._hover: str | None = None
        self._press: tuple[int, int, str | None] | None = None
        self._dragging = False
        self._drag_offset = (0, 0)
        self._hit_regions: list[tuple[str, tuple[float, float, float, float]]] = []
        self._tip_window: tk.Toplevel | None = None
        self._tip_job: str | None = None
        self._tip_region: str | None = None
        self._tip_text = ""
        self._popup: tk.Toplevel | None = None
        self._popup_canvas: tk.Canvas | None = None
        self._popup_photo: ImageTk.PhotoImage | None = None
        self._popup_item: int | None = None
        self._popup_text: tk.Text | None = None
        self._popup_scroll: tk.Scrollbar | None = None
        self._popup_bg: Image.Image | None = None
        self._popup_hover: str | None = None
        self._popup_sig: str = ""
        self._popup_copy_until = 0.0
        self._popup_copy_count = 0
        self._popup_feedback_job: str | None = None
        self._popup_resize_job: str | None = None
        self._popup_resize_last = 0.0
        self._menu_active = False
        self._menu_watch_job: str | None = None
        self._popup_text_font: tkfont.Font | None = None
        self._flash_dialog: tk.Toplevel | None = None

        self._menu = tk.Menu  # bound after root creation
        self._opacity_var: tk.DoubleVar | None = None
        self._loglines_var: tk.IntVar | None = None
        self._summary_var: tk.StringVar | None = None

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Agent HUD")
        self.root.overrideredirect(True)
        self.root.configure(bg=KEY_COLOR)
        self.root.report_callback_exception = self._tk_exception  # type: ignore[method-assign]

        self.canvas = tk.Canvas(self.root, highlightthickness=0, bd=0, bg=KEY_COLOR, takefocus=0)
        self.canvas.pack(fill="both", expand=True)
        self.root.update_idletasks()
        self.hwnd = widget_hwnd(self.root)
        self._scale = get_dpi_scale(self.hwnd)

        self._base_image: Image.Image | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._canvas_item: int | None = None
        self._photo_size: tuple[int, int] = (0, 0)
        self._layered: LayeredWindow | None = None
        self._layered_error = ""
        self._layered_disabled = bool(args.no_layered) or not IS_WINDOWS
        self._last_view_key: tuple[Any, ...] | None = None
        self._popup_feedback_job: str | None = None
        self._popup_feedback_text = ""
        self._popup_feedback_until = 0.0

        self._compute_layout()
        self._initial_position()
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")
        self._bind_events()
        self._init_window_backend()
        self._build_menu()

        self._poll_job = self.root.after(0, self._tick_poll)
        self._topmost_job = self.root.after(1200, self._enforce_topmost)
        self._config_job = self.root.after(250, self._tick_config)
        self._shake_job = self.root.after(SHAKE_MONITOR_MS, self._tick_shake)
        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)
        # 保证 Ctrl+C（终端启动时）也能优雅收尾
        self._sigint_job = self.root.after(400, self._install_sigint)
        self._write_pid_file()

    # ── 启动 / 窗口后端 ──
    def _install_sigint(self) -> None:
        if not self._closing:
            try:
                import signal
                signal.signal(signal.SIGINT, lambda *_: self.root.after(0, self.shutdown))
            except (ValueError, OSError):
                pass
            self._sigint_job = None

    def _tk_exception(self, exc_type, exc_value, exc_tb) -> None:
        # 后台轮询里的偶发 Tk 错误不应直接弹窗打断使用；仅在调试模式打印
        if getattr(self.args, "debug", False):
            import traceback
            traceback.print_exception(exc_type, exc_value, exc_tb)

    def _init_window_backend(self) -> None:
        self.root.deiconify()
        self.root.update_idletasks()
        self.hwnd = widget_hwnd(self.root) or self.hwnd
        if not self._layered_disabled:
            try:
                set_exstyle(
                    self.hwnd,
                    add=WS_EX_LAYERED | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST,
                    remove=WS_EX_APPWINDOW,
                )
                self._layered = LayeredWindow(self.hwnd)
                self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")
                self.root.update_idletasks()
                _user32.SetWindowPos(
                    self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
                )
            except Exception as exc:
                self._layered_error = str(exc)
                if self._layered is not None:
                    self._layered.close()
                self._layered = None
        if self._layered is None:
            self._setup_fallback_backend()
        self._render_base()

    def _setup_fallback_backend(self) -> None:
        # 普通边框窗口 + 颜色键透明（无逐像素 alpha，但交互与动画保持完整）
        if IS_WINDOWS and self.hwnd:
            set_exstyle(
                self.hwnd,
                add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST,
                remove=WS_EX_APPWINDOW,
                frame_changed=False,
            )
        try:
            self.root.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        try:
            self.root.wm_attributes("-transparentcolor", KEY_COLOR)
        except tk.TclError:
            pass
        try:
            self.root.wm_attributes("-alpha", self._opacity)
        except tk.TclError:
            pass

    def _push_frame(self, image: Image.Image) -> None:
        if self._closing or getattr(self, "_shake_hidden", False):
            return
        if self._layered is not None:
            try:
                self._layered.update(image, getattr(self, "_effective_opacity", self._opacity))
            except Exception as exc:
                self._layered_error = str(exc)
            return
        if image.size != self._photo_size or self._photo is None:
            self._photo = ImageTk.PhotoImage(image, master=self.root)
            self._photo_size = image.size
            if self._canvas_item is None:
                self._canvas_item = self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
            else:
                self.canvas.itemconfigure(self._canvas_item, image=self._photo)
        else:
            self._photo.paste(image)

    def _initial_position(self) -> None:
        win = self.cfg.get("window", {})
        saved_x, saved_y = win.get("x"), win.get("y")
        if isinstance(saved_x, int) and isinstance(saved_y, int):
            x, y = saved_x, saved_y
        else:
            left, top, right, bottom = primary_work_area()
            x = right - self.width - 20
            y = bottom - self.height - 22
        self.x, self.y, _ = clamp_into_work_area(int(x), int(y), self.width, self.height)

    def _is_simple(self) -> bool:
        return getattr(self, "_appearance_mode", "simple") == "simple"

    def _task_tree(self) -> dict[str, Any] | None:
        snap = self._snapshot
        tree = snap.get("tree") if isinstance(snap, dict) else None
        return tree if isinstance(tree, dict) and tree.get("tasks") else None

    def _task_rows(self) -> list[tuple[dict[str, Any], int]]:
        """Flatten tasks into directory rows: (task, indent depth), parents before children."""
        tree = self._task_tree()
        if not tree:
            return []
        tasks = tree.get("tasks") or []
        by_parent: dict[str, list[dict[str, Any]]] = {}
        known = {str(t.get("id") or "") for t in tasks}
        for task in tasks:
            parent = str(task.get("parent") or "")
            if parent not in known:
                parent = ""
            by_parent.setdefault(parent, []).append(task)
        out: list[tuple[dict[str, Any], int]] = []
        def walk(parent: str, depth: int) -> None:
            for task in by_parent.get(parent, []):
                out.append((task, depth))
                walk(str(task.get("id") or ""), depth + 1)
        walk("", 0)
        return out

    def _task_extra(self) -> float:
        if self._is_simple() or getattr(self, "_collapsed", False) or not getattr(self, "_show_tasks", True):
            return 0.0
        rows = self._task_rows()
        if not rows:
            return 0.0
        shown = 0 if getattr(self, "_tasks_collapsed", False) else min(len(rows), TASK_PANEL_MAX_ROWS)
        # Expanded directory lives in its own right-hand column with a two-line
        # header (title+percentage, then a full-width progress bar).
        header_h = 54.0 if shown else TASK_PANEL_HEADER_H
        return TASK_PANEL_PAD + header_h + shown * TASK_ROW_H + (10.0 if shown else 0.0)

    def _task_two_col(self) -> bool:
        """True while the directory is expanded in detailed mode (right column)."""
        if self._is_simple() or getattr(self, "_collapsed", False):
            return False
        if not getattr(self, "_show_tasks", True) or getattr(self, "_tasks_collapsed", False):
            return False
        return bool(self._task_rows())

    def _subagent_rows(self) -> list[dict[str, Any]]:
        snap = self._snapshot
        rows = snap.get("subagents") if isinstance(snap, dict) else None
        items = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
        # Keep the detailed panel useful under pressure: active/problem children
        # stay visible even when more than three children have already finished.
        priority = {"running": 0, "thinking": 0, "error": 0, "starting": 1, "waiting_background": 1}
        return sorted(items, key=lambda r: priority.get(str(r.get("status", "done")), 2))

    def _subagent_extra(self) -> float:
        """Height added under the detailed bottom capsule for child agents."""
        if self._is_simple() or getattr(self, "_collapsed", False):
            return 0.0
        rows = self._subagent_rows()
        if not rows:
            return 0.0
        shown = min(len(rows), SUBAGENT_MAX_ROWS)
        return (SUBAGENT_GAP + SUBAGENT_PAD_TOP + SUBAGENT_HEADER_H
                + shown * SUBAGENT_ROW_H + SUBAGENT_PAD_BOTTOM)

    def _compute_layout(self) -> None:
        if self._is_simple():
            self._extra = 0.0
            self._sub_extra = 0.0
            logical_w, logical_h = (COLLAPSED_W, COLLAPSED_H) if self._collapsed else (SIMPLE_W, SIMPLE_H)
        else:
            self._extra = self._task_extra()
            self._sub_extra = self._subagent_extra()
            self._col_extra = 0.0
            self._base_xoff = 0.0
            if self._collapsed:
                self._sub_extra = 0.0
                self._base_yoff = 0.0
                logical_w, logical_h = COLLAPSED_W, COLLAPSED_H
            elif self._task_two_col():
                # Two columns: capsules on the left, expanded directory on the right.
                # Child-agent rows hang under the left capsules, so centre the
                # whole left stack beside the taller directory.
                self._col_extra = TASK_COL_W + TASK_COL_GAP
                left_h = EXPANDED_H + self._sub_extra
                logical_w = EXPANDED_W + self._col_extra
                logical_h = max(left_h, self._extra)
                self._base_yoff = max(0.0, (logical_h - left_h) / 2.0)
            else:
                self._base_yoff = self._extra
                logical_w, logical_h = EXPANDED_W, EXPANDED_H + self._extra + self._sub_extra
        self._wlog, self._hlog = logical_w, logical_h
        self.width = int(round(logical_w * self._scale))
        self.height = int(round(logical_h * self._scale))
        self._build_flow_paths()

    def _build_flow_paths(self) -> None:
        self._flow_paths = []
        self._flow_frame_cache.clear()
        self._flow_style_key = None
        self._flow_frame_count = 0
        self._stop_flow_worker()
        self._flow_render_token += 1
        if self._is_simple():
            if self._collapsed:
                path = _circle_path(48.0, 43.0, 30.5, self._scale, step=0.9)
                path["center"] = (48.0, 43.0)
            else:
                path = _circle_path(64.0, 62.0, SIMPLE_CIRCLE_RADIUS, self._scale, step=0.9)
                path["center"] = (64.0, 62.0)
            path.update({"shape": "circle", "radius": 30.5 if self._collapsed else SIMPLE_CIRCLE_RADIUS, "scale": self._scale})
            self._flow_paths.append(path)
            return
        extra = getattr(self, "_base_yoff", 0.0)
        if self._collapsed:
            specs = [(COLLAPSED_RECT, COLLAPSED_RADIUS)]
        else:
            specs = [((TOP_RECT[0], TOP_RECT[1] + extra, TOP_RECT[2], TOP_RECT[3] + extra), TOP_RADIUS)]
        for rect, radius in specs:
            path = _rounded_rect_path(rect, radius, self._scale, step=0.9)
            path["rect"] = rect
            path["radius"] = radius
            path["scale"] = self._scale
            path["shape"] = "rect"
            self._flow_paths.append(path)

    def _move_window(self, x: int, y: int) -> None:
        self.x, self.y = int(x), int(y)
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")

    def _resize_for_state(self) -> None:
        self._compute_layout()
        self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
        self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")
        self.root.update_idletasks()
        self._photo = None
        self._photo_size = (0, 0)
        self._canvas_item = None
        if self.canvas is not None:
            self.canvas.delete("all")

    # ── 配置文件热加载 / 进程登记（供侧边栏控制台发现与重启） ──
    def _config_stamp(self) -> int:
        try:
            return self.config_path.stat().st_mtime_ns
        except OSError:
            return 0

    def _write_pid_file(self) -> None:
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._pid_path.parent / f".{self._pid_path.name}.{os.getpid()}.tmp"
            tmp.write_text(str(os.getpid()), encoding="ascii")
            os.replace(tmp, self._pid_path)
        except OSError:
            pass

    def _remove_pid_file(self) -> None:
        try:
            if self._pid_path.read_text(encoding="ascii").strip() == str(os.getpid()):
                self._pid_path.unlink()
        except OSError:
            pass

    def _tick_config(self) -> None:
        self._config_job = None
        if self._closing:
            return
        try:
            stamp = self._config_stamp()
            if stamp and stamp != self._config_stamp_last:
                fresh = load_config(self.config_path)
                self._config_stamp_last = stamp
                self._apply_external_config(fresh)
        except Exception:
            if getattr(self.args, "debug", False):
                import traceback
                traceback.print_exc()
        if not self._closing:
            self._config_job = self.root.after(250, self._tick_config)

    def _apply_external_config(self, fresh: dict[str, Any]) -> None:
        """Apply style/preference edits from the sidebar console (or another editor)."""
        theme_changed = fresh.get("theme") != self.cfg.get("theme")
        if theme_changed:
            self.cfg["theme"] = copy.deepcopy(fresh["theme"])
            if self._anim_job is not None or self._current_flow_style() is not None:
                self._cancel_animation()
                self._sync_animation()
        opacity = float(fresh.get("opacity", self._opacity))
        if abs(opacity - self._opacity) > 1e-6:
            self._opacity = opacity
            self.cfg["opacity"] = opacity
            if self._opacity_var is not None:
                try:
                    self._opacity_var.set(round(opacity * 100))
                except tk.TclError:
                    pass
            self._apply_opacity()
        log_lines = int(fresh.get("log_lines", self._log_lines))
        if log_lines != self._log_lines:
            self._log_lines = log_lines
            self.cfg["log_lines"] = log_lines
            if self._loglines_var is not None:
                try:
                    self._loglines_var.set(log_lines)
                except tk.TclError:
                    pass
            self._cancel_flash_job()
            self._flash.reset_attempt()
            self._flash.clear_result()
            self._flash_logs_key = ""
            self._snapshot = None
            self._poll()
            if self._popup_open():
                self._refresh_popup_if_open(force=True)
        summary_mode = str(fresh.get("summary_mode", self._summary_mode))
        if summary_mode != self._summary_mode and summary_mode in ("local", "flash"):
            if self._summary_var is not None:
                try:
                    self._summary_var.set(summary_mode)
                except tk.TclError:
                    pass
            self._on_mode_select()
        if fresh.get("flash") != self.cfg.get("flash"):
            # Configuration may have been edited externally; keep in-memory Flash settings fresh.
            self.cfg["flash"] = copy.deepcopy(fresh["flash"])
            self._flash.cfg = self.cfg
        quiet_fresh = fresh.get("quiet")
        if isinstance(quiet_fresh, dict) and quiet_fresh != self.cfg.get("quiet"):
            self.cfg["quiet"] = copy.deepcopy(quiet_fresh)
            self._quiet_since = None
            self._update_quiet(time.time())
        app_fresh = fresh.get("appearance")
        if isinstance(app_fresh, dict) and app_fresh != self.cfg.get("appearance"):
            self._apply_appearance(app_fresh)
        shake_fresh = fresh.get("shake")
        if isinstance(shake_fresh, dict) and shake_fresh != self.cfg.get("shake"):
            self.cfg["shake"] = copy.deepcopy(shake_fresh)
            self._apply_shake_config()

    def _close_popup(self) -> None:  # overridden below; placeholder for early calls
        pass

    # ── 数据轮询 / 摘要状态 ──
    def _tick_poll(self) -> None:
        if self._closing:
            return
        self._poll_job = self.root.after(POLL_MS, self._tick_poll)
        try:
            self._poll()
        except Exception:
            if getattr(self.args, "debug", False):
                import traceback
                traceback.print_exc()

    def _poll(self) -> None:
        now = time.time()
        self._poll_alert(now)
        new = read_progress_snapshot(self.progress_path, self._log_lines)
        changed = False
        if new is not None:
            old = self._snapshot
            if old is None or old.get("_signature") != new.get("_signature") or old.get("logs") != new.get("logs"):
                self._snapshot = new
                self._data_changed_at = time.monotonic()
                self._flash_logs_key = FlashSummarizer.fingerprint(new.get("logs") or [])
                changed = True
        if self._flash.drain():
            changed = True
        self._refresh_view_state(now)
        self._maybe_flash(now, state_changed=changed)
        self._refresh_view_state(now)
        self._update_quiet(now)
        # The directory panel comes and goes with the live task tree: resize in
        # place (keeping the top-left anchor) before the next base-frame render.
        if not self._is_simple() and not self._collapsed:
            want_extra = self._task_extra()
            want_sub = self._subagent_extra()
            if (abs(want_extra - float(getattr(self, "_extra", 0.0))) > 0.1
                    or abs(want_sub - float(getattr(self, "_sub_extra", 0.0))) > 0.1):
                self._cancel_animation()
                self._resize_for_state()
                self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
                self._move_window(self.x, self.y)
                self._base_image = None
        # DPI 变化（窗口拖到另一块缩放不同的显示器）
        new_scale = get_dpi_scale(self.hwnd)
        if abs(new_scale - self._scale) > 0.01:
            self._scale = new_scale
            self._resize_for_state()
            self._base_image = None
        key = self._view_key()
        if key != self._last_view_key:
            self._render_base()
        self._refresh_popup_if_open()

    def _poll_alert(self, now: float) -> None:
        alert = read_alert_state(self._alert_path, now)
        if alert is None or alert.get("id") == getattr(self, "_alert_dismissed_id", None):
            if getattr(self, "_alert", None) is not None:
                self._alert = None
            return
        old = getattr(self, "_alert", None)
        if old is None or old.get("id") != alert.get("id"):
            self._alert = alert
            self._base_image = None

    def _ack_alert(self) -> None:
        """Click-to-dismiss: drop the reminder card and resume the normal quiet countdown."""
        alert = getattr(self, "_alert", None)
        if alert is None:
            return
        self._alert_dismissed_id = alert.get("id")
        self._alert = None
        now = time.time()
        self._refresh_view_state(now)
        self._quiet_since = None
        self._update_quiet(now)
        self._base_image = None
        self._render_base()

    def _title_text(self) -> str:
        alert = getattr(self, "_alert", None)
        if alert is not None:
            return "有个问题在等你" if alert.get("kind") == "ask" else "任务跑完了"
        return "正在跑的任务"

    def _view_key(self) -> tuple[Any, ...]:
        snap = self._snapshot
        snap_key = None
        if snap is not None:
            snap_key = (
                snap.get("status"), snap.get("project"), snap.get("model"), snap.get("step"),
                snap.get("total_steps"), snap.get("tokens"), snap.get("cache_hit_pct"),
                snap.get("cost"), snap.get("background_tasks"), snap.get("error"),
                snap.get("elapsed_sec"), len(snap.get("logs") or []),
            )
        tree = self._task_tree()
        tree_key = None
        if tree is not None:
            tree_key = (
                tree.get("id"), tree.get("title"),
                tuple((t.get("id"), t.get("title"), t.get("status"), t.get("parent")) for t in (tree.get("tasks") or [])),
            )
        sub_key = tuple(
            (r.get("id"), r.get("name"), r.get("label"), r.get("status"), r.get("summary"),
             r.get("steps"), round(float(r.get("elapsed_sec") or 0.0)))
            for r in self._subagent_rows()
        )
        return (
            self._collapsed, round(self._scale, 4), self._vstatus, self._heartbeat,
            self._display_summary, self._raw_summary, self._local_summary, snap_key,
            self._summary_mode, self._flash.error_text if self._summary_mode == "flash" else "",
            self._appearance_mode, round(getattr(self, "_extra", 0.0), 1), self._tasks_collapsed,
            round(getattr(self, "_sub_extra", 0.0), 1), tree_key, sub_key,
        )

    def _refresh_view_state(self, now: float) -> None:
        snap = self._snapshot
        if snap is None:
            self._vstatus, self._age, self._stale = "offline", 0.0, False
            self._heartbeat = "等待任务数据…"
            self._raw_summary = ""
            self._local_summary = "等待任务数据…"
            self._display_summary = "等待任务数据…"
            self._flash_hint = ""
        else:
            vstatus, age, stale = visual_state(snap, now)
            self._vstatus, self._age, self._stale = vstatus, age, stale
            secs = int(age)
            self._heartbeat = f"最后更新 {secs} 秒前" + (" · 心跳超时" if stale else "")
            raw_summary = _clean_line(snap.get("summary") or "")
            self._raw_summary = raw_summary
            self._local_summary = local_summarize(raw_summary, snap.get("status", "idle"), snap.get("logs") or [], 64)
            self._flash_hint = ""
            if self._summary_mode == "flash":
                flash_text = self._flash.visible_text(self._flash_logs_key)
                if flash_text and self._flash.config_ready():
                    self._display_summary = local_summarize(flash_text, snap.get("status", "idle"), [], 48)
                else:
                    self._display_summary = self._local_summary
                    if not self._flash.config_ready():
                        self._flash_hint = "Flash 摘要未启用或缺少 API Key，已回退本地摘要"
                    elif self._flash._busy:
                        self._flash_hint = "Flash 摘要请求中，当前显示本地摘要…"
                    elif self._flash.error_text:
                        self._flash_hint = "Flash 请求失败，已回退本地摘要：" + self._flash.error_text
            else:
                self._display_summary = self._local_summary
        # A real reminder from the DSH sound-alert bundle takes over the display
        # so the HUD wakes up (and stays awake) until it is acknowledged.
        alert = getattr(self, "_alert", None)
        if alert is not None:
            if alert.get("kind") == "ask":
                self._vstatus = "waiting_background"
                self._heartbeat = "有个问题在等你回答"
                text = "有个问题在等你 · 回来看一眼吧"
            else:
                self._vstatus = "done"
                self._heartbeat = "本轮跑完了 · 等你回来"
                text = "本轮任务已完成 · 回来看一眼吧"
            self._stale = False
            self._raw_summary = text
            self._local_summary = text
            self._display_summary = text
            self._flash_hint = ""

    def _cancel_flash_job(self) -> None:
        if self._flash_job is not None:
            try:
                self.root.after_cancel(self._flash_job)
            except tk.TclError:
                pass
            self._flash_job = None

    def _maybe_flash(self, now: float, *, state_changed: bool = False) -> None:
        snap = self._snapshot
        if snap is None or self._summary_mode != "flash" or not self._flash.config_ready():
            self._cancel_flash_job()
            return
        logs_key = FlashSummarizer.fingerprint(snap.get("logs") or [])
        if logs_key != self._flash_logs_key:
            self._flash_logs_key = logs_key
        if state_changed:
            self._cancel_flash_job()
        delay = self._flash.maybe_request(snap, logs_key, now)
        if delay > 0.05 and self._flash_job is None:
            self._flash_job = self.root.after(max(50, int(delay * 1000) + 40), self._flash_retry)

    def _flash_retry(self) -> None:
        self._flash_job = None
        if self._closing:
            return
        try:
            self._poll()
        except Exception:
            if getattr(self.args, "debug", False):
                import traceback
                traceback.print_exc()

    # ── 字体 / 文本工具 ──
    def _f(self, kind: str, size_logical: float, sf: float) -> ImageFont.FreeTypeFont:
        return _load_font(kind, max(4, int(round(size_logical * sf))))

    @staticmethod
    def _fit_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: float) -> str:
        if max_width <= 0:
            return ""
        if draw.textlength(text, font=font) <= max_width:
            return text
        ellipsis = "…"
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            candidate = text[:mid].rstrip() + ellipsis
            if draw.textlength(candidate, font=font) <= max_width:
                lo = mid
            else:
                hi = mid - 1
        return (text[:lo].rstrip() + ellipsis) if lo > 0 else ellipsis

    # ── 基础帧渲染 ──
    def _new_canvas(self, sf: float) -> Image.Image:
        return Image.new(
            "RGBA",
            (max(1, int(round(self._wlog * sf))), max(1, int(round(self._hlog * sf)))),
            (0, 0, 0, 0),
        )

    def _paint_shadow(self, canvas: Image.Image, sf: float, items: list[tuple[tuple[float, float, float, float], float]]) -> None:
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        for rect, radius in items:
            x0, y0, x1, y1 = [int(round(v * sf)) for v in rect]
            off = int(round(4 * sf))
            d.rounded_rectangle([x0, y0 + off, x1, y1 + off], radius=int(round(radius * sf)), fill=(0, 0, 0, 118))
        layer = layer.filter(ImageFilter.GaussianBlur(5 * sf))
        canvas.alpha_composite(layer)

    def _paint_capsule(
        self, canvas: Image.Image, sf: float, rect: tuple[float, float, float, float], radius: float,
        top_rgb: tuple[int, int, int], bottom_rgb: tuple[int, int, int], border_rgb: tuple[int, int, int],
        *, alpha: int = 247,
    ) -> None:
        x0, y0, x1, y1 = [int(round(v * sf)) for v in rect]
        w, h = x1 - x0, y1 - y0
        r = max(1, int(round(radius * sf)))
        mask = Image.new("L", (w, h), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
        grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        for yy in range(h):
            t = yy / max(1, h - 1)
            gd.line([(0, yy), (w, yy)], fill=_rgba(mix(top_rgb, bottom_rgb, t), alpha))
        canvas.paste(grad, (x0, y0), mask)
        d = ImageDraw.Draw(canvas)
        d.rounded_rectangle([x0, y0, x1 - 1, y1 - 1], radius=r, outline=_rgba(border_rgb, 255), width=max(1, int(round(1.0 * sf))))

    def _flow_kind(self) -> str:
        if self._vstatus in ("running", "thinking"):
            return "active"
        if self._vstatus == "waiting_background":
            return "waiting"
        if self._vstatus == "stale":
            return "stale"
        if self._vstatus == "error":
            return "error"
        return "none"

    def _present_base(self) -> None:
        if self._base_image is None or self._closing or getattr(self, "_shake_hidden", False):
            return
        self._push_frame(self._base_image)
        self._sync_animation()

    def _status_rgb(self) -> tuple[int, int, int]:
        st = getattr(self, "_vstatus", "offline")
        if st in ("running", "thinking"):
            return (62, 220, 154)
        if st in ("waiting_background", "stale"):
            return (255, 200, 87)
        if st == "error":
            return (255, 93, 98)
        return (147, 160, 180)

    def _draw_simple_dock(self, canvas: Image.Image, sf: float) -> Image.Image:
        """Inactive compact mode: one dark whale badge, nothing else on screen."""
        self._hit_regions = [("collapsed", (0.0, 0.0, 96.0, 96.0))]
        rect = (14.0, 11.0, 82.0, 81.0)
        self._paint_shadow(canvas, sf, [(rect, 35.0)])
        d = ImageDraw.Draw(canvas)
        d.ellipse([v * sf for v in rect], fill=(9, 12, 20, 250), outline=(46, 54, 72, 255), width=max(1, int(round(1.4 * sf))))
        icon = make_whale_icon(max(12, int(round(50 * sf))))
        canvas.alpha_composite(icon, (int(round(48 * sf - icon.width / 2.0)), int(round(47 * sf - icon.height / 2.0))))
        return canvas

    def _draw_simple_expanded(self, canvas: Image.Image, sf: float) -> Image.Image:
        """v3 compact: whale badge + static glow progress bar above the step card. No stats text."""
        self._hit_regions = [
            ("simple_circle", SIMPLE_CIRCLE_RECT),
            ("simple_box", (SIMPLE_BOX_RECT[0], 8.0, SIMPLE_BOX_RECT[2], SIMPLE_BOX_RECT[3])),
        ]
        self._paint_shadow(canvas, sf, [(SIMPLE_CIRCLE_RECT, 40.0), (SIMPLE_BOX_RECT, SIMPLE_BOX_RADIUS)])
        # Static (non-animated) progress bar, aligned with the step card width.
        rows = self._task_rows()
        total = len(rows)
        done = sum(1 for task, _ in rows if task.get("status") == "done")
        if total:
            pct = done / total
        else:
            snap = self._snapshot or {}
            try:
                steps = float(snap.get("total_steps") or 0)
                pct = max(0.0, min(1.0, float(snap.get("step") or 0) / steps)) if steps > 0 else 0.0
            except (TypeError, ValueError):
                pct = 0.0
        self._paint_static_progress(canvas, sf, SIMPLE_BAR_RECT[0], SIMPLE_BAR_RECT[1],
                                    SIMPLE_BAR_RECT[2] - SIMPLE_BAR_RECT[0], SIMPLE_BAR_RECT[3] - SIMPLE_BAR_RECT[1], pct)
        # step card
        self._paint_capsule(
            canvas, sf, SIMPLE_BOX_RECT, SIMPLE_BOX_RADIUS,
            (25, 31, 45), (14, 18, 28), (54, 65, 88), alpha=250,
        )
        d = ImageDraw.Draw(canvas)
        # solid dark whale badge
        d.ellipse([v * sf for v in SIMPLE_CIRCLE_RECT], fill=(8, 11, 18, 252), outline=(46, 55, 72, 255), width=max(1, int(round(1.4 * sf))))
        icon = make_whale_icon(max(12, int(round(54 * sf))))
        canvas.alpha_composite(icon, (int(round(64 * sf - icon.width / 2.0)), int(round(62 * sf - icon.height / 2.0))))
        # status dot + small caption + one-line summary
        dot = self._status_rgb()
        dcx, dcy = 159.0 * sf, 49.0 * sf
        dr = 4.2 * sf
        d.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=_rgba(dot, 255))
        small = self._f("regular", 10.5, sf)
        alert = getattr(self, "_alert", None)
        small_caption = ("等你回答" if alert.get("kind") == "ask" else "任务完成") if alert is not None else "当前步骤"
        d.text((170 * sf, 49 * sf), small_caption, font=small, fill=(143, 156, 180, 255), anchor="lm")
        main_font = self._f("bold", 18.5, sf)
        snap = self._snapshot
        if snap is None:
            text = "等待任务数据…"
        else:
            text = self._display_summary or self._raw_summary or "正在处理本轮任务"
        text = self._fit_text(d, _clean_line(text), main_font, 310 * sf)
        d.text((157 * sf, 75 * sf), text, font=main_font, fill=(238, 243, 252, 255), anchor="lm")
        return canvas

    def _paint_static_progress(self, canvas: Image.Image, sf: float, x: float, y: float, w: float, h: float, pct: float) -> None:
        """Glowing amber→cream progress bar that stays still (shares the ring's theme colours)."""
        pct = max(0.0, min(1.0, float(pct)))
        d = ImageDraw.Draw(canvas)
        radius = int(round(h * sf / 2.0))
        d.rounded_rectangle([x * sf, y * sf, (x + w) * sf, (y + h) * sf], radius=radius,
                            fill=(24, 30, 44, 255), outline=(58, 70, 94, 255), width=max(1, int(round(sf))))
        if pct <= 0.0:
            return
        try:
            style = self._current_flow_style() or flow_style_from_theme(self.cfg.get("theme", DEFAULT_CONFIG["theme"]), "running")
            tail = tuple(int(c) for c in style.get("tail", (232, 163, 61)))
            head = tuple(int(c) for c in style.get("head", (255, 240, 196)))
            alpha_k = max(0.35, min(1.0, float(style.get("alpha", 0.95))))
        except Exception:
            tail, head, alpha_k = (232, 163, 61), (255, 240, 196), 0.95
        fw = max(h, w * pct)
        pw, ph = max(1, int(round(fw * sf))), max(1, int(round(h * sf)))
        grad = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        gpx = grad.load()
        for ix in range(pw):
            t = ix / max(1, pw - 1)
            c = mix(tail, head, t ** 1.15)
            a = int(round(255 * alpha_k * (0.56 + 0.44 * min(1.0, t / 0.85))))
            for iy in range(ph):
                gpx[ix, iy] = (int(c[0]), int(c[1]), int(c[2]), a)
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=min(radius, ph // 2), fill=255)
        grad.putalpha(Image.composite(grad.getchannel("A"), Image.new("L", grad.size, 0), mask))
        pad = max(2, int(round(5 * sf)))
        glow = Image.new("RGBA", (pw + pad * 2, ph + pad * 2), (0, 0, 0, 0))
        glow.alpha_composite(grad, (pad, pad))
        glow = glow.filter(ImageFilter.GaussianBlur(max(1, int(round(2.4 * sf)))))
        canvas.alpha_composite(glow, (int(round(x * sf)) - pad, int(round(y * sf)) - pad))
        canvas.alpha_composite(grad, (int(round(x * sf)), int(round(y * sf))))
        # subtle glossy highlight along the top edge, still completely static
        hx0, hx1 = (x + h * 0.6) * sf, (x + fw - h * 0.6) * sf
        if hx1 > hx0:
            hy = (y + h * 0.24) * sf
            ImageDraw.Draw(canvas).line((hx0, hy, hx1, hy), fill=(255, 255, 255, int(56 * alpha_k)), width=max(1, int(round(0.8 * sf))))

    def _draw_task_panel(self, canvas: Image.Image, sf: float, extra: float) -> Image.Image:
        """v3 directory task tree: slim bar on top when collapsed, right column when expanded."""
        tree = self._task_tree()
        if not tree or extra <= 0:
            return canvas
        rows = self._task_rows()
        total = len(rows)
        done = sum(1 for task, _ in rows if task.get("status") == "done")
        pct = 0.0 if total == 0 else done / total
        two_col = self._task_two_col()
        if two_col:
            px0 = float(EXPANDED_W) + TASK_COL_GAP
            px1 = float(self._wlog) - 18.0
            panel = (px0, 8.0, px1, extra - 6.0)
            self._hit_regions.append(("tasks_toggle", (px0, 4.0, px1, extra - 4.0)))
        else:
            px0, px1 = 18.0, float(EXPANDED_W) - 18.0
            panel = (px0, 8.0, px1, extra - 6.0)
            self._hit_regions.append(("tasks_toggle", (px0, 4.0, px1, extra - 4.0)))
        self._paint_shadow(canvas, sf, [(panel, 20.0)])
        self._paint_capsule(canvas, sf, panel, 20.0, (31, 36, 53), (19, 23, 35), (56, 67, 90), alpha=245)
        d = ImageDraw.Draw(canvas)
        title_font = self._f("bold", 13.0, sf)
        pct_font = self._f("regular", 11.0, sf)
        pct_text = f"{done} / {total}  ·  {int(round(pct * 100))}%"
        fill_col = _rgba(self._status_rgb() if pct < 1.0 else (74, 222, 128), 255)
        bh = 5.0
        if two_col:
            cy = 26.0 * sf
            d.text(((px0 + 18.0) * sf, cy), "任务目录", font=title_font, fill=(232, 238, 250, 255), anchor="lm")
            d.text(((px1 - 40.0) * sf, cy), pct_text, font=pct_font, fill=(170, 183, 206, 255), anchor="rm")
            bx0, bx1, by = px0 + 18.0, px1 - 18.0, 45.0 * sf
            cx, r = (px1 - 18.0) * sf, 4.5 * sf
        else:
            cy = 27.0 * sf
            d.text((38.0 * sf, cy), "任务目录", font=title_font, fill=(232, 238, 250, 255), anchor="lm")
            bx0, bx1, by = 142.0, 398.0, cy
            d.text((410.0 * sf, cy), pct_text, font=pct_font, fill=(170, 183, 206, 255), anchor="lm")
            cx, r = (EXPANDED_W - 42.0) * sf, 4.5 * sf
        d.rounded_rectangle([bx0 * sf, by - bh * sf, bx1 * sf, by + bh * sf], radius=int(3 * sf), fill=(40, 48, 68, 255))
        fill_w = max(0.0, (bx1 - bx0) * pct)
        if fill_w > 1.0:
            d.rounded_rectangle([bx0 * sf, by - bh * sf, (bx0 + fill_w) * sf, by + bh * sf], radius=int(3 * sf),
                                fill=fill_col)
        if self._tasks_collapsed:
            d.line([(cx - r * 0.6, cy - r), (cx + r * 0.6, cy), (cx - r * 0.6, cy + r)],
                   fill=(175, 187, 208, 255), width=max(2, int(round(1.7 * sf))), joint="curve")
        else:
            d.line([(cx - r, cy - r * 0.5), (cx, cy + r * 0.7), (cx + r, cy - r * 0.5)],
                   fill=(175, 187, 208, 255), width=max(2, int(round(1.7 * sf))), joint="curve")
        if self._tasks_collapsed:
            return canvas
        shown = rows[:TASK_PANEL_MAX_ROWS]
        row_font = self._f("regular", 11.5, sf)
        bold_row = self._f("bold", 11.5, sf)
        colors = {"done": (74, 222, 128), "active": (255, 208, 102), "blocked": (255, 107, 107),
                  "pending": (120, 133, 158), "paused": (139, 150, 172), "retired": (91, 100, 121)}
        y = (66.0 if two_col else 44.0) + TASK_ROW_H / 2.0
        for i, (task, depth) in enumerate(shown):
            status = str(task.get("status") or "pending")
            col = colors.get(status, colors["pending"])
            if two_col:
                indent = px0 + 28.0 + min(depth, 4) * 14.0
            else:
                indent = 40.0 + min(depth, 4) * 18.0
            if status == "active":
                d.rounded_rectangle([(indent - 8) * sf, (y - 11) * sf, (px1 - 10) * sf, (y + 11) * sf],
                                    radius=int(6 * sf), fill=(44, 47, 62, 255))
            if depth > 0:
                d.line([(indent - 8) * sf, (y - 10) * sf, (indent - 8) * sf, y * sf], fill=(72, 85, 110, 255), width=max(1, int(sf)))
                d.line([(indent - 8) * sf, y * sf, (indent - 3) * sf, y * sf], fill=(72, 85, 110, 255), width=max(1, int(sf)))
            # Vector status marks (font glyphs like ○/▾ are missing in YaHei and render as tofu boxes).
            icx, icy, ir = indent * sf, y * sf, 4.4 * sf
            lw = max(1, int(round(1.4 * sf)))
            if status in ("done", "active", "blocked"):
                d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], fill=_rgba(col, 255))
                if status == "done":
                    d.line([(icx - ir * 0.48, icy + ir * 0.02), (icx - ir * 0.10, icy + ir * 0.38), (icx + ir * 0.55, icy - ir * 0.38)],
                           fill=(12, 24, 20, 255), width=max(2, int(round(1.5 * sf))), joint="curve")
                elif status == "active":
                    d.ellipse([icx - ir * 0.34, icy - ir * 0.34, icx + ir * 0.34, icy + ir * 0.34], fill=(25, 30, 42, 255))
                else:
                    d.text((icx, icy + 0.2 * sf), "!", font=self._f("bold", 8.5, sf), fill=(40, 10, 12, 255), anchor="mm")
            elif status == "retired":
                d.line([(icx - ir * 0.6, icy), (icx + ir * 0.6, icy)], fill=_rgba(col, 255), width=lw)
            else:
                d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], outline=_rgba(col, 255), width=lw)
                if status == "paused":
                    d.ellipse([icx - ir * 0.36, icy - ir * 0.36, icx + ir * 0.36, icy + ir * 0.36], fill=_rgba(col, 255))
            title = task.get("title") or ""
            if i == len(shown) - 1 and len(rows) > len(shown):
                title += f"   (+{len(rows) - len(shown)} 项未显示)"
            row_font_use = bold_row if status == "active" else row_font
            max_w = ((px1 - 12.0) - (indent + 17.0)) * sf
            title = self._fit_text(d, title, row_font_use, max_w)
            d.text(((indent + 17) * sf, y * sf), title, font=row_font_use,
                   fill=(234, 240, 251, 255) if status in ("done", "active") else (158, 170, 193, 255), anchor="lm")
            y += TASK_ROW_H
        return canvas

    def _draw_subagent_panel(self, canvas: Image.Image, sf: float, base_yoff: float) -> Image.Image:
        """v3.3 child-agent rows hanging under the detailed bottom capsule."""
        rows = self._subagent_rows()
        subextra = float(getattr(self, "_sub_extra", 0.0))
        if not rows or subextra <= 0:
            return canvas
        shown = rows[:SUBAGENT_MAX_ROWS]
        total = len(rows)
        active = sum(1 for r in rows if str(r.get("status")) in ("running", "thinking", "waiting_background", "starting"))
        x0, x1 = 18.0, float(EXPANDED_W) - 18.0
        y0 = base_yoff + EXPANDED_H + SUBAGENT_GAP
        y1 = y0 + subextra - SUBAGENT_GAP
        panel = (x0, y0, x1, y1)
        self._paint_shadow(canvas, sf, [(panel, 16.0)])
        self._paint_capsule(
            canvas, sf, panel, 16.0, (32, 37, 54), (20, 24, 36), (54, 65, 88), alpha=242,
        )
        d = ImageDraw.Draw(canvas)
        title_font = self._f("bold", 11.2, sf)
        meta_font = self._f("regular", 10.5, sf)
        row_font = self._f("regular", 11.6, sf)
        tag_font = self._f("bold", 10.2, sf)
        head_cy = (y0 + SUBAGENT_PAD_TOP + SUBAGENT_HEADER_H / 2.0) * sf
        # Small accent bar + title.
        d.rounded_rectangle([(x0 + 18) * sf, head_cy - 6 * sf, (x0 + 21) * sf, head_cy + 6 * sf],
                            radius=max(1, int(round(1.5 * sf))), fill=(255, 190, 96, 255))
        d.text(((x0 + 28) * sf, head_cy), "子智能体", font=title_font, fill=(220, 229, 246, 255), anchor="lm")
        status_text = f"{active} 个进行中" if active else "全部结束"
        meta = f"{total} 个 · {status_text}"
        if total > len(shown):
            meta += f" · 另有 {total - len(shown)} 个"
        d.text(((x1 - 16) * sf, head_cy), meta, font=meta_font, fill=(154, 168, 193, 255), anchor="rm")
        y = y0 + SUBAGENT_PAD_TOP + SUBAGENT_HEADER_H + SUBAGENT_ROW_H / 2.0
        for row in shown:
            st = str(row.get("status") or "idle")
            if st in ("running", "thinking"):
                col = (74, 222, 128)
            elif st in ("waiting_background", "starting"):
                col = (251, 191, 36)
            elif st == "error":
                col = (255, 107, 107)
            else:
                col = (122, 134, 158)
            icx, icy, ir = (x0 + 24.0) * sf, y * sf, 3.9 * sf
            lw = max(1, int(round(1.3 * sf)))
            if st == "done":
                d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], fill=_rgba(col, 255))
                d.line([(icx - ir * 0.45, icy + ir * 0.02), (icx - ir * 0.08, icy + ir * 0.38),
                        (icx + ir * 0.5, icy - ir * 0.36)], fill=(16, 22, 33, 255),
                       width=max(2, int(round(1.4 * sf))), joint="curve")
            elif st == "error":
                d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], fill=_rgba(col, 255))
                d.ellipse([icx - ir * 0.28, icy - ir * 0.28, icx + ir * 0.28, icy + ir * 0.28], fill=(38, 12, 15, 255))
            elif st in ("running", "thinking"):
                d.ellipse([icx - ir * 1.55, icy - ir * 1.55, icx + ir * 1.55, icy + ir * 1.55], fill=_rgba(col, 46))
                d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], fill=_rgba(col, 255))
                d.ellipse([icx - ir * 0.34, icy - ir * 0.34, icx + ir * 0.34, icy + ir * 0.34], fill=(17, 30, 24, 255))
            else:
                d.ellipse([icx - ir, icy - ir, icx + ir, icy + ir], outline=_rgba(col, 255), width=lw)
                if st in ("waiting_background", "starting"):
                    d.ellipse([icx - ir * 0.4, icy - ir * 0.4, icx + ir * 0.4, icy + ir * 0.4], fill=_rgba(col, 255))
            # Name pill (short handle). Prefer the explicit subagent name.
            tag = _clean_line(row.get("name") or row.get("label") or "子任务")
            tag = self._fit_text(d, tag, tag_font, 112 * sf)
            tag_x = (x0 + 35.0) * sf
            tw = d.textlength(tag, font=tag_font) + 15 * sf
            d.rounded_rectangle([tag_x, (y - 9.0) * sf, tag_x + tw, (y + 9.0) * sf],
                                radius=int(round(7 * sf)), fill=(42, 49, 69, 235),
                                outline=_rgba(col, 96), width=max(1, int(round(1.0 * sf))))
            d.text((tag_x + 7.5 * sf, y * sf), tag, font=tag_font, fill=(210, 221, 241, 255), anchor="lm")
            sx = tag_x + tw + 9 * sf
            summary_color = (230, 238, 252, 255) if st in ("running", "thinking", "waiting_background", "starting") else (
                (255, 150, 156, 255) if st == "error" else (150, 162, 185, 255))
            summary_text = self._fit_text(d, str(row.get("summary") or ""), row_font, (x1 - 16.0) * sf - sx)
            d.text((sx, y * sf), summary_text, font=row_font, fill=summary_color, anchor="lm")
            y += SUBAGENT_ROW_H
        return canvas

    def _render_base(self) -> None:
        if self._closing or getattr(self, "_shake_hidden", False):
            return
        started = time.perf_counter()
        self._refresh_view_state(time.time())
        # Supersample for anti-aliasing, but never spend more than ~2x the
        # device-pixel grid on a 150–200% DPI laptop: drawing at 4x and then
        # LANCZOS-downsampling cost >100ms per rebuild, and the heartbeat text
        # changes every second. At 200% scaling sf=2 is already native 1:1.
        sf = max(2.0, float(self._scale))
        if self._is_simple():
            canvas = self._new_canvas(sf)
            canvas = self._draw_collapsed(canvas, sf) if self._collapsed else self._draw_simple_expanded(canvas, sf)
        else:
            extra = float(getattr(self, "_extra", 0.0)) if not self._collapsed else 0.0
            subextra = float(getattr(self, "_sub_extra", 0.0)) if not self._collapsed else 0.0
            canvas = self._new_canvas(sf)
            if self._collapsed:
                canvas = self._draw_collapsed(canvas, sf)
            elif extra > 0 or subextra > 0:
                # Render the two detailed capsules in the normal 768x180 space,
                # then place them in the left column. Hit boxes and the flow
                # path are shifted by the same logical offsets.
                bx = float(getattr(self, "_base_xoff", 0.0))
                by = float(getattr(self, "_base_yoff", extra))
                inner = Image.new("RGBA", (int(round(EXPANDED_W * sf)), int(round(EXPANDED_H * sf))), (0, 0, 0, 0))
                inner = self._draw_expanded(inner, sf)
                for i, (key, (x0, y0, x1, y1)) in enumerate(self._hit_regions):
                    self._hit_regions[i] = (key, (x0 + bx, y0 + by, x1 + bx, y1 + by))
                canvas.alpha_composite(inner, (int(round(bx * sf)), int(round(by * sf))))
                if extra > 0:
                    canvas = self._draw_task_panel(canvas, sf, extra)
                if subextra > 0:
                    canvas = self._draw_subagent_panel(canvas, sf, by)
            else:
                canvas = self._draw_expanded(canvas, sf)
        final = canvas if canvas.size == (self.width, self.height) else canvas.resize(
            (self.width, self.height), Image.Resampling.LANCZOS
        )
        self._base_image = final
        self._last_view_key = self._view_key()
        self._present_base()
        if getattr(self.args, "debug", False):
            elapsed = (time.perf_counter() - started) * 1000.0
            print(
                f"[AgentHUD] base render {self.width}x{self.height} sf={sf:g} {elapsed:.0f}ms",
                flush=True,
            )

    def _draw_expanded(self, canvas: Image.Image, sf: float) -> Image.Image:
        flow_kind = self._flow_kind()
        snap = self._snapshot
        has = snap is not None
        hover = self._hover
        self._hit_regions = []

        def add_region(key: str, x0: float, y0: float, x1: float, y1: float) -> None:
            self._hit_regions.append((key, (float(x0), float(y0), float(x1), float(y1))))

        self._paint_shadow(canvas, sf, [(TOP_RECT, TOP_RADIUS), (BOTTOM_RECT, BOTTOM_RADIUS)])
        self._paint_capsule(
            canvas, sf, TOP_RECT, TOP_RADIUS, (41, 46, 63), (24, 28, 40),
            TOP_BORDER_BASE.get(flow_kind, TOP_BORDER_BASE["none"]),
        )
        self._paint_capsule(
            canvas, sf, BOTTOM_RECT, BOTTOM_RADIUS, (35, 40, 56), (21, 25, 36), (53, 62, 84),
        )
        measure = ImageDraw.Draw(canvas)

        # ── 文本测量（后面决定布局） ──
        title_font = self._f("bold", 17, sf)
        hb_font = self._f("regular", 12, sf)
        model_font = self._f("regular", 12, sf)
        proj_font = self._f("regular", 12, sf)
        title_text = self._title_text()
        title_x = 84.0
        dot_cx = (title_x * sf) + measure.textlength(title_text, font=title_font) + 15 * sf
        dot_cy = 46 * sf
        hb_text = self._heartbeat
        hb_x = dot_cx + 15 * sf
        hb_w = measure.textlength(hb_text, font=hb_font)
        model_raw = _clean_line(snap.get("model") or "") if has else ""
        model_text = self._fit_text(measure, model_raw or "—", model_font, 146 * sf)
        model_w = measure.textlength(model_text, font=model_font)
        model_right_x = 660.0
        chip_left_px = hb_x + hb_w + 14 * sf
        chip_right_px = model_right_x * sf - model_w - 14 * sf
        chip_rect: tuple[float, float, float, float] | None = None
        project_draw_text = ""
        if chip_right_px - chip_left_px >= 64 * sf:
            project_raw = "项目 · " + (_clean_line(snap.get("project") or "") if has else "") or ""
            if not has or not _clean_line(snap.get("project") or ""):
                project_raw = "项目 · 未命名项目"
            # Hug the text instead of stretching across all free space; cap at the
            # room left before the model name.
            natural_px = measure.textlength(project_raw, font=proj_font) + 22 * sf
            chip_right_px = min(chip_right_px, chip_left_px + natural_px)
            chip_rect = (chip_left_px / sf, 34.0, chip_right_px / sf, 58.0)
            project_draw_text = self._fit_text(measure, project_raw, proj_font, chip_right_px - chip_left_px - 18 * sf)

        # ── 半透明叠层：悬停、卡片、错误胶囊、辉光、按钮圆底 ──
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)

        def rr(rect: tuple[float, float, float, float], radius: float, *, fill=None, outline=None, width: float = 1.0) -> None:
            od.rounded_rectangle(
                [int(round(v * sf)) for v in rect],
                radius=max(1, int(round(radius * sf))),
                fill=fill, outline=outline, width=max(1, int(round(width * sf))),
            )

        def ell(rect: tuple[float, float, float, float], *, fill=None, outline=None, width: float = 1.0) -> None:
            od.ellipse(
                [int(round(v * sf)) for v in rect],
                fill=fill, outline=outline, width=max(1, int(round(width * sf))),
            )

        if hover == "summary":
            rr((28.0, 100.0, 372.0, 154.0), 14, fill=(255, 255, 255, 12))
        ell(COLLAPSE_BTN, fill=(255, 255, 255, 28) if hover == "collapse" else None,
            outline=(255, 255, 255, 20), width=1.0)
        ell(MENU_BTN, fill=(255, 255, 255, 22) if hover == "menu" else None,
            outline=(255, 255, 255, 16), width=1.0)
        rr(STATS_RECT, 14, fill=(9, 12, 20, 150), outline=(255, 255, 255, 16), width=1.0)

        error_text = ""
        if has:
            raw_error = _clean_line(snap.get("error") or "")
            if raw_error:
                error_text = raw_error
            elif snap.get("status") == "error":
                error_text = "任务报错（数据源未提供 error 文本）"
        if error_text:
            rr((555.0, 127.0, 733.0, 147.0), 10, fill=(255, 82, 90, 46), outline=(255, 112, 118, 88), width=1.0)

        if chip_rect is not None:
            rr(chip_rect, 12, fill=(255, 255, 255, 13), outline=(255, 255, 255, 18), width=1.0)

        dot_color = DOT_COLORS.get(self._vstatus, DOT_COLORS["offline"])
        if self._vstatus in ("running", "thinking", "waiting_background", "error", "stale"):
            gr = 10.0 * sf
            od.ellipse([dot_cx - gr, dot_cy - gr, dot_cx + gr, dot_cy + gr], fill=_rgba(dot_color, 32))

        canvas = Image.alpha_composite(canvas, overlay)
        draw = ImageDraw.Draw(canvas)

        # 鲸鱼：官方 DeepSeek 鲸鱼标（来自打包的高分辨率矢量光栅图）
        icon = make_whale_icon(max(12, int(round(46 * sf))))
        canvas.alpha_composite(
            icon,
            (int(round(51 * sf - icon.width / 2.0)), int(round(46 * sf - icon.height / 2.0))),
        )
        draw = ImageDraw.Draw(canvas)

        # 顶栏文字与图标
        draw.text((title_x * sf, 46 * sf), title_text, font=title_font, fill=COLORS["title"], anchor="lm")
        draw.ellipse([dot_cx - 4.4 * sf, dot_cy - 4.4 * sf, dot_cx + 4.4 * sf, dot_cy + 4.4 * sf], fill=_rgba(dot_color, 255))
        hb_color = COLORS["heartbeat_warn"] if self._stale else COLORS["heartbeat"]
        draw.text((hb_x, 46 * sf), hb_text, font=hb_font, fill=hb_color, anchor="lm")
        draw.text((model_right_x * sf, 46 * sf), model_text, font=model_font, fill=(178, 190, 214, 255), anchor="rm")
        if chip_rect is not None:
            draw.text((chip_left_px + 9 * sf, 46 * sf), project_draw_text, font=proj_font, fill=(207, 217, 239, 255), anchor="lm")

        # 收起按钮（V 形箭头）
        chev_w = max(1, int(round(2.2 * sf)))
        pts = [(719.5 * sf, 42.5 * sf), (727.0 * sf, 49.2 * sf), (734.5 * sf, 42.5 * sf)]
        draw.line(pts, fill=(226, 233, 247, 255), width=chev_w, joint="curve")
        r = chev_w / 2.0
        for p in (pts[0], pts[-1]):
            draw.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=(226, 233, 247, 255))
        # 设置按钮（齿轮：圆环 + 八齿 + 轴心）
        gcx, gcy = 686.0 * sf, 46.0 * sf
        gr = 4.3 * sf
        gcol = (226, 233, 247, 255) if hover == "menu" else (188, 200, 223, 255)
        gw = max(1, int(round(1.7 * sf)))
        draw.ellipse([gcx - gr, gcy - gr, gcx + gr, gcy + gr], outline=gcol, width=gw)
        for ang in range(0, 360, 45):
            a = math.radians(ang)
            draw.line([
                (gcx + math.cos(a) * (gr + 0.4 * sf), gcy + math.sin(a) * (gr + 0.4 * sf)),
                (gcx + math.cos(a) * (gr + 2.3 * sf), gcy + math.sin(a) * (gr + 2.3 * sf)),
            ], fill=gcol, width=gw)
        draw.ellipse([gcx - 1.3 * sf, gcy - 1.3 * sf, gcx + 1.3 * sf, gcy + 1.3 * sf], fill=gcol)

        # 底栏左侧：摘要（单行）
        label_font = self._f("bold", 11.2, sf)
        link_font = self._f("regular", 11.2, sf)
        summary_font = self._f("bold", 15.5, sf)
        draw.text((36 * sf, 111 * sf), "当前步骤", font=label_font, fill=(143, 156, 182, 255), anchor="lm")
        draw.text(
            (SUMMARY_LABEL_RIGHT * sf, 111 * sf), "查看日志 ›", font=link_font,
            fill=COLORS["link_hover"] if hover == "summary" else COLORS["link"], anchor="rm",
        )
        summary_display = self._fit_text(draw, self._display_summary or "—", summary_font, 332 * sf)
        draw.text(
            (36 * sf, 133 * sf), summary_display, font=summary_font,
            fill=COLORS["summary"] if has else COLORS["muted"], anchor="lm",
        )

        # 底栏右侧：基本数据
        col_x = [396.0, 479.0, 562.0, 645.0]
        col_w = 80.0
        y1, y2 = 115.0, 137.0
        label_font = self._f("regular", 10.8, sf)
        value_font = self._f("bold", 12.0, sf)

        def metric(x: float, y: float, label: str, value: str, color: tuple[int, int, int, int], width: float = col_w) -> None:
            draw.text((x * sf, y * sf), label, font=label_font, fill=COLORS["label"], anchor="lm")
            lw = draw.textlength(label, font=label_font)
            vx = x * sf + lw + 5 * sf
            fitted = self._fit_text(draw, value, value_font, width * sf - lw - 5 * sf)
            draw.text((vx, y * sf), fitted, font=value_font, fill=color, anchor="lm")

        if has:
            step_now = int(snap.get("step", 0) or 0)
            step_total = int(snap.get("total_steps", 0) or 0)
            # Live DSH events know the current step but not a planned total.
            m_step = f"{step_now}/{step_total}" if step_total > 0 else f"{step_now} 步"
            m_time = format_elapsed(snap.get("elapsed_sec", 0.0))
            m_tokens = format_tokens(snap.get("tokens", 0))
            m_cache = f"{snap.get('cache_hit_pct', 0.0):.1f}%"
            m_cost = format_cost(snap.get("cost", 0.0))
            bg_count = int(snap.get("background_tasks", 0))
            m_bg = str(bg_count)
        else:
            m_step = m_time = m_tokens = m_cache = m_cost = m_bg = "—"
            bg_count = 0
        metric(col_x[0], y1, "步数", m_step, COLORS["value"])
        metric(col_x[1], y1, "耗时", m_time, COLORS["value"])
        metric(col_x[2], y1, "Token", m_tokens, COLORS["value_amber"])
        metric(col_x[3], y1, "缓存", m_cache, COLORS["value_green"])
        metric(col_x[0], y2, "费用", m_cost, COLORS["value"])
        metric(col_x[1], y2, "后台", m_bg, COLORS["value_amber"] if bg_count > 0 else COLORS["value"])
        err_font = self._f("bold", 10.8, sf)
        if error_text:
            err_line = self._fit_text(draw, "错误 · " + error_text, err_font, 733 * sf - 555 * sf - 18 * sf)
            draw.text((564 * sf, y2 * sf), err_line, font=err_font, fill=COLORS["error"], anchor="lm")
        else:
            metric(col_x[2], y2, "错误", "无" if has else "—", (110, 122, 145, 255), width=150.0)

        # 命中区域（逻辑坐标）
        add_region("collapse", *COLLAPSE_BTN)
        add_region("menu", *MENU_BTN)
        add_region("summary", *SUMMARY_AREA)
        if chip_rect is not None:
            add_region("project", *chip_rect)
        add_region(
            "status",
            (dot_cx - 11 * sf) / sf, 32.0, (hb_x + hb_w + 3 * sf) / sf, 60.0,
        )
        keys_row1 = ("stats:step", "stats:time", "stats:tokens", "stats:cache")
        for i, key in enumerate(keys_row1):
            add_region(key, col_x[i] - 5, y1 - 11, col_x[i] + col_w - 1, y1 + 11)
        add_region("stats:cost", col_x[0] - 5, y2 - 11, col_x[0] + col_w - 1, y2 + 11)
        add_region("stats:bg", col_x[1] - 5, y2 - 11, col_x[1] + col_w - 1, y2 + 11)
        add_region("stats:error", 556.0, 125.0, 735.0, 149.0)
        return canvas

    def _draw_collapsed(self, canvas: Image.Image, sf: float) -> Image.Image:
        if self._is_simple():
            return self._draw_simple_dock(canvas, sf)
        flow_kind = self._flow_kind()
        self._hit_regions = [("collapsed", (0.0, 0.0, float(COLLAPSED_W), float(COLLAPSED_H)))]
        self._paint_shadow(canvas, sf, [(COLLAPSED_RECT, COLLAPSED_RADIUS)])
        self._paint_capsule(
            canvas, sf, COLLAPSED_RECT, COLLAPSED_RADIUS, (41, 46, 63), (24, 28, 40),
            TOP_BORDER_BASE.get(flow_kind, TOP_BORDER_BASE["none"]),
        )
        badge_color: tuple[int, int, int] | None = None
        if self._vstatus in ("running", "thinking", "waiting_background"):
            badge_color = (255, 208, 90)
        elif self._vstatus == "error":
            badge_color = (255, 93, 98)
        elif self._vstatus == "stale":
            badge_color = (196, 152, 74)
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        box = [int(round(v * sf)) for v in COLLAPSED_RECT]
        if self._hover == "collapsed":
            od.ellipse(box, fill=(255, 255, 255, 10))
        inset = int(round(1.7 * sf))
        od.ellipse(
            [box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset],
            outline=(255, 255, 255, 18), width=max(1, int(round(1.0 * sf))),
        )
        bx, by = 75 * sf, 23 * sf
        if badge_color is not None:
            gr = 12.5 * sf
            od.ellipse([bx - gr, by - gr, bx + gr, by + gr], fill=_rgba(badge_color, 36))
        canvas = Image.alpha_composite(canvas, overlay)
        icon = make_whale_icon(max(12, int(round(42 * sf))))
        canvas.alpha_composite(
            icon,
            (int(round(46.5 * sf - icon.width / 2.0)), int(round(44.0 * sf - icon.height / 2.0))),
        )
        draw = ImageDraw.Draw(canvas)
        if badge_color is not None:
            draw.ellipse([bx - 6.6 * sf, by - 6.6 * sf, bx + 6.6 * sf, by + 6.6 * sf], fill=(24, 28, 40, 255))
            draw.ellipse([bx - 5.0 * sf, by - 5.0 * sf, bx + 5.0 * sf, by + 5.0 * sf], fill=_rgba(badge_color, 255))
            hi = mix(badge_color, (255, 255, 255), 0.55)
            draw.ellipse([bx - 3.2 * sf, by - 3.4 * sf, bx - 1.4 * sf, by - 1.6 * sf], fill=_rgba(hi, 255))
        return canvas

    # ── 黄色流光描边动画（Canvas after + Pillow 轻量帧） ──
    def _current_flow_style(self) -> dict[str, Any] | None:
        return flow_style_from_theme(self.cfg.get("theme", DEFAULT_CONFIG["theme"]), self._vstatus)

    def _sync_animation(self) -> None:
        style = self._current_flow_style()
        if style is None or self._closing or self._popup_open() or getattr(self, "_shake_hidden", False):
            self._cancel_animation()
            return
        if self._anim_job is None:
            self._last_frame_time = time.monotonic()
            _set_anim_timer_precision(True)
            self._anim_job = self.root.after(max(15, int(1000 / style["fps"])), self._anim_tick)

    def _cancel_animation(self) -> None:
        if self._anim_job is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except tk.TclError:
                pass
            self._anim_job = None
        _set_anim_timer_precision(False)

    def _anim_tick(self) -> None:
        self._anim_job = None
        if self._closing or getattr(self, "_shake_hidden", False):
            _set_anim_timer_precision(False)
            return
        if self._popup_open():
            return
        style = self._current_flow_style()
        if style is None or self._base_image is None:
            _set_anim_timer_precision(False)
            return
        now = time.monotonic()
        dt = max(0.0, min(0.20, now - self._last_frame_time))
        self._last_frame_time = now
        style_key = (
            style["fps"], style["period"], style["trail"], style["alpha"],
            style["width"], style["head"], style["tail"],
        )
        if style_key != self._flow_style_key:
            self._flow_style_key = style_key
            # At most ~120 frames per cycle (covers 24 fps over 5 s; longer
            # cycles reuse the nearest pre-rendered phase instead of hoarding RAM).
            self._flow_frame_count = max(8, min(120, int(round(style["period"] * style["fps"]))))
            self._phase = 0.0
            self._flow_frame_cache.clear()
            self._flow_render_token += 1
            self._start_flow_worker(style, self._flow_frame_count, self._flow_render_token)
        self._drain_flow_packets()
        count = max(8, self._flow_frame_count)
        idx = int(self._phase * count) % count
        cached = self._flow_frame_cache.get(idx)
        # Advance only once the renderer has produced something to show; from
        # then on it stays ahead of playback, so no tick ever waits for pixels.
        if self._flow_frame_cache:
            self._phase = (self._phase + dt / style["period"]) % 1.0
            idx = int(self._phase * count) % count
            cached = self._flow_frame_cache.get(idx) or cached
        if cached is not None and self._base_image is not None:
            frame = self._base_image.copy()
            for px, py, blob in cached:
                try:
                    patch = Image.open(io.BytesIO(blob)).convert("RGBA")
                    patch.load()
                    frame.alpha_composite(patch, (px, py))
                except Exception:
                    continue
            self._push_frame(frame)
        if not self._closing:
            # Tk's ``after`` on Windows fires on 15.625 ms system ticks. Asking
            # for a non-multiple (e.g. 66 ms for 15 fps) makes frames alternate
            # between 62 and 78 ms, which reads as jitter. Quantise to whole
            # ticks instead (4 ticks for 15 fps = a steady ~16 fps cadence),
            # then trim the measured decode+push cost so the next paint lands
            # on the same tick boundary.
            ticks = max(1, int(round(64.0 / max(1, int(style["fps"])))))
            delay_ms = max(15, int(round(ticks * 15.625)) - 10)
            self._anim_job = self.root.after(delay_ms, self._anim_tick)

    def _drain_flow_packets(self) -> None:
        """Move newly streamed glow patches from the reader thread into the frame cache."""
        while True:
            try:
                token, idx, px, py, blob = self._flow_packet_queue.get_nowait()
            except queue.Empty:
                break
            if token != self._flow_render_token:
                continue
            bucket = self._flow_frame_cache.setdefault(idx, [])
            if px >= 0:
                bucket.append((px, py, blob))

    def _flow_reader_main(self, proc: subprocess.Popen[bytes], token: int) -> None:
        """Reader thread: decode [idx,x,y,len] + RGBA PNG patches from the worker's stdout."""
        stream = proc.stdout
        if stream is None:
            return
        try:
            while True:
                header = stream.read(16)
                if not header or len(header) < 16:
                    break
                idx, px, py, length = struct.unpack(">iiii", header)
                if idx < 0 or idx > 512 or length < 0 or length > 16 * 1024 * 1024:
                    break
                blob = stream.read(length) if length else b""
                if len(blob) != length:
                    break
                self._flow_packet_queue.put((token, idx, px, py, blob))
        except Exception:
            pass

    def _report_flow_worker_failure(self) -> None:
        if self._flow_worker_failed:
            return
        proc = getattr(self, "_flow_render_proc", None)
        if proc is None or proc.poll() in (None, 0):
            return
        self._flow_worker_failed = True
        sys.stderr.write(f"[AgentHUD] flow worker failed (exit {proc.returncode})\n")

    def _stop_flow_worker(self) -> None:
        """Stop the previous renderer and discard its in-flight packets; nothing touches disk."""
        proc = getattr(self, "_flow_render_proc", None)
        if proc is not None:
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:
                pass
            try:
                proc.wait(timeout=0.5)
            except Exception:
                pass
        self._flow_render_proc = None
        try:
            while True:
                self._flow_packet_queue.get_nowait()
        except queue.Empty:
            pass

    def _start_flow_worker(self, style: dict[str, Any], count: int, token: int) -> None:
        """Stream pre-rendered RGBA glow patches from an isolated child over a pipe.

        No temporary folder or cache files are used. The worker receives a tiny
        JSON spec on stdin, emits length-prefixed PNG patches on stdout and exits
        once the whole cycle is ready; a reader thread queues them for the Tk
        loop, which only pastes a handful of patches per displayed frame.
        """
        if self._base_image is None:
            return
        self._stop_flow_worker()
        self._flow_packet_queue = queue.Queue()
        try:
            spec = {
                "style": style,
                "count": int(count),
                "scale": self._scale,
                "size": [self.width, self.height],
                "paths": [
                    {
                        "shape": path.get("shape", "rect"),
                        "rect": list(path.get("rect", (0, 0, 0, 0))),
                        "center": list(path.get("center", (0, 0))),
                        "radius": float(path["radius"]),
                    } for path in self._flow_paths
                ],
            }
            cmd = [sys.executable, os.path.abspath(__file__), "--flow-worker"]
            kwargs: dict[str, Any] = {
                "stdin": subprocess.PIPE,
                "stdout": subprocess.PIPE,
                "stderr": subprocess.DEVNULL,
            }
            if IS_WINDOWS:
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._flow_render_proc = subprocess.Popen(cmd, **kwargs)
            proc = self._flow_render_proc
            if proc.stdin is None or proc.stdout is None:
                raise RuntimeError("flow worker pipes unavailable")
            proc.stdin.write(json.dumps(spec).encode("utf-8"))
            proc.stdin.close()
            threading.Thread(
                target=self._flow_reader_main, args=(proc, token),
                name="hud-flow-reader", daemon=True,
            ).start()
            self._flow_worker_failed = False
        except Exception as exc:
            self._flow_worker_failed = True
            sys.stderr.write(f"[AgentHUD] flow worker failed to start: {type(exc).__name__}: {exc}\n")

    def _render_flow_parts(
        self,
        style: dict[str, Any],
        phase: float,
        size: tuple[int, int],
        paths: list[dict[str, Any]] | None = None,
    ) -> list[tuple[Image.Image, Image.Image, int, int]]:
        """Render one liquid-light phase as small (rgb, mask, x, y) layers.

        Design goals (v2.1, after feedback that a single hard comet looked stiff):
        * a long, soft bell-shaped gilded ribbon that fades in at its tail and
          melts out at its leading edge (no abrupt cut-off or "loading spinner" look);
        * a second, wider and softer echo half a lap away so the rim always carries
          flowing light and the corners never show a dead gap;
        * colour drifts from tail to head with a white-hot specular highlight near
          the crest, plus a blurred outer halo under the crisp core;
        * rounded corners are sampled as true arcs and supersampled 2x with LANCZOS.

        Everything is pre-rendered into tight patches and cached per theme cycle by
        _anim_tick, so a frame at runtime is just base.copy() + a few small pastes.
        """
        from bisect import bisect_right
        parts: list[tuple[Image.Image, Image.Image, int, int]] = []
        frame_w, frame_h = size
        trail = float(style["trail"])
        alpha_max = float(style["alpha"])
        w_min, w_max = style["width"]
        head, tail = style["head"], style["tail"]
        fs = 2  # extra supersampling on top of the device pixel grid
        # Drawn back-to-front: soft echo first, then the main ribbon over it.
        waves = (
            {
                "offset": 0.46,
                "length": max(0.14, min(0.95, trail * 0.62)),
                "strength": 0.46, "width_scale": 0.86,
                "peak": 0.68, "tail_pow": 1.75, "head_pow": 1.55,
            },
            {
                "offset": 0.0,
                "length": max(0.16, min(0.96, trail)),
                "strength": 1.0, "width_scale": 1.0,
                "peak": 0.76, "tail_pow": 2.05, "head_pow": 1.35,
            },
        )
        for path in (self._flow_paths if paths is None else paths):
            total = float(path["total"])
            if total <= 0:
                continue
            pts, cum = path["pts"], path["cum"]
            n = len(pts)
            s = float(path["scale"])

            def point_at(distance: float) -> tuple[float, float]:
                distance %= total
                idx = bisect_right(cum, distance) - 1
                if idx < 0:
                    idx = 0
                if idx >= n - 1:
                    idx = n - 2
                span = cum[idx + 1] - cum[idx]
                t = 0.0 if span <= 0 else (distance - cum[idx]) / span
                ax, ay = pts[idx]
                bx, by = pts[(idx + 1) % n]
                return (ax + (bx - ax) * t, ay + (by - ay) * t)

            for wave in waves:
                length = float(wave["length"])
                strength = float(wave["strength"])
                peak = float(wave["peak"])
                w_scale = float(wave["width_scale"])
                w_phase = (phase + float(wave["offset"])) % 1.0
                # Dense samples along the ribbon. Draw from tail toward head so
                # later caps overwrite earlier ones into a seamless gradient.
                segments = max(96, min(260, int(total * length * fs / 5.0)))
                samples = [
                    point_at((w_phase - (k / segments) * length) * total)
                    for k in range(segments + 1)
                ]
                halo_sigma = max(1.3, 2.0 * s)
                margin = (w_max * s) * 0.5 + 3.3 * halo_sigma + 2.0
                xs = [p[0] for p in samples]
                ys = [p[1] for p in samples]
                rx0 = max(0, int(math.floor(min(xs) - margin)))
                ry0 = max(0, int(math.floor(min(ys) - margin)))
                rx1 = min(frame_w, int(math.ceil(max(xs) + margin)))
                ry1 = min(frame_h, int(math.ceil(max(ys) + margin)))
                rw, rh = rx1 - rx0, ry1 - ry0
                if rw <= 0 or rh <= 0:
                    continue
                ow, oh = rw * fs, rh * fs
                rgb = Image.new("RGB", (ow, oh), (0, 0, 0))
                mask = Image.new("L", (ow, oh), 0)
                drgb = ImageDraw.Draw(rgb)
                dmask = ImageDraw.Draw(mask)

                def to_super(p: tuple[float, float]) -> tuple[float, float]:
                    return ((p[0] - rx0) * fs, (p[1] - ry0) * fs)

                for k in range(segments - 1, -1, -1):
                    u = 1.0 - (k + 0.5) / segments
                    if u <= peak:
                        fade = u / peak
                        bell = fade ** float(wave["tail_pow"])
                    else:
                        fade = (1.0 - u) / (1.0 - peak)
                        bell = fade ** float(wave["head_pow"])
                    if bell <= 0.004:
                        continue
                    a_int = max(0, min(255, int(round(255.0 * alpha_max * strength * bell))))
                    hue_pos = min(1.0, u / peak)
                    smooth_hue = hue_pos * hue_pos * (3.0 - 2.0 * hue_pos)
                    color = mix(tail, head, smooth_hue)
                    if u > peak:
                        glint = ((u - peak) / (1.0 - peak)) ** 1.4
                        color = mix(color, (255, 255, 255), 0.42 * strength * glint)
                    w_logical = (w_min + (w_max - w_min) * (bell ** 0.42)) * w_scale
                    w_super = max(2, int(round(w_logical * s * fs)))
                    ax, ay = to_super(samples[k])
                    bx, by = to_super(samples[k + 1])
                    drgb.line([(ax, ay), (bx, by)], fill=color, width=w_super)
                    dmask.line([(ax, ay), (bx, by)], fill=a_int, width=w_super)
                    rad = w_super / 2.0
                    for cx, cy in ((ax, ay), (bx, by)):
                        drgb.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=color)
                        dmask.ellipse([cx - rad, cy - rad, cx + rad, cy + rad], fill=a_int)

                # 2x supersampling followed by a 2x2 box filter is an exact
                # antialias for our purpose and ~3x faster than Lanczos, which
                # matters because every frame is rasterised on a CPU.
                rgb_small = rgb.resize((rw, rh), Image.Resampling.BOX)
                mask_small = mask.resize((rw, rh), Image.Resampling.BOX)
                # 1) Soft outer bloom/glow, created from the same core mask.
                glow_mask = mask_small.filter(ImageFilter.GaussianBlur(halo_sigma))
                glow_mask = glow_mask.point(lambda p: min(255, int(p * 0.62)))
                glow_box = glow_mask.getbbox()
                if glow_box is not None:
                    glow_rgb = Image.new(
                        "RGB", (rw, rh), mix(tail, head, 0.62 if strength >= 0.9 else 0.45)
                    )
                    parts.append((
                        glow_rgb.crop(glow_box), glow_mask.crop(glow_box),
                        rx0 + glow_box[0], ry0 + glow_box[1],
                    ))
                # 2) Crisp supersampled liquid ribbon on top of its glow.
                core_box = mask_small.getbbox()
                if core_box is not None:
                    parts.append((
                        rgb_small.crop(core_box), mask_small.crop(core_box),
                        rx0 + core_box[0], ry0 + core_box[1],
                    ))
        return parts

    def _compose_flow_frame(self, base: Image.Image, style: dict[str, Any], phase: float) -> Image.Image:
        """Compose a single flow frame from freshly rendered trail patches."""
        frame = base.copy()
        for rgb, mask, rx0, ry0 in self._render_flow_parts(style, phase, base.size):
            frame.paste(rgb, (rx0, ry0), mask)
        return frame

    # ── 鼠标交互（主窗） ──
    def _bind_events(self) -> None:
        c = self.canvas
        c.bind("<ButtonPress-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Motion>", self._on_motion)
        c.bind("<Leave>", self._on_leave)
        c.bind("<Button-3>", self._on_context_menu)

    def _hit(self, x_px: float, y_px: float) -> str | None:
        lx, ly = x_px / self._scale, y_px / self._scale
        for key, (x0, y0, x1, y1) in self._hit_regions:
            if x0 <= lx <= x1 and y0 <= ly <= y1:
                return key
        return None

    def _cursor_for(self, key: str | None) -> str:
        if key in ("summary", "collapse", "menu", "collapsed", "copy", "close"):
            return "hand2"
        return ""

    def _safe_cursor(self, widget: tk.Misc, cursor: str) -> None:
        try:
            widget.configure(cursor=cursor)
        except tk.TclError:
            try:
                widget.configure(cursor="")
            except tk.TclError:
                pass

    def _set_hover(self, key: str | None) -> None:
        if key == self._hover:
            return
        old = self._hover
        self._hover = key
        visual = {"summary", "collapse", "menu", "collapsed"}
        if old in visual or key in visual:
            self._render_base()

    def _on_motion(self, event: tk.Event) -> None:
        if self._dragging:
            return
        self._pointer_root = (int(event.x_root), int(event.y_root))
        key = self._hit(event.x, event.y)
        self._set_hover(key)
        self._update_tooltip_hover(key)
        if not self._dragging:
            self._safe_cursor(self.canvas, self._cursor_for(key))

    def _on_leave(self, event: tk.Event) -> None:
        if self._dragging:
            return
        self._set_hover(None)
        self._update_tooltip_hover(None)
        self._safe_cursor(self.canvas, "")

    def _on_press(self, event: tk.Event) -> None:
        key = self._hit(event.x, event.y)
        self._qlog(f"press key={key} docked={getattr(self, '_quiet_docked', False)} dim={getattr(self, '_quiet_dim', False)} xy={event.x},{event.y}")
        self._press = (int(event.x_root), int(event.y_root), key)
        self._drag_offset = (int(event.x_root) - self.x, int(event.y_root) - self.y)
        self._dragging = False
        self._hide_tip()
        if self._popup_open() and key != "summary":
            self._close_popup()

    def _on_drag(self, event: tk.Event) -> None:
        if self._press is None:
            return
        dx = int(event.x_root) - self._press[0]
        dy = int(event.y_root) - self._press[1]
        if not self._dragging and (dx * dx + dy * dy) >= 36:
            self._dragging = True
        if self._dragging:
            self._hide_tip()
            if self._hover is not None:
                self._set_hover(None)
            self._safe_cursor(self.canvas, "fleur")
            self._move_window(int(event.x_root) - self._drag_offset[0], int(event.y_root) - self._drag_offset[1])

    def _on_release(self, event: tk.Event) -> None:
        if self._press is None:
            return
        _, _, key = self._press
        self._press = None
        was_dragging = self._dragging
        self._dragging = False
        self._qlog(f"release key={key} dragging={was_dragging} docked={getattr(self, '_quiet_docked', False)} dim={getattr(self, '_quiet_dim', False)}")
        if was_dragging:
            self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
            self._move_window(self.x, self.y)
            self._save_window_position()
            self._safe_cursor(self.canvas, "")
            self._set_hover(None)
            return
        # One left click on a faded capsule or on the tiny docked whale wakes it
        # right away; the waking click is not also treated as a button press.
        if getattr(self, "_quiet_docked", False) or getattr(self, "_quiet_dim", False):
            self._wake_from_quiet()
            self._safe_cursor(self.canvas, "")
            self._set_hover(None)
            return
        if key is None:
            self._safe_cursor(self.canvas, "")
            return
        if getattr(self, "_alert", None) is not None and key != "menu":
            # Click the reminder card (in either mode) to acknowledge it. The
            # normal 8 s quiet linger starts from this click, not from the alert.
            self._ack_alert()
            self._safe_cursor(self.canvas, "")
            self._set_hover(None)
            return
        if key in ("collapsed", "collapse"):
            self._toggle_collapsed()
        elif key == "tasks_toggle":
            self._tasks_collapsed = not self._tasks_collapsed
            self.cfg.setdefault("appearance", {})["tasks_collapsed"] = self._tasks_collapsed
            self._save_config(("appearance",))
            self._cancel_animation()
            self._resize_for_state()
            self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
            self._move_window(self.x, self.y)
            self._base_image = None
            self._render_base()
        elif key == "menu":
            self._open_settings_dialog()
        elif key == "summary":
            self._toggle_logs()
        # 点击后重新计算一下悬停，避免光标停留在旧状态
        try:
            lx, ly = event.x, event.y
            new_key = self._hit(lx, ly)
            self._set_hover(new_key)
            self._safe_cursor(self.canvas, self._cursor_for(new_key))
        except Exception:
            pass

    def _on_context_menu(self, event: tk.Event) -> None:
        self._hide_tip()
        self._update_tooltip_hover(None)
        # The mode switch label/command depends on the live appearance mode;
        # rebuild before posting so a hot-switched HUD never shows a stale entry.
        self._build_menu()
        self._post_menu(self._menu, int(event.x_root), int(event.y_root))

    def _post_menu(self, menu: tk.Menu, x: int, y: int) -> None:
        # The native menu is created when posted; promote it a few times while it
        # appears (and after cascades open) so the topmost HUD never covers it.
        self._menu_active = True
        for delay in (1, 20, 45, 90):
            try:
                self.root.after(delay, self._promote_menus_once)
            except tk.TclError:
                pass
        try:
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except tk.TclError:
                pass
            self._menu_active = False

    def _promote_menus_once(self) -> None:
        """Keep every visible popup menu/cascade of this process above the HUD."""
        if self._menu_watch_job is not None:
            return
        self._promote_menus_now()

    def _menu_watch_tick(self) -> None:
        self._menu_watch_job = None
        self._promote_menus_now()

    def _promote_menus_now(self) -> None:
        if self._closing:
            self._menu_active = False
            return
        shown = raise_own_popup_menus()
        if self._menu_active or shown > 0:
            try:
                self._menu_watch_job = self.root.after(120, self._menu_watch_tick)
            except tk.TclError:
                self._menu_watch_job = None

    def _toggle_collapsed(self) -> None:
        if self._closing:
            return
        self._close_popup()
        self._hide_tip()
        self._hover = None
        self._collapsed = not self._collapsed
        self.cfg.setdefault("window", {})["collapsed"] = self._collapsed
        self._save_config(("window",))
        self._phase = 0.0
        self._resize_for_state()
        self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
        self._move_window(self.x, self.y)
        self._base_image = None
        self._safe_cursor(self.canvas, "")
        self._render_base()

    def _apply_appearance(self, appearance: dict[str, Any]) -> None:
        """Hot-apply the v3 detailed/simple mode and task-directory visibility."""
        mode = "simple" if appearance.get("mode") == "simple" else "detailed"
        show_tasks = bool(appearance.get("show_tasks", True))
        collapsed_tasks = bool(appearance.get("tasks_collapsed", True))
        self._appearance_mode = mode
        self._show_tasks = show_tasks
        self._tasks_collapsed = collapsed_tasks
        self.cfg["appearance"] = {"mode": mode, "show_tasks": show_tasks, "tasks_collapsed": collapsed_tasks}
        self._close_popup()
        self._cancel_animation()
        self._hide_tip()
        self._hover = None
        if mode == "simple":
            self._collapsed = True
            self._quiet_docked = True
            self._quiet_restore_collapsed = False
            self._quiet_since = time.time() - 3600.0
            self._quiet_dim = False
        else:
            self._collapsed = False
            self._quiet_docked = False
            self._quiet_dim = False
            self._quiet_since = None
        self._base_image = None
        self._compute_layout()
        self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
        self._resize_for_state()
        self._move_window(self.x, self.y)
        self._render_base()
        self._apply_opacity()
        self._enforce_topmost()

    def _set_mode(self, mode: str) -> None:
        app = dict(self.cfg.get("appearance") or {})
        app.update({"mode": "simple" if mode == "simple" else "detailed", "show_tasks": self._show_tasks,
                    "tasks_collapsed": self._tasks_collapsed})
        self._apply_appearance(app)
        self._save_config(("appearance",))

    def _toggle_show_tasks(self) -> None:
        app = dict(self.cfg.get("appearance") or {})
        app.update({"mode": self._appearance_mode, "show_tasks": not self._show_tasks,
                    "tasks_collapsed": self._tasks_collapsed})
        self._apply_appearance(app)
        self._save_config(("appearance",))

    # ── 悬停提示 ──
    @staticmethod
    def _wrap_tip_text(text: str, width: int = 34) -> str:
        import textwrap
        out: list[str] = []
        for raw_line in str(text).splitlines() or [""]:
            if not raw_line:
                out.append("")
                continue
            out.extend(textwrap.wrap(raw_line, width=width, break_long_words=True, break_on_hyphens=False) or [""])
        return "\n".join(out)

    def _tooltip_text(self, key: str | None) -> str:
        snap = self._snapshot
        if not key:
            return ""
        if key == "summary":
            if snap is None:
                return f"等待 progress.json 数据…\n路径：{self.progress_path}\n点击打开日志浮层；也可先运行 demo_progress.py 看模拟进度。"
            raw = self._raw_summary or "（数据源未提供 summary）"
            lines = [f"完整摘要：{raw}"]
            if self._display_summary != self._raw_summary:
                lines.append(f"单行显示：{self._display_summary}")
            if self._summary_mode == "flash":
                flash_text = self._flash.visible_text(self._flash_logs_key)
                if flash_text and self._flash.config_ready():
                    lines.append("摘要模式：Flash（联网总结最近日志）")
                elif self._flash_hint:
                    lines.append(self._flash_hint)
                else:
                    lines.append("摘要模式：Flash（当前暂显示本地摘要）")
            else:
                lines.append("摘要模式：local（本地规则，不联网）")
            lines.append(f"点击打开最近 {self._popup_display_lines()} 行日志浮层")
            return "\n".join(lines)
        if key == "project":
            proj = _clean_line(snap.get("project") or "") if snap else ""
            return f"项目 / 工作区\n{proj or '未命名项目'}"
        if key == "status":
            label = STATUS_LABELS.get(self._vstatus, self._vstatus)
            raw_status = snap.get("status") if snap else "—"
            return (
                f"状态：{label}\n原始 status：{raw_status}\n{self._heartbeat}\n"
                f"数据每 1 秒刷新；超过 {int(STALE_AFTER)} 秒无更新会显示心跳超时并变暗。\n"
                f"绿=执行/思考，黄=等后台/休眠，红=报错，灰=完成/离线"
            )
        if key == "collapse":
            return "收起\n只留下 DeepSeek 鲸鱼小圆；再点一下展开。"
        if key == "menu":
            return "菜单\n摘要模式（local / Flash）、透明度、日志行数、吸附角落、退出等。"
        if key.startswith("stats:"):
            if snap is None:
                return "暂时还没有 progress.json 数据。"
            if key == "stats:step":
                return f"步数\n当前步骤 / 计划总步数\n当前：{snap.get('step', 0)} / {snap.get('total_steps', 0)}"
            if key == "stats:time":
                return f"已跑时间\n来自数据源 elapsed_sec\n当前：{format_elapsed(snap.get('elapsed_sec', 0.0))}"
            if key == "stats:tokens":
                return f"Token 用量\n本会话累计 token 数\n当前：{int(snap.get('tokens', 0)):,}"
            if key == "stats:cache":
                return f"缓存命中率\n越高越省 token，由数据源提供\n当前：{snap.get('cache_hit_pct', 0.0):.1f}%"
            if key == "stats:cost":
                return f"本会话费用\n由数据源给出的累计估算费用\n当前：{format_cost(snap.get('cost', 0.0))}"
            if key == "stats:bg":
                bg = int(snap.get('background_tasks', 0))
                return f"后台任务数\n仍在运行的后台任务 / 进程\n当前：{bg}" + ("（有后台任务在等）" if bg > 0 else "")
            if key == "stats:error":
                err = _clean_line(snap.get("error") or "")
                if err:
                    return "错误详情\n" + err
                if snap.get("status") == "error":
                    return "错误\nstatus=error，但数据源没有填写 error 文本。"
                return "错误\n当前没有报错。status=error 或 error 非空时会在这里红色高亮。"
        return ""

    def _update_tooltip_hover(self, key: str | None) -> None:
        if key == self._tip_region:
            return
        self._hide_tip()
        self._tip_region = key
        text = self._tooltip_text(key)
        if not text:
            return
        self._tip_text = text
        self._tip_job = self.root.after(360, self._show_tip)

    def _hide_tip(self) -> None:
        if self._tip_job is not None:
            try:
                self.root.after_cancel(self._tip_job)
            except tk.TclError:
                pass
            self._tip_job = None
        if self._tip_window is not None:
            try:
                self._tip_window.destroy()
            except tk.TclError:
                pass
            self._tip_window = None
        self._tip_region = None

    def _show_tip(self) -> None:
        self._tip_job = None
        if self._closing or not self._tip_text:
            return
        region = self._tip_region
        self._hide_tip()
        tip = tk.Toplevel(self.root)
        tip.withdraw()
        tip.overrideredirect(True)
        tip.title("Agent HUD 提示")
        bg, border, fg = "#0e121c", "#3a4560", "#e7edf9"
        tip.configure(bg=border)
        font = (FONT_REGULAR, -max(9, int(round(11.5 * self._scale))))
        frame = tk.Frame(tip, bg=bg, padx=max(8, int(round(11 * self._scale))), pady=max(6, int(round(8 * self._scale))))
        frame.pack(padx=1, pady=1)
        label = tk.Label(
            frame, text=self._wrap_tip_text(self._tip_text, 34), justify="left", anchor="w",
            font=font, bg=bg, fg=fg, padx=0, pady=0,
        )
        label.pack()
        tip.update_idletasks()
        tw, th = tip.winfo_reqwidth(), tip.winfo_reqheight()
        px, py = getattr(self, "_pointer_root", (self.x + self.width // 2, self.y + self.height // 2))
        wa = monitor_work_area_at(px, py)
        x = px + 16
        y = py + 20
        if x + tw > wa[2] - 8:
            x = px - tw - 12
        if y + th > wa[3] - 8:
            y = py - th - 12
        x = max(wa[0] + 8, min(x, wa[2] - tw - 8))
        y = max(wa[1] + 8, min(y, wa[3] - th - 8))
        tip.geometry(f"+{int(x)}+{int(y)}")
        tip.deiconify()
        tip.update_idletasks()
        try:
            thwnd = widget_hwnd(tip)
            if thwnd:
                set_exstyle(
                    thwnd,
                    add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_TRANSPARENT,
                    remove=WS_EX_APPWINDOW, frame_changed=False,
                )
                _user32.SetWindowPos(thwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        except Exception:
            pass
        self._tip_window = tip
        self._tip_region = region

    # ── 日志浮层 ──
    def _popup_display_lines(self) -> int:
        # The context-menu choice "日志行数" is the single source of truth for
        # how many trailing log lines the HUD reads, shows and copies.
        try:
            return max(5, min(1000, int(self._log_lines)))
        except (TypeError, ValueError):
            return 200

    def _popup_open(self) -> bool:
        top = getattr(self, "_popup", None)
        if top is None:
            return False
        try:
            return bool(top.winfo_exists())
        except tk.TclError:
            return False

    def _toggle_logs(self) -> None:
        if self._popup_open():
            self._close_popup()
        else:
            self._open_logs()

    def _open_logs(self) -> None:
        if self._closing or self._popup_open():
            return
        self._hide_tip()
        self._cancel_animation()
        pcfg = self.cfg.get("popup") if isinstance(self.cfg.get("popup"), dict) else {}
        wlog = max(430.0, min(1100.0, _as_float(pcfg.get("width"), 640.0, minimum=430.0)))
        hlog = max(290.0, min(640.0, _as_float(pcfg.get("height"), 380.0, minimum=290.0)))
        scale = self._scale
        wp, hp = int(round(wlog * scale)), int(round(hlog * scale))
        wa = monitor_work_area_at(self.x + self.width // 2, self.y + self.height // 2)
        x = self.x + int(round(750 * scale)) - wp
        above_y = self.y + int(round(18 * scale)) - hp
        below_y = self.y + self.height - int(round(18 * scale))
        if above_y >= wa[1] + 6:
            y = above_y
        elif below_y + hp <= wa[3] - 6:
            y = below_y
        else:
            y = wa[1] + 10
        x, y, wa = clamp_into_work_area(x, y, wp, hp, wa)
        self._popup_x, self._popup_y = int(x), int(y)
        self._popup_wlog, self._popup_hlog = float(wlog), float(hlog)
        self._popup_hover = None
        self._popup_drag = None
        self._popup_sig = ""
        self._popup_content_sig = None
        self._popup_bg_sig = None
        self._popup_follow_tail = True
        self._popup_yview = (0.0, 1.0)
        self._popup_scroll_rect = None
        self._popup_feedback_text = ""
        self._popup_copy_until = 0.0
        self._popup_item = None
        self._popup_photo = None
        self._popup_scroll_items_created = False
        self._popup_text_win = None
        self._popup_hwnd = 0
        self._popup_activated = False
        self._popup_well = (24.0, 78.0, wlog - 24.0, hlog - 50.0)

        top = tk.Toplevel(self.root)
        top.withdraw()
        top.overrideredirect(True)
        top.title("Agent HUD 日志")
        top.configure(bg=KEY_COLOR)
        try:
            top.wm_attributes("-topmost", True)
        except tk.TclError:
            pass
        if IS_WINDOWS:
            try:
                top.wm_attributes("-transparentcolor", KEY_COLOR)
            except tk.TclError:
                pass
        self._popup = top
        cv = tk.Canvas(top, highlightthickness=0, bd=0, bg=KEY_COLOR, takefocus=0)
        cv.pack(fill="both", expand=True)
        self._popup_canvas = cv
        px_font = -max(9, int(round(13.2 * scale)))
        self._popup_text_font = tkfont.Font(root=self.root, family=FONT_REGULAR, size=px_font, weight="normal")
        text = tk.Text(
            cv, bd=0, highlightthickness=0, relief="flat", bg="#0d111b", fg="#d9e3f5",
            selectbackground="#2f5896", selectforeground="#ffffff", insertbackground="#f5d27a",
            padx=0, pady=0, wrap="word", cursor="xterm", spacing1=3, spacing2=2, spacing3=4,
            undo=False, exportselection=False, font=self._popup_text_font, takefocus=1,
        )
        text.tag_configure("log", foreground="#d9e3f5")
        text.tag_configure("placeholder", foreground="#8998b5")
        text.configure(yscrollcommand=self._popup_on_yscroll, state="disabled")
        self._popup_text = text
        top.geometry(f"{wp}x{hp}+{self._popup_x}+{self._popup_y}")
        # 先画底图（含图片项），再放 Text 窗口，保证文字在图片之上
        self._render_popup_bg()
        cv.bind("<ButtonPress-1>", self._popup_press)
        cv.bind("<B1-Motion>", self._popup_drag_motion)
        cv.bind("<ButtonRelease-1>", self._popup_release)
        cv.bind("<Motion>", self._popup_hover_motion)
        cv.bind("<Leave>", self._popup_leave)
        cv.bind("<MouseWheel>", self._popup_wheel)
        text.bind("<MouseWheel>", self._popup_wheel)
        text.bind("<ButtonPress-1>", self._popup_body_click, add="+")
        top.bind("<MouseWheel>", self._popup_wheel)
        top.bind("<Escape>", self._popup_escape)
        self._popup_text_win = cv.create_window(0, 0, window=text, anchor="nw")
        top.deiconify()
        top.update_idletasks()
        try:
            phwnd = widget_hwnd(top)
            self._popup_hwnd = phwnd
            set_exstyle(
                phwnd,
                add=WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST,
                remove=WS_EX_APPWINDOW, frame_changed=False,
            )
            _user32.SetWindowPos(phwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        except Exception:
            pass
        self._apply_popup_layout()
        self._refresh_popup_if_open(force=True)
        self._apply_popup_layout()
        self._refresh_popup_after_text()

    def _refresh_popup_after_text(self) -> None:
        if not self._popup_open() or self._popup_text is None:
            return
        try:
            first, last = self._popup_text.yview()
            self._popup_yview = (float(first), float(last))
        except Exception:
            pass
        self._update_popup_scrollbar()

    def _close_popup(self) -> None:
        if getattr(self, "_popup_feedback_job", None):
            try:
                self.root.after_cancel(self._popup_feedback_job)
            except tk.TclError:
                pass
        self._popup_feedback_job = None
        if getattr(self, "_popup_resize_job", None):
            try:
                self.root.after_cancel(self._popup_resize_job)
            except tk.TclError:
                pass
        self._popup_resize_job = None
        top = getattr(self, "_popup", None)
        self._popup = None
        self._popup_canvas = None
        self._popup_text = None
        self._popup_text_font = None
        self._popup_photo = None
        self._popup_item = None
        self._popup_text_win = None
        self._popup_hover = None
        self._popup_drag = None
        self._popup_scroll_rect = None
        self._popup_hwnd = 0
        self._popup_bg = None
        if top is not None:
            try:
                top.destroy()
            except tk.TclError:
                pass
        if not self._closing:
            self._sync_animation()

    def _popup_counts(self) -> tuple[int, int]:
        snap = self._snapshot
        logs = list(snap.get("logs") or []) if snap else []
        return len(logs[-self._popup_display_lines():]), len(logs)

    def _render_popup_bg(self, quick: bool = False) -> None:
        if not self._popup_open() or self._popup_canvas is None:
            return
        W, H = self._popup_wlog, self._popup_hlog
        scale = self._scale
        # Full quality supersamples for silky rounded corners. The quick path is
        # used while the user drags the resize grip: at device resolution the
        # panel still looks clean, but it is ~4x fewer pixels and no big blur.
        sf = scale * (1 if quick else SUPERSAMPLE)
        wpx, hpx = max(1, int(round(W * sf))), max(1, int(round(H * sf)))
        canvas = Image.new("RGBA", (wpx, hpx), (0, 0, 0, 0))
        # 柔影
        layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ld = ImageDraw.Draw(layer)
        ld.rounded_rectangle(
            [int(round(14 * sf)), int(round(14 * sf)), int(round((W - 16) * sf)), int(round((H - 12) * sf))],
            radius=int(round(22 * sf)), fill=(0, 0, 0, 150),
        )
        layer = layer.filter(ImageFilter.GaussianBlur((1.4 if quick else 4.2) * sf))
        canvas.alpha_composite(layer)
        # 面板渐变
        px0, py0, px1, py1 = [int(round(v * sf)) for v in (14, 11, W - 16, H - 15)]
        pw, ph = px1 - px0, py1 - py0
        pr = max(1, int(round(22 * sf)))
        mask = Image.new("L", (pw, ph), 0)
        ImageDraw.Draw(mask).rounded_rectangle([0, 0, pw - 1, ph - 1], radius=pr, fill=255)
        grad = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        gd = ImageDraw.Draw(grad)
        p_top, p_bottom = (40, 46, 63), (21, 25, 37)
        for yy in range(ph):
            gd.line([(0, yy), (pw, yy)], fill=_rgba(mix(p_top, p_bottom, yy / max(1, ph - 1)), 253))
        canvas.paste(grad, (px0, py0), mask)
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle([px0, py0, px1 - 1, py1 - 1], radius=pr, outline=(76, 89, 120, 255), width=max(1, int(round(1.0 * sf))))

        def S(v: float) -> int:
            return int(round(v * sf))

        title_font = self._f("bold", 16.5, sf)
        sub_font = self._f("regular", 11.0, sf)
        btn_font = self._f("bold", 12.0, sf)
        foot_font = self._f("regular", 10.8, sf)
        draw.text((S(36), S(33)), "执行日志", font=title_font, fill=(238, 243, 252, 255), anchor="lm")
        copy_rect = (W - 184.0, 23.0, W - 92.0, 51.0)
        close_rect = (W - 84.0, 23.0, W - 28.0, 51.0)
        self._popup_copy_rect = copy_rect
        self._popup_close_rect = close_rect
        shown, total = self._popup_counts()
        if self._snapshot is None:
            subtitle = "等待 progress.json 数据…"
        else:
            label = STATUS_LABELS.get(self._vstatus, self._vstatus)
            limit = max(5, min(1000, int(self._log_lines)))
            subtitle = f"{label} · 最近 {shown} 条（日志上限 {limit} 行）"
        sub_fit = self._fit_text(draw, subtitle, sub_font, (copy_rect[0] - 36 - 10) * sf)
        draw.text((S(36), S(55)), sub_fit, font=sub_font, fill=(143, 156, 182, 255), anchor="lm")
        hover = self._popup_hover

        def button(rect: tuple[float, float, float, float], label: str, key: str, *, danger: bool = False) -> None:
            if hover == key:
                fill = (118, 48, 54, 255) if danger else (55, 66, 90, 255)
                outline = (255, 120, 126, 180) if danger else (150, 170, 220, 190)
                fg = (255, 226, 228, 255) if danger else (244, 248, 255, 255)
            else:
                fill = (38, 44, 62, 255) if danger else (46, 54, 73, 255)
                outline = (92, 68, 78, 255) if danger else (78, 92, 122, 255)
                fg = (238, 196, 198, 255) if danger else (216, 226, 245, 255)
            draw.rounded_rectangle([S(rect[0]), S(rect[1]), S(rect[2]), S(rect[3])], radius=S(12), fill=fill, outline=outline, width=max(1, S(1.0)))
            draw.text((S((rect[0] + rect[2]) / 2), S((rect[1] + rect[3]) / 2)), label, font=btn_font, fill=fg, anchor="mm")

        button(copy_rect, "复制日志", "copy")
        button(close_rect, "关闭", "close", danger=True)
        draw.line([(S(36), S(69)), (S(W - 36), S(69))], fill=(49, 58, 78, 255), width=max(1, S(1.0)))
        well = (24.0, 78.0, W - 24.0, H - 50.0)
        draw.rounded_rectangle([S(well[0]), S(well[1]), S(well[2]), S(well[3])], radius=S(14), fill=(13, 17, 27, 255), outline=(45, 55, 76, 255), width=max(1, S(1.0)))
        draw.line([(S(36), S(H - 44)), (S(W - 36), S(H - 44))], fill=(44, 52, 70, 255), width=max(1, S(1.0)))
        hint = "拖右下角加宽 · 点正文后滚轮滚动 · Esc 关闭"
        hint_fit = self._fit_text(draw, hint, foot_font, (W - 64 - 36 - 12) * sf)
        draw.text((S(36), S(H - 26)), hint_fit, font=foot_font, fill=(126, 139, 165, 255), anchor="lm")
        if self._popup_feedback_text:
            copied = self._popup_feedback_text.startswith("已复制")
            draw.text((S(W - 62), S(H - 26)), self._popup_feedback_text, font=foot_font,
                      fill=(126, 227, 170, 255) if copied else (205, 168, 112, 255), anchor="rm")
        grip_base = (117, 132, 162, 255) if hover == "resize" else (88, 102, 131, 255)
        for off in (0.0, 7.0):
            draw.line(
                [(S(W - 36 + off), S(H - 22)), (S(W - 22), S(H - 36 + off))],
                fill=grip_base, width=max(1, S(1.4)),
            )
        self._popup_bg = canvas
        out_w, out_h = int(round(W * scale)), int(round(H * scale))
        final = canvas if canvas.size == (out_w, out_h) else canvas.resize((out_w, out_h), Image.Resampling.LANCZOS)
        try:
            photo = ImageTk.PhotoImage(final, master=self.root)
        except Exception:
            return
        self._popup_photo = photo
        cv = self._popup_canvas
        if self._popup_item is None:
            self._popup_item = cv.create_image(0, 0, anchor="nw", image=photo)
        else:
            cv.itemconfigure(self._popup_item, image=photo)
        if not self._popup_scroll_items_created:
            cv.create_line(0, 0, 0, 0, fill="#252e45", width=max(1, int(round(4 * scale))), capstyle="round", tags=("scroll_track",))
            cv.create_line(0, 0, 0, 0, fill="#6277a2", width=max(1, int(round(6 * scale))), capstyle="round", tags=("scroll_thumb",))
            self._popup_scroll_items_created = True
        self._update_popup_scrollbar()

    def _apply_popup_layout(self) -> None:
        if not self._popup_open() or self._popup_canvas is None or self._popup_text_win is None:
            return
        W, H = self._popup_wlog, self._popup_hlog
        scale = self._scale
        well = (24.0, 78.0, W - 24.0, H - 50.0)
        self._popup_well = well
        cv = self._popup_canvas
        tx = int(round((well[0] + 14) * scale))
        ty = int(round((well[1] + 10) * scale))
        tw = max(10, int(round((well[2] - well[0] - 14 - 28) * scale)))
        th = max(10, int(round((well[3] - well[1] - 20) * scale)))
        cv.coords(self._popup_text_win, tx, ty)
        cv.itemconfigure(self._popup_text_win, width=tw, height=th)

    def _popup_on_yscroll(self, first: str, last: str) -> None:
        try:
            self._popup_yview = (float(first), float(last))
        except (TypeError, ValueError):
            return
        self._update_popup_scrollbar()

    def _update_popup_scrollbar(self) -> None:
        if not self._popup_open() or self._popup_canvas is None or not self._popup_scroll_items_created:
            return
        W, H = self._popup_wlog, self._popup_hlog
        scale = self._scale
        well_x0, well_y0, well_x1, well_y1 = self._popup_well
        first, last = self._popup_yview
        visible = max(0.0, min(1.0, last - first))
        track_x = well_x1 - 17.0
        ty0, ty1 = well_y0 + 14.0, well_y1 - 14.0
        tlen = max(1.0, ty1 - ty0)
        thumb_len = max(24.0, min(tlen, tlen * visible))
        if visible >= 0.999:
            pos = 0.0
        else:
            pos = max(0.0, min(1.0, first / max(1e-9, 1.0 - visible)))
        th0 = ty0 + pos * (tlen - thumb_len)
        th1 = th0 + thumb_len
        self._popup_scroll_rect = (track_x, ty0, ty1, th0, th1)
        cv = self._popup_canvas
        cv.coords("scroll_track", round(track_x * scale), round(ty0 * scale), round(track_x * scale), round(ty1 * scale))
        cv.coords("scroll_thumb", round(track_x * scale), round(th0 * scale), round(track_x * scale), round(th1 * scale))
        try:
            cv.itemconfigure("scroll_thumb", state="hidden" if visible >= 0.999 else "normal")
        except tk.TclError:
            pass

    def _refresh_popup_if_open(self, force: bool = False) -> None:
        if not self._popup_open() or self._popup_text is None:
            return
        snap = self._snapshot
        all_logs = list(snap.get("logs") or []) if snap else []
        showing = all_logs[-self._popup_display_lines():] if all_logs else []
        content_sig = (tuple(showing), total if (total := len(all_logs)) is not None else 0, self._vstatus if snap else "offline")
        bg_sig = (round(self._popup_wlog, 2), round(self._popup_hlog, 2), len(showing), len(all_logs), self._vstatus, self._popup_feedback_text)
        if force or content_sig != self._popup_content_sig:
            self._popup_content_sig = content_sig
            self._popup_set_logs(showing)
        if force or bg_sig != self._popup_bg_sig:
            self._popup_bg_sig = bg_sig
            self._render_popup_bg()
        self._refresh_popup_after_text()

    def _popup_set_logs(self, showing: list[str]) -> None:
        text = self._popup_text
        if text is None:
            return
        follow = self._popup_follow_tail
        try:
            old_top = float(text.yview()[0])
        except Exception:
            old_top = 1.0
        text.configure(state="normal")
        text.delete("1.0", "end")
        if showing:
            text.insert("1.0", "\n".join(showing), ("log",))
        else:
            if self._snapshot is None:
                msg = "还没有日志。\n\n等待 progress.json 更新，或运行 demo_progress.py 查看模拟进度。"
            else:
                label = STATUS_LABELS.get(self._vstatus, self._vstatus)
                msg = f"暂无日志。\n当前状态：{label}。数据源 logs 为空时，这里会保持等待。"
            text.insert("1.0", msg, ("placeholder",))
        text.configure(state="disabled")
        try:
            if follow:
                text.yview_moveto(1.0)
            else:
                text.yview_moveto(old_top)
            first, last = text.yview()
            self._popup_yview = (float(first), float(last))
        except Exception:
            pass
        self._update_popup_scrollbar()

    def _popup_activate(self) -> None:
        if not self._popup_open():
            return
        if self._popup_activated:
            return
        self._popup_activated = True
        phwnd = self._popup_hwnd
        if IS_WINDOWS and phwnd:
            try:
                set_exstyle(phwnd, add=0, remove=WS_EX_NOACTIVATE, frame_changed=False)
                _user32.SetWindowPos(phwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
                _user32.SetForegroundWindow(phwnd)
            except Exception:
                pass
        try:
            self._popup.lift()
            self._popup.focus_force()
            self._popup_text.focus_set()
        except Exception:
            pass

    def _popup_body_click(self, event: tk.Event) -> None:
        self._popup_activate()

    def _popup_escape(self, event: tk.Event | None = None) -> str:
        self._close_popup()
        return "break"

    def _popup_hit(self, x_px: float, y_px: float) -> str | None:
        if not self._popup_open():
            return None
        s = self._scale
        lx, ly = x_px / s, y_px / s
        W, H = self._popup_wlog, self._popup_hlog
        cr = getattr(self, "_popup_copy_rect", (W - 184.0, 23.0, W - 92.0, 51.0))
        cl = getattr(self, "_popup_close_rect", (W - 84.0, 23.0, W - 28.0, 51.0))
        if cr[0] <= lx <= cr[2] and cr[1] <= ly <= cr[3]:
            return "copy"
        if cl[0] <= lx <= cl[2] and cl[1] <= ly <= cl[3]:
            return "close"
        if lx >= W - 40 and ly >= H - 40:
            return "resize"
        if lx >= W - 19 and ly > 62:
            return "resize_w"
        rect = self._popup_scroll_rect
        if rect is not None and abs(lx - rect[0]) <= 9.0 and rect[1] - 6 <= ly <= rect[2] + 6:
            if rect[3] - 4 <= ly <= rect[4] + 4:
                return "thumb"
            return "track"
        if ly < 68 and 18 < lx < W - 190:
            return "drag_zone"
        return None

    def _popup_cursor_for(self, key: str | None) -> str:
        return {
            "copy": "hand2", "close": "hand2", "resize": "size_nw_se", "resize_w": "size_we",
            "drag_zone": "fleur", "thumb": "", "track": "",
        }.get(key or "", "")

    def _popup_hover_motion(self, event: tk.Event) -> None:
        if self._popup_drag is not None:
            return
        key = self._popup_hit(event.x, event.y)
        self._safe_cursor(self._popup_canvas, self._popup_cursor_for(key))
        if key != self._popup_hover:
            old = self._popup_hover
            self._popup_hover = key
            if old in ("copy", "close", "resize") or key in ("copy", "close", "resize"):
                self._render_popup_bg()

    def _popup_leave(self, event: tk.Event) -> None:
        if self._popup_drag is not None:
            return
        if self._popup_hover is not None:
            old = self._popup_hover
            self._popup_hover = None
            if old in ("copy", "close", "resize"):
                self._render_popup_bg()

    def _popup_press(self, event: tk.Event) -> None:
        if not self._popup_open():
            return
        key = self._popup_hit(event.x, event.y)
        self._popup_drag = None
        if key == "copy":
            self._popup_copy()
        elif key == "close":
            self._close_popup()
        elif key == "thumb" and self._popup_scroll_rect:
            s = self._scale
            py = event.y_root / s - self._popup_y / s
            self._popup_drag = ("thumb", py - self._popup_scroll_rect[3])
        elif key == "track" and self._popup_scroll_rect:
            s = self._scale
            py = event.y_root / s - self._popup_y / s
            if self._popup_text is not None:
                if py < self._popup_scroll_rect[3]:
                    self._popup_text.yview_scroll(-1, "pages")
                elif py > self._popup_scroll_rect[4]:
                    self._popup_text.yview_scroll(1, "pages")
                self._popup_note_user_scroll()
        elif key == "resize":
            self._popup_drag = ("resize", int(event.x_root), int(event.y_root), self._popup_wlog, self._popup_hlog)
        elif key == "resize_w":
            self._popup_drag = ("resize_w", int(event.x_root), int(event.y_root), self._popup_wlog, self._popup_hlog)
        elif key == "drag_zone":
            self._popup_drag = ("move", int(event.x_root) - self._popup_x, int(event.y_root) - self._popup_y)

    def _popup_drag_motion(self, event: tk.Event) -> None:
        if not self._popup_open() or self._popup_drag is None:
            return
        mode = self._popup_drag[0]
        s = self._scale
        if mode == "move":
            nx = int(event.x_root) - self._popup_drag[1]
            ny = int(event.y_root) - self._popup_drag[2]
            self._popup_x, self._popup_y = nx, ny
            try:
                self._popup.geometry(f"+{nx}+{ny}")
            except tk.TclError:
                pass
        elif mode in ("resize", "resize_w"):
            _, sx, sy, sw, sh = self._popup_drag
            new_w = max(430.0, min(1100.0, sw + (event.x_root - sx) / s))
            new_h = max(290.0, min(640.0, sh + ((event.y_root - sy) / s if mode == "resize" else 0.0)))
            if abs(new_w - self._popup_wlog) > 0.5 or abs(new_h - self._popup_hlog) > 0.5:
                self._popup_wlog, self._popup_hlog = round(new_w), round(new_h)
                wp, hp = int(round(self._popup_wlog * s)), int(round(self._popup_hlog * s))
                wa = monitor_work_area_at(self._popup_x + 40, self._popup_y + 30)
                self._popup_x, self._popup_y, _ = clamp_into_work_area(self._popup_x, self._popup_y, wp, hp, wa)
                self._popup.geometry(f"{wp}x{hp}+{self._popup_x}+{self._popup_y}")
                self._popup.update_idletasks()
                self._popup_resize_schedule()
        elif mode == "thumb" and self._popup_scroll_rect and self._popup_text is not None:
            _, ty0, ty1, th0, th1 = self._popup_scroll_rect
            grab = self._popup_drag[1]
            py = event.y_root / s - self._popup_y / s
            track_len = max(1.0, ty1 - ty0)
            thumb_len = max(1.0, th1 - th0)
            travel = max(1e-6, track_len - thumb_len)
            pos = max(0.0, min(1.0, (py - grab - ty0) / travel))
            first, last = self._popup_yview
            visible = max(0.0, min(1.0, last - first))
            self._popup_text.yview_moveto(pos * max(0.0, 1.0 - visible))
            self._popup_note_user_scroll()

    def _popup_resize_draw(self, *, quick: bool = False) -> None:
        """Repaint the popup surface at its current logical size."""
        started = time.perf_counter()
        self._popup_resize_last = time.monotonic()
        self._popup_bg_sig = None
        self._render_popup_bg(quick=quick)
        self._apply_popup_layout()
        self._refresh_popup_after_text()
        if getattr(self.args, "debug", False):
            elapsed = (time.perf_counter() - started) * 1000.0
            print(
                f"[AgentHUD] popup repaint {self._popup_wlog}x{self._popup_hlog} "
                f"{'quick' if quick else 'full'} {elapsed:.0f}ms",
                flush=True,
            )

    def _popup_resize_schedule(self) -> None:
        """Throttle expensive surface repaints during a resize drag.

        A full 2x-supersampled repaint costs tens of milliseconds; doing one per
        mouse-move piles up Tk events and makes the window lag behind the cursor.
        Paint at most ~12 fps while dragging and always finish with a trailing
        paint so the final size is exact even if motion stopped mid-interval.
        """
        # Never paint inside the Motion handler itself. A repaint costs longer
        # than one mouse event, so painting per event builds a backlog that
        # outlives the drag by seconds. Keep at most ONE queued timer; it always
        # paints whatever the latest size is when it gets to run.
        if self._popup_resize_job is None:
            self._popup_resize_job = self.root.after(45, self._popup_resize_settle)

    def _popup_resize_settle(self) -> None:
        self._popup_resize_job = None
        if not self._popup_open():
            return
        if self._popup_drag and self._popup_drag[0] in ("resize", "resize_w"):
            self._popup_resize_draw(quick=True)

    def _popup_release(self, event: tk.Event) -> None:
        if self._popup_drag is None:
            return
        mode = self._popup_drag[0]
        self._popup_drag = None
        if mode in ("resize", "resize_w"):
            if self._popup_resize_job is not None:
                try:
                    self.root.after_cancel(self._popup_resize_job)
                except tk.TclError:
                    pass
                self._popup_resize_job = None
            # Final, full-quality paint is queued just after release so pending
            # geometry events are handled first and the last paint is exact.
            self._popup_resize_job = self.root.after(30, self._popup_resize_final)
            pcfg = self.cfg.setdefault("popup", {})
            pcfg["width"] = int(round(self._popup_wlog))
            pcfg["height"] = int(round(self._popup_hlog))
            self._save_config(("popup",))
        key = self._popup_hit(event.x, event.y)
        self._popup_hover = key
        self._safe_cursor(self._popup_canvas, self._popup_cursor_for(key))

    def _popup_resize_final(self) -> None:
        self._popup_resize_job = None
        if self._popup_open():
            self._popup_resize_draw(quick=False)

    def _popup_note_user_scroll(self) -> None:
        if self._popup_text is None:
            return
        try:
            first, last = self._popup_text.yview()
            self._popup_yview = (float(first), float(last))
            self._popup_follow_tail = float(last) >= 0.999
        except Exception:
            pass
        self._update_popup_scrollbar()

    def _popup_wheel(self, event: tk.Event) -> str:
        if not self._popup_open() or self._popup_text is None:
            return "break"
        delta = getattr(event, "delta", 0)
        if delta == 0:
            return "break"
        steps = int(-delta / 120 * 3) if abs(delta) >= 120 else (-3 if delta > 0 else 3)
        if steps == 0:
            steps = -3 if delta > 0 else 3
        self._popup_text.yview_scroll(steps, "units")
        self._popup_note_user_scroll()
        return "break"

    def _popup_copy(self) -> None:
        if not self._popup_open():
            return
        snap = self._snapshot
        showing = list(snap.get("logs") or [])[-self._popup_display_lines():] if snap else []
        now = time.monotonic()
        if showing:
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append("\n".join(showing))
                self.root.update_idletasks()
                self._popup_feedback_text = f"已复制 {len(showing)} 行"
            except tk.TclError:
                self._popup_feedback_text = "复制失败"
            self._popup_copy_until = now + 1.8
        else:
            self._popup_feedback_text = "暂无日志可复制"
            self._popup_copy_until = now + 1.6
        self._popup_bg_sig = None
        self._render_popup_bg()
        if self._popup_feedback_job:
            try:
                self.root.after_cancel(self._popup_feedback_job)
            except tk.TclError:
                pass
        self._popup_feedback_job = self.root.after(1900, self._popup_feedback_expire)

    def _popup_feedback_expire(self) -> None:
        self._popup_feedback_job = None
        if not self._popup_open():
            return
        self._popup_feedback_text = ""
        self._popup_bg_sig = None
        self._render_popup_bg()

    # ── 右键菜单 / 配置 ──
    def _build_menu(self) -> None:
        self._summary_var = tk.StringVar(master=self.root, value=self._summary_mode)
        self._opacity_var = tk.IntVar(master=self.root, value=int(round(self._opacity * 100)))
        self._loglines_var = tk.IntVar(master=self.root, value=int(self._log_lines))
        m_bg, m_fg, m_active, m_disabled = "#1a2030", "#e8eefb", "#33415f", "#6c7a94"
        menu_font = (FONT_REGULAR, 10)

        def new_menu(**kw: Any) -> tk.Menu:
            return tk.Menu(
                self.root, tearoff=0, bg=m_bg, fg=m_fg, activebackground=m_active,
                activeforeground="#ffffff", disabledforeground=m_disabled,
                bd=0, relief="flat", font=menu_font, **kw,
            )

        menu = new_menu()
        menu.add_command(label="设置…（外观 · 个性化流光 · 安静行为）", command=self._open_settings_dialog)
        other_mode = "detailed" if self._is_simple() else "simple"
        menu.add_command(
            label="切换到详细版" if other_mode == "detailed" else "切换到简略版（鲸鱼圆章）",
            command=lambda: self._set_mode("detailed" if self._is_simple() else "simple"),
        )
        menu.add_command(
            label=("✓ " if self._show_tasks else "") + "在详细版顶部显示任务目录",
            command=self._toggle_show_tasks,
        )
        menu.add_separator()
        summary_menu = new_menu()
        summary_menu.add_radiobutton(label="local · 本地规则（默认，不联网）", variable=self._summary_var, value="local", command=self._on_mode_select)
        summary_menu.add_radiobutton(label="flash · DeepSeek Flash（联网，可选）", variable=self._summary_var, value="flash", command=self._on_mode_select)
        summary_menu.add_separator()
        summary_menu.add_command(label="Flash 摘要设置（API Key / 模型 / 间隔）…", command=self._open_flash_dialog)
        menu.add_cascade(label="摘要模式", menu=summary_menu)

        opacity_menu = new_menu()
        for pct in (100, 95, 90, 85, 80, 75, 65):
            label = f"{pct}%" + ("（不透明）" if pct == 100 else "")
            opacity_menu.add_radiobutton(label=label, variable=self._opacity_var, value=pct, command=self._on_opacity_select)
        menu.add_cascade(label="透明度", menu=opacity_menu)

        lines_menu = new_menu()
        for n in (50, 100, 200, 400, 600, 1000):
            label = f"{n} 行" + ("（默认）" if n == 200 else "")
            lines_menu.add_radiobutton(label=label, variable=self._loglines_var, value=n, command=self._on_log_lines_select)
        menu.add_cascade(label="日志行数", menu=lines_menu)

        menu.add_separator()
        menu.add_command(label="打开日志浮层", command=self._open_logs)
        menu.add_command(label="Flash 摘要设置…", command=self._open_flash_dialog)
        snap_menu = new_menu()
        for key, label in (("top-left", "左上角"), ("top-right", "右上角"), ("bottom-left", "左下角"), ("bottom-right", "右下角")):
            snap_menu.add_command(label=label, command=lambda k=key: self._snap_to_corner(k))
        menu.add_cascade(label="吸附到角落", menu=snap_menu)
        menu.add_separator()
        menu.add_command(label="退出 Agent HUD", command=self.shutdown)
        self._menu = menu

    def _save_config(self, keys: tuple[str, ...] | None = None) -> bool:
        """Merge HUD-owned fields into the freshest on-disk config.

        The sidebar console may have changed theme/opacity since this process last
        polled; reloading before writing avoids clobbering those edits.
        """
        if keys is None:
            keys = ("window", "popup", "opacity", "log_lines", "summary_mode", "flash", "appearance", "quiet", "shake", "theme")
        disk = load_config(self.config_path)
        for key in keys:
            if key in self.cfg:
                disk[key] = copy.deepcopy(self.cfg[key])
        return save_config(self.config_path, disk)

    def _save_window_position(self) -> None:
        win = self.cfg.setdefault("window", {})
        win["x"] = int(self.x)
        win["y"] = int(self.y)
        win["collapsed"] = bool(self._collapsed) and not self._is_simple()
        self._save_config(("window",))

    def _snap_to_corner(self, corner: str) -> None:
        left, top, right, bottom = monitor_work_area_at(self.x + self.width // 2, self.y + self.height // 2)
        margin = max(8, int(round(14 * self._scale)))
        x = left + margin if corner.endswith("left") else right - self.width - margin
        y = top + margin if corner.startswith("top") else bottom - self.height - margin
        self.x, self.y, _ = clamp_into_work_area(int(x), int(y), self.width, self.height, (left, top, right, bottom))
        self._move_window(self.x, self.y)
        self._save_window_position()

    def _open_menu_at_button(self) -> None:
        self._hide_tip()
        self._update_tooltip_hover(None)
        x = self.x + int(round(600 * self._scale))
        y = self.y + int(round(62 * self._scale))
        self._post_menu(self._menu, x, y)

    def _apply_opacity(self) -> None:
        target = float(self._opacity)
        q = self.cfg.get("quiet") or {}
        if getattr(self, "_quiet_docked", False):
            target = max(0.45, min(1.0, float(q.get("fade_opacity", 0.20))))
        elif getattr(self, "_quiet_dim", False):
            target = max(0.06, min(1.0, float(q.get("fade_opacity", 0.20))))
        self._effective_opacity = target
        if self._layered is not None:
            self._present_base()
        else:
            try:
                self.root.wm_attributes("-alpha", float(self._effective_opacity))
            except tk.TclError:
                pass

    def _on_opacity_select(self) -> None:
        value = max(50, min(100, int(self._opacity_var.get())))
        self._opacity = round(value / 100.0, 2)
        self.cfg["opacity"] = self._opacity
        self._save_config(("opacity",))
        self._apply_opacity()
        self._update_quiet(time.time())

    def _on_log_lines_select(self) -> None:
        value = max(20, min(5000, int(self._loglines_var.get())))
        self._log_lines = value
        self.cfg["log_lines"] = value
        self._save_config(("log_lines",))
        self._cancel_flash_job()
        self._flash.reset_attempt()
        self._flash.clear_result()
        self._flash_logs_key = ""
        self._snapshot = None
        self._poll()
        if self._popup_open():
            self._refresh_popup_if_open(force=True)

    def _on_mode_select(self) -> None:
        value = str(self._summary_var.get())
        if value not in ("local", "flash"):
            value = "local"
        if value == self._summary_mode:
            return
        self._summary_mode = value
        self.cfg["summary_mode"] = value
        self._save_config(("summary_mode",))
        self._cancel_flash_job()
        self._flash.reset_attempt()
        self._flash.clear_result()
        if self._snapshot is not None:
            self._flash_logs_key = FlashSummarizer.fingerprint(self._snapshot.get("logs") or [])
        now = time.time()
        self._refresh_view_state(now)
        self._maybe_flash(now, state_changed=True)
        self._refresh_view_state(now)
        self._render_base()

    # ── Flash 设置对话框 ──
    def _update_quiet(self, now: float) -> None:
        """Only show at full strength while a task is active; dim or dock small when idle."""
        q = self.cfg.get("quiet") or {}
        mode = q.get("mode", "fade")
        active = (
            getattr(self, "_vstatus", "offline") in ("running", "thinking", "waiting_background", "error")
            or getattr(self, "_alert", None) is not None
        )
        if mode == "off" or active:
            self._quiet_since = None
            want_dim = False
            want_dock = False
        else:
            if getattr(self, "_quiet_since", None) is None:
                self._quiet_since = now
            # Stay fully visible during the whole linger period after a task
            # ends; only after it elapses dim or dock (one quick switch, no animation).
            quiet = (now - self._quiet_since) >= float(q.get("delay_sec", 8.0))
            want_dim = bool(quiet and mode == "fade")
            want_dock = bool(quiet and mode == "hide")
        was_dim = bool(getattr(self, "_quiet_dim", False))
        was_docked = bool(getattr(self, "_quiet_docked", False))
        self._quiet_hidden = False
        if want_dock:
            self._quiet_dim = False
            if not was_docked:
                self._enter_quiet_dock()
            elif was_dim:
                self._apply_opacity()
            return
        if was_docked:
            # Task resumed (or quiet mode changed): restore the pre-dock layout first.
            self._quiet_docked = False
            self._quiet_dim = want_dim
            self._restore_from_quiet_dock()
            self._apply_opacity()
            return
        if bool(want_dim) != was_dim:
            self._quiet_dim = bool(want_dim)
            self._apply_opacity()

    def _enter_quiet_dock(self) -> None:
        """Hidden mode: collapse to a small clickable whale at the same corner."""
        if getattr(self, "_quiet_docked", False):
            return
        self._quiet_docked = True
        self._quiet_restore_collapsed = bool(getattr(self, "_collapsed", False))
        if self._popup_open():
            self._close_popup()
        self._hide_tip()
        self._hover = None
        self._base_image = None
        if not self._collapsed:
            self._collapsed = True
            self._compute_layout()
            self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
            self._resize_for_state()
        self._render_base()
        self._apply_opacity()

    def _restore_from_quiet_dock(self) -> None:
        restore_collapsed = bool(getattr(self, "_quiet_restore_collapsed", False))
        self._quiet_restore_collapsed = False
        self._hover = None
        self._base_image = None
        self._collapsed = restore_collapsed
        self._resize_for_state()
        self.x, self.y, _ = clamp_into_work_area(self.x, self.y, self.width, self.height)
        self._move_window(self.x, self.y)
        self._render_base()
        self._enforce_topmost()

    def _wake_from_quiet(self) -> None:
        """Single click while dimmed/docked: return to full strength right away."""
        self._qlog("wake_from_quiet: begin")
        # Clicking means "I want to see it": keep the woken HUD at full strength
        # for a grace period before quiet mode is allowed to take it again.
        self._quiet_since = time.time() + 12.0
        self._quiet_dim = False
        if getattr(self, "_quiet_docked", False):
            self._quiet_docked = False
            self._restore_from_quiet_dock()
        self._effective_opacity = self._opacity
        self._apply_opacity()
        self._enforce_topmost()
        self._qlog(f"wake_from_quiet: done collapsed={self._collapsed} size={self.width}x{self.height}")

    def _qlog(self, message: str) -> None:
        """Opt-in diagnostics for quiet-mode/click regression tests only."""
        if os.environ.get("AGENT_HUD_QUIET_DEBUG") != "1":
            return
        try:
            with open(self.config_path.parent / "quiet_debug.log", "a", encoding="utf-8") as fh:
                fh.write(f"{time.strftime('%H:%M:%S')} pid={os.getpid()} {message}\n")
        except OSError:
            pass

    def _open_settings_dialog(self) -> None:
        existing = getattr(self, "_settings_dialog", None)
        if existing is not None:
            try:
                existing.deiconify()
                existing.lift()
                existing.focus_force()
                return
            except tk.TclError:
                self._settings_dialog = None
        self._hide_tip()
        self._update_tooltip_hover(None)
        theme0 = normalize_theme(self.cfg.get("theme"))
        run0 = theme0["running"]
        q0 = self.cfg.get("quiet") or {}
        bg, card, fg, muted, accent = "#121620", "#1A2030", "#E8EDF7", "#8F9BB3", "#E8A33D"
        dlg = tk.Toplevel(self.root)
        self._settings_dialog = dlg
        dlg.withdraw()
        dlg.title("Agent HUD 设置")
        dlg.configure(bg=bg)
        dlg.resizable(False, False)
        try:
            dlg.transient(self.root)
            dlg.attributes("-topmost", True)
        except tk.TclError:
            pass
        wrap = tk.Frame(dlg, bg=bg, padx=24, pady=16)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="Agent HUD 设置", bg=bg, fg=fg, font=("Microsoft YaHei UI", 14, "bold"), anchor="w").pack(fill="x")
        tk.Label(wrap, text="外观模式、个性化流光和安静行为都收在这里；保存后悬浮窗立即热更新。", bg=bg, fg=muted,
                 font=("Microsoft YaHei UI", 9), anchor="w").pack(fill="x", pady=(3, 8))

        def section(text: str, hint: str) -> tk.Frame:
            tk.Label(wrap, text=text, bg=bg, fg=accent, font=("Microsoft YaHei UI", 10, "bold"), anchor="w").pack(fill="x", pady=(8, 0))
            tk.Label(wrap, text=hint, bg=bg, fg=muted, font=("Microsoft YaHei UI", 8), anchor="w").pack(fill="x", pady=(0, 4))
            box = tk.Frame(wrap, bg=card, padx=14, pady=9)
            box.pack(fill="x")
            return box

        mode_var = tk.StringVar(value=self._appearance_mode)
        head_var = tk.StringVar(value=str(run0["head"]))
        tail_var = tk.StringVar(value=str(run0["tail"]))
        speed_var = tk.DoubleVar(value=max(0.3, min(3.0, 4.6 / max(0.8, float(run0["period"])))))
        trail_var = tk.DoubleVar(value=float(run0["trail"]) * 100.0)
        fps_var = tk.DoubleVar(value=float(run0["fps"]))
        width_var = tk.DoubleVar(value=float(run0["width"]))
        alpha_var = tk.DoubleVar(value=float(run0["alpha"]) * 100.0)
        qmode_var = tk.StringVar(value=str(q0.get("mode", "hide")))
        qdelay_var = tk.DoubleVar(value=float(q0.get("delay_sec", 8.0)))
        fade_var = tk.DoubleVar(value=float(q0.get("fade_opacity", 0.20)) * 100.0)
        opacity_var = tk.DoubleVar(value=float(self.cfg.get("opacity", 1.0)) * 100.0)

        # 01 appearance mode
        b1 = section("01  外观模式", "决定悬浮窗出现时的结构；随时可切换。")
        for value, title, desc in (
            ("detailed", "详细版", "双胶囊：步数 / 耗时 / Token / 缓存 / 费用 / 后台 / 错误 + 顶部可折叠任务目录"),
            ("simple", "简略版（推荐默认）", "鲸鱼圆章 + 当前步骤小框；空闲只留圆章，点击唤回；没有统计、日志、设置按钮"),
        ):
            row = tk.Frame(b1, bg=card)
            row.pack(fill="x", pady=2)
            tk.Radiobutton(row, text=title, variable=mode_var, value=value, bg=card, fg=fg, selectcolor="#2B3750",
                           activebackground=card, activeforeground=fg, highlightthickness=0,
                           font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w")
            tk.Label(row, text=desc, bg=card, fg=muted, font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=(22, 0))

        # 02 personalized flow
        b2 = section("02  个性化 · 流光", "配色、速度、拖尾全部回到这里；拖动滑杆可看数值变化，保存后立即生效。")
        PRESETS = {
            "amber": ("琥珀金", {"head": "#FFF0C4", "tail": "#E8A33D", "fps": 15, "period": 4.6, "trail": 0.62, "width": 3.0, "alpha": 0.95}),
            "frost": ("冰川蓝", {"head": "#D8F4FF", "tail": "#58B8FF", "fps": 15, "period": 2.6, "trail": 0.32, "width": 2.8, "alpha": 0.95}),
            "violet": ("星云紫", {"head": "#F4C9FF", "tail": "#9D74FF", "fps": 15, "period": 2.2, "trail": 0.32, "width": 2.8, "alpha": 0.95}),
            "mint": ("薄荷青", {"head": "#C9FFE9", "tail": "#4FE0B0", "fps": 15, "period": 2.8, "trail": 0.32, "width": 2.8, "alpha": 0.95}),
        }
        preset_row = tk.Frame(b2, bg=card)
        preset_row.pack(fill="x", pady=(0, 6))
        tk.Label(preset_row, text="配色预设", bg=card, fg=muted, font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(0, 10))
        swatch_labels: list[tk.Label] = []

        def refresh_swatches() -> None:
            for lab, var in swatch_labels:
                try:
                    color = normalize_hex_color(var.get())
                    if color is None:
                        raise ValueError("invalid color")
                    lab.configure(bg=color)
                except Exception:
                    pass
            both_ok = all(normalize_hex_color(v.get()) is not None for _, v in swatch_labels)
            color_msg.configure(
                text="点色块打开调色板，或直接输入 #RRGGBB 后保存" if both_ok
                else "颜色格式：6 位十六进制，例如 #FF8800（可直接点色块选色）",
                fg=muted if both_ok else "#FFB86B",
            )

        def choose_color(var: tk.StringVar) -> None:
            current = normalize_hex_color(var.get()) or "#FFFFFF"
            try:
                _rgb, picked = colorchooser.askcolor(color=current, parent=dlg, title="选择流光颜色")
            except tk.TclError:
                picked = None
            if picked:
                var.set(str(picked).upper())
                refresh_swatches()

        def apply_preset(key: str) -> None:
            spec = PRESETS[key][1]
            head_var.set(spec["head"])
            tail_var.set(spec["tail"])
            speed_var.set(max(0.3, min(3.0, 4.6 / spec["period"])))
            trail_var.set(spec["trail"] * 100.0)
            fps_var.set(spec["fps"])
            width_var.set(spec["width"])
            alpha_var.set(spec["alpha"] * 100.0)
            refresh_swatches()

        for key, (label, _spec) in PRESETS.items():
            tk.Button(preset_row, text=label, command=lambda k=key: apply_preset(k), bg="#26314A", fg=fg,
                      activebackground="#34435F", activeforeground=fg, relief="flat", padx=10, pady=3,
                      font=("Microsoft YaHei UI", 9), cursor="hand2").pack(side="left", padx=(0, 6))

        color_row = tk.Frame(b2, bg=card)
        color_row.pack(fill="x", pady=(0, 4))
        for label, var in (("头部亮色", head_var), ("尾部拖色", tail_var)):
            cell = tk.Frame(color_row, bg=card)
            cell.pack(side="left", fill="x", expand=True, padx=(0, 10))
            tk.Label(cell, text=label, bg=card, fg=muted, font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(0, 6))
            sw = tk.Label(cell, text="", width=4, bg="#FFFFFF", relief="flat", cursor="hand2",
                          font=("Microsoft YaHei UI", 11))
            sw.pack(side="left", padx=(0, 6))
            sw.bind("<Button-1>", lambda _e, v=var: choose_color(v))
            swatch_labels.append((sw, var))
            ent = tk.Entry(cell, textvariable=var, width=10, bg="#162136", fg=fg, insertbackground=fg, relief="flat",
                           highlightthickness=1, highlightbackground="#33405A", highlightcolor=accent,
                           font=("Consolas", 11), takefocus=True)
            ent.pack(side="left", fill="x", expand=True, ipady=4)
            ent.bind("<Return>", lambda _e, v=var: v.set(normalize_hex_color(v.get()) or v.get()))
            ent.bind("<FocusOut>", lambda _e, v=var: v.set(normalize_hex_color(v.get()) or v.get()))
            ent.bind("<Button-1>", lambda e: e.widget.focus_set())
            var.trace_add("write", lambda *_: refresh_swatches())
        color_msg = tk.Label(b2, text="", bg=card, fg=muted, font=("Microsoft YaHei UI", 8), anchor="w")
        color_msg.pack(fill="x", pady=(0, 3))

        def scale_row(parent: tk.Frame, label: str, var: tk.DoubleVar, lo: float, hi: float, fmt: Any,
                      unit: str = "", suffix: Any = None, resolution: float = 0.01,
                      thumb_length: int = 46, trough_width: int = 20) -> None:
            row = tk.Frame(parent, bg=card)
            row.pack(fill="x", pady=1)
            top = tk.Frame(row, bg=card)
            top.pack(fill="x")
            tk.Label(top, text=label, bg=card, fg=fg, font=("Microsoft YaHei UI", 9), anchor="w").pack(side="left")
            val_lbl = tk.Label(top, text="", bg=card, fg=accent, font=("Microsoft YaHei UI", 9, "bold"), anchor="e")
            val_lbl.pack(side="right")

            def shown() -> str:
                try:
                    v = float(var.get())
                except Exception:
                    return ""
                base = fmt(v) + unit if callable(fmt) else fmt.format(v) + unit
                return base + (suffix(v) if suffix else "")

            def on_change(*_args: Any) -> None:
                val_lbl.configure(text=shown())

            sc = tk.Scale(row, from_=lo, to=hi, orient="horizontal", variable=var, showvalue=False,
                          resolution=resolution, bg=accent, fg=fg, troughcolor="#33405A", highlightthickness=0, bd=0,
                          activebackground="#FFD27A", sliderrelief="flat", sliderlength=thumb_length, width=trough_width,
                          command=lambda _v: on_change())
            sc.pack(fill="x", pady=(1, 0))
            var.trace_add("write", on_change)
            on_change()

        scale_row(b2, "流动速度 · 滑动变阻器", speed_var, 0.30, 3.0, lambda v: f"{v:.2f}×",
                  suffix=lambda v: f"  ·  一圈 {4.6 / max(0.3, v):.1f} s", resolution=0.01,
                  thumb_length=58, trough_width=26)
        tk.Label(b2, text="往右拖 = 流光更快（0.30×–3.0×）；往左更慢更稳。", bg=card, fg=muted, font=("Microsoft YaHei UI", 8), anchor="w").pack(fill="x")
        scale_row(b2, "拖尾长度 · 拽尾", trail_var, 6.0, 85.0, "{:.0f}", " %", resolution=1.0)
        scale_row(b2, "动画帧率", fps_var, 8.0, 24.0, "{:.0f}", " fps", resolution=1.0)
        scale_row(b2, "线条粗细", width_var, 1.4, 5.0, "{:.1f}", " px", resolution=0.1)
        scale_row(b2, "线条亮度", alpha_var, 30.0, 100.0, "{:.0f}", " %", resolution=1.0)

        # 03 quiet behaviour
        b3 = section("03  安静行为", "任务结束后先全亮停留一段时间，再一次性淡化或收起（不是渐变）。")
        qrow = tk.Frame(b3, bg=card)
        qrow.pack(fill="x", pady=(0, 2))
        tk.Label(qrow, text="安静时", bg=card, fg=fg, font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(0, 12))
        for value, label in (("fade", "淡化"), ("hide", "隐藏（收成小鲸鱼）"), ("off", "始终显示")):
            tk.Radiobutton(qrow, text=label, variable=qmode_var, value=value, bg=card, fg=fg, selectcolor="#2B3750",
                           activebackground=card, activeforeground=fg, highlightthickness=0,
                           font=("Microsoft YaHei UI", 9)).pack(side="left", padx=(0, 12))
        scale_row(b3, "任务结束后停留", qdelay_var, 0.0, 30.0, "{:.1f}", " 秒", resolution=0.5)
        scale_row(b3, "淡化程度", fade_var, 6.0, 75.0, "{:.0f}", " %", resolution=1.0)
        scale_row(b3, "整体不透明度", opacity_var, 50.0, 100.0, "{:.0f}", " %", resolution=1.0)
        shk_row = tk.Frame(b3, bg=card)
        shk_row.pack(fill="x", pady=(6, 0))
        tk.Label(shk_row, text="鼠标晃动隐藏", bg=card, fg=fg, font=("Microsoft YaHei UI", 9)).pack(side="left")
        tk.Label(shk_row, text="在胶囊附近快速晃两下 → 挪开才恢复", bg=card, fg=muted,
                 font=("Microsoft YaHei UI", 8)).pack(side="left", padx=(10, 0))
        tk.Button(shk_row, text="调整晃动幅度…", command=self._open_shake_dialog, bg="#26314A", fg=fg,
                  activebackground="#34435F", activeforeground=fg, relief="flat", padx=10, pady=3,
                  font=("Microsoft YaHei UI", 9), cursor="hand2").pack(side="right")

        btn_row = tk.Frame(wrap, bg=bg)
        btn_row.pack(fill="x", pady=(12, 0))

        def close_dialog() -> None:
            self._settings_dialog = None
            try:
                dlg.destroy()
            except tk.TclError:
                pass

        def restore_defaults() -> None:
            mode_var.set("simple")
            apply_preset("amber")
            # amber preset in the defaults keeps the original 4.6 s / 62 % / 3.0 px values
            speed_var.set(1.0)
            qmode_var.set("hide")
            qdelay_var.set(8.0)
            fade_var.set(20.0)
            opacity_var.set(100.0)

        def save_settings() -> None:
            theme = normalize_theme(self.cfg.get("theme"))
            run = theme["running"]
            head_color = normalize_hex_color(head_var.get())
            tail_color = normalize_hex_color(tail_var.get())
            if head_color is None or tail_color is None:
                color_msg.configure(text="颜色格式不对：请输入 #RRGGBB（例如 #FF8800）后再保存", fg="#FF6B7A")
                return
            run["head"] = head_color
            run["tail"] = tail_color
            theme["preset"] = "custom"
            speed = max(0.30, min(3.0, float(speed_var.get())))
            run["period"] = round(4.6 / speed, 3)
            run["trail"] = round(max(0.06, min(0.85, float(trail_var.get()) / 100.0)), 3)
            run["fps"] = int(round(max(8.0, min(24.0, float(fps_var.get())))))
            run["width"] = round(max(1.4, min(5.0, float(width_var.get()))), 2)
            run["alpha"] = round(max(0.30, min(1.0, float(alpha_var.get()) / 100.0)), 2)
            theme = normalize_theme(theme)
            quiet = {
                "mode": qmode_var.get() if qmode_var.get() in ("fade", "hide", "off") else "hide",
                "fade_opacity": round(max(0.06, min(0.75, float(fade_var.get()) / 100.0)), 2),
                "delay_sec": round(max(0.0, min(30.0, float(qdelay_var.get()))), 1),
            }
            opacity = round(max(0.50, min(1.0, float(opacity_var.get()) / 100.0)), 2)
            new_app = {"mode": mode_var.get() if mode_var.get() in ("simple", "detailed") else "simple",
                       "show_tasks": self._show_tasks, "tasks_collapsed": self._tasks_collapsed}
            appearance_changed = new_app != (self.cfg.get("appearance") or {})
            theme_changed = theme != self.cfg.get("theme")
            self.cfg["theme"] = theme
            self.cfg["quiet"] = quiet
            self.cfg["opacity"] = opacity
            self.cfg["appearance"] = new_app
            self._opacity = opacity
            if self._opacity_var is not None:
                try:
                    self._opacity_var.set(round(opacity * 100))
                except tk.TclError:
                    pass
            self._save_config(("theme", "quiet", "opacity", "appearance"))
            self._quiet_since = None
            if appearance_changed:
                self._apply_appearance(new_app)
            else:
                if theme_changed:
                    self._cancel_animation()
                self._apply_opacity()
                self._update_quiet(time.time())
                self._sync_animation()
            close_dialog()

        tk.Button(btn_row, text="取消", command=close_dialog, bg="#26314A", fg=fg, activebackground="#34435F",
                  activeforeground=fg, relief="flat", padx=16, pady=6, font=("Microsoft YaHei UI", 10), cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(btn_row, text="保存并应用", command=save_settings, bg=accent, fg="#1B1405", activebackground="#FFD27A",
                  activeforeground="#1B1405", relief="flat", padx=18, pady=6, font=("Microsoft YaHei UI", 10, "bold"), cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(btn_row, text="恢复默认", command=restore_defaults, bg="#26314A", fg=fg, activebackground="#34435F",
                  activeforeground=fg, relief="flat", padx=14, pady=6, font=("Microsoft YaHei UI", 10), cursor="hand2").pack(side="right")
        dlg.protocol("WM_DELETE_WINDOW", close_dialog)
        dlg.bind("<Escape>", lambda _e: close_dialog())
        refresh_swatches()
        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        left, top, right, bottom = monitor_work_area_at(self.x + self.width // 2, self.y + self.height // 2)
        px = self.x + self.width + 16
        if px + w > right - 8:
            px = self.x - w - 16
        px = max(left + 8, min(right - w - 8, px))
        py = max(top + 8, min(bottom - h - 8, self.y + 16))
        dlg.geometry(f"+{int(px)}+{int(py)}")
        dlg.deiconify()
        try:
            dlg.lift()
            dlg.focus_force()
            if IS_WINDOWS:
                dlg.update_idletasks()
                _user32.SetWindowPos(widget_hwnd(dlg), HWND_TOPMOST, 0, 0, 0, 0,
                                     SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        except tk.TclError:
            pass


    # ── Flash 设置对话框 ──
    def _close_flash_dialog(self) -> None:
        dlg = getattr(self, "_flash_dialog", None)
        self._flash_dialog = None
        if dlg is not None:
            try:
                dlg.destroy()
            except tk.TclError:
                pass

    def _open_flash_dialog(self) -> None:
        existing = getattr(self, "_flash_dialog", None)
        if existing is not None:
            try:
                if existing.winfo_exists():
                    existing.lift()
                    existing.focus_force()
                    if IS_WINDOWS:
                        ehwnd = widget_hwnd(existing)
                        if ehwnd:
                            _user32.SetWindowPos(
                                ehwnd, HWND_TOPMOST, 0, 0, 0, 0,
                                SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                            )
                    return
            except tk.TclError:
                pass
        self._hide_tip()
        cfgf = self.cfg.get("flash") or {}
        s = self._scale
        bg, card, fg, muted, line = "#121827", "#0e1320", "#e9eefb", "#98a7c2", "#2b3750"

        def px(logical: float) -> int:
            return -max(8, int(round(logical * s)))

        def gap(logical: float) -> int:
            return max(2, int(round(logical * s)))

        dlg = tk.Toplevel(self.root)
        dlg.title("Flash 摘要设置")
        dlg.configure(bg=bg)
        dlg.resizable(False, False)
        try:
            dlg.attributes("-topmost", True)
        except tk.TclError:
            pass
        self._flash_dialog = dlg
        dlg.protocol("WM_DELETE_WINDOW", self._close_flash_dialog)
        wrap = tk.Frame(dlg, bg=bg, padx=gap(20), pady=gap(16))
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="Flash 摘要（可选，联网）", font=(FONT_BOLD, px(16)), bg=bg, fg=fg, anchor="w").grid(
            row=0, column=0, columnspan=2, sticky="we",
        )
        desc = (
            "默认关闭。开启后，HUD 会把最近的日志节选发给 DeepSeek API 生成一句摘要；同一批日志最多请求一次，"
            "并按最小间隔限流。失败、超时或限流时自动回退到本地摘要。\n"
            "API Key 只保存在本机 config.json 中，不会写入日志。"
        )
        tk.Label(
            wrap, text=desc, font=(FONT_REGULAR, px(11)), bg=bg, fg=muted, justify="left",
            wraplength=gap(470), anchor="w",
        ).grid(row=1, column=0, columnspan=2, sticky="we", pady=(gap(6), gap(12)))
        enabled_var = tk.BooleanVar(master=dlg, value=bool(cfgf.get("enabled")))
        key_var = tk.StringVar(master=dlg, value=str(cfgf.get("api_key") or ""))
        url_var = tk.StringVar(master=dlg, value=str(cfgf.get("base_url") or "https://api.deepseek.com"))
        model_var = tk.StringVar(master=dlg, value=str(cfgf.get("model") or "deepseek-chat"))
        interval_var = tk.StringVar(master=dlg, value=str(cfgf.get("min_interval_sec", 8.0)))
        chars_var = tk.StringVar(master=dlg, value=str(cfgf.get("max_chars", 1200)))
        show_var = tk.BooleanVar(master=dlg, value=False)
        tk.Checkbutton(
            wrap, text="启用 Flash 摘要（会联网）", variable=enabled_var, bg=bg, fg=fg,
            activebackground=bg, activeforeground=fg, selectcolor="#24314d",
            highlightthickness=0, bd=0, font=(FONT_REGULAR, px(12)), anchor="w",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(0, gap(10)))

        def add_row(row: int, label: str, var: tk.StringVar, show: str | None = None) -> tk.Entry:
            tk.Label(wrap, text=label, font=(FONT_REGULAR, px(11)), bg=bg, fg="#c4d0e6", anchor="w").grid(
                row=row, column=0, sticky="w", pady=gap(4),
            )
            e = tk.Entry(
                wrap, textvariable=var, width=40, bg=card, fg=fg, insertbackground=fg, relief="flat",
                highlightthickness=1, highlightbackground=line, highlightcolor="#e7b94f",
                font=(FONT_REGULAR, px(11)),
            )
            if show:
                e.configure(show=show)
            e.grid(row=row, column=1, sticky="we", pady=gap(4), padx=(gap(12), 0), ipady=gap(5))
            return e

        key_entry = add_row(3, "API Key", key_var, show="•")
        tk.Checkbutton(
            wrap, text="显示 API Key", variable=show_var,
            command=lambda: key_entry.configure(show="" if show_var.get() else "•"),
            bg=bg, fg=muted, activebackground=bg, activeforeground=fg, selectcolor="#24314d",
            highlightthickness=0, bd=0, font=(FONT_REGULAR, px(10.5)),
        ).grid(row=4, column=1, sticky="e", pady=(0, gap(6)))
        add_row(5, "Base URL", url_var)
        add_row(6, "模型名", model_var)
        add_row(7, "最小请求间隔（秒，3–300）", interval_var)
        add_row(8, "日志节选上限（字符，200–4000）", chars_var)
        tk.Label(
            wrap, text="请求地址 = Base URL + /chat/completions（已以该路径结尾则原样使用）。默认模型 deepseek-chat，可改成账号可用的其他模型。",
            font=(FONT_REGULAR, px(10)), bg=bg, fg="#7f90aa", wraplength=gap(470), justify="left", anchor="w",
        ).grid(row=9, column=0, columnspan=2, sticky="we", pady=(gap(8), gap(6)))
        err_var = tk.StringVar(master=dlg, value="")
        tk.Label(
            wrap, textvariable=err_var, font=(FONT_REGULAR, px(11)), bg=bg, fg="#ff9a9e",
            anchor="w", justify="left", wraplength=gap(470),
        ).grid(row=10, column=0, columnspan=2, sticky="we", pady=(0, gap(6)))
        btns = tk.Frame(wrap, bg=bg)
        btns.grid(row=11, column=0, columnspan=2, sticky="e", pady=(gap(6), 0))

        def save() -> None:
            try:
                interval = float(interval_var.get().strip())
                chars = int(float(chars_var.get().strip()))
            except ValueError:
                err_var.set("请填写有效的数字：最小请求间隔 3–300 秒，日志节选 200–4000 字符。")
                return
            if not (3.0 <= interval <= 300.0):
                err_var.set("最小请求间隔需在 3–300 秒之间。")
                return
            if not (200 <= chars <= 4000):
                err_var.set("日志节选上限需在 200–4000 字符之间。")
                return
            url = url_var.get().strip() or "https://api.deepseek.com"
            if not (url.startswith("http://") or url.startswith("https://")):
                err_var.set("Base URL 需以 http:// 或 https:// 开头。")
                return
            key = key_var.get().strip()
            enabled = bool(enabled_var.get())
            if enabled and not key:
                err_var.set("启用 Flash 摘要前，请先填写 API Key。")
                return
            model = model_var.get().strip() or "deepseek-chat"
            self.cfg["flash"] = {
                "enabled": enabled, "api_key": key, "base_url": url, "model": model,
                "timeout_sec": 10.0, "min_interval_sec": float(interval), "max_chars": int(chars),
            }
            self._flash.cfg = self.cfg
            self._cancel_flash_job()
            self._flash.reset_attempt()
            self._flash.clear_result()
            if self._snapshot is not None:
                self._flash_logs_key = FlashSummarizer.fingerprint(self._snapshot.get("logs") or [])
            else:
                self._flash_logs_key = ""
            self._save_config(("flash",))
            self._close_flash_dialog()
            now = time.time()
            self._refresh_view_state(now)
            if self._summary_mode == "flash":
                self._maybe_flash(now, state_changed=True)
                self._refresh_view_state(now)
            self._render_base()

        def make_btn(parent: tk.Misc, text: str, cmd, primary: bool = False) -> tk.Button:
            return tk.Button(
                parent, text=text, command=cmd, font=(FONT_BOLD if primary else FONT_REGULAR, px(11)),
                bg="#e9b94f" if primary else "#222c42", fg="#161b26" if primary else "#e2eaf8",
                activebackground="#f3c968" if primary else "#2c3955",
                activeforeground="#161b26" if primary else "#ffffff",
                relief="flat", bd=0, padx=gap(16), pady=gap(6), cursor="hand2",
            )

        make_btn(btns, "取消", self._close_flash_dialog).pack(side="left", padx=(0, gap(8)))
        make_btn(btns, "保存设置", save, primary=True).pack(side="left")
        dlg.update_idletasks()
        dw, dh = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        wa = monitor_work_area_at(self.x + self.width // 2, self.y + self.height // 2)
        dx = wa[0] + max(8, (wa[2] - wa[0] - dw) // 2)
        dy = wa[1] + max(8, (wa[3] - wa[1] - dh) // 3)
        dlg.geometry(f"+{int(dx)}+{int(dy)}")
        dlg.lift()
        if IS_WINDOWS:
            dhwnd = widget_hwnd(dlg)
            if dhwnd:
                _user32.SetWindowPos(
                    dhwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | 0x0040,
                )
        try:
            dlg.focus_force()
            key_entry.focus_set()
        except tk.TclError:
            pass
        dlg.bind("<Escape>", lambda e: (self._close_flash_dialog(), "break")[1])

    def _open_shake_dialog(self) -> None:
        """Small secondary dialog: tune the wiggle-to-hide sensitivity."""
        existing = getattr(self, "_shake_dialog", None)
        if existing is not None:
            try:
                existing.deiconify()
                existing.lift()
                existing.focus_force()
                return
            except tk.TclError:
                self._shake_dialog = None
        s = self.cfg.get("shake") or {}
        bg, card, fg, muted, accent = "#121620", "#1A2030", "#E8EDF7", "#8F9BB3", "#E8A33D"
        dlg = tk.Toplevel(self.root)
        self._shake_dialog = dlg
        dlg.withdraw()
        dlg.title("Agent HUD · 鼠标晃动隐藏")
        dlg.configure(bg=bg)
        dlg.resizable(False, False)
        try:
            dlg.transient(self.root)
            dlg.attributes("-topmost", True)
        except tk.TclError:
            pass
        wrap = tk.Frame(dlg, bg=bg, padx=24, pady=16)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="鼠标晃动隐藏", bg=bg, fg=fg, font=("Microsoft YaHei UI", 13, "bold"), anchor="w").pack(fill="x")
        tk.Label(wrap, text="数值越小越灵敏；保存后即时生效。留空或拖动期间不会触发，移出监控边距才恢复。",
                 bg=bg, fg=muted, font=("Microsoft YaHei UI", 8), anchor="w").pack(fill="x", pady=(3, 8))
        box = tk.Frame(wrap, bg=card, padx=14, pady=10)
        box.pack(fill="x")
        enabled_var = tk.BooleanVar(value=bool(s.get("enabled", True)))
        leg_var = tk.DoubleVar(value=float(s.get("leg_px", SHAKE_MIN_LEG)))
        window_var = tk.DoubleVar(value=float(s.get("window_sec", SHAKE_WINDOW_SEC)))
        margin_var = tk.DoubleVar(value=float(s.get("margin_px", SHAKE_MARGIN)))
        tk.Checkbutton(box, text="启用晃动隐藏", variable=enabled_var, bg=card, fg=fg, selectcolor="#2B3750",
                       activebackground=card, activeforeground=fg, highlightthickness=0,
                       font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(0, 4))

        def row(label: str, var: tk.DoubleVar, lo: float, hi: float, unit: str, res: float) -> None:
            r = tk.Frame(box, bg=card)
            r.pack(fill="x", pady=2)
            top = tk.Frame(r, bg=card)
            top.pack(fill="x")
            tk.Label(top, text=label, bg=card, fg=fg, font=("Microsoft YaHei UI", 9), anchor="w").pack(side="left")
            val = tk.Label(top, text="", bg=card, fg=accent, font=("Microsoft YaHei UI", 9, "bold"), anchor="e")
            val.pack(side="right")

            def shown(*_a: Any) -> None:
                try:
                    val.configure(text=f"{float(var.get()):g}{unit}")
                except Exception:
                    pass

            sc = tk.Scale(r, from_=lo, to=hi, orient="horizontal", variable=var, showvalue=False, resolution=res,
                          bg=accent, fg=fg, troughcolor="#33405A", highlightthickness=0, bd=0,
                          activebackground="#FFD27A", sliderrelief="flat", sliderlength=44, width=20,
                          command=lambda _v: shown())
            sc.pack(fill="x", pady=(1, 0))
            var.trace_add("write", shown)
            shown()

        row("触发摆幅 · 单次至少要摆", leg_var, 8.0, 40.0, " px", 1.0)
        row("时间窗 · 两次反向须在此窗口内", window_var, 0.3, 1.0, " 秒", 0.05)
        row("监控边距 · 鼠标外扩多少像素仍监控", margin_var, 8.0, 80.0, " px", 1.0)
        btn = tk.Frame(wrap, bg=bg)
        btn.pack(fill="x", pady=(12, 0))

        def close_dialog() -> None:
            self._shake_dialog = None
            try:
                dlg.destroy()
            except tk.TclError:
                pass

        def reset_values() -> None:
            enabled_var.set(True)
            leg_var.set(float(SHAKE_MIN_LEG))
            window_var.set(float(SHAKE_WINDOW_SEC))
            margin_var.set(float(SHAKE_MARGIN))

        def save_values() -> None:
            try:
                leg = round(max(8.0, min(40.0, float(leg_var.get()))), 1)
                window = round(max(0.3, min(1.0, float(window_var.get()))), 2)
                margin = round(max(8.0, min(80.0, float(margin_var.get()))), 1)
            except Exception:
                return
            self.cfg["shake"] = {"enabled": bool(enabled_var.get()), "leg_px": leg, "window_sec": window, "margin_px": margin}
            self._apply_shake_config()
            self._save_config(("shake",))
            close_dialog()

        tk.Button(btn, text="取消", command=close_dialog, bg="#26314A", fg=fg, activebackground="#34435F",
                  activeforeground=fg, relief="flat", padx=16, pady=6, font=("Microsoft YaHei UI", 10), cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(btn, text="保存并应用", command=save_values, bg=accent, fg="#1B1405", activebackground="#FFD27A",
                  activeforeground="#1B1405", relief="flat", padx=18, pady=6, font=("Microsoft YaHei UI", 10, "bold"), cursor="hand2").pack(side="right", padx=(8, 0))
        tk.Button(btn, text="恢复默认", command=reset_values, bg="#26314A", fg=fg, activebackground="#34435F",
                  activeforeground=fg, relief="flat", padx=14, pady=6, font=("Microsoft YaHei UI", 10), cursor="hand2").pack(side="right")
        tk.Label(wrap, text="默认：触发摆幅 16 px · 时间窗 0.50 秒 · 监控边距 32 px", bg=bg, fg=muted,
                 font=("Microsoft YaHei UI", 8), anchor="w").pack(fill="x", pady=(8, 0))
        dlg.protocol("WM_DELETE_WINDOW", close_dialog)
        dlg.bind("<Escape>", lambda _e: close_dialog())
        dlg.update_idletasks()
        w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
        left, top, right, bottom = monitor_work_area_at(self.x + self.width // 2, self.y + self.height // 2)
        px = max(left + 8, min(right - w - 8, self.x + (self.width - w) // 2))
        py = max(top + 8, min(bottom - h - 8, self.y + 16))
        dlg.geometry(f"+{int(px)}+{int(py)}")
        dlg.deiconify()
        try:
            dlg.lift()
            dlg.focus_force()
            if IS_WINDOWS:
                dlg.update_idletasks()
                _user32.SetWindowPos(widget_hwnd(dlg), HWND_TOPMOST, 0, 0, 0, 0,
                                     SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER)
        except tk.TclError:
            pass

    # ── 鼠标靠近后快速晃动 → 整块隐藏；鼠标离开监控区 → 原样恢复 ──
    def _shake_should_ignore(self) -> bool:
        if self._closing:
            return True
        if self._press is not None or self._dragging or self._menu_active:
            return True
        if self._popup_open():
            return True
        for attr in ("_settings_dialog", "_shake_dialog", "_flash_dialog"):
            dlg = getattr(self, attr, None)
            if dlg is None:
                continue
            try:
                if dlg.winfo_exists() and dlg.state() != "withdrawn":
                    return True
            except tk.TclError:
                setattr(self, attr, None)
        if IS_WINDOWS:
            try:
                # Ignore wiggles while the user is holding either mouse button
                # anywhere on the desktop (dragging files, windows, text, ...).
                if (_user32.GetAsyncKeyState(VK_LBUTTON) & 0x8000) or (_user32.GetAsyncKeyState(VK_RBUTTON) & 0x8000):
                    return True
            except Exception:
                pass
        return False

    def _enter_shake_hide(self, rect: tuple[int, int, int, int]) -> None:
        if self._closing or getattr(self, "_shake_hidden", False):
            return
        margin = float(getattr(self, "_shake_margin", SHAKE_MARGIN)) * float(self._scale)
        self._shake_hide_rect = (rect[0] - margin, rect[1] - margin, rect[2] + margin, rect[3] + margin)
        self._shake_hidden = True
        self._shake_zone_ref = None
        self._shake_detector.reset()
        self._qlog("shake_hide: enter")
        self._hide_tip()
        # Stop drawing while hidden: no Tk animation timer and no renderer child.
        self._cancel_animation()
        self._stop_flow_worker()
        self._flow_render_token += 1
        self._flow_style_key = None
        self._flow_frame_cache.clear()
        try:
            self.root.withdraw()
        except tk.TclError:
            pass

    def _restore_from_shake_hide(self) -> None:
        if not getattr(self, "_shake_hidden", False):
            return
        self._shake_hidden = False
        self._shake_hide_rect = None
        self._shake_zone_ref = None
        self._shake_detector.reset()
        self._qlog("shake_hide: restore")
        try:
            self.root.deiconify()
            self.root.geometry(f"{self.width}x{self.height}+{self.x}+{self.y}")
            self.root.update_idletasks()
            if IS_WINDOWS and self.hwnd:
                _user32.SetWindowPos(
                    self.hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER,
                )
            # Content kept updating in the background while hidden; render the
            # latest snapshot once, then let the flow animation resume.
            self._base_image = None
            self._last_view_key = None
            self._render_base()
            # ``_cancel_animation`` stopped both the Tk timer and the renderer
            # child when we hid. Re-arm the timer so the glow actually resumes;
            # its next tick respawns the flow worker for the current style.
            self._sync_animation()
        except tk.TclError:
            pass

    def _apply_shake_config(self) -> None:
        """Apply the configurable wiggle thresholds to the live detector."""
        raw = self.cfg.get("shake")
        s = raw if isinstance(raw, dict) else {}
        enabled = s.get("enabled", True)
        self._shake_enabled = enabled if isinstance(enabled, bool) else True
        leg = _as_number(s.get("leg_px"))
        leg = SHAKE_MIN_LEG if leg is None else max(8.0, min(40.0, leg))
        window = _as_number(s.get("window_sec"))
        window = SHAKE_WINDOW_SEC if window is None else max(0.3, min(1.0, window))
        margin = _as_number(s.get("margin_px"))
        margin = SHAKE_MARGIN if margin is None else max(8.0, min(80.0, margin))
        self._shake_leg = float(leg)
        self._shake_window = float(window)
        self._shake_margin = float(margin)
        self._shake_detector = ShakeDetector(
            margin=self._shake_margin,
            window_sec=self._shake_window,
            min_leg=self._shake_leg,
        )
        self._shake_zone_ref = None
        if not self._shake_enabled and getattr(self, "_shake_hidden", False):
            self._restore_from_shake_hide()

    def _update_shake_monitor(self) -> None:
        if not getattr(self, "_shake_enabled", True):
            self._shake_detector.reset()
            if getattr(self, "_shake_hidden", False):
                self._restore_from_shake_hide()
            return
        pos = _get_cursor_pos()
        if pos is None:
            self._shake_detector.reset()
            return
        cx, cy = pos
        now = time.monotonic()
        if getattr(self, "_shake_hidden", False):
            zone = self._shake_hide_rect
            if zone is None or cx < zone[0] or cx > zone[2] or cy < zone[1] or cy > zone[3]:
                self._qlog(f"shake_hide: leave cursor=({cx},{cy}) zone={zone}")
                self._restore_from_shake_hide()
            return
        rect = (int(self.x), int(self.y), int(self.x + self.width), int(self.y + self.height))
        if self._shake_zone_ref != rect:
            self._shake_zone_ref = rect
            self._shake_detector.reset()
        margin = float(getattr(self, "_shake_margin", SHAKE_MARGIN)) * float(self._scale)
        if cx < rect[0] - margin or cx > rect[2] + margin or cy < rect[1] - margin or cy > rect[3] + margin:
            self._shake_detector.reset()
            return
        if self._shake_should_ignore():
            self._shake_detector.reset()
            return
        scale = float(self._scale) or 1.0
        if self._shake_detector.update(cx / scale, cy / scale, now):
            self._shake_detector.reset()
            self._enter_shake_hide(rect)

    def _tick_shake(self) -> None:
        self._shake_job = None
        if self._closing:
            return
        try:
            self._update_shake_monitor()
        except Exception:
            if getattr(self.args, "debug", False):
                import traceback
                traceback.print_exc()
        if not self._closing:
            try:
                self._shake_job = self.root.after(SHAKE_MONITOR_MS, self._tick_shake)
            except tk.TclError:
                self._shake_job = None

    # ── 置顶守护 / 退出 ──
    def _enforce_topmost(self) -> None:
        self._topmost_job = None
        if self._closing:
            return
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_NOOWNERZORDER
        def ensure(hwnd: int) -> None:
            # Only repair the topmost bit when it was actually lost. Re-asserting
            # SetWindowPos(HWND_TOPMOST) on a timer makes overlapping always-on-top
            # windows (menus, other overlays) fight for z-order and visibly twitch.
            if not hwnd:
                return
            style = int(_user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
            if not (style & WS_EX_TOPMOST):
                _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, flags)
        try:
            if self.hwnd and not getattr(self, "_shake_hidden", False):
                ensure(self.hwnd)
            if self._popup_open() and self._popup_hwnd:
                ensure(self._popup_hwnd)
            if self._tip_window is not None:
                try:
                    thwnd = widget_hwnd(self._tip_window)
                    ensure(thwnd)
                except tk.TclError:
                    self._tip_window = None
            dlg = getattr(self, "_flash_dialog", None)
            if dlg is not None:
                try:
                    if dlg.winfo_exists():
                        ensure(widget_hwnd(dlg))
                    else:
                        self._flash_dialog = None
                except tk.TclError:
                    self._flash_dialog = None
        except Exception:
            pass
        if not self._closing:
            self._topmost_job = self.root.after(1200, self._enforce_topmost)

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        for attr in ("_poll_job", "_topmost_job", "_sigint_job", "_flash_job", "_config_job", "_shake_job"):
            job = getattr(self, attr, None)
            if job is not None:
                try:
                    self.root.after_cancel(job)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        self._cancel_animation()
        self._stop_flow_worker()
        self._hide_tip()
        self._close_popup()
        self._close_flash_dialog()
        try:
            self._save_window_position()
        except Exception:
            pass
        self._remove_pid_file()
        if self._layered is not None:
            try:
                self._layered.close()
            except Exception:
                pass
            self._layered = None
        try:
            self.root.quit()
            self.root.destroy()
        except tk.TclError:
            pass


# ───────────────────────────── 字体资源 ─────────────────────────────
@lru_cache(maxsize=256)
def _load_font(kind: str, size_px: int) -> ImageFont.ImageFont:
    windir = Path(os.environ.get("WINDIR", "C:/Windows"))
    fonts_dir = windir / "Fonts"
    local_fonts = Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "Windows" / "Fonts" if os.environ.get("LOCALAPPDATA") else None
    candidates_by_kind = {
        "bold": ["msyhbd.ttc", "msyh.ttc", "msyhl.ttc", "simhei.ttf", "segoeuib.ttf", "arialbd.ttf"],
        "regular": ["msyh.ttc", "msyhl.ttc", "simhei.ttf", "segoeui.ttf", "arial.ttf"],
        "latin": ["seguisb.ttf", "segoeuib.ttf", "segoeui.ttf", "arial.ttf", "msyh.ttc"],
        "mono": ["consola.ttf", "consolab.ttf", "cour.ttf", "msyh.ttc"],
    }
    search_dirs: list[Path] = []
    if os.environ.get("AGENT_HUD_FONT_DIR"):
        search_dirs.append(Path(os.environ["AGENT_HUD_FONT_DIR"]))
    search_dirs.append(fonts_dir)
    if local_fonts is not None:
        search_dirs.append(local_fonts)
    search_dirs.extend([
        Path("/usr/share/fonts/truetype/dejavu"),
        Path("/usr/share/fonts/truetype/noto"),
        Path("/usr/share/fonts/opentype/noto"),
        Path("/System/Library/Fonts"),
    ])
    for name in candidates_by_kind.get(kind, []) + ["DejaVuSans.ttf", "Arial.ttf", "arial.ttf"]:
        for directory in search_dirs:
            path = directory / name
            try:
                if path.is_file():
                    return ImageFont.truetype(str(path), size=size_px)
            except (OSError, ValueError):
                continue
    try:
        return ImageFont.load_default(size=size_px)
    except TypeError:
        return ImageFont.load_default()


# ───────────────────────────── 入口 ─────────────────────────────
def _acquire_single_instance() -> bool:
    """Claim a per-user Windows named mutex so only one HUD window can exist.

    The PID file only protects one config directory; during testing different
    config directories could each start a window and their keep-on-top loops
    would fight each other. This mutex is global to the desktop session.
    """
    if not IS_WINDOWS:
        return True
    global _SINGLE_INSTANCE_HANDLE
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.CreateMutexW(None, False, "Local\\AgentHUD.Desktop.SingleInstance")
        if not handle:
            return True  # API failure: fall back to the PID-file guard.
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
            kernel32.CloseHandle(handle)
            return False
        _SINGLE_INSTANCE_HANDLE = handle
        return True
    except Exception:
        return True


def _flow_worker_main() -> int:
    """Render one cycle of glow patches in a throw-away process and stream them on stdout.

    Nothing is written to disk (no temp folder). The parent sends a JSON spec
    on stdin, then reads packets ``>iiii`` (frame index, x, y, byte length)
    followed by a PNG RGBA patch. A zero-length packet with x=-1 marks a frame
    as complete.
    """
    import traceback

    try:
        spec = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        style = spec["style"]
        count = int(spec["count"])
        scale = float(spec["scale"])
        size = (int(spec["size"][0]), int(spec["size"][1]))
        paths: list[dict[str, Any]] = []
        for item in spec["paths"]:
            shape = item.get("shape", "rect")
            radius = float(item["radius"])
            if shape == "circle":
                cx, cy = item["center"]
                path = _circle_path(float(cx), float(cy), radius, scale, step=0.9)
                path["center"] = (float(cx), float(cy))
            else:
                rect = tuple(item["rect"])
                path = _rounded_rect_path(rect, radius, scale, step=0.9)
                path["rect"] = rect
            path["radius"] = radius
            path["scale"] = scale
            path["shape"] = shape
            paths.append(path)
        out = sys.stdout.buffer
        for idx in range(count):
            # _render_flow_parts does not touch instance state when paths is passed.
            parts = AgentHUD._render_flow_parts(None, style, idx / count, size, paths)  # type: ignore[arg-type]
            for rgb, mask, rx0, ry0 in parts:
                patch = rgb.convert("RGBA")
                patch.putalpha(mask)
                buf = io.BytesIO()
                patch.save(buf, format="PNG", compress_level=1)
                blob = buf.getvalue()
                out.write(struct.pack(">iiii", idx, int(rx0), int(ry0), len(blob)))
                out.write(blob)
            out.write(struct.pack(">iiii", idx, -1, -1, 0))
            out.flush()
        return 0
    except Exception:
        sys.stderr.write(traceback.format_exc()[:1200])
        sys.stderr.flush()
        return 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="agent_hud.py",
        description="Agent HUD — DeepSeek Harness 本地悬浮任务进度胶囊（Tkinter + Pillow）",
    )
    parser.add_argument("--progress", help="progress.json 路径（优先级最高）")
    parser.add_argument("--workspace", help="工作区目录：读取 <workspace>/progress.json")
    parser.add_argument("--config", help="config.json 路径（默认 %%APPDATA%%\\AgentHUD\\config.json）")
    parser.add_argument("--no-layered", action="store_true", help="禁用 UpdateLayeredWindow，改用普通颜色键透明窗口")
    parser.add_argument("--debug", action="store_true", help="在终端输出调试信息")
    parser.add_argument("--flow-worker", dest="flow_worker", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.flow_worker:
        return _flow_worker_main()
    if not _acquire_single_instance():
        if args.debug:
            print("[AgentHUD] another instance is already running; exiting.", flush=True)
        return 0
    config_path = resolve_config_path(args.config)
    existing = _read_pid_file(config_path.parent / "hud.pid")
    if existing and existing != os.getpid() and _pid_alive(existing):
        if args.debug:
            print(f"[AgentHUD] already running (pid={existing})", flush=True)
        return 0
    enable_dpi_awareness()
    app = AgentHUD(args)
    if args.debug:
        try:
            print(
                f"[AgentHUD] progress={app.progress_path} config={app.config_path} "
                f"scale={app._scale:.3f} layered={app._layered is not None} {app._layered_error}",
                flush=True,
            )
        except Exception:
            pass
    try:
        app.root.mainloop()
    finally:
        if not app._closing:
            app.shutdown()
    return 0


def _rounded_rect_path(rect: tuple[float, float, float, float], radius: float, scale: float, step: float = 1.6) -> dict[str, Any]:
    """Dense clockwise perimeter polyline in physical pixels for the flowing rim."""
    x0, y0, x1, y1 = [v * scale for v in rect]
    r = radius * scale
    pts: list[tuple[float, float]] = []

    def add(x: float, y: float) -> None:
        if not pts or abs(pts[-1][0] - x) > 0.01 or abs(pts[-1][1] - y) > 0.01:
            pts.append((x, y))

    def line(xa: float, ya: float, xb: float, yb: float) -> None:
        length = math.hypot(xb - xa, yb - ya)
        count = max(1, int(length / step))
        for i in range(count + 1):
            t = i / count
            add(xa + (xb - xa) * t, ya + (yb - ya) * t)

    def arc(cx: float, cy: float, a0: float, a1: float) -> None:
        approx = abs(a1 - a0) * math.pi / 180.0 * r
        count = max(4, int(approx / step))
        for i in range(count + 1):
            a = math.radians(a0 + (a1 - a0) * i / count)
            add(cx + r * math.cos(a), cy + r * math.sin(a))

    line(x0 + r, y0, x1 - r, y0)
    arc(x1 - r, y0 + r, -90, 0)
    line(x1, y0 + r, x1, y1 - r)
    arc(x1 - r, y1 - r, 0, 90)
    line(x1 - r, y1, x0 + r, y1)
    arc(x0 + r, y1 - r, 90, 180)
    line(x0, y1 - r, x0, y0 + r)
    arc(x0 + r, y0 + r, 180, 270)
    add(pts[0][0], pts[0][1])
    cum = [0.0]
    for i in range(len(pts) - 1):
        cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
    return {"pts": pts, "cum": cum, "total": cum[-1]}


def _circle_path(cx: float, cy: float, radius: float, scale: float, step: float = 0.9) -> dict[str, Any]:
    """Dense clockwise circular perimeter in physical pixels for the simple-mode badge."""
    r = radius * scale
    count = max(96, int(2 * math.pi * r / step))
    pts = [(cx * scale + r * math.cos(-math.pi / 2 + 2 * math.pi * i / count),
            cy * scale + r * math.sin(-math.pi / 2 + 2 * math.pi * i / count)) for i in range(count + 1)]
    cum = [0.0]
    for i in range(count):
        cum.append(cum[-1] + math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]))
    return {"pts": pts, "cum": cum, "total": cum[-1]}


if __name__ == "__main__":
    raise SystemExit(main())
