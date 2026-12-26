# Win32 window/process boundaries intentionally contain and sanitize failures.
# ruff: noqa: BLE001
"""Roblox window management: layout, anti-AFK, watcher support, client tweaks.

The layout math and the general approach (measure the smallest window Roblox
accepts, spread with overlap below that, focus-poke for anti-AFK) follow the
behaviour of Roblox MultiHub. The implementation here is independent Python
and deliberately improves on the rough edges:

- Anti-AFK is per-window scheduled with jitter, remembers each window's due
  time, restores the cursor/foreground reliably, and never steals focus from
  the window the user is currently using.
- ClientAppSettings.json is merged (unknown user keys survive) instead of
  being overwritten/deleted wholesale.
- The instance registry + crash breaker make auto-relaunch safe: bounded
  retries with cooldown, plus a mass-exit pause so a Roblox auto-update does
  not look like every client crashed at once.

Everything Win32-specific sits behind a small backend protocol so the layout
math, scheduling, adoption and breaker logic are testable with fakes on any
OS (the same pattern as NamedMutex in core.py).
"""
from __future__ import annotations

import ctypes
import json
import math
import queue
import random
import re
import sys
import threading
import time
import urllib.parse  # noqa: F401  (kept for parity with core imports; unused paths may import it)
from collections.abc import Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from .core import _atomic_write_bytes, get_config_dir

# Roblox refuses framed windows smaller than about 816x638 (800x600 client).
FRAMED_DEFAULT_MIN_W = 816
FRAMED_DEFAULT_MIN_H = 638

ROBLOX_EXE_NAME = "robloxplayerbeta.exe"

SW_MINIMIZE = 6
SW_RESTORE = 9
SHOW_AFTER_FOCUSED = 5
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_EX_TOPMOST = 0x00000008
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SWP_NOSENDCHANGING = 0x0400
GW_OWNER = 4
WM_SETTEXT = 0x000C
WM_CLOSE = 0x0010
SMTO_ABORTIFHUNG = 0x0002
DWMWA_EXTENDED_FRAME_BOUNDS = 9

VK_SPACE = 0x20
VK_I = 0x49
VK_O = 0x4F
VK_W = 0x57
VK_A = 0x41
VK_S = 0x53
VK_D = 0x44

# Input mirroring ("link" windows): low-level hook ids, messages, key bits.
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_CHAR = 0x0102
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002
MK_XBUTTON1 = 0x0020
MK_XBUTTON2 = 0x0040
MK_MBUTTON = 0x0010
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_XDOWN = 0x0080
MOUSEEVENTF_XUP = 0x0100
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x1000
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
LLKHF_EXTENDED = 0x01
LLKHF_INJECTED = 0x10
LLKHF_UP = 0x80
LLMHF_INJECTED = 0x01

LAYOUT_MODES = ("auto", "grid", "fixed")
SORT_MODES = ("manual", "name", "pid")
ANTI_AFK_ACTIONS = ("nudge", "space", "zoom", "rotate")
PRIORITY_LEVELS = ("normal", "below_normal", "above_normal", "high")
_PRIORITY_CLASS = {
    "below_normal": 0x00004000,
    "normal": 0x00000020,
    "above_normal": 0x00000080,
    "high": 0x00000100,
}
GFX_PRESETS = ("default", "light", "lowcpu", "lowest")


def mirror_client_point(src_x: int, src_y: int, src_w: int, src_h: int,
                        dst_w: int, dst_h: int) -> tuple[int, int]:
    """Map a source client point to a target client point by relative position.

    Same-size windows keep the exact pixel; differently sized windows scale
    proportionally (top-left anchored), clamped inside the target client area.
    """
    if src_w <= 0 or src_h <= 0 or dst_w <= 0 or dst_h <= 0:
        return int(src_x), int(src_y)
    fraction_x = min(max(src_x / src_w, 0.0), 1.0)
    fraction_y = min(max(src_y / src_h, 0.0), 1.0)
    return (min(dst_w - 1, max(0, round(fraction_x * dst_w))),
            min(dst_h - 1, max(0, round(fraction_y * dst_h))))


def mirror_key_lparam(scan_code: int, extended: bool, key_up: bool,
                      repeat: int = 1) -> int:
    """Build the lParam for a mirrored WM_KEYDOWN/WM_KEYUP message."""
    value = (repeat & 0xFFFF) | ((scan_code & 0xFF) << 16)
    if extended:
        value |= 1 << 24
    if key_up:
        value |= (1 << 30) | (1 << 31)
    return value & 0xFFFFFFFF


def mirror_char_for_vk(vk: int) -> int:
    """Character code for the WM_CHAR that follows a key-down, or 0 for none."""
    if 0x41 <= vk <= 0x5A:  # VK_A..VK_Z -> lowercase a-z
        return vk + 0x20
    if 0x30 <= vk <= 0x39:  # VK_0..VK_9
        return vk
    if vk == VK_SPACE:
        return 0x20
    if vk in (0x08, 0x09, 0x0D):  # VK_BACK, VK_TAB, VK_RETURN
        return vk
    return 0


_MOUSE_MIRROR_STATES = {
    WM_LBUTTONDOWN: MK_LBUTTON,
    WM_RBUTTONDOWN: MK_RBUTTON,
    WM_MBUTTONDOWN: MK_MBUTTON,
}

_MIRROR_BUTTON_FLAGS = {
    WM_LBUTTONDOWN: MOUSEEVENTF_LEFTDOWN,
    WM_LBUTTONUP: MOUSEEVENTF_LEFTUP,
    WM_RBUTTONDOWN: MOUSEEVENTF_RIGHTDOWN,
    WM_RBUTTONUP: MOUSEEVENTF_RIGHTUP,
    WM_MBUTTONDOWN: MOUSEEVENTF_MIDDLEDOWN,
    WM_MBUTTONUP: MOUSEEVENTF_MIDDLEUP,
    WM_XBUTTONDOWN: MOUSEEVENTF_XDOWN,
    WM_XBUTTONUP: MOUSEEVENTF_XUP,
}

_XBUTTON1 = 0x0001
_XBUTTON2 = 0x0002


def mirror_mouse_button_flag(wparam: int) -> int:
    """MOUSEEVENTF_* flag cho một WM_*BUTTON* message, 0 nếu không phải nút bấm."""
    return _MIRROR_BUTTON_FLAGS.get(int(wparam), 0)


def mirror_wheel_delta(mouse_data: int) -> int:
    """Delta bánh xe có dấu từ high-word của mouseData trong LL mouse hook."""
    delta = (int(mouse_data) >> 16) & 0xFFFF
    return delta - 0x10000 if delta >= 0x8000 else delta


def mirror_xbutton_data(mouse_data: int) -> int:
    """Mã XBUTTON1/XBUTTON2 cho SendInput mouseData, 0 nếu không phải nút X."""
    high = (int(mouse_data) >> 16) & 0xFFFF
    return high if high in (_XBUTTON1, _XBUTTON2) else 0


def mirror_absolute_point(screen_x: int, screen_y: int,
                          origin_x: int, origin_y: int,
                          width: int, height: int) -> tuple[int, int]:
    """Đổi điểm màn hình sang không gian tuyệt đối 0..65535 của SendInput."""
    width = max(1, int(width))
    height = max(1, int(height))
    norm_x = round((int(screen_x) - int(origin_x)) * 65535 / width)
    norm_y = round((int(screen_y) - int(origin_y)) * 65535 / height)
    return (min(65535, max(0, norm_x)), min(65535, max(0, norm_y)))


def clean_int(value: object, default: int, minimum: int, maximum: int) -> int:
    try:
        number = int(float(str(value).strip())) if isinstance(value, str) else int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, number))


def clean_choice(value: object, allowed: tuple[str, ...], default: str) -> str:
    text = str(value or "").strip().lower()
    return text if text in allowed else default


def clean_anti_afk_interval_minutes(value: object) -> int:
    """Minutes between anti-AFK pulses; Roblox kicks after about 20 idle."""
    return clean_int(value, 12, 5, 19)


def clean_anti_afk_action(value: object) -> str:
    return clean_choice(value, ANTI_AFK_ACTIONS, "nudge")


def clean_fps_cap(value: object) -> int:
    return clean_int(value, 0, 0, 1000)


def clean_volume_percent(value: object) -> int:
    return clean_int(value, -1, -1, 100)


def clean_gfx_preset(value: object) -> str:
    return clean_choice(value, GFX_PRESETS, "default")


# ---------------------------------------------------------------------------
# Geometry + layout math (pure)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def x(self) -> int:
        return self.left

    @property
    def y(self) -> int:
        return self.top


@dataclass(frozen=True)
class MonitorDesc:
    device: str = ""
    label: str = ""
    bounds: Rect = field(default_factory=lambda: Rect(0, 0, 1920, 1080))
    work: Rect = field(default_factory=lambda: Rect(0, 0, 1920, 1040))
    primary: bool = True

    def area(self, use_work_area: bool) -> Rect:
        return self.work if use_work_area else self.bounds


@dataclass
class LayoutSettings:
    mode: str = "auto"          # auto | grid | fixed
    cols: int = 0               # 0 = derive
    rows: int = 0               # 0 = derive
    fixed_w: int = 800
    fixed_h: int = 600
    gap: int = 0
    margin: int = 0
    scale: int = 100            # percent of each cell the window fills
    stretch_last: bool = True
    borderless: bool = False
    always_on_top: bool = False
    use_work_area: bool = True
    label_titles: bool = False
    monitor: str = ""           # monitor device name, "" = primary
    sort_mode: str = "manual"   # manual | name | pid
    min_w: int = 0              # measured smallest accepted size, 0 = use default
    min_h: int = 0

    def effective_min(self) -> tuple[int, int]:
        return (
            self.min_w if self.min_w > 0 else FRAMED_DEFAULT_MIN_W,
            self.min_h if self.min_h > 0 else FRAMED_DEFAULT_MIN_H,
        )

    @classmethod
    def from_settings(cls, settings: dict) -> LayoutSettings:
        def as_bool(key: str, default: bool) -> bool:
            value = settings.get(key, default)
            if isinstance(value, bool):
                return value
            if isinstance(value, str):
                return value.strip().lower() in {"true", "1", "yes", "on"}
            if isinstance(value, (int, float)):
                return bool(value)
            return default

        return cls(
            mode=clean_choice(settings.get("window_layout_mode"), LAYOUT_MODES, "auto"),
            cols=clean_int(settings.get("window_cols"), 0, 0, 16),
            rows=clean_int(settings.get("window_rows"), 0, 0, 16),
            fixed_w=clean_int(settings.get("window_fixed_w"), 800, 200, 10000),
            fixed_h=clean_int(settings.get("window_fixed_h"), 600, 150, 10000),
            gap=clean_int(settings.get("window_gap"), 0, 0, 500),
            margin=clean_int(settings.get("window_margin"), 0, 0, 500),
            scale=clean_int(settings.get("window_scale"), 100, 20, 100),
            stretch_last=as_bool("window_stretch_last", True),
            borderless=as_bool("window_borderless", False),
            always_on_top=as_bool("window_always_on_top", False),
            use_work_area=as_bool("window_use_work_area", True),
            label_titles=as_bool("window_label_titles", False),
            monitor=str(settings.get("window_monitor") or "")[:128],
            sort_mode=clean_choice(settings.get("window_sort_mode"), SORT_MODES, "manual"),
            min_w=clean_int(settings.get("window_min_w"), 0, 0, 10000),
            min_h=clean_int(settings.get("window_min_h"), 0, 0, 10000),
        )

    def to_settings(self) -> dict:
        return {
            "window_layout_mode": self.mode,
            "window_cols": self.cols,
            "window_rows": self.rows,
            "window_fixed_w": self.fixed_w,
            "window_fixed_h": self.fixed_h,
            "window_gap": self.gap,
            "window_margin": self.margin,
            "window_scale": self.scale,
            "window_stretch_last": self.stretch_last,
            "window_borderless": self.borderless,
            "window_always_on_top": self.always_on_top,
            "window_use_work_area": self.use_work_area,
            "window_label_titles": self.label_titles,
            "window_monitor": self.monitor,
            "window_sort_mode": self.sort_mode,
            "window_min_w": self.min_w,
            "window_min_h": self.min_h,
        }


@dataclass(frozen=True)
class LayoutPlan:
    rects: tuple[Rect, ...]
    overlap: bool
    cols: int
    rows: int
    capacity: int
    area: Rect
    min_w: int
    min_h: int


def grid_size(count: int, area: Rect, settings: LayoutSettings,
              min_w: int, min_h: int) -> tuple[int, int]:
    """Columns/rows for auto mode prefer cells near a 3:2 shape; custom first."""
    if count <= 0:
        return (1, 1)
    gap = max(0, settings.gap)
    if settings.mode == "grid" and (settings.cols > 0 or settings.rows > 0):
        if settings.cols > 0 and settings.rows > 0:
            cols = settings.cols
            rows = settings.rows
            if cols * rows < count:
                rows = (count + cols - 1) // cols
        elif settings.cols > 0:
            cols = settings.cols
            rows = (count + cols - 1) // cols
        else:
            rows = settings.rows
            cols = (count + rows - 1) // rows
        return (max(1, cols), max(1, rows))

    best_feasible = (float("inf"), 1, count)
    best_any = (float("inf"), 1, count)
    for cols in range(1, count + 1):
        rows = (count + cols - 1) // cols
        cell_w = (area.width - gap * (cols - 1)) / cols
        cell_h = (area.height - gap * (rows - 1)) / rows
        if cell_w < 1 or cell_h < 1:
            continue
        empty = cols * rows - count
        score = abs(math.log(cell_w / cell_h) - math.log(1.5)) + 0.05 * empty
        if score < best_any[0] - 1e-9:
            best_any = (score, cols, rows)
        feasible = (min_w <= 0 or cell_w + 0.5 >= min_w) and (
            min_h <= 0 or cell_h + 0.5 >= min_h)
        if feasible and score < best_feasible[0] - 1e-9:
            best_feasible = (score, cols, rows)
    chosen = best_feasible if best_feasible[0] != float("inf") else best_any
    return (chosen[1], chosen[2])


def capacity(area: Rect, settings: LayoutSettings, min_w: int, min_h: int) -> int:
    """How many windows of the minimum size fit without overlap (0 = unknown)."""
    if min_w <= 0 or min_h <= 0:
        return 0
    margin = max(0, settings.margin)
    gap = max(0, settings.gap)
    avail_w = area.width - 2 * margin
    avail_h = area.height - 2 * margin
    cols = max(1, (avail_w + gap) // (min_w + gap)) if avail_w > 0 else 0
    rows = max(1, (avail_h + gap) // (min_h + gap)) if avail_h > 0 else 0
    return cols * rows


def compute_rects(count: int, area: Rect, settings: LayoutSettings,
                  min_w: int | None = None, min_h: int | None = None,
                  ) -> tuple[list[Rect], bool, int, int]:
    """Target visible rectangles for ``count`` windows inside ``area``.

    Returns (rects, overlap, cols, rows). When grid cells would be smaller
    than the smallest window Roblox accepts, windows are spread with overlap
    so each one still shows its own corner.
    """
    eff_min_w, eff_min_h = settings.effective_min()
    if min_w is not None:
        eff_min_w = min_w
    if min_h is not None:
        eff_min_h = min_h
    rects: list[Rect] = []
    if count <= 0:
        return rects, False, 0, 0
    margin = max(0, settings.margin)
    inner = Rect(area.left + margin, area.top + margin,
                 area.right - margin, area.bottom - margin)
    if inner.width < 100 or inner.height < 100:
        inner = area
    gap = max(0, settings.gap)

    if settings.mode == "fixed":
        fixed_w = max(200, settings.fixed_w, eff_min_w)
        fixed_h = max(150, settings.fixed_h, eff_min_h)
        x, y, offset = inner.left, inner.top, 0
        overlap = False
        cols_seen = 1
        for index in range(count):
            if x + fixed_w > inner.right and x > inner.left + offset:
                x = inner.left + offset
                y += fixed_h + gap
                cols_seen = max(cols_seen, index)
            if y + fixed_h > inner.bottom and y > inner.top + offset:
                offset += 32
                x = inner.left + offset
                y = inner.top + offset
                overlap = True
            rects.append(Rect(x, y, x + fixed_w, y + fixed_h))
            x += fixed_w + gap
        rows_seen = (count + max(1, cols_seen) - 1) // max(1, cols_seen)
        return rects, overlap, max(1, cols_seen), rows_seen

    cols, rows = grid_size(count, inner, settings, eff_min_w, eff_min_h)
    cell_w = (inner.width - gap * (cols - 1)) / cols
    cell_h = (inner.height - gap * (rows - 1)) / rows
    used_rows = (count + cols - 1) // cols

    if cell_w + 0.5 >= eff_min_w and cell_h + 0.5 >= eff_min_h:
        scale = min(100, max(20, settings.scale))
        for index in range(count):
            row, col = divmod(index, cols)
            cols_this_row = cols
            if settings.stretch_last and row == used_rows - 1:
                in_row = count - row * cols
                if 0 < in_row < cols:
                    cols_this_row = in_row
            top = inner.top + round(row * (inner.height + gap) / rows)
            bottom = inner.top + round((row + 1) * (inner.height + gap) / rows) - gap
            left = inner.left + round(col * (inner.width + gap) / cols_this_row)
            right = inner.left + round((col + 1) * (inner.width + gap) / cols_this_row) - gap
            cell = Rect(left, top, right, bottom)
            if scale < 100:
                width = max(eff_min_w, cell.width * scale // 100)
                height = max(eff_min_h, cell.height * scale // 100)
                width = min(width, cell.width)
                height = min(height, cell.height)
                left2 = cell.left + (cell.width - width) // 2
                top2 = cell.top + (cell.height - height) // 2
                cell = Rect(left2, top2, left2 + width, top2 + height)
            rects.append(cell)
        return rects, False, cols, rows

    overlap_w = max(eff_min_w, 200)
    overlap_h = max(eff_min_h, 150)
    for index in range(count):
        row, col = divmod(index, cols)
        x = (inner.left + round(col * (inner.width - overlap_w) / (cols - 1))
             if cols > 1 and inner.width > overlap_w else inner.left)
        y = (inner.top + round(row * (inner.height - overlap_h) / (rows - 1))
             if rows > 1 and inner.height > overlap_h else inner.top)
        rects.append(Rect(x, y, x + overlap_w, y + overlap_h))
    return rects, True, cols, rows


def plan_layout(count: int, area: Rect, settings: LayoutSettings) -> LayoutPlan:
    min_w, min_h = settings.effective_min()
    rects, overlap, cols, rows = compute_rects(count, area, settings, min_w, min_h)
    return LayoutPlan(
        rects=tuple(rects), overlap=overlap, cols=cols, rows=rows,
        capacity=capacity(area, settings, min_w, min_h), area=area,
        min_w=min_w, min_h=min_h,
    )


@dataclass(frozen=True)
class ProcessInfo:
    pid: int
    name: str


@dataclass(frozen=True)
class RawWindow:
    hwnd: int
    pid: int
    title: str = ""
    rect: Rect | None = None
    minimized: bool = False
    zoomed: bool = False
    visible: bool = True
    owner: bool = False


@dataclass(frozen=True)
class WindowInfo:
    hwnd: int
    pid: int
    title: str = ""
    rect: Rect | None = None
    minimized: bool = False
    zoomed: bool = False

    @property
    def has_window(self) -> bool:
        return self.hwnd != 0

    @property
    def label(self) -> str:
        size = f"{self.rect.width}x{self.rect.height} " if self.rect else ""
        return f"PID {self.pid}  {size}{self.title}".strip()


def sort_windows(windows: list[WindowInfo], sort_mode: str,
                 names: dict[int, str] | None = None) -> list[WindowInfo]:
    if sort_mode == "pid":
        return sorted(windows, key=lambda w: w.pid)
    if sort_mode == "name":
        names = names or {}
        return sorted(windows, key=lambda w: ((names.get(w.pid) or "").casefold(), w.pid))
    return list(windows)


# ---------------------------------------------------------------------------
# Win32 backend
# ---------------------------------------------------------------------------

class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", _POINT), ("mouseData", ctypes.c_uint32),
                ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t)]


class _KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("vkCode", ctypes.c_uint32), ("scanCode", ctypes.c_uint32),
                ("flags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t)]


class _MSG(ctypes.Structure):
    _fields_ = [("hwnd", ctypes.c_void_p), ("message", ctypes.c_uint32),
                ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_size_t),
                ("time", ctypes.c_uint32), ("pt", _POINT),
                ("lPrivate", ctypes.c_uint32)]


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int32), ("top", ctypes.c_int32),
                ("right", ctypes.c_int32), ("bottom", ctypes.c_int32)]


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("rcMonitor", _RECT),
                ("rcWork", _RECT), ("dwFlags", ctypes.c_uint32),
                ("szDevice", ctypes.c_wchar * 32)]


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_uint32), ("cntUsage", ctypes.c_uint32),
                ("th32ProcessID", ctypes.c_uint32), ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_uint32), ("cntThreads", ctypes.c_uint32),
                ("th32ParentProcessID", ctypes.c_uint32), ("pcPriClassBase", ctypes.c_int32),
                ("dwFlags", ctypes.c_uint32), ("szExeFile", ctypes.c_wchar * 260)]


class _PROCESS_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [("Reserved1", ctypes.c_void_p), ("PebBaseAddress", ctypes.c_void_p),
                ("Reserved2_1", ctypes.c_void_p), ("Reserved2_2", ctypes.c_void_p),
                ("UniqueProcessId", ctypes.c_void_p), ("Reserved3", ctypes.c_void_p)]


class _UNICODE_STRING(ctypes.Structure):
    _fields_ = [("Length", ctypes.c_ushort), ("MaximumLength", ctypes.c_ushort),
                ("Buffer", ctypes.c_void_p)]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32),
                ("mouseData", ctypes.c_uint32), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_ushort), ("wScan", ctypes.c_ushort),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32),
                ("dwExtraInfo", ctypes.c_size_t)]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", ctypes.c_uint32), ("wParamL", ctypes.c_ushort),
                ("wParamH", ctypes.c_ushort)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


class _PROCESS_MEMORY_COUNTERS(ctypes.Structure):
    _fields_ = [("cb", ctypes.c_uint32), ("PageFaultCount", ctypes.c_uint32),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


if sys.platform.startswith("win"):
    _WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    _MONENUMPROC = ctypes.WINFUNCTYPE(
        ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(_RECT), ctypes.c_void_p)
else:  # pragma: no cover - definitions only exercised on Windows
    _WNDENUMPROC = None  # type: ignore[assignment]
    _MONENUMPROC = None  # type: ignore[assignment]


class _DpiScope:
    """Per-thread PER_MONITOR_AWARE_V2 so coordinates are physical pixels."""

    def __init__(self, backend: Win32Backend):
        self._backend = backend
        self._old = None

    def __enter__(self):
        user32 = self._backend._user32
        if user32 is not None:
            try:
                self._old = user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:
                self._old = None
        return self

    def __exit__(self, *_exc):
        if self._backend._user32 is not None and self._old:
            try:
                self._backend._user32.SetThreadDpiAwarenessContext(self._old)
            except Exception:  # noqa: S110
                pass
        return False


def _configure_function(lib, name, argtypes, restype):
    """Đặt argtypes/restype cho một hàm Win32 nếu DLL có xuất hàm đó.

    Trả về hàm đã cấu hình, hoặc None khi DLL không có hàm này. Nhờ vậy
    một hàm thiếu trên máy người dùng chỉ làm mất đúng tính năng đó, thay
    vì làm hỏng toàn bộ backend rồi bị UI báo sai là "chỉ có trên Windows"
    ngay cả khi đang chạy Windows."""
    fn = getattr(lib, name, None)
    if fn is None:
        return None
    fn.argtypes = argtypes
    fn.restype = restype
    return fn


class Win32Backend:
    """Real Win32 implementation. Inert (all no-ops) off Windows."""

    def __init__(self, sleep: Callable[[float], None] = time.sleep):
        self.sleep = sleep
        self._user32 = None
        self._kernel32 = None
        self._dwmapi = None
        self._ntdll = None
        self.init_error = ""
        self._missing_functions: tuple[str, ...] = ()
        self._mirror_thread: threading.Thread | None = None
        self._mirror_worker_thread: threading.Thread | None = None
        self._mirror_proc = None
        self._mirror_hooks: dict[str, int] = {}
        self._mirror_provider = None
        self._mirror_queue: queue.Queue | None = None
        self._mirror_stop: threading.Event | None = None
        self._mirror_thread_id = 0
        self._mirror_error = ""
        self._mirror_mode = "focus"
        self._mirror_stats_count = 0
        self._mirror_refresh_ms = 0
        self._mirror_held_keys: dict[int, tuple[int, bool]] = {}
        self._mirror_held_buttons: dict[int, int] = {}
        self._mirror_last_source = 0
        self._mirror_last_sweep = 0.0
        self._mirror_last_point = None
        self._mirror_last_targets: list[int] = []
        self._mirror_key_retry_after: dict[int, float] = {}
        self._mirror_dropped_count = 0
        if sys.platform.startswith("win"):
            errors: list[str] = []

            def _load(dll_name: str, **kwargs):
                try:
                    return ctypes.WinDLL(dll_name, **kwargs)
                except Exception as exc:
                    errors.append(f"{dll_name}: {exc}")
                    return None

            self._user32 = _load("user32", use_last_error=True)
            self._kernel32 = _load("kernel32", use_last_error=True)
            self._dwmapi = _load("dwmapi", use_last_error=True)
            self._ntdll = _load("ntdll")
            if self._user32 is not None and self._kernel32 is not None:
                try:
                    self._configure_api()
                except Exception as exc:
                    errors.append(f"configure: {exc}")
            if errors:
                self.init_error = "; ".join(errors)

    @property
    def available(self) -> bool:
        return self._user32 is not None and self._kernel32 is not None

    def _configure_api(self) -> None:
        missing: list[str] = []

        def setup(lib, name, argtypes, restype) -> None:
            if _configure_function(lib, name, argtypes, restype) is None:
                missing.append(name)

        u = self._user32
        if u is not None:
            setup(u, "SetThreadDpiAwarenessContext", [ctypes.c_void_p], ctypes.c_void_p)
            setup(u, "EnumWindows", [_WNDENUMPROC, ctypes.c_void_p], ctypes.c_bool)
            setup(u, "GetWindowThreadProcessId",
                  [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)], ctypes.c_uint32)
            setup(u, "IsWindowVisible", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "IsWindow", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "IsIconic", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "IsZoomed", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "GetWindow", [ctypes.c_void_p, ctypes.c_uint32], ctypes.c_void_p)
            setup(u, "GetWindowRect", [ctypes.c_void_p, ctypes.POINTER(_RECT)], ctypes.c_bool)
            setup(u, "SetWindowPos",
                  [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_int32,
                   ctypes.c_int32, ctypes.c_int32, ctypes.c_uint32], ctypes.c_bool)
            setup(u, "ShowWindow", [ctypes.c_void_p, ctypes.c_int32], ctypes.c_bool)
            setup(u, "SetForegroundWindow", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "GetForegroundWindow", [], ctypes.c_void_p)
            setup(u, "BringWindowToTop", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "GetWindowLongW", [ctypes.c_void_p, ctypes.c_int32], ctypes.c_int32)
            setup(u, "SetWindowLongW",
                  [ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32], ctypes.c_int32)
            setup(u, "GetWindowTextW",
                  [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int], ctypes.c_int)
            setup(u, "SendMessageTimeoutW",
                  [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_wchar_p,
                   ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)], ctypes.c_void_p)
            setup(u, "PostMessageW",
                  [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p],
                  ctypes.c_bool)
            setup(u, "EnumDisplayMonitors",
                  [ctypes.c_void_p, ctypes.c_void_p, _MONENUMPROC, ctypes.c_void_p],
                  ctypes.c_bool)
            setup(u, "GetMonitorInfoW",
                  [ctypes.c_void_p, ctypes.POINTER(_MONITORINFOEXW)], ctypes.c_bool)
            setup(u, "GetCursorPos", [ctypes.POINTER(ctypes.c_int32 * 2)], ctypes.c_bool)
            setup(u, "SetCursorPos", [ctypes.c_int32, ctypes.c_int32], ctypes.c_bool)
            setup(u, "AttachThreadInput",
                  [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_bool], ctypes.c_bool)
            setup(u, "MapVirtualKeyW", [ctypes.c_uint32, ctypes.c_uint32], ctypes.c_uint32)
            setup(u, "SendInput",
                  [ctypes.c_uint32, ctypes.POINTER(_INPUT), ctypes.c_int], ctypes.c_uint32)
            # Input mirroring ("link" windows): low-level hooks + posted input.
            setup(u, "SetWindowsHookExW",
                  [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32],
                  ctypes.c_void_p)
            setup(u, "UnhookWindowsHookEx", [ctypes.c_void_p], ctypes.c_bool)
            setup(u, "CallNextHookEx",
                  [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_size_t],
                  ctypes.c_ssize_t)
            setup(u, "GetMessageW",
                  [ctypes.POINTER(_MSG), ctypes.c_void_p, ctypes.c_uint32,
                   ctypes.c_uint32], ctypes.c_int)
            setup(u, "PostThreadMessageW",
                  [ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
                   ctypes.c_void_p], ctypes.c_bool)
            setup(u, "ScreenToClient",
                  [ctypes.c_void_p, ctypes.POINTER(_POINT)], ctypes.c_bool)
            setup(u, "GetClientRect",
                  [ctypes.c_void_p, ctypes.POINTER(_RECT)], ctypes.c_bool)
            setup(u, "ClientToScreen",
                  [ctypes.c_void_p, ctypes.POINTER(_POINT)], ctypes.c_bool)
            setup(u, "GetSystemMetrics", [ctypes.c_int], ctypes.c_int)
        if self._dwmapi is not None:
            setup(self._dwmapi, "DwmGetWindowAttribute",
                  [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32],
                  ctypes.c_int32)
        k = self._kernel32
        if k is not None:
            setup(k, "CreateToolhelp32Snapshot", [ctypes.c_uint32, ctypes.c_uint32],
                  ctypes.c_void_p)
            setup(k, "Process32FirstW",
                  [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)], ctypes.c_bool)
            setup(k, "Process32NextW",
                  [ctypes.c_void_p, ctypes.POINTER(_PROCESSENTRY32W)], ctypes.c_bool)
            setup(k, "CloseHandle", [ctypes.c_void_p], ctypes.c_bool)
            setup(k, "OpenProcess", [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32],
                  ctypes.c_void_p)
            setup(k, "ReadProcessMemory",
                  [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                   ctypes.POINTER(ctypes.c_size_t)], ctypes.c_bool)
            setup(k, "SetPriorityClass", [ctypes.c_void_p, ctypes.c_uint32], ctypes.c_bool)
            setup(k, "EmptyWorkingSet", [ctypes.c_void_p], ctypes.c_bool)
            setup(k, "GetCurrentThreadId", [], ctypes.c_uint32)
            setup(k, "GetModuleHandleW", [ctypes.c_wchar_p], ctypes.c_void_p)
            mem_args = [ctypes.c_void_p, ctypes.POINTER(_PROCESS_MEMORY_COUNTERS),
                        ctypes.c_uint32]
            get_mem = (_configure_function(k, "K32GetProcessMemoryInfo", mem_args,
                                           ctypes.c_bool)
                       or _configure_function(k, "GetProcessMemoryInfo", mem_args,
                                              ctypes.c_bool))
            if get_mem is not None:
                self._get_process_memory_info = get_mem
            else:
                missing.append("GetProcessMemoryInfo")
        if self._ntdll is not None:
            setup(self._ntdll, "NtQueryInformationProcess",
                  [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32,
                   ctypes.POINTER(ctypes.c_uint32)], ctypes.c_int32)
        self._missing_functions = tuple(missing)
    # -- DPI --------------------------------------------------------------
    def dpi_scope(self):
        if not self.available:
            return nullcontext()
        return _DpiScope(self)

    # -- processes ----------------------------------------------------------
    def list_processes(self) -> list[ProcessInfo]:
        if not self.available:
            return []
        snapshot = self._kernel32.CreateToolhelp32Snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
        invalid = ctypes.c_void_p(-1).value
        if not snapshot or snapshot == invalid:
            return []
        result: list[ProcessInfo] = []
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            if self._kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
                while True:
                    result.append(ProcessInfo(int(entry.th32ProcessID), entry.szExeFile or ""))
                    if not self._kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                        break
                    if len(result) >= 8192:
                        break
        finally:
            self._kernel32.CloseHandle(snapshot)
        return result

    def roblox_pids(self) -> list[int]:
        return [p.pid for p in self.list_processes()
                if p.name.casefold() == ROBLOX_EXE_NAME]

    def process_command_line(self, pid: int) -> str:
        """Best-effort command line via the PEB; "" when unavailable.

        Used to match a window to an account by its browser-tracker id.
        Every failure is quiet — callers fall back to launch-order adoption.
        """
        if not self.available or not pid:
            return ""
        process_query = 0x0400
        process_vm_read = 0x0010
        handle = self._kernel32.OpenProcess(process_query | process_vm_read, False, pid)
        if not handle:
            return ""
        try:
            basic = _PROCESS_BASIC_INFORMATION()
            status = self._ntdll.NtQueryInformationProcess(
                handle, 0, ctypes.byref(basic), ctypes.sizeof(basic), None)
            if status != 0 or not basic.PebBaseAddress:
                return ""

            def read_memory(address: int, size: int) -> bytes:
                buffer = ctypes.create_string_buffer(size)
                read = ctypes.c_size_t(0)
                ok = self._kernel32.ReadProcessMemory(
                    handle, ctypes.c_void_p(address), buffer, size, ctypes.byref(read))
                return buffer.raw[:read.value] if ok else b""

            params_ptr = ctypes.c_void_p()
            raw = read_memory(basic.PebBaseAddress + 0x20, ctypes.sizeof(params_ptr))
            if len(raw) < ctypes.sizeof(params_ptr):
                return ""
            params_ptr.value = ctypes.c_void_p.from_buffer_copy(raw).value
            if not params_ptr.value:
                return ""
            raw = read_memory(params_ptr.value + 0x70, ctypes.sizeof(_UNICODE_STRING))
            if len(raw) < ctypes.sizeof(_UNICODE_STRING):
                return ""
            command = _UNICODE_STRING.from_buffer_copy(raw)
            if not command.Buffer or command.Length == 0 or command.Length > 32768:
                return ""
            data = read_memory(command.Buffer, command.Length)
            return data.decode("utf-16-le", "replace")
        except Exception:
            return ""
        finally:
            self._kernel32.CloseHandle(handle)

    def set_process_priority(self, pid: int, level: str) -> bool:
        if not self.available or level not in _PRIORITY_CLASS:
            return False
        handle = self._kernel32.OpenProcess(0x0200 | 0x1000, False, pid)  # SET_INFORMATION|QUERY_LIMITED
        if not handle:
            return False
        try:
            return bool(self._kernel32.SetPriorityClass(handle, _PRIORITY_CLASS[level]))
        finally:
            self._kernel32.CloseHandle(handle)

    def process_working_set(self, pid: int) -> int | None:
        if not self.available or not hasattr(self, "_get_process_memory_info"):
            return None
        handle = self._kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            counters = _PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            if self._get_process_memory_info(handle, ctypes.byref(counters), counters.cb):
                return int(counters.WorkingSetSize)
            return None
        finally:
            self._kernel32.CloseHandle(handle)

    def empty_working_set(self, pid: int) -> bool:
        if not self.available:
            return False
        handle = self._kernel32.OpenProcess(0x0200 | 0x0400, False, pid)
        if not handle:
            return False
        try:
            return bool(self._kernel32.EmptyWorkingSet(handle))
        finally:
            self._kernel32.CloseHandle(handle)

    # -- windows ------------------------------------------------------------
    def enum_top_windows(self) -> list[RawWindow]:
        if not self.available:
            return []
        found: list[RawWindow] = []

        def callback(hwnd, _lparam) -> bool:
            pid = ctypes.c_uint32(0)
            self._user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            buffer = ctypes.create_unicode_buffer(512)
            self._user32.GetWindowTextW(hwnd, buffer, 512)
            owner = self._user32.GetWindow(hwnd, GW_OWNER)
            found.append(RawWindow(
                hwnd=int(ctypes.cast(hwnd, ctypes.c_void_p).value or 0),
                pid=int(pid.value),
                title=buffer.value or "",
                rect=self.window_rect(int(ctypes.cast(hwnd, ctypes.c_void_p).value or 0)),
                minimized=bool(self._user32.IsIconic(hwnd)),
                zoomed=bool(self._user32.IsZoomed(hwnd)),
                visible=bool(self._user32.IsWindowVisible(hwnd)),
                owner=bool(owner),
            ))
            return True

        proc = _WNDENUMPROC(callback)
        self._user32.EnumWindows(proc, None)
        return found

    def _frame_delta(self, hwnd: int) -> tuple[int, int, int, int]:
        if not self.available or not hwnd:
            return (0, 0, 0, 0)
        window_rect = _RECT()
        frame_rect = _RECT()
        if not self._user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(window_rect)):
            return (0, 0, 0, 0)
        if self._dwmapi.DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS,
                ctypes.byref(frame_rect), ctypes.sizeof(frame_rect)) != 0:
            return (0, 0, 0, 0)
        left = frame_rect.left - window_rect.left
        top = frame_rect.top - window_rect.top
        right = window_rect.right - frame_rect.right
        bottom = window_rect.bottom - frame_rect.bottom
        if min(left, top, right, bottom) < 0 or max(left, top, right, bottom) > 40:
            return (0, 0, 0, 0)
        return (left, top, right, bottom)

    def window_rect(self, hwnd: int) -> Rect | None:
        """Visible rectangle (without the invisible resize border)."""
        if not self.available or not hwnd or not self._user32.IsWindow(ctypes.c_void_p(hwnd)):
            return None
        raw = _RECT()
        if not self._user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(raw)):
            return None
        dl, dt, dr, db = self._frame_delta(hwnd)
        return Rect(raw.left + dl, raw.top + dt, raw.right - dr, raw.bottom - db)

    def is_window(self, hwnd: int) -> bool:
        return bool(self.available and hwnd and self._user32.IsWindow(ctypes.c_void_p(hwnd)))

    def is_iconic(self, hwnd: int) -> bool:
        return bool(self.available and hwnd and self._user32.IsIconic(ctypes.c_void_p(hwnd)))

    def show_window(self, hwnd: int, command: int) -> bool:
        if not self.available or not hwnd:
            return False
        return bool(self._user32.ShowWindow(ctypes.c_void_p(hwnd), command))

    def get_window_style(self, hwnd: int, index: int) -> int:
        if not self.available or not hwnd:
            return 0
        return int(self._user32.GetWindowLongW(ctypes.c_void_p(hwnd), index))

    def set_window_style(self, hwnd: int, index: int, value: int) -> bool:
        if not self.available or not hwnd:
            return False
        self._user32.SetWindowLongW(ctypes.c_void_p(hwnd), index, ctypes.c_int32(value))
        return True

    def frame_changed(self, hwnd: int) -> bool:
        if not self.available or not hwnd:
            return False
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
        return bool(self._user32.SetWindowPos(
            ctypes.c_void_p(hwnd), None, 0, 0, 0, 0, flags))

    def place_window(self, hwnd: int, target: Rect, *, insert_after: str = "none",
                     to_front: bool = True) -> Rect:
        """Move/resize to ``target`` (visible coords); returns the real rect."""
        if not self.available or not hwnd:
            return target
        dl, dt, dr, db = self._frame_delta(hwnd)
        flags = SWP_NOACTIVATE | SWP_SHOWWINDOW | SWP_NOSENDCHANGING
        after = None
        if insert_after == "topmost":
            after = ctypes.c_void_p(-1)
        elif insert_after == "notopmost":
            after = ctypes.c_void_p(-2)
        elif not to_front:
            flags |= SWP_NOZORDER
        self._user32.SetWindowPos(
            ctypes.c_void_p(hwnd), after, target.left - dl, target.top - dt,
            target.width + dl + dr, target.height + dt + db, flags)
        actual = self.window_rect(hwnd)
        return actual if actual is not None else target

    def foreground_window(self) -> int:
        if not self.available:
            return 0
        handle = self._user32.GetForegroundWindow()
        return int(handle or 0) if not isinstance(handle, int) else handle

    def force_foreground(self, hwnd: int) -> bool:
        if not self.available or not hwnd:
            return False
        if self.foreground_window() == hwnd:
            return True
        foreground = self._user32.GetForegroundWindow()
        fg_thread = 0
        if foreground:
            pid = ctypes.c_uint32(0)
            fg_thread = int(self._user32.GetWindowThreadProcessId(
                foreground, ctypes.byref(pid)) or 0)
        me = int(self._kernel32.GetCurrentThreadId())
        attached = bool(fg_thread and fg_thread != me
                        and self._user32.AttachThreadInput(me, fg_thread, True))
        try:
            self._user32.BringWindowToTop(ctypes.c_void_p(hwnd))
            self._user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
        finally:
            if attached:
                self._user32.AttachThreadInput(me, fg_thread, False)
        return self.foreground_window() == hwnd

    def set_window_text(self, hwnd: int, text: str) -> bool:
        if not self.available or not hwnd:
            return False
        result = ctypes.c_void_p()
        returned = self._user32.SendMessageTimeoutW(
            ctypes.c_void_p(hwnd), WM_SETTEXT, None, text,
            SMTO_ABORTIFHUNG, 500, ctypes.byref(result))
        return bool(returned)

    def post_close(self, hwnd: int) -> bool:
        if not self.available or not hwnd:
            return False
        return bool(self._user32.PostMessageW(ctypes.c_void_p(hwnd), WM_CLOSE, None, None))

    # -- monitors -------------------------------------------------------------
    def list_monitors(self) -> list[MonitorDesc]:
        if not self.available:
            return []
        monitors: list[MonitorDesc] = []

        def callback(hmonitor, _hdc, _rect, _data) -> bool:
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(info)
            if self._user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
                monitors.append(MonitorDesc(
                    device=info.szDevice or "",
                    bounds=Rect(info.rcMonitor.left, info.rcMonitor.top,
                                info.rcMonitor.right, info.rcMonitor.bottom),
                    work=Rect(info.rcWork.left, info.rcWork.top,
                              info.rcWork.right, info.rcWork.bottom),
                    primary=bool(info.dwFlags & 1),
                ))
            return True

        proc = _MONENUMPROC(callback)
        self._user32.EnumDisplayMonitors(None, None, proc, None)
        return monitors

    # -- input (anti-AFK) ------------------------------------------------------
    def cursor_pos(self) -> tuple[int, int] | None:
        if not self.available:
            return None
        point = (ctypes.c_int32 * 2)()
        if self._user32.GetCursorPos(ctypes.byref(point)):
            return (int(point[0]), int(point[1]))
        return None

    def set_cursor_pos(self, x: int, y: int) -> bool:
        if not self.available:
            return False
        return bool(self._user32.SetCursorPos(int(x), int(y)))

    def _send_input(self, events: list[_INPUT]) -> bool:
        if not self.available or not events:
            return False
        array = (_INPUT * len(events))(*events)
        sent = self._user32.SendInput(len(events), array, ctypes.sizeof(_INPUT))
        return sent == len(events)

    def mouse_move_relative(self, dx: int, dy: int) -> bool:
        if not self.available:
            return False
        event = _INPUT()
        event.type = 0  # INPUT_MOUSE
        event.u.mi.dx = int(dx)
        event.u.mi.dy = int(dy)
        event.u.mi.dwFlags = 0x0001  # MOUSEEVENTF_MOVE
        if self._send_input([event]):
            return True
        try:  # legacy fallback (still supported on Windows 10/11)
            mouse_event = self._user32.mouse_event
            mouse_event.argtypes = [ctypes.c_uint32, ctypes.c_int32, ctypes.c_int32,
                                    ctypes.c_size_t, ctypes.c_void_p]
            mouse_event(0x0001, int(dx), int(dy), 0, None)
            return True
        except Exception:
            return False

    def key_press(self, vk: int) -> bool:
        if not self.available or not vk:
            return False
        scan = int(self._user32.MapVirtualKeyW(vk, 0))  # MAPVK_VK_TO_VSC
        down = _INPUT()
        down.type = 1  # INPUT_KEYBOARD
        down.u.ki.wVk = vk
        down.u.ki.wScan = scan
        up = _INPUT()
        up.type = 1
        up.u.ki.wVk = vk
        up.u.ki.wScan = scan
        up.u.ki.dwFlags = 0x0002  # KEYEVENTF_KEYUP
        if self._send_input([down]):
            self.sleep(0.07)
            self._send_input([up])
            return True
        try:  # legacy fallback
            keybd_event = self._user32.keybd_event
            keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint32, ctypes.c_void_p]
            keybd_event(vk, scan, 0, None)
            self.sleep(0.07)
            keybd_event(vk, scan, 0x0002, None)
            return True
        except Exception:
            return False


    # -- input mirroring ("link" windows) -----------------------------------
    # Low-level keyboard/mouse hooks observe real input; while a linked
    # (tracked) Roblox window is in the foreground, a copy of each key press
    # or click is posted to every other linked window at the same relative
    # client position. The user's own input in the focused window is never
    # modified (the hook only enqueues a copy and immediately calls the next
    # hook), injected/synthetic events are ignored, and client messages let
    # background windows receive input without stealing focus.

    def set_input_mirror(self, enabled: bool, provider=None,
                         mode: str = "focus", hold_refresh_ms: int = 0) -> bool:
        """Bật/tắt nhân bản phím+chuột theo trạng thái đang giữ. provider()
        trả tuple HWND các cửa sổ Roblox đã link (UI cấp). mode "focus"
        (mặc định): chuyển focus từng cửa sổ đích rồi gửi SendInput thật —
        Roblox bỏ qua phím dạng PostMessage ở cửa sổ nền. Chỉ edge bấm/thả
        mới phải chuyển cửa sổ (auto-repeat khi giữ phím bị bỏ qua) nên giữ
        W là giữ thật ở mọi cửa sổ đích cho tới khi thả. mode "message":
        PostMessage không chuyển cửa sổ nhưng một số game bỏ qua.
        hold_refresh_ms > 0 (chỉ focus mode): định kỳ gửi lại keydown cho
        các phím đang giữ, phòng trường hợp client xóa phím khi mất focus.
        False nếu backend/hook không sẵn sàng."""
        self._mirror_mode = "focus" if str(mode).lower() == "focus" else "message"
        try:
            self._mirror_refresh_ms = max(0, int(hold_refresh_ms))
        except Exception:
            self._mirror_refresh_ms = 0
        if enabled:
            return self._start_input_mirror(provider)
        self._stop_input_mirror()
        return True

    def input_mirror_active(self) -> bool:
        thread = self._mirror_thread
        return thread is not None and thread.is_alive()

    def input_mirror_stats(self) -> int:
        """Số input event đã nhân bản thành công (để UI hiển thị tiến độ)."""
        return int(self._mirror_stats_count)

    def input_mirror_dropped(self) -> int:
        """Số event bị drop vì hàng đợi đầy (chẩn đoán; 0 khi không có)."""
        return int(getattr(self, "_mirror_dropped_count", 0) or 0)

    def input_mirror_error_text(self) -> str:
        """Lý do cài hook thất bại gần nhất (rỗng nếu không có)."""
        return str(self._mirror_error or "")

    def input_mirror_held(self) -> tuple[int, ...]:
        """VK codes đang được giữ trong các cửa sổ đích (để UI hiển thị)."""
        return tuple(sorted(int(vk) for vk in self._mirror_held_keys))

    def _start_input_mirror(self, provider) -> bool:
        if not self.available or provider is None:
            return False
        if self.input_mirror_active():
            self._mirror_provider = provider
            return True
        required = ["SetWindowsHookExW", "UnhookWindowsHookEx", "CallNextHookEx",
                    "GetMessageW", "PostThreadMessageW", "PostMessageW",
                    "GetForegroundWindow", "ScreenToClient", "GetClientRect",
                    "ClientToScreen", "MapVirtualKeyW"]
        if self._mirror_mode == "focus":
            # Focus-switch delivery also needs real input injection (SendInput)
            # and reliable window activation; fail loudly if any is missing.
            required += ["SendInput", "GetSystemMetrics", "SetForegroundWindow",
                         "BringWindowToTop", "AttachThreadInput",
                         "GetWindowThreadProcessId"]
        missing = [name for name in required
                   if getattr(self._user32, name, None) is None]
        if missing:
            self._mirror_error = ("input mirroring functions unavailable: "
                                  + ", ".join(missing))
            return False
        self._mirror_provider = provider
        self._mirror_error = ""
        self._mirror_held_keys = {}
        self._mirror_held_buttons = {}
        self._mirror_last_source = 0
        self._mirror_last_sweep = 0.0
        self._mirror_last_point = None
        self._mirror_last_targets = []
        self._mirror_key_retry_after = {}
        self._mirror_dropped_count = 0
        self._mirror_queue = queue.Queue(maxsize=512)
        self._mirror_stop = threading.Event()
        ready = threading.Event()
        worker = threading.Thread(target=self._mirror_worker_main,
                                  name="ram-input-mirror-worker", daemon=True)
        hook_thread = threading.Thread(target=self._mirror_hook_main,
                                       args=(ready,),
                                       name="ram-input-mirror-hook", daemon=True)
        self._mirror_worker_thread = worker
        self._mirror_thread = hook_thread
        worker.start()
        hook_thread.start()
        if not ready.wait(timeout=3.0) or self._mirror_error:
            self._stop_input_mirror()
            return False
        return True

    def _stop_input_mirror(self) -> None:
        if self._mirror_stop is not None:
            self._mirror_stop.set()
        thread_id = self._mirror_thread_id
        post = getattr(self._user32, "PostThreadMessageW", None) \
            if self._user32 is not None else None
        if thread_id and post is not None:
            try:
                post(thread_id, WM_QUIT, None, None)
            except Exception:  # noqa: S110 - best-effort thread wakeup
                pass
        for thread in (self._mirror_worker_thread, self._mirror_thread):
            if thread is not None:
                thread.join(timeout=2.0)
        self._mirror_worker_thread = None
        self._mirror_thread = None
        self._mirror_hooks = {}
        self._mirror_proc = None
        self._mirror_thread_id = 0

    def _mirror_hook_main(self, ready: threading.Event) -> None:
        user32 = self._user32
        kernel32 = self._kernel32
        events = self._mirror_queue
        hooks: dict[str, int] = {}

        def _enqueue(item) -> None:
            try:
                events.put_nowait(item)
            except Exception:  # queue full: drop copy, input unaffected
                self._mirror_dropped_count = int(
                    getattr(self, "_mirror_dropped_count", 0) or 0) + 1

        buttons_down = [0]  # số nút chuột đang giữ (chỉ enqueue move khi kéo)

        def _proc(code, wparam, lparam):
            try:
                if code == HC_ACTION and events is not None:
                    if wparam in (WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP):
                        data = ctypes.cast(
                            lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                        if not (data.flags & LLKHF_INJECTED):
                            _enqueue(("key", int(data.vkCode), int(data.scanCode),
                                      int(data.flags),
                                      wparam in (WM_KEYUP, WM_SYSKEYUP),
                                      wparam in (WM_SYSKEYDOWN, WM_SYSKEYUP)))
                    elif wparam == WM_MOUSEMOVE:
                        if buttons_down[0] > 0:
                            data = ctypes.cast(
                                lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                            if not (data.flags & LLMHF_INJECTED):
                                _enqueue(("mouse", int(wparam), int(data.pt.x),
                                          int(data.pt.y), int(data.mouseData)))
                    elif wparam in _MOUSE_MIRROR_STATES or wparam in (
                            WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP,
                            WM_XBUTTONDOWN, WM_XBUTTONUP, WM_MOUSEWHEEL):
                        data = ctypes.cast(
                            lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                        if not (data.flags & LLMHF_INJECTED):
                            if wparam in _MOUSE_MIRROR_STATES or \
                                    wparam == WM_XBUTTONDOWN:
                                buttons_down[0] += 1
                            elif wparam in (WM_LBUTTONUP, WM_RBUTTONUP,
                                            WM_MBUTTONUP, WM_XBUTTONUP):
                                buttons_down[0] = max(0, buttons_down[0] - 1)
                            _enqueue(("mouse", int(wparam), int(data.pt.x),
                                      int(data.pt.y), int(data.mouseData)))
            except Exception:  # noqa: S110 - hook must always call next
                pass
            handle = hooks.get("mouse" if wparam >= WM_MOUSEMOVE else "key")
            return user32.CallNextHookEx(handle, code, wparam, lparam)

        callback_type = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
        proc = callback_type(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t,
                             ctypes.c_size_t)(_proc)
        self._mirror_proc = proc
        if kernel32 is not None and getattr(kernel32, "GetCurrentThreadId", None):
            self._mirror_thread_id = int(kernel32.GetCurrentThreadId())
        get_module = getattr(kernel32, "GetModuleHandleW", None) \
            if kernel32 is not None else None
        hmod = get_module(None) if get_module is not None else None
        hooks["key"] = int(user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, proc, hmod, 0) or 0)
        hooks["mouse"] = int(user32.SetWindowsHookExW(
            WH_MOUSE_LL, proc, hmod, 0) or 0)
        if not hooks["key"] or not hooks["mouse"]:
            self._mirror_error = "SetWindowsHookExW failed"
            for handle in hooks.values():
                if handle:
                    user32.UnhookWindowsHookEx(handle)
            ready.set()
            return
        self._mirror_hooks = hooks
        ready.set()
        message = _MSG()
        while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
            pass
        for handle in hooks.values():
            user32.UnhookWindowsHookEx(handle)

    def _mirror_worker_main(self) -> None:
        events = self._mirror_queue
        stop = self._mirror_stop
        while stop is None or not stop.is_set():
            refresh_ms = int(getattr(self, "_mirror_refresh_ms", 0) or 0)
            timeout = 0.05 if (refresh_ms > 0 and self._mirror_held_keys) else 0.25
            try:
                event = events.get(timeout=timeout)
            except Exception:  # queue timeout is the sweep wakeup
                self._mirror_maybe_sweep()
                continue
            try:
                self._dispatch_mirror_event(event)
            except Exception:  # noqa: S110 - one bad event must not kill mirroring
                pass
        try:
            self._mirror_flush_held()  # thả sạch phím/nút đang giữ trước khi dừng
        except Exception:  # noqa: S110 - shutdown cleanup is best-effort
            pass

    def _dispatch_mirror_event(self, event) -> None:
        resolved = self._mirror_resolve()
        if resolved is None:
            return
        source, targets, live = resolved
        if event[0] == "key":
            self._mirror_dispatch_key(event, source, targets, live)
        elif event[0] == "mouse":
            self._mirror_dispatch_mouse(event, source, targets, live)

    def _mirror_resolve(self):
        """(source, targets, live) cho đợt delivery, hoặc None khi không có
        đích nào. source là cửa sổ tracked đang foreground; nếu người dùng
        đã chuyển sang app khác giữa lúc giữ phím thì dùng cửa sổ nguồn gần
        nhất để edge nhả phím vẫn được dọn sạch — live=False chỉ ra trường
        hợp đó: chỉ edge *bắt đầu* trong cửa sổ nguồn mới được mirror tiếp,
        còn edge nhả của phím đã mirror thì luôn dọn."""
        provider = self._mirror_provider
        if provider is None:
            return None
        try:
            hwnds = [int(hwnd) for hwnd in provider() if hwnd]
        except Exception:
            return None
        if len(hwnds) < 2:
            # Không còn đích nào: trạng thái giữ không ai nhận nữa, xóa để khi
            # cửa sổ thứ hai mở lại, keydown (repeat) kế tiếp tự đồng bộ lại.
            self._mirror_held_keys.clear()
            self._mirror_held_buttons.clear()
            return None
        foreground = int(self._user32.GetForegroundWindow() or 0)
        if foreground in hwnds:
            self._mirror_last_source = foreground
            targets = [h for h in hwnds if h != foreground]
            self._mirror_last_targets = list(targets)
            return foreground, targets, True
        if self._mirror_last_source in hwnds:
            source = int(self._mirror_last_source)
            targets = [h for h in hwnds if h != source]
            self._mirror_last_targets = list(targets)
            return source, targets, False
        return None

    def _restore_mirror_source(self, source: int) -> None:
        """Sau khi gửi SendInput cho các cửa sổ đích, trả focus về cửa sổ gốc."""
        try:
            if int(self._user32.GetForegroundWindow() or 0) != int(source):
                self.force_foreground(int(source))
        except Exception:  # noqa: S110 - restoring focus is best-effort
            pass

    def _mirror_key_event(self, vk: int, scan_code: int,
                          extended: bool, key_up: bool):
        """Một _INPUT phím thật (scan-code) cho keyboard batch."""
        event = _INPUT()
        event.type = INPUT_KEYBOARD
        event.u.ki.wVk = int(vk)
        event.u.ki.wScan = int(scan_code) & 0xFFFF
        flags = KEYEVENTF_SCANCODE
        if extended:
            flags |= KEYEVENTF_EXTENDEDKEY
        if key_up:
            flags |= KEYEVENTF_KEYUP
        event.u.ki.dwFlags = flags
        event.u.ki.time = 0
        event.u.ki.dwExtraInfo = 0
        return event

    def _mirror_mouse_event(self, screen_x: int, screen_y: int,
                            flags: int, data: int = 0):
        """Một _INPUT chuột tuyệt đối tới điểm màn hình cho trước."""
        user32 = self._user32
        origin_x = int(user32.GetSystemMetrics(SM_XVIRTUALSCREEN))
        origin_y = int(user32.GetSystemMetrics(SM_YVIRTUALSCREEN))
        width = int(user32.GetSystemMetrics(SM_CXVIRTUALSCREEN))
        height = int(user32.GetSystemMetrics(SM_CYVIRTUALSCREEN))
        norm_x, norm_y = mirror_absolute_point(
            screen_x, screen_y, origin_x, origin_y, width, height)
        event = _INPUT()
        event.type = INPUT_MOUSE
        event.u.mi.dx = norm_x
        event.u.mi.dy = norm_y
        event.u.mi.mouseData = int(data) & 0xFFFF
        event.u.mi.dwFlags = (int(flags) | MOUSEEVENTF_ABSOLUTE
                              | MOUSEEVENTF_VIRTUALDESK)
        event.u.mi.time = 0
        event.u.mi.dwExtraInfo = 0
        return event

    def _mirror_focus_keys(self, source: int, targets, keys) -> int:
        """Gửi một đợt phím (edge đơn, sweep giữ phím, hoặc xả nhả khi dừng)
        tới từng cửa sổ đích: foreground -> SendInput cả đợt một lần -> cửa
        sổ tiếp theo -> trả focus về nguồn. Chỉ được gọi khi trạng thái thật
        thay đổi nên thực tế không nhấp nháy liên tục."""
        events = [self._mirror_key_event(vk, scan, extended, key_up)
                  for vk, scan, extended, key_up in keys]
        if not events:
            return 0
        delivered = 0
        for target in targets:
            if self.force_foreground(int(target)) and self._send_input(events):
                delivered += 1
        if delivered:
            self._restore_mirror_source(source)
            self._mirror_stats_count += delivered
            self._mirror_last_sweep = time.monotonic()
        return delivered

    def _mirror_focus_points(self, mapped) -> list[tuple[int, int, int]]:
        """Client points -> screen points (cho SendInput tuyệt đối)."""
        points = []
        for target, dst_x, dst_y in mapped:
            point = _POINT(dst_x, dst_y)
            if self._user32.ClientToScreen(target, ctypes.byref(point)):
                points.append((int(target), int(point.x), int(point.y)))
        return points

    def _mirror_focus_mouse(self, source: int, points, flag_data_pairs) -> int:
        """Click/cuộn [move, button...] một nhịp nguyên tử cho từng cửa sổ
        đích; con trỏ vật lý luôn được trả về đúng vị trí trước khi mirror."""
        cursor = self.cursor_pos()
        delivered = 0
        try:
            for target, screen_x, screen_y in points:
                if not self.force_foreground(int(target)):
                    continue
                events = [self._mirror_mouse_event(screen_x, screen_y, 0, 0)]
                events += [self._mirror_mouse_event(screen_x, screen_y, flags, data)
                           for flags, data in flag_data_pairs]
                if self._send_input(events):
                    delivered += 1
        finally:
            if delivered:
                self._restore_mirror_source(source)
                self._mirror_stats_count += delivered
                self._mirror_last_sweep = time.monotonic()
            if cursor is not None:
                self.set_cursor_pos(int(cursor[0]), int(cursor[1]))
        return delivered

    def _mirror_post_key(self, targets, vk: int, scan_code: int,
                         extended: bool, key_up: bool, system: bool) -> int:
        """PostMessage một edge phím tới các cửa sổ đích (message mode)."""
        user32 = self._user32
        lparam = mirror_key_lparam(scan_code, extended, key_up)
        if key_up and system:
            message = WM_SYSKEYUP
        elif key_up:
            message = WM_KEYUP
        elif system:
            message = WM_SYSKEYDOWN
        else:
            message = WM_KEYDOWN
        delivered = 0
        for target in targets:
            user32.PostMessageW(target, message, vk, lparam)
            delivered += 1
        if not key_up and not system:
            char_code = mirror_char_for_vk(vk)
            if char_code:
                for target in targets:
                    user32.PostMessageW(target, WM_CHAR, char_code, lparam)
        return delivered

    def _mirror_mk_state(self) -> int:
        """MK_* tổng hợp từ các nút chuột đang giữ (cho message mode)."""
        state = 0
        for wparam_down, xdata in self._mirror_held_buttons.items():
            if wparam_down == WM_LBUTTONDOWN:
                state |= MK_LBUTTON
            elif wparam_down == WM_RBUTTONDOWN:
                state |= MK_RBUTTON
            elif wparam_down == WM_MBUTTONDOWN:
                state |= MK_MBUTTON
            elif wparam_down == WM_XBUTTONDOWN:
                state |= MK_XBUTTON1 if int(xdata) == _XBUTTON1 else MK_XBUTTON2
        return state

    def _mirror_post_mouse_mapped(self, mapped, wparam: int,
                                  mouse_data: int) -> int:
        """PostMessage một sự kiện chuột đã ánh xạ tới các cửa sổ đích."""
        user32 = self._user32
        if wparam == WM_MOUSEWHEEL:
            message = WM_MOUSEWHEEL
            state = int(mouse_data) & 0xFFFF0000
            pre_move = False
        elif wparam == WM_MOUSEMOVE:
            message = WM_MOUSEMOVE
            state = self._mirror_mk_state()
            pre_move = False
        elif wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN,
                        WM_XBUTTONDOWN):
            message = wparam
            state = self._mirror_mk_state()
            pre_move = True
        else:  # button releases carry no MK state of their own
            message = wparam
            state = 0
            pre_move = False
        delivered = 0
        for target, dst_x, dst_y in mapped:
            packed = ((dst_y & 0xFFFF) << 16) | (dst_x & 0xFFFF)
            if pre_move:
                user32.PostMessageW(target, WM_MOUSEMOVE, state, packed)
            user32.PostMessageW(target, message, state, packed)
            delivered += 1
        return delivered

    def _mirror_map_points(self, source: int, targets,
                           screen_x: int, screen_y: int):
        """Ánh xạ điểm màn hình của cửa sổ nguồn sang client tọa độ từng cửa
        sổ đích: [(hwnd, dst_client_x, dst_client_y)]. None nếu điểm nằm
        ngoài client area cửa sổ nguồn — click ra ngoài không có gì mirror."""
        user32 = self._user32
        point = _POINT(int(screen_x), int(screen_y))
        if not user32.ScreenToClient(source, ctypes.byref(point)):
            return None
        src_rect = _RECT()
        if not user32.GetClientRect(source, ctypes.byref(src_rect)):
            return None
        src_w = int(src_rect.right - src_rect.left)
        src_h = int(src_rect.bottom - src_rect.top)
        src_x, src_y = int(point.x), int(point.y)
        if not (0 <= src_x < src_w and 0 <= src_y < src_h):
            return None
        mapped = []
        for target in targets:
            dst_rect = _RECT()
            if not user32.GetClientRect(target, ctypes.byref(dst_rect)):
                continue
            dst_x, dst_y = mirror_client_point(
                src_x, src_y, src_w, src_h,
                int(dst_rect.right - dst_rect.left),
                int(dst_rect.bottom - dst_rect.top))
            mapped.append((int(target), dst_x, dst_y))
        return mapped or None

    def _mirror_deliver_mouse_edge(self, source: int, targets,
                                   screen_x: int, screen_y: int,
                                   flags: int, data: int,
                                   wparam: int, mouse_data: int) -> None:
        """Gửi một edge chuột (bấm/thả/cuộn) theo mode đã chọn."""
        mapped = self._mirror_map_points(source, targets, screen_x, screen_y)
        if not mapped:
            return
        if self._mirror_mode == "focus":
            points = self._mirror_focus_points(mapped)
            if points:
                self._mirror_focus_mouse(source, points, [(flags, data)])
            return
        self._mirror_stats_count += self._mirror_post_mouse_mapped(
            mapped, wparam, mouse_data)

    def _mirror_dispatch_key(self, event, source, targets, live) -> None:
        """Mirror một phím theo *trạng thái*: keydown do auto-repeat bị bỏ
        qua hoàn toàn (không tốn một lần chuyển focus nào), chỉ edge bấm/thả
        mới được gửi — giữ W là giữ phím thật ở mọi cửa sổ đích cho tới khi
        người dùng thả tay."""
        _kind, vk, scan_code, flags, key_up, system = event
        vk = int(vk)
        user32 = self._user32
        if key_up:
            retry_after_map = getattr(self, "_mirror_key_retry_after", None)
            if retry_after_map:
                retry_after_map.pop(vk, None)
            held = self._mirror_held_keys.pop(vk, None)
            if held is None:
                return  # thả phím chưa từng mirror (gõ ở app khác): bỏ qua
            scan_code, extended = held
            edge_up = True
        else:
            if vk in self._mirror_held_keys:
                return  # auto-repeat khi đang giữ: trạng thái đã mirror xong
            if not live:
                return  # bấm ngoài cửa sổ tracked: không bao giờ mirror
            retry_after_map = getattr(self, "_mirror_key_retry_after", None) or {}
            if time.monotonic() < float(retry_after_map.get(vk, 0.0)):
                return  # lần thử trước thất bại toàn bộ: chờ nhịp thử lại
            if not scan_code:
                scan_code = int(user32.MapVirtualKeyW(vk, 0))
            extended = bool(flags & LLKHF_EXTENDED)
            self._mirror_held_keys[vk] = (int(scan_code), extended)
            edge_up = False
        if self._mirror_mode == "focus":
            delivered = self._mirror_focus_keys(
                source, targets, [(vk, int(scan_code), extended, edge_up)])
            if not edge_up and delivered == 0:
                # No target accepted the keydown (foreground-locked): do not
                # mark it held, or every later repeat is swallowed and the key
                # is lost for the whole hold. The next auto-repeat retries
                # once this short window opens instead.
                self._mirror_held_keys.pop(vk, None)
                retry_after = getattr(self, "_mirror_key_retry_after", None)
                if retry_after is not None:
                    retry_after[vk] = time.monotonic() + 0.25
        else:
            self._mirror_stats_count += self._mirror_post_key(
                targets, vk, int(scan_code), extended, edge_up, bool(system))

    def _mirror_dispatch_mouse(self, event, source, targets, live) -> None:
        """Mirror chuột theo edge: bấm/thả/cuộn là edge nguyên tử; di chuyển
        thuần chỉ được mirror (message mode) khi đang giữ nút để kéo."""
        _kind, wparam, screen_x, screen_y, mouse_data = event
        wparam = int(wparam)
        screen_x, screen_y = int(screen_x), int(screen_y)
        self._mirror_last_point = (screen_x, screen_y)
        if wparam == WM_MOUSEMOVE:
            if self._mirror_held_buttons and self._mirror_mode == "message":
                mapped = self._mirror_map_points(
                    source, targets, screen_x, screen_y)
                if mapped:
                    self._mirror_stats_count += self._mirror_post_mouse_mapped(
                        mapped, wparam, int(mouse_data))
            return  # focus mode không giành con trỏ vì di chuyển thuần
        if wparam == WM_MOUSEWHEEL:
            if not live:
                return
            self._mirror_deliver_mouse_edge(
                source, targets, screen_x, screen_y,
                MOUSEEVENTF_WHEEL, mirror_wheel_delta(mouse_data) & 0xFFFF,
                wparam, int(mouse_data))
            return
        button_flag = mirror_mouse_button_flag(wparam)
        if not button_flag:
            return
        if wparam in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN,
                      WM_XBUTTONDOWN):
            if wparam in self._mirror_held_buttons or not live:
                return
            xdata = mirror_xbutton_data(mouse_data)
            self._mirror_held_buttons[wparam] = xdata
            data = xdata if wparam == WM_XBUTTONDOWN else 0
        else:  # thả nút: WM_*BUTTONUP luôn là WM_*BUTTONDOWN + 1
            down_wparam = wparam - 1
            if down_wparam not in self._mirror_held_buttons:
                return
            data = self._mirror_held_buttons.pop(down_wparam)
        self._mirror_deliver_mouse_edge(
            source, targets, screen_x, screen_y, button_flag, data,
            wparam, int(mouse_data))

    def _mirror_maybe_sweep(self) -> None:
        """Focus mode + hold-refresh bật: định kỳ gửi lại keydown cho các
        phím đang giữ, phòng trường hợp client đích xóa trạng thái phím khi
        mất focus. Chỉ chạy khi cửa sổ nguồn đang foreground (không bao giờ
        giành focus của người dùng từ app khác) và đã quá khoảng refresh kể
        từ đợt delivery gần nhất."""
        refresh_ms = int(getattr(self, "_mirror_refresh_ms", 0) or 0)
        if refresh_ms <= 0 or not self._mirror_held_keys:
            return
        elapsed = time.monotonic() - float(getattr(self, "_mirror_last_sweep", 0.0))
        if elapsed < refresh_ms / 1000.0:
            return
        resolved = self._mirror_resolve()
        if resolved is None:
            return
        source, targets, live = resolved
        if not live:
            return
        keys = [(vk, scan, extended, False)
                for vk, (scan, extended) in sorted(self._mirror_held_keys.items())]
        if keys:
            self._mirror_focus_keys(source, targets, keys)

    def _mirror_flush_held(self) -> None:
        """Thả sạch mọi phím/nút đang mirror khi dừng (tránh kẹt phím ở các
        cửa sổ đích). Chạy trong worker thread ngay trước khi thoát."""
        held_keys = dict(self._mirror_held_keys)
        held_buttons = dict(self._mirror_held_buttons)
        self._mirror_held_keys.clear()
        self._mirror_held_buttons.clear()
        if not held_keys and not held_buttons:
            return
        resolved = self._mirror_resolve()
        if resolved is None:
            # The provider may answer empty right now (a target is closing);
            # still release into the last targets that accepted input so a
            # held key cannot stick in a window that is still alive.
            cached = [int(h) for h in getattr(self, "_mirror_last_targets", []) if h]
            if not cached:
                return
            resolved = (int(getattr(self, "_mirror_last_source", 0) or 0), cached, False)
        source, targets, _live = resolved
        if held_keys:
            ups = [(vk, scan, extended, True)
                   for vk, (scan, extended) in held_keys.items()]
            if self._mirror_mode == "focus":
                self._mirror_focus_keys(source, targets, ups)
            else:
                for vk, scan, extended, _up in ups:
                    self._mirror_stats_count += self._mirror_post_key(
                        targets, vk, scan, extended, True, False)
        if held_buttons and self._mirror_last_point is not None:
            mapped = self._mirror_map_points(
                source, targets, *self._mirror_last_point)
            if mapped:
                if self._mirror_mode == "focus":
                    points = self._mirror_focus_points(mapped)
                    pairs = []
                    for down_wparam, xdata in held_buttons.items():
                        up_flag = mirror_mouse_button_flag(down_wparam + 1)
                        if up_flag:
                            pairs.append((up_flag, int(xdata)))
                    if points and pairs:
                        self._mirror_focus_mouse(source, points, pairs)
                else:
                    for down_wparam in held_buttons:
                        self._mirror_stats_count += self._mirror_post_mouse_mapped(
                            mapped, down_wparam + 1, 0)


# ---------------------------------------------------------------------------
# Window manager (backend-driven)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PlacedWindow:
    info: WindowInfo
    target: Rect
    actual: Rect


@dataclass(frozen=True)
class LayoutOutcome:
    placed: tuple[PlacedWindow, ...]
    overlap: bool
    cols: int
    rows: int
    capacity: int
    area: Rect
    min_w: int
    min_h: int
    measured_min_changed: bool = False


@dataclass(frozen=True)
class TrimResult:
    per_pid: tuple[tuple[int, int | None, int | None, int | None], ...] = ()
    total_freed: int = 0
    failed: tuple[int, ...] = ()


class RobloxWindowManager:
    def __init__(self, backend=None, sleep: Callable[[float], None] = time.sleep):
        self.backend = backend or Win32Backend()
        self.sleep = sleep
        self._original_styles: dict[int, int] = {}
        self._topmost: set[int] = set()

    @property
    def available(self) -> bool:
        return bool(getattr(self.backend, "available", False))

    def backend_error(self) -> str:
        """Nguyên nhân thật khiến backend không khả dụng (rỗng nếu không có)."""
        return str(getattr(self.backend, "init_error", "") or "")

    # -- discovery -----------------------------------------------------------
    def monitors(self) -> list[MonitorDesc]:
        try:
            monitors = list(self.backend.list_monitors())
        except Exception:
            return []
        monitors.sort(key=lambda m: (0 if m.primary else 1, m.bounds.left, m.bounds.top))
        labelled: list[MonitorDesc] = []
        for index, monitor in enumerate(monitors):
            label = monitor.label or (
                f"Monitor {index + 1} — {monitor.bounds.width} x {monitor.bounds.height}"
                + ("  (primary)" if monitor.primary else ""))
            labelled.append(MonitorDesc(monitor.device, label, monitor.bounds,
                                        monitor.work, monitor.primary))
        return labelled

    @staticmethod
    def pick_monitor(monitors: list[MonitorDesc], device: str) -> MonitorDesc | None:
        if not monitors:
            return None
        if device:
            for monitor in monitors:
                if monitor.device == device:
                    return monitor
        for monitor in monitors:
            if monitor.primary:
                return monitor
        return monitors[0]

    def find_windows(self, pids: list[int] | None = None) -> list[WindowInfo]:
        """Biggest visible top-level Roblox window per PID, plus ghost PIDs."""
        with self.backend.dpi_scope():
            try:
                raw_windows = self.backend.enum_top_windows()
            except Exception:
                raw_windows = []
            if pids is None:
                try:
                    pid_order = list(self.backend.roblox_pids())
                except Exception:
                    pid_order = []
            else:
                pid_order = list(pids)
        wanted = set(pid_order)
        by_pid: dict[int, WindowInfo] = {}
        for raw in raw_windows:
            if raw.pid not in wanted or not raw.visible or raw.owner:
                continue
            rect = raw.rect
            if rect is None:
                continue
            if not raw.minimized and (rect.width < 120 or rect.height < 90):
                continue
            existing = by_pid.get(raw.pid)
            if (existing is not None and existing.rect is not None
                    and existing.rect.width * existing.rect.height >= rect.width * rect.height):
                continue
            by_pid[raw.pid] = WindowInfo(raw.hwnd, raw.pid, raw.title, rect,
                                         raw.minimized, raw.zoomed)
        result: list[WindowInfo] = []
        for pid in pid_order:
            if pid in by_pid:
                result.append(by_pid[pid])
            else:
                result.append(WindowInfo(0, pid))
        return result

    # -- layout ----------------------------------------------------------------
    def apply_layout(self, windows: list[WindowInfo], settings: LayoutSettings,
                     monitor: MonitorDesc,
                     names: dict[int, str] | None = None) -> LayoutOutcome:
        """Place every windowed entry; second pass when Roblox clamps bigger."""
        area = monitor.area(settings.use_work_area)
        targets = sort_windows([w for w in windows if w.has_window], settings.sort_mode, names)
        min_w, min_h = settings.effective_min()
        placed: tuple[PlacedWindow, ...] = ()
        overlap = False
        cols = rows = 0
        measured_changed = False
        for attempt in range(2):
            rects, overlap, cols, rows = compute_rects(
                len(targets), area, settings, min_w, min_h)
            placed_list: list[PlacedWindow] = []
            for index, (window, target) in enumerate(zip(targets, rects, strict=True)):
                actual = self._place(window, target, settings, to_front=True)
                placed_list.append(PlacedWindow(window, target, actual))
            placed = tuple(placed_list)
            if attempt == 1:
                break
            probe_w, probe_h = min_w, min_h
            for placed_window in placed:
                if placed_window.target.width <= min_w and placed_window.actual.width > probe_w:
                    probe_w = placed_window.actual.width
                if placed_window.target.height <= min_h and placed_window.actual.height > probe_h:
                    probe_h = placed_window.actual.height
            if probe_w != min_w or probe_h != min_h:
                min_w, min_h = probe_w, probe_h
                measured_changed = True
                settings.min_w = min_w
                settings.min_h = min_h
                continue
            break
        if settings.label_titles and names:
            for window in targets:
                name = names.get(window.pid)
                if name:
                    self.set_title(window.hwnd, name)
        return LayoutOutcome(
            placed=placed, overlap=overlap, cols=cols, rows=rows,
            capacity=capacity(area, settings, min_w, min_h), area=area,
            min_w=min_w, min_h=min_h, measured_min_changed=measured_changed,
        )

    def _place(self, window: WindowInfo, target: Rect, settings: LayoutSettings,
               to_front: bool) -> Rect:
        hwnd = window.hwnd
        if not hwnd or not self.backend.is_window(hwnd):
            return target
        if window.minimized or window.zoomed:
            self.backend.show_window(hwnd, SW_RESTORE)
            self.sleep(0.08)
        if settings.borderless:
            style = int(self.backend.get_window_style(hwnd, GWL_STYLE) or 0)
            if style and hwnd not in self._original_styles:
                self._original_styles[hwnd] = style
            stripped = style & ~(WS_CAPTION | WS_THICKFRAME)
            if style and stripped != style:
                self.backend.set_window_style(hwnd, GWL_STYLE, stripped)
                self.backend.frame_changed(hwnd)
        if settings.always_on_top:
            insert_after = "topmost"
            self._topmost.add(hwnd)
        elif hwnd in self._topmost:
            insert_after = "notopmost"
            self._topmost.discard(hwnd)
        else:
            insert_after = "none"
        with self.backend.dpi_scope():
            return self.backend.place_window(
                hwnd, target, insert_after=insert_after, to_front=to_front)

    def restore_borders(self) -> int:
        restored = 0
        for hwnd, style in list(self._original_styles.items()):
            try:
                if self.backend.is_window(hwnd):
                    self.backend.set_window_style(hwnd, GWL_STYLE, style)
                    self.backend.frame_changed(hwnd)
                    restored += 1
            except Exception:  # noqa: S112 - one bad window must not block the rest
                continue
        self._original_styles.clear()
        return restored

    def clear_always_on_top(self, hwnds: list[int] | None = None) -> int:
        targets = [h for h in (hwnds if hwnds is not None else sorted(self._topmost))
                   if h in self._topmost]
        cleared = 0
        for hwnd in targets:
            try:
                if self.backend.is_window(hwnd):
                    self.backend.place_window(
                        hwnd, self.backend.window_rect(hwnd) or Rect(0, 0, 0, 0),
                        insert_after="notopmost", to_front=False)
                    cleared += 1
            except Exception:  # noqa: S112 - per-window best effort
                continue
            self._topmost.discard(hwnd)
        return cleared

    # -- simple window ops -------------------------------------------------------
    def set_title(self, hwnd: int, title: str) -> bool:
        try:
            return bool(self.backend.set_window_text(hwnd, title))
        except Exception:
            return False

    def set_input_mirror(self, enabled: bool, hwnds_provider=None,
                         mode: str = "focus", hold_refresh_ms: int = 0) -> bool:
        """Nhân bản phím/chuột từ cửa sổ Roblox đang focus sang các cửa sổ
        còn lại (provider() trả tuple HWND các cửa sổ đã link). mode "focus"
        (mặc định) gửi input thật bằng SendInput theo edge bấm/thả; mode
        "message" dùng PostMessage không chuyển cửa sổ. hold_refresh_ms > 0
        bật sweep giữ phím định kỳ ở focus mode."""
        setter = getattr(self.backend, "set_input_mirror", None)
        if setter is None:
            return False
        try:
            return bool(setter(enabled, hwnds_provider, mode, hold_refresh_ms))
        except Exception:
            return False

    def input_mirror_active(self) -> bool:
        getter = getattr(self.backend, "input_mirror_active", None)
        if getter is None:
            return False
        try:
            return bool(getter())
        except Exception:
            return False

    def input_mirror_stats(self) -> int:
        """Số input event mirror đã gửi thành công (0 nếu backend không hỗ trợ)."""
        getter = getattr(self.backend, "input_mirror_stats", None)
        if getter is None:
            return 0
        try:
            return int(getter())
        except Exception:
            return 0

    def input_mirror_dropped(self) -> int:
        """Số event mirror bị drop vì hàng đợi đầy (0 nếu không hỗ trợ)."""
        getter = getattr(self.backend, "input_mirror_dropped", None)
        if getter is None:
            return 0
        try:
            return int(getter())
        except Exception:
            return 0

    def input_mirror_error(self) -> str:
        """Lý do mirror không bật được gần nhất (rỗng nếu không có/không hỗ trợ)."""
        getter = getattr(self.backend, "input_mirror_error_text", None)
        if getter is None:
            return ""
        try:
            return str(getter() or "")
        except Exception:
            return ""

    def input_mirror_held(self) -> tuple[int, ...]:
        """VK codes đang được giữ ở các cửa sổ đích (() nếu không hỗ trợ)."""
        getter = getattr(self.backend, "input_mirror_held", None)
        if getter is None:
            return ()
        try:
            return tuple(int(vk) for vk in getter())
        except Exception:
            return ()

    def focus(self, window: WindowInfo) -> bool:
        if not window.has_window:
            return False
        try:
            if window.minimized:
                self.backend.show_window(window.hwnd, SW_RESTORE)
            return bool(self.backend.force_foreground(window.hwnd))
        except Exception:
            return False

    def minimize_all(self, windows: list[WindowInfo]) -> int:
        count = 0
        for window in windows:
            if window.has_window and self.backend.show_window(window.hwnd, SW_MINIMIZE):
                count += 1
        return count

    def restore_all(self, windows: list[WindowInfo]) -> int:
        count = 0
        for window in windows:
            if window.has_window and self.backend.show_window(window.hwnd, SW_RESTORE):
                count += 1
        return count

    def close_window(self, window: WindowInfo) -> bool:
        if not window.has_window:
            return False
        try:
            return bool(self.backend.post_close(window.hwnd))
        except Exception:
            return False

    # -- processes ---------------------------------------------------------------
    def trim_memory(self, pids: list[int]) -> TrimResult:
        per_pid: list[tuple[int, int | None, int | None, int | None]] = []
        failed: list[int] = []
        total = 0
        for pid in pids:
            try:
                before = self.backend.process_working_set(pid)
                ok = bool(self.backend.empty_working_set(pid))
                after = self.backend.process_working_set(pid) if ok else None
            except Exception:
                before = after = None
                ok = False
            if not ok:
                failed.append(pid)
                per_pid.append((pid, before, None, None))
                continue
            freed = None
            if before is not None and after is not None:
                freed = max(0, before - after)
                total += freed
            per_pid.append((pid, before, after, freed))
        return TrimResult(tuple(per_pid), total, tuple(failed))

    def set_priority(self, pids: list[int], level: str) -> int:
        level = clean_choice(level, PRIORITY_LEVELS, "normal")
        count = 0
        for pid in pids:
            try:
                if self.backend.set_process_priority(pid, level):
                    count += 1
            except Exception:  # noqa: S112 - per-PID best effort; caller gets the count
                continue
        return count


# ---------------------------------------------------------------------------
# Anti-AFK
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AntiAfkPulseResult:
    pulsed: int = 0
    failed_hwnds: tuple[int, ...] = ()
    skipped_foreground: int = 0
    busy: bool = False


class AntiAfkController:
    """Per-window idle pulses: focus briefly, nudge, restore everything.

    Only windows the caller passes in (tracked RAM launches) are touched.
    The window the user is looking at is skipped and rescheduled, and the
    previously focused window + cursor position are restored afterwards.
    """

    def __init__(self, backend, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 rng: random.Random | None = None):
        self.backend = backend
        self.sleep = sleep
        self.clock = clock
        self.rng = rng or random.Random()
        self._next_due: dict[int, float] = {}
        self._rotate_next: dict[int, int] = {}
        self._busy = False

    def _rotated_action(self, hwnd: int) -> str:
        order = ("nudge", "space", "zoom")
        index = self._rotate_next.get(hwnd, 0)
        self._rotate_next[hwnd] = index + 1
        return order[index % len(order)]

    def _delay(self, interval_seconds: float) -> float:
        """Jitter theo tỉ lệ nhịp cài đặt (0.8-1.05 lần), kẹp an toàn:
        không dưới 30 giây và không vượt 17 phút. Roblox đá client idle
        khoảng 20 phút, nên nhịp 19 phút cộng jitter dương kiểu cũ có thể
        vượt ngưỡng và vẫn bị đá."""
        delay = interval_seconds * self.rng.uniform(0.8, 1.05)
        return max(30.0, min(delay, 17 * 60.0))

    def register(self, windows: list[WindowInfo], interval_minutes: float,
                 now: float | None = None) -> None:
        moment = self.clock() if now is None else now
        interval_seconds = max(30.0, float(interval_minutes) * 60.0)
        live = set()
        for window in windows:
            if not window.has_window:
                continue
            live.add(window.hwnd)
            if window.hwnd not in self._next_due:
                self._next_due[window.hwnd] = moment + self._delay(interval_seconds)
        for hwnd in [h for h in self._next_due if h not in live]:
            del self._next_due[hwnd]
            self._rotate_next.pop(hwnd, None)

    def due_windows(self, windows: list[WindowInfo], interval_minutes: float,
                    now: float | None = None) -> list[WindowInfo]:
        moment = self.clock() if now is None else now
        self.register(windows, interval_minutes, now=moment)
        return [w for w in windows
                if w.has_window and self._next_due.get(w.hwnd, float("inf")) <= moment]

    def next_due_in(self, windows: list[WindowInfo], interval_minutes: float,
                    now: float | None = None) -> float | None:
        moment = self.clock() if now is None else now
        self.register(windows, interval_minutes, now=moment)
        dues = [self._next_due[w.hwnd] for w in windows if w.has_window and w.hwnd in self._next_due]
        return min(dues) - moment if dues else None

    def pulse(self, windows: list[WindowInfo], action: str,
              interval_minutes: float, force: bool = False) -> AntiAfkPulseResult:
        if self._busy:
            return AntiAfkPulseResult(busy=True)
        self._busy = True
        pulsed = 0
        failed: list[int] = []
        skipped = 0
        foreground = 0
        try:
            action = clean_anti_afk_action(action)
            interval_seconds = max(30.0, float(interval_minutes) * 60.0)
            try:
                foreground = int(self.backend.foreground_window() or 0)
            except Exception:
                foreground = 0
            for window in windows:
                if not window.has_window:
                    continue
                if window.hwnd == foreground and not force:
                    skipped += 1
                    self._next_due[window.hwnd] = self.clock() + self._delay(interval_seconds)
                    continue
                effective_action = (
                    self._rotated_action(window.hwnd) if action == "rotate" else action)
                if self._poke(window, effective_action):
                    pulsed += 1
                    self._next_due[window.hwnd] = self.clock() + self._delay(interval_seconds)
                else:
                    failed.append(window.hwnd)
                    self._next_due[window.hwnd] = self.clock() + self._delay(interval_seconds)
                # Jittered gap between pokes so a multi-window pulse never
                # looks like a metronome from the outside.
                self.sleep(self.rng.uniform(0.05, 0.35))
        finally:
            try:
                if (foreground and self.backend.is_window(foreground)
                        and int(self.backend.foreground_window() or 0) != foreground):
                    self.backend.force_foreground(foreground)
            except Exception:  # noqa: S110
                pass
            self._busy = False
        return AntiAfkPulseResult(pulsed, tuple(failed), skipped, False)

    def _poke(self, window: WindowInfo, action: str) -> bool:
        hwnd = window.hwnd
        try:
            if not self.backend.is_window(hwnd):
                return False
            minimized = bool(window.minimized) or bool(self.backend.is_iconic(hwnd))
            if minimized:
                self.backend.show_window(hwnd, SW_RESTORE)
            focused = bool(self.backend.force_foreground(hwnd))
            if not focused:
                self.sleep(0.1)
                focused = bool(self.backend.force_foreground(hwnd))
            if not focused:
                if minimized:
                    self.backend.show_window(hwnd, SW_MINIMIZE)
                return False
            self.sleep(0.12)
            self._do_action(hwnd, action)
            self.sleep(0.08)
            if minimized:
                self.backend.show_window(hwnd, SW_MINIMIZE)
            return True
        except Exception:
            return False

    def _do_action(self, hwnd: int, action: str) -> None:
        if action == "space":
            self.backend.key_press(VK_SPACE)
        elif action == "zoom":
            self.backend.key_press(VK_I)
            self.sleep(0.06)
            self.backend.key_press(VK_O)
        else:  # mouse nudge over the window's own centre, cursor restored
            original = None
            try:
                original = self.backend.cursor_pos()
            except Exception:
                original = None
            rect = None
            try:
                rect = self.backend.window_rect(hwnd)
            except Exception:
                rect = None
            if rect is not None and rect.width > 20 and rect.height > 20:
                self.backend.set_cursor_pos((rect.left + rect.right) // 2,
                                            (rect.top + rect.bottom) // 2)
                self.sleep(0.03)
                self.backend.mouse_move_relative(4, 2)
                self.sleep(0.04)
                self.backend.mouse_move_relative(-4, -2)
                self.sleep(0.02)
                if original is not None:
                    self.backend.set_cursor_pos(original[0], original[1])
            else:
                self.backend.mouse_move_relative(4, 0)
                self.sleep(0.04)
                self.backend.mouse_move_relative(-4, 0)


# ---------------------------------------------------------------------------
# Macro presets (repeating input sequences for tracked windows)
# ---------------------------------------------------------------------------

MACRO_PRESETS = ("idle", "wander", "jump_loop")

# Steps are tuples: ("key", vk) / ("move", dx, dy) / ("wait", seconds).
_MACRO_STEPS: dict[str, tuple[tuple, ...]] = {
    "idle": (
        ("move", 6, 0), ("wait", 3.0),
        ("key", VK_SPACE), ("wait", 5.0),
        ("move", -12, 0), ("wait", 4.0),
        ("key", VK_SPACE), ("wait", 6.0),
        ("move", 6, 0),
    ),
    "wander": (
        ("key", VK_W), ("wait", 1.5),
        ("move", 40, 0), ("wait", 2.0),
        ("key", VK_SPACE), ("wait", 1.0),
        ("key", VK_A), ("wait", 1.5),
        ("move", -80, 0), ("wait", 2.0),
        ("key", VK_SPACE),
        ("move", 40, 0),
    ),
    "jump_loop": (
        ("key", VK_SPACE), ("wait", 0.9),
        ("move", 14, 0), ("wait", 0.9),
        ("key", VK_SPACE), ("wait", 0.9),
        ("move", -28, 0), ("wait", 0.9),
        ("key", VK_SPACE), ("wait", 1.4),
        ("move", 14, 0), ("wait", 2.0),
    ),
}


def clean_macro_preset(value: object) -> str:
    return clean_choice(value, MACRO_PRESETS, "idle")


def macro_steps(preset: object) -> tuple[tuple, ...]:
    return _MACRO_STEPS[clean_macro_preset(preset)]


@dataclass(frozen=True)
class MacroResult:
    steps_run: int = 0
    windows_touched: int = 0
    stopped: bool = False


class MacroRunner:
    """Run a preset input sequence on tracked windows until stopped.

    Same safety rules as anti-AFK: only windows the caller passes in are
    touched, each window is focused briefly before its sequence, and the
    previously focused window is restored when the run ends. Waits are
    interruptible through the stop event, so Stop reacts within one step.
    """

    def __init__(self, backend, wait: Callable[[float], bool] | None = None):
        self.backend = backend
        self._wait = wait

    def run(self, windows, steps, stop_event: threading.Event) -> MacroResult:
        wait = self._wait or stop_event.wait
        steps_run = 0
        touched: set[int] = set()
        try:
            foreground = int(self.backend.foreground_window() or 0)
        except Exception:
            foreground = 0
        try:
            targets = [w for w in windows if w.has_window]
            index = 0
            while targets and not stop_event.is_set():
                window = targets[index % len(targets)]
                index += 1
                if not self._focus(window):
                    continue
                touched.add(window.hwnd)
                for step in steps:
                    if stop_event.is_set():
                        break
                    steps_run += 1
                    kind = step[0]
                    if kind == "wait":
                        if wait(float(step[1])):
                            break
                    elif kind == "key":
                        self.backend.key_press(int(step[1]))
                    elif kind == "move":
                        self.backend.mouse_move_relative(int(step[1]), int(step[2]))
                if wait(0.25):
                    break
        finally:
            try:
                if (foreground and self.backend.is_window(foreground)
                        and int(self.backend.foreground_window() or 0) != foreground):
                    self.backend.force_foreground(foreground)
            except Exception:  # noqa: S110
                pass
        return MacroResult(steps_run, len(touched), stop_event.is_set())

    def _focus(self, window) -> bool:
        try:
            if not self.backend.is_window(window.hwnd):
                return False
            if bool(window.minimized) or bool(self.backend.is_iconic(window.hwnd)):
                self.backend.show_window(window.hwnd, SW_RESTORE)
            if self.backend.force_foreground(window.hwnd):
                return True
            return bool(self.backend.force_foreground(window.hwnd))
        except Exception:
            return False


# ---------------------------------------------------------------------------
# Instance registry + relaunch breaker (watcher support)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class PendingLaunch:
    account_id: str
    tracker_id: str
    launched_at: float
    pids_before: frozenset = frozenset()


@dataclass(frozen=True)
class TrackedInstance:
    account_id: str
    pid: int
    tracker_id: str = ""
    launched_at: float = 0.0


class InstanceRegistry:
    """Which Roblox PID belongs to which RAM account in this session."""

    def __init__(self):
        self._tracked: dict[int, TrackedInstance] = {}
        self._pending: list[PendingLaunch] = []

    def track(self, account_id: str, pid: int, tracker_id: str = "",
              now: float = 0.0) -> TrackedInstance:
        instance = TrackedInstance(account_id, int(pid), tracker_id, now)
        self._tracked[int(pid)] = instance
        return instance

    def add_pending(self, account_id: str, tracker_id: str, now: float,
                    pids_before: frozenset | set | list = ()) -> None:
        self.discard_pending(account_id)
        self._pending.append(PendingLaunch(
            account_id, tracker_id or "", float(now), frozenset(int(p) for p in pids_before)))

    def discard_pending(self, account_id: str) -> None:
        self._pending = [p for p in self._pending if p.account_id != account_id]

    def forget_account(self, account_id: str) -> list[int]:
        removed = [pid for pid, inst in self._tracked.items() if inst.account_id == account_id]
        for pid in removed:
            del self._tracked[pid]
        self.discard_pending(account_id)
        return removed

    def untrack(self, pid: int) -> TrackedInstance | None:
        return self._tracked.pop(int(pid), None)

    def instance_for_pid(self, pid: int) -> TrackedInstance | None:
        return self._tracked.get(int(pid))

    def account_for_pid(self, pid: int) -> str:
        instance = self._tracked.get(int(pid))
        return instance.account_id if instance else ""

    def tracked_pids(self) -> set[int]:
        return set(self._tracked)

    def instances_for_account(self, account_id: str) -> list[TrackedInstance]:
        return [inst for inst in self._tracked.values() if inst.account_id == account_id]

    def pending(self) -> list[PendingLaunch]:
        return list(self._pending)

    def prune_pending(self, now: float, max_age: float = 120.0) -> list[PendingLaunch]:
        expired = [p for p in self._pending if now - p.launched_at > max_age]
        if expired:
            markers = {id(p) for p in expired}
            self._pending = [p for p in self._pending if id(p) not in markers]
        return expired

    def adopt(self, windows: list[WindowInfo],
              command_line_of: Callable[[int], str],
              first_seen: dict[int, float] | None = None,
              now: float = 0.0) -> list[TrackedInstance]:
        """Attach newly appeared windows to pending launches.

        Tracker-id match on the process command line wins; otherwise the
        oldest pending launch (launched before the window first appeared,
        and the PID did not exist before that launch) takes the window.
        """
        adopted: list[TrackedInstance] = []
        for window in windows:
            if not window.has_window or window.pid in self._tracked or not self._pending:
                continue
            seen_at = (first_seen or {}).get(window.pid, now)
            candidates = [p for p in self._pending
                          if window.pid not in p.pids_before and seen_at >= p.launched_at - 2.0]
            if not candidates:
                continue
            chosen: PendingLaunch | None = None
            tracker_matches = [p for p in candidates if p.tracker_id]
            if tracker_matches:
                try:
                    command_line = command_line_of(window.pid) or ""
                except Exception:
                    command_line = ""
                for pending in tracker_matches:
                    if pending.tracker_id in command_line:
                        chosen = pending
                        break
            if chosen is None:
                chosen = min(candidates, key=lambda p: p.launched_at)
            instance = self.track(chosen.account_id, window.pid, chosen.tracker_id,
                                  now=chosen.launched_at)
            self._pending.remove(chosen)
            adopted.append(instance)
        return adopted


@dataclass
class _BreakerState:
    count: int = 0
    window_start: float = 0.0
    gave_up_at: float | None = None


class RelaunchBreaker:
    """Bounds watcher relaunches: at most N per window, then a cooldown."""

    def __init__(self, max_times: int = 3, window_seconds: float = 600.0,
                 cooldown_seconds: float = 600.0):
        self.max_times = max(1, int(max_times))
        self.window_seconds = float(window_seconds)
        self.cooldown_seconds = float(cooldown_seconds)
        self._state: dict[str, _BreakerState] = {}

    def _fresh(self, key: str, now: float) -> _BreakerState:
        state = self._state.get(key)
        if state is None:
            state = _BreakerState(window_start=now)
            self._state[key] = state
            return state
        if state.gave_up_at is not None and now - state.gave_up_at >= self.cooldown_seconds:
            state = _BreakerState(window_start=now)
            self._state[key] = state
            return state
        if state.count and now - state.window_start >= self.window_seconds and state.gave_up_at is None:
            state.count = 0
            state.window_start = now
        return state

    def allows(self, key: str, now: float) -> bool:
        state = self._fresh(key, now)
        if state.gave_up_at is not None:
            return False
        return state.count < self.max_times

    def record(self, key: str, now: float) -> bool:
        """Count one relaunch; True when this tipped the breaker over."""
        state = self._fresh(key, now)
        if state.gave_up_at is not None:
            return False
        if state.count == 0:
            state.window_start = now
        state.count += 1
        if state.count >= self.max_times:
            state.gave_up_at = now
            return True
        return False

    def clear(self, key: str) -> None:
        self._state.pop(key, None)

    def gave_up_keys(self, now: float) -> list[str]:
        result = []
        for key in list(self._state):
            state = self._fresh(key, now)
            if state.gave_up_at is not None:
                result.append(key)
        return result


# ---------------------------------------------------------------------------
# ClientAppSettings.json (graphics presets) + GlobalBasicSettings (FPS/volume)
# ---------------------------------------------------------------------------

# Flags Roblox currently honours from ClientAppSettings.json (allowlist).
GFX_ALLOWLIST = frozenset({
    "DFIntCSGLevelOfDetailSwitchingDistance",
    "DFIntCSGLevelOfDetailSwitchingDistanceL12",
    "DFIntCSGLevelOfDetailSwitchingDistanceL23",
    "DFIntCSGLevelOfDetailSwitchingDistanceL34",
    "FFlagHandleAltEnterFullscreenManually",
    "DFFlagTextureQualityOverrideEnabled",
    "DFIntTextureQualityOverride",
    "FIntDebugForceMSAASamples",
    "DFFlagDisableDPIScale",
    "FFlagDebugGraphicsPreferD3D11",
    "FFlagDebugSkyGray",
    "DFFlagDebugPauseVoxelizer",
    "DFIntDebugFRMQualityLevelOverride",
    "FIntFRMMaxGrassDistance",
    "FIntFRMMinGrassDistance",
    "FFlagDebugGraphicsPreferVulkan",
    "FFlagDebugGraphicsPreferOpenGL",
    "FIntGrassMovementReducedMotionFactor",
})

GFX_PRESET_FLAGS: dict[str, dict[str, str]] = {
    "default": {},
    "light": {
        "DFFlagTextureQualityOverrideEnabled": "True",
        "DFIntTextureQualityOverride": "2",
        "FIntDebugForceMSAASamples": "1",
    },
    "lowcpu": {
        "DFIntDebugFRMQualityLevelOverride": "3",
        "DFFlagTextureQualityOverrideEnabled": "True",
        "DFIntTextureQualityOverride": "1",
        "FIntDebugForceMSAASamples": "1",
        "FIntFRMMinGrassDistance": "0",
        "FIntFRMMaxGrassDistance": "0",
    },
    "lowest": {
        "DFIntDebugFRMQualityLevelOverride": "1",
        "DFFlagTextureQualityOverrideEnabled": "True",
        "DFIntTextureQualityOverride": "0",
        "FIntDebugForceMSAASamples": "1",
        "FIntFRMMinGrassDistance": "0",
        "FIntFRMMaxGrassDistance": "0",
        "DFFlagDebugPauseVoxelizer": "True",
        "DFFlagDebugSkyGray": "True",
        "DFIntCSGLevelOfDetailSwitchingDistance": "0",
        "DFIntCSGLevelOfDetailSwitchingDistanceL12": "0",
        "DFIntCSGLevelOfDetailSwitchingDistanceL23": "0",
        "DFIntCSGLevelOfDetailSwitchingDistanceL34": "0",
    },
}


def build_gfx_flags(preset: str) -> dict[str, str]:
    return dict(GFX_PRESET_FLAGS.get(clean_gfx_preset(preset), {}))


def merge_managed_flags(existing: dict, flags: dict,
                        previously_managed: list[str]) -> tuple[dict, list[str]]:
    """Merge our flags into the user's file, dropping only our stale keys."""
    merged = dict(existing)
    for key in previously_managed or []:
        if key not in flags:
            merged.pop(key, None)
    merged.update(flags)
    return merged, sorted(flags)


@dataclass(frozen=True)
class ClientSettingsWriteResult:
    ok: bool
    path: Path
    managed_flags: tuple[str, ...] = ()
    changed: bool = False
    error: str = ""


def client_settings_path(exe_path: str, local_appdata: Path | None = None) -> Path:
    """User-writable ClientAppSettings.json location.

    Older RAM wrote inside the client install folder beside
    RobloxPlayerBeta.exe (the Versions directory). That tree belongs to the
    client itself — writing there is exactly what tamper detection looks
    for — so RAM now only ever uses the documented per-user location
    ``%LOCALAPPDATA%\\Roblox\\ClientSettings``. ``exe_path`` is accepted
    for API compatibility and deliberately ignored for the returned path.
    """
    base = (Path(local_appdata) if local_appdata is not None
            else Path.home() / "AppData" / "Local")
    return base / "Roblox" / "ClientSettings" / "ClientAppSettings.json"


def legacy_exe_client_settings_path(exe_path: str) -> Path:
    """Pre-1.3.2 beside-exe location; used only to clean up flags written by
    older RAM versions when the user explicitly restores settings files."""
    return Path(exe_path).resolve().parent / "ClientSettings" / "ClientAppSettings.json"


def clear_legacy_exe_client_settings(exe_path: str,
                                     previously_managed: list[str]) -> bool:
    """Remove RAM-managed flags from the legacy beside-exe settings file.

    Returns True only when the file actually changed. Unknown user keys are
    preserved (same merge rules as normal writes); a missing file or no
    managed keys is a no-op.
    """
    if not exe_path or not previously_managed:
        return False
    path = legacy_exe_client_settings_path(exe_path)
    if not path.is_file():
        return False
    result = write_client_settings(
        path, "default", [str(k) for k in previously_managed])
    return bool(result.ok and result.changed)


def write_client_settings(path: Path, preset: str,
                          previously_managed: list[str]) -> ClientSettingsWriteResult:
    """Merge preset flags into ClientAppSettings.json without clobbering.

    Unknown keys already in the file are preserved. An unreadable/invalid
    existing file is refused rather than overwritten.
    """
    flags = build_gfx_flags(preset)
    existing: dict = {}
    if path.exists():
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            return ClientSettingsWriteResult(
                False, path, error=f"existing ClientAppSettings.json is not readable JSON ({exc})")
        if not isinstance(parsed, dict):
            return ClientSettingsWriteResult(
                False, path, error="existing ClientAppSettings.json is not a JSON object")
        existing = parsed
    merged, managed = merge_managed_flags(existing, flags, previously_managed)
    if merged == existing:
        return ClientSettingsWriteResult(True, path, tuple(managed), changed=False)
    try:
        _atomic_write_bytes(path, json.dumps(merged, indent=2).encode("utf-8"))
    except Exception as exc:
        return ClientSettingsWriteResult(False, path, error=f"could not write ({exc})")
    return ClientSettingsWriteResult(True, path, tuple(managed), changed=True)


class ClientSettingsError(Exception):
    """A Roblox settings file could not be updated safely."""


def find_basic_settings_file(local_appdata: Path) -> Path | None:
    directory = Path(local_appdata) / "Roblox"
    if not directory.is_dir():
        return None
    best: Path | None = None
    best_number = -1
    for candidate in directory.glob("GlobalBasicSettings_*.xml"):
        suffix = candidate.stem.removeprefix("GlobalBasicSettings_")
        if suffix.isdigit() and int(suffix) > best_number:
            best = candidate
            best_number = int(suffix)
    return best


def _ram_backup_dir(backup_dir: Path | None = None) -> Path:
    """RAM's own setting-backup dir. Backups live here — never as extra
    files inside Roblox's folder."""
    return Path(backup_dir) if backup_dir is not None else get_config_dir() / "setting-backups"


def _basic_values_equal(tag: str, current_text: str, rendered_value: str) -> bool:
    """Numeric-aware equality for one settings entry.

    Roblox rewrites floats in its own format (0.500000); a string compare
    would fight Roblox forever, rewriting the file on every apply even when
    the value is already correct. Compare numerically when both sides parse.
    """
    current = str(current_text).strip()
    if current == rendered_value:
        return True
    try:
        if tag == "float":
            return abs(float(current) - float(rendered_value)) < 1e-6
        if tag == "int":
            return int(current) == int(rendered_value)
    except (TypeError, ValueError):
        return False
    return False


def _set_basic_setting(path: Path, name: str, rendered_value: str, tag: str,
                       backup_dir: Path | None = None) -> bool:
    """Replace one <int>/<float name="...">value</..>; verify by reading back.

    Writes ONLY when the value actually differs (numeric-aware compare, so
    Roblox's own formatting never triggers a rewrite loop). The pre-edit
    snapshot goes to RAM's own backup dir — nothing extra is left inside
    Roblox's folder.
    """
    try:
        xml = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ClientSettingsError(f"could not read {path.name}: {exc}") from exc
    pattern_text = "<" + tag + ' name="' + re.escape(name) + '">([^<]*)(</' + tag + ">)"
    pattern = re.compile(pattern_text)
    match = pattern.search(xml)
    if not match:
        raise ClientSettingsError(
            f"{path.name} has no {name} entry yet — start Roblox once normally, "
            "close it, then try again")
    if _basic_values_equal(tag, match.group(1), rendered_value):
        return False
    backup_root = _ram_backup_dir(backup_dir)
    backup = backup_root / (path.name + ".ram-backup")
    try:
        if not backup.exists():
            backup_root.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(path.read_bytes())
        updated = xml[:match.start(1)] + rendered_value + xml[match.end(1):]
        _atomic_write_bytes(path, updated.encode("utf-8"))
        check = pattern.search(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ClientSettingsError(f"could not write {path.name}: {exc}") from exc
    if not check or not _basic_values_equal(tag, check.group(1), rendered_value):
        raise ClientSettingsError(f"{path.name} changed again right after writing {name}")
    return True


def apply_fps_cap(settings: dict, local_appdata: Path | None = None,
                  backup_dir: Path | None = None) -> str | None:
    """Write FramerateCap (0 = restore Roblox default -1) if we ever wrote it."""
    cap = clean_fps_cap(settings.get("fps_cap", 0))
    if cap <= 0 and not settings.get("fps_cap_written"):
        return None
    directory = local_appdata or (Path.home() / "AppData" / "Local")
    path = find_basic_settings_file(directory)
    if path is None:
        return ("FPS cap: Roblox settings file not found — start Roblox once "
                "normally, close it, then try again.") if cap > 0 else None
    try:
        changed = _set_basic_setting(path, "FramerateCap", str(cap if cap > 0 else -1), "int",
                                     backup_dir=backup_dir)
    except ClientSettingsError as exc:
        return f"FPS cap: {exc}"
    settings["fps_cap_written"] = cap > 0
    if cap > 0:
        return f"FPS cap {cap} written to Roblox settings." if changed else f"FPS cap {cap} already set."
    return "FPS cap removed; Roblox uses its own frame rate setting." if changed else None


def apply_volume(settings: dict, local_appdata: Path | None = None,
                 backup_dir: Path | None = None) -> str | None:
    percent = clean_volume_percent(settings.get("volume_percent", -1))
    if percent < 0 and not settings.get("volume_written"):
        return None
    directory = local_appdata or (Path.home() / "AppData" / "Local")
    path = find_basic_settings_file(directory)
    if path is None:
        return ("Volume: Roblox settings file not found — start Roblox once "
                "normally, close it, then try again.") if percent >= 0 else None
    value = 0.0 if percent < 0 else percent / 100.0
    rendered = f"{value:.4f}".rstrip("0").rstrip(".") or "0"
    try:
        changed = _set_basic_setting(path, "MasterVolume", rendered, "float",
                                     backup_dir=backup_dir)
    except ClientSettingsError as exc:
        return f"Volume: {exc}"
    settings["volume_written"] = percent >= 0
    if percent >= 0:
        return f"In-game volume {percent}% written to Roblox settings." if changed \
            else f"In-game volume {percent}% already set."
    return "In-game volume override removed." if changed else None


def apply_performance_file_settings(settings: dict, exe_path: str = "",
                                    local_appdata: Path | None = None,
                                    backup_dir: Path | None = None,
                                    skip_basic_settings: bool = False) -> list[str]:
    """Apply graphics preset (+ FPS cap/volume unless skipped); returns log lines.

    ``skip_basic_settings`` (used at launch while another client is running)
    leaves GlobalBasicSettings untouched: a running client rewrites that
    file from its in-memory values on exit, so writing now would only fight
    it and churn the file back and forth. Values already on disk still
    apply to the newly launching client. Mutates ``settings`` managed-key
    bookkeeping (gfx_managed_keys, fps_cap_written, volume_written) so the
    caller can persist it.
    """
    messages: list[str] = []
    path = client_settings_path(exe_path, local_appdata)
    previously = settings.get("gfx_managed_keys") or []
    if not isinstance(previously, list):
        previously = []
    result = write_client_settings(path, clean_gfx_preset(settings.get("gfx_preset", "default")),
                                   [str(k) for k in previously])
    if result.ok:
        settings["gfx_managed_keys"] = list(result.managed_flags)
        if result.changed:
            messages.append(f"Graphics preset applied ({path}).")
    else:
        messages.append(f"Graphics preset: {result.error}")
    if skip_basic_settings:
        return messages
    fps_message = apply_fps_cap(settings, local_appdata, backup_dir=backup_dir)
    if fps_message:
        messages.append(fps_message)
    volume_message = apply_volume(settings, local_appdata, backup_dir=backup_dir)
    if volume_message:
        messages.append(volume_message)
    return messages


def restore_ram_setting_backups(
        local_appdata: Path | None = None,
        backup_dir: Path | None = None) -> tuple[int, tuple[str, ...]]:
    """Restore GlobalBasicSettings_*.xml files from RAM's setting backups.

    Backups live in RAM's own backup dir; legacy in-place ``*.ram-backup``
    files next to the XML are restored (and cleaned up) too, so RAM versions
    before the relocation restore seamlessly. Only files RAM itself edited
    (FPS cap / volume) are touched. The original bytes are written
    atomically and the consumed backup is removed. Returns (count, names).
    """
    directory = (local_appdata or (Path.home() / "AppData" / "Local")) / "Roblox"
    if not directory.is_dir():
        return 0, ()
    restored: list[str] = []
    seen: set[str] = set()

    def _restore_from(backup: Path) -> None:
        target_name = backup.name.removesuffix(".ram-backup")
        if not target_name.startswith("GlobalBasicSettings_") or target_name in seen:
            return
        try:
            _atomic_write_bytes(directory / target_name, backup.read_bytes())
            backup.unlink()
        except OSError:
            return
        seen.add(target_name)
        restored.append(target_name)

    for backup in sorted(
            _ram_backup_dir(backup_dir).glob("GlobalBasicSettings_*.xml.ram-backup")):
        _restore_from(backup)
    for backup in sorted(directory.glob("GlobalBasicSettings_*.xml.ram-backup")):
        if backup.name.removesuffix(".ram-backup") in seen:
            try:  # superseded by the canonical RAM-dir backup: just clean up
                backup.unlink()
            except OSError:
                pass
            continue
        _restore_from(backup)
    return len(restored), tuple(restored)
