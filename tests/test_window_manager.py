# Fake-backend tests for window layout, anti-AFK, registry, breaker, and the
# Roblox client-settings writers. The Win32 layer is exercised through a
# fake so the suite runs on any OS; Tk smoke stays display-gated like test_ui.
# ruff: noqa: BLE001
from __future__ import annotations

import base64
import ctypes
import gc
import json
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from contextlib import nullcontext
from pathlib import Path
from unittest import mock

from ram_app.core import (
    AccountStore,
    HttpResult,
    LaunchTarget,
    RobloxAPI,
    SecurityError,
    build_direct_args,
    transport_self_check,
)
from ram_app.window_manager import (
    _POINT,
    _RECT,
    GWL_STYLE,
    INPUT_KEYBOARD,
    INPUT_MOUSE,
    KEYEVENTF_KEYUP,
    KEYEVENTF_SCANCODE,
    MOUSEEVENTF_ABSOLUTE,
    MOUSEEVENTF_LEFTDOWN,
    MOUSEEVENTF_LEFTUP,
    SW_MINIMIZE,
    SW_RESTORE,
    VK_SPACE,
    WM_CHAR,
    WM_KEYDOWN,
    WM_KEYUP,
    WM_LBUTTONDOWN,
    WM_LBUTTONUP,
    WM_MOUSEMOVE,
    WM_MOUSEWHEEL,
    AntiAfkController,
    InstanceRegistry,
    LayoutSettings,
    MacroRunner,
    MonitorDesc,
    RawWindow,
    Rect,
    RelaunchBreaker,
    RobloxWindowManager,
    Win32Backend,
    WindowInfo,
    _basic_values_equal,
    _configure_function,
    apply_fps_cap,
    apply_performance_file_settings,
    apply_volume,
    build_gfx_flags,
    capacity,
    clean_anti_afk_action,
    clean_anti_afk_interval_minutes,
    clean_macro_preset,
    clear_legacy_exe_client_settings,
    client_settings_path,
    compute_rects,
    find_basic_settings_file,
    grid_size,
    macro_steps,
    merge_managed_flags,
    mirror_absolute_point,
    mirror_char_for_vk,
    mirror_client_point,
    mirror_key_lparam,
    mirror_mouse_button_flag,
    mirror_wheel_delta,
    mirror_xbutton_data,
    plan_layout,
    restore_ram_setting_backups,
    write_client_settings,
)


def _cleanup_temp_dir(temp) -> None:
    # Windows may keep just-closed app/Tk files briefly locked; retry cleanup.
    for attempt in range(15):
        try:
            temp.cleanup()
            return
        except OSError:
            if attempt == 14:
                raise
            gc.collect()
            time.sleep(0.2)


class FakeCrypto:
    use_dpapi = True
    init_error = ""

    def encrypt(self, plaintext):
        return "dpapi:fake-" + base64.b64encode(plaintext.encode()).decode()

    def decrypt(self, stored):
        if stored.startswith("dpapi:fake-"):
            return base64.b64decode(stored[len("dpapi:fake-"):]).decode()
        if stored.startswith("dpapi:"):
            raise SecurityError("unknown dpapi")
        return stored

    def needs_migration(self, stored):
        return False


class FakeBackend:
    """Minimal Win32 stand-in: Roblox clamp, styles, focus, cursor, memory."""

    def __init__(self, min_w=816, min_h=638):
        self.available = True
        self.min_w = min_w
        self.min_h = min_h
        self.windows: list[RawWindow] = []
        self.pids: list[int] = []
        self.command_lines: dict[int, str] = {}
        self.monitors_list = [MonitorDesc(
            device=r"\\.\DISPLAY1", label="",
            bounds=Rect(0, 0, 1920, 1080), work=Rect(0, 0, 1920, 1040), primary=True)]
        self.rects: dict[int, Rect] = {}
        self.minimized: set[int] = set()
        self.styles: dict[int, int] = {}
        self.titles: dict[int, str] = {}
        self.foreground = 999
        self.cursor = (10, 20)
        self.cursor_log: list[tuple[int, int]] = []
        self.keys: list[int] = []
        self.moves: list[tuple[int, int]] = []
        self.shown: list[tuple[int, int]] = []
        self.priority: dict[int, str] = {}
        self.working_set: dict[int, int] = {}
        self.trimmed: list[int] = []
        self.closed: list[int] = []
        self.placed: list[tuple[int, Rect]] = []
        self.fail_foreground: set[int] = set()
        self.on_key = None

    def dpi_scope(self):
        return nullcontext()

    def enum_top_windows(self):
        return list(self.windows)

    def roblox_pids(self):
        return list(self.pids)

    def process_command_line(self, pid):
        return self.command_lines.get(pid, "")

    def list_monitors(self):
        return list(self.monitors_list)

    def is_window(self, hwnd):
        return hwnd in self.rects

    def is_iconic(self, hwnd):
        return hwnd in self.minimized

    def show_window(self, hwnd, command):
        self.shown.append((hwnd, command))
        if command == SW_MINIMIZE:
            self.minimized.add(hwnd)
        elif command == SW_RESTORE:
            self.minimized.discard(hwnd)
        return True

    def get_window_style(self, hwnd, index):
        return self.styles.get((hwnd, index), 0)

    def set_window_style(self, hwnd, index, value):
        self.styles[(hwnd, index)] = value
        return True

    def frame_changed(self, hwnd):
        return True

    def place_window(self, hwnd, target, insert_after="none", to_front=True):
        width = max(target.width, self.min_w)
        height = max(target.height, self.min_h)
        actual = Rect(target.left, target.top, target.left + width, target.top + height)
        self.rects[hwnd] = actual
        self.placed.append((hwnd, target))
        return actual

    def window_rect(self, hwnd):
        return self.rects.get(hwnd)

    def foreground_window(self):
        return self.foreground

    def force_foreground(self, hwnd):
        if hwnd in self.fail_foreground:
            return False
        self.foreground = hwnd
        return True

    def set_window_text(self, hwnd, text):
        self.titles[hwnd] = text
        return True

    def post_close(self, hwnd):
        self.closed.append(hwnd)
        return True

    def cursor_pos(self):
        return self.cursor

    def set_cursor_pos(self, x, y):
        self.cursor = (x, y)
        self.cursor_log.append((x, y))
        return True

    def mouse_move_relative(self, dx, dy):
        self.moves.append((dx, dy))
        return True

    def key_press(self, vk):
        self.keys.append(vk)
        if self.on_key is not None:
            self.on_key(vk)
        return True

    def set_process_priority(self, pid, level):
        self.priority[pid] = level
        return True

    def process_working_set(self, pid):
        return self.working_set.get(pid)

    def empty_working_set(self, pid):
        self.trimmed.append(pid)
        if pid in self.working_set:
            self.working_set[pid] = 10 * 1024 * 1024
        return True


def make_manager(backend=None):
    backend = backend or FakeBackend()
    return RobloxWindowManager(backend, sleep=lambda _seconds: None), backend


class LayoutMathTests(unittest.TestCase):
    def test_auto_grid_tiles_area_without_overlap(self):
        settings = LayoutSettings()
        rects, overlap, cols, rows = compute_rects(2, Rect(0, 0, 1920, 1040), settings)
        self.assertFalse(overlap)
        self.assertEqual((cols, rows), (2, 1))
        self.assertEqual(rects[0], Rect(0, 0, 960, 1040))
        self.assertEqual(rects[1], Rect(960, 0, 1920, 1040))

    def test_overlap_when_cells_below_roblox_minimum(self):
        settings = LayoutSettings()
        rects, overlap, _cols, _rows = compute_rects(4, Rect(0, 0, 1920, 1040), settings)
        self.assertTrue(overlap)
        for rect in rects:
            self.assertGreaterEqual(rect.width, 816)
            self.assertGreaterEqual(rect.height, 638)

    def test_custom_grid_honored_with_overflow_rows(self):
        settings = LayoutSettings(mode="grid", cols=2, rows=2)
        _rects, _overlap, cols, rows = compute_rects(6, Rect(0, 0, 2000, 2000), settings)
        self.assertEqual((cols, rows), (2, 3))

    def test_grid_size_prefers_feasible_cells(self):
        settings = LayoutSettings()
        cols, rows = grid_size(4, Rect(0, 0, 1920, 1040), settings, 816, 638)
        self.assertLessEqual(cols * rows, 8)
        self.assertGreaterEqual(cols, 1)

    def test_capacity_counts_minimum_windows(self):
        settings = LayoutSettings()
        self.assertEqual(capacity(Rect(0, 0, 1920, 1040), settings, 816, 638), 2)
        self.assertEqual(capacity(Rect(0, 0, 1632, 1276), settings, 816, 638), 4)
        self.assertEqual(capacity(Rect(0, 0, 1920, 1040), settings, 0, 0), 0)

    def test_fixed_mode_uses_fixed_size_and_cascades(self):
        settings = LayoutSettings(mode="fixed", fixed_w=800, fixed_h=600)
        rects, _overlap, _cols, _rows = compute_rects(3, Rect(0, 0, 1700, 700), settings)
        self.assertEqual(rects[0].width, 816)  # Roblox framed minimum wins over 800x600
        self.assertEqual(rects[1].left, rects[0].right)

    def test_gap_and_margin_are_respected(self):
        settings = LayoutSettings(mode="grid", cols=2, rows=1, gap=10, margin=20)
        rects, overlap, _c, _r = compute_rects(2, Rect(0, 0, 1000, 800), settings, 100, 100)
        self.assertFalse(overlap)
        self.assertEqual(rects[0].left, 20)
        self.assertEqual(rects[1].left - rects[0].right, 10)
        self.assertEqual(rects[1].right, 980)

    def test_scale_shrinks_inside_cell_but_not_below_minimum(self):
        settings = LayoutSettings(mode="grid", cols=1, rows=1, scale=50)
        rects, _o, _c, _r = compute_rects(1, Rect(0, 0, 2000, 1500), settings)
        self.assertEqual((rects[0].width, rects[0].height), (1000, 750))

    def test_layout_settings_from_settings_clamps(self):
        parsed = LayoutSettings.from_settings({
            "window_layout_mode": "bogus", "window_scale": 5, "window_gap": -3,
            "anti_afk_interval": 999, "window_fixed_w": 10,
        })
        self.assertEqual(parsed.mode, "auto")
        self.assertEqual(parsed.scale, 20)
        self.assertEqual(parsed.gap, 0)
        self.assertEqual(parsed.fixed_w, 200)
        self.assertEqual(clean_anti_afk_interval_minutes(999), 19)
        self.assertEqual(clean_anti_afk_interval_minutes("junk"), 12)

    def test_plan_layout_reports_overlap_and_capacity(self):
        plan = plan_layout(4, Rect(0, 0, 1920, 1040), LayoutSettings())
        self.assertTrue(plan.overlap)
        self.assertEqual(plan.capacity, 2)
        self.assertEqual(len(plan.rects), 4)


class WindowManagerTests(unittest.TestCase):
    def test_find_windows_picks_biggest_visible_unowned(self):
        manager, backend = make_manager()
        backend.pids = [11, 22, 33]
        backend.windows = [
            RawWindow(1, 11, "small", Rect(0, 0, 200, 200)),
            RawWindow(2, 11, "Roblox", Rect(0, 0, 1000, 700)),
            RawWindow(3, 22, "popup", Rect(0, 0, 500, 400), owner=True),
            RawWindow(4, 22, "Roblox", Rect(50, 50, 1050, 750)),
        ]
        found = {w.pid: w for w in manager.find_windows()}
        self.assertEqual(found[11].hwnd, 2)
        self.assertEqual(found[22].hwnd, 4)
        self.assertEqual(found[33].hwnd, 0)  # ghost entry for windowless PID

    def test_apply_layout_probe_measures_larger_minimum(self):
        backend = FakeBackend(min_w=900, min_h=700)
        manager, _ = make_manager(backend)
        for hwnd, pid in ((1, 101), (2, 102)):
            backend.rects[hwnd] = Rect(0, 0, 800, 600)
        settings = LayoutSettings(mode="fixed", fixed_w=800, fixed_h=600)
        windows = [WindowInfo(1, 101), WindowInfo(2, 102)]
        monitor = MonitorDesc(bounds=Rect(0, 0, 3000, 1200), work=Rect(0, 0, 3000, 1200))
        outcome = manager.apply_layout(windows, settings, monitor)
        self.assertTrue(outcome.measured_min_changed)
        self.assertEqual((outcome.min_w, outcome.min_h), (900, 700))
        self.assertEqual((settings.min_w, settings.min_h), (900, 700))
        self.assertEqual(outcome.placed[0].target.width, 900)

    def test_borderless_style_applied_and_restored(self):
        manager, backend = make_manager()
        styled = 0x16CF0000
        backend.rects[5] = Rect(0, 0, 800, 600)
        backend.styles[(5, GWL_STYLE)] = styled
        settings = LayoutSettings(mode="grid", cols=1, rows=1, borderless=True)
        monitor = MonitorDesc(bounds=Rect(0, 0, 1920, 1080), work=Rect(0, 0, 1920, 1080))
        manager.apply_layout([WindowInfo(5, 55)], settings, monitor)
        self.assertNotEqual(backend.styles[(5, GWL_STYLE)], styled)
        self.assertEqual(manager.restore_borders(), 1)
        self.assertEqual(backend.styles[(5, GWL_STYLE)], styled)

    def test_label_titles_use_account_names(self):
        manager, backend = make_manager()
        backend.rects[7] = Rect(0, 0, 900, 700)
        settings = LayoutSettings(mode="grid", cols=1, rows=1, label_titles=True)
        monitor = MonitorDesc(bounds=Rect(0, 0, 1920, 1080), work=Rect(0, 0, 1920, 1080))
        manager.apply_layout([WindowInfo(7, 77)], settings, monitor, names={77: "alice"})
        self.assertEqual(backend.titles[7], "alice")

    def test_trim_memory_reports_freed_bytes(self):
        manager, backend = make_manager()
        backend.working_set = {31: 300 * 1024 * 1024, 32: 100 * 1024 * 1024}
        result = manager.trim_memory([31, 32])
        self.assertEqual(result.failed, ())
        self.assertEqual(result.total_freed, (290 + 90) * 1024 * 1024)

    def test_set_priority_delegates_level(self):
        manager, backend = make_manager()
        self.assertEqual(manager.set_priority([41, 42], "high"), 2)
        self.assertEqual(backend.priority, {41: "high", 42: "high"})
        self.assertEqual(manager.set_priority([41], "bogus"), 1)  # sanitized to normal
        self.assertEqual(backend.priority[41], "normal")


class AntiAfkTests(unittest.TestCase):
    def make_controller(self, backend):
        clock = [1000.0]
        controller = AntiAfkController(
            backend, sleep=lambda _s: None, clock=lambda: clock[0],
            rng=__import__("random").Random(7))
        return controller, clock

    def test_due_windows_respect_schedule(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        controller, clock = self.make_controller(backend)
        window = WindowInfo(1, 11, "Roblox", Rect(0, 0, 900, 700))
        self.assertEqual(controller.due_windows([window], 12, now=clock[0]), [])
        due_at = controller._next_due[1]
        self.assertEqual(controller.due_windows([window], 12, now=due_at - 1), [])
        self.assertEqual(controller.due_windows([window], 12, now=due_at), [window])

    def test_pulse_skips_foreground_window(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        backend.rects[2] = Rect(1000, 0, 1900, 700)
        backend.foreground = 1
        controller, _clock = self.make_controller(backend)
        windows = [WindowInfo(1, 11), WindowInfo(2, 22)]
        result = controller.pulse(windows, "space", 12)
        self.assertEqual(result.pulsed, 1)
        self.assertEqual(result.skipped_foreground, 1)
        self.assertEqual(backend.keys, [0x20])
        self.assertEqual(backend.foreground, 1)  # restored after the pulse

    def test_pulse_inter_window_sleep_is_jittered_within_bounds(self):
        backend = FakeBackend()
        sleeps = []
        controller = AntiAfkController(
            backend, sleep=sleeps.append, clock=lambda: 1000.0,
            rng=__import__("random").Random(11))
        windows = [WindowInfo(i, 10 + i) for i in (1, 2, 3, 4)]
        for window in windows:
            backend.rects[window.hwnd] = Rect(0, 0, 900, 700)
        result = controller.pulse(windows, "space", 12, force=True)
        self.assertEqual(result.pulsed, 4)
        self.assertGreaterEqual(len(sleeps), 3)
        for value in sleeps:
            self.assertGreaterEqual(value, 0.05)
            self.assertLessEqual(value, 0.35)
        self.assertGreater(len(set(sleeps)), 1)  # not a metronome

    def test_pulse_zoom_presses_i_then_o(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        controller, _clock = self.make_controller(backend)
        result = controller.pulse([WindowInfo(1, 11)], "zoom", 12, force=True)
        self.assertEqual(result.pulsed, 1)
        self.assertEqual(backend.keys, [0x49, 0x4F])  # VK_I, VK_O

    def test_nudge_restores_cursor_position(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(100, 100, 1000, 800)
        backend.cursor = (5, 6)
        controller, _clock = self.make_controller(backend)
        result = controller.pulse([WindowInfo(1, 11)], "nudge", 12, force=True)
        self.assertEqual(result.pulsed, 1)
        self.assertEqual(backend.moves, [(4, 2), (-4, -2)])
        self.assertEqual(backend.cursor, (5, 6))
        self.assertIn((550, 450), backend.cursor_log)  # window centre visited

    def test_pulse_is_not_reentrant(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        controller, _clock = self.make_controller(backend)
        nested: list = []
        backend.on_key = lambda _vk: nested.append(
            controller.pulse([WindowInfo(1, 11)], "space", 12, force=True))
        controller.pulse([WindowInfo(1, 11)], "space", 12, force=True)
        self.assertEqual(len(nested), 1)
        self.assertTrue(nested[0].busy)

    def test_unfocusable_window_is_reported_failed(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        backend.fail_foreground.add(1)
        controller, _clock = self.make_controller(backend)
        result = controller.pulse([WindowInfo(1, 11)], "nudge", 12, force=True)
        self.assertEqual(result.pulsed, 0)
        self.assertEqual(result.failed_hwnds, (1,))


    def test_delay_is_proportional_and_capped(self):
        controller, _clock = self.make_controller(FakeBackend())
        short = [controller._delay(300.0) for _ in range(30)]
        self.assertTrue(all(240.0 <= value <= 315.0 for value in short))
        long = [controller._delay(1140.0) for _ in range(30)]
        self.assertTrue(all(912.0 <= value <= 1020.0 for value in long))

    def test_rotate_cycles_nudge_space_zoom(self):
        self.assertEqual(clean_anti_afk_action("rotate"), "rotate")
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        controller, _clock = self.make_controller(backend)
        window = WindowInfo(1, 11)
        for _ in range(3):
            result = controller.pulse([window], "rotate", 12, force=True)
            self.assertEqual(result.pulsed, 1)
        self.assertEqual(backend.moves, [(4, 2), (-4, -2)])  # 1st: nudge
        self.assertEqual(backend.keys, [0x20, 0x49, 0x4F])  # 2nd: space, 3rd: I+O


class MacroTests(unittest.TestCase):
    def test_runner_executes_steps_until_stopped(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        stop = threading.Event()
        backend.on_key = lambda _vk: stop.set()
        runner = MacroRunner(backend)
        result = runner.run(
            [WindowInfo(1, 11)],
            (("key", 0x20), ("wait", 5.0), ("move", 3, 0)),
            stop)
        self.assertTrue(result.stopped)
        self.assertEqual(result.steps_run, 1)
        self.assertEqual(result.windows_touched, 1)
        self.assertEqual(backend.keys, [0x20])
        self.assertEqual(backend.moves, [])

    def test_runner_jump_loop_preset_sequence(self):
        backend = FakeBackend()
        backend.rects[1] = Rect(0, 0, 900, 700)
        stop = threading.Event()
        presses: list[int] = []

        def _on_key(vk) -> None:
            presses.append(vk)
            if len(presses) >= 2:
                stop.set()

        backend.on_key = _on_key
        runner = MacroRunner(backend, wait=lambda _seconds: False)
        result = runner.run([WindowInfo(1, 11)], macro_steps("jump_loop"), stop)
        self.assertTrue(result.stopped)
        self.assertEqual(result.steps_run, 5)
        self.assertEqual(backend.keys, [0x20, 0x20])
        self.assertEqual(backend.moves, [(14, 0)])

    def test_clean_macro_preset_fallback(self):
        self.assertEqual(clean_macro_preset("wander"), "wander")
        self.assertEqual(clean_macro_preset("nope"), "idle")
        self.assertEqual(macro_steps("nope"), macro_steps("idle"))
        self.assertTrue(macro_steps("jump_loop"))


class RestoreBackupTests(unittest.TestCase):
    def test_restore_ram_setting_backups(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(_cleanup_temp_dir, tmp)
        directory = Path(tmp.name) / "Roblox"
        directory.mkdir(parents=True)
        current = directory / "GlobalBasicSettings_7.xml"
        backup = directory / "GlobalBasicSettings_7.xml.ram-backup"
        current.write_text("modified", encoding="utf-8")
        backup.write_text("original", encoding="utf-8")
        count, names = restore_ram_setting_backups(Path(tmp.name))
        self.assertEqual(count, 1)
        self.assertEqual(names, ("GlobalBasicSettings_7.xml",))
        self.assertEqual(current.read_text(encoding="utf-8"), "original")
        self.assertFalse(backup.exists())
        self.assertEqual(restore_ram_setting_backups(Path(tmp.name)), (0, ()))

    def test_restore_prefers_ram_backup_dir_and_cleans_legacy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(_cleanup_temp_dir, tmp)
        directory = Path(tmp.name) / "Roblox"
        directory.mkdir(parents=True)
        backup_dir = Path(tmp.name) / "ram-backups"
        backup_dir.mkdir()
        current = directory / "GlobalBasicSettings_7.xml"
        ram_backup = backup_dir / "GlobalBasicSettings_7.xml.ram-backup"
        legacy_backup = directory / "GlobalBasicSettings_7.xml.ram-backup"
        current.write_text("modified", encoding="utf-8")
        ram_backup.write_text("original-new", encoding="utf-8")
        legacy_backup.write_text("original-legacy", encoding="utf-8")
        count, names = restore_ram_setting_backups(Path(tmp.name), backup_dir=backup_dir)
        self.assertEqual(count, 1)
        self.assertEqual(names, ("GlobalBasicSettings_7.xml",))
        self.assertEqual(current.read_text(encoding="utf-8"), "original-new")
        self.assertFalse(ram_backup.exists())
        self.assertFalse(legacy_backup.exists())


class BackendInitTests(unittest.TestCase):
    def test_configure_function_tolerates_missing_export(self):
        class _FakeLib:
            pass

        lib = _FakeLib()
        lib.Present = _FakeLib()
        fn = _configure_function(lib, "Present", [int], bool)
        self.assertIs(fn, lib.Present)
        self.assertEqual(fn.argtypes, [int])
        self.assertIs(fn.restype, bool)
        self.assertIsNone(_configure_function(lib, "Missing", [int], bool))

    def test_win32_backend_records_init_state(self):
        backend = Win32Backend()
        self.assertIsInstance(backend.init_error, str)
        self.assertIsInstance(backend._missing_functions, tuple)

    def test_manager_backend_error(self):
        backend = FakeBackend()
        manager = RobloxWindowManager(backend)
        self.assertEqual(manager.backend_error(), "")
        backend.init_error = "user32: boom"
        self.assertEqual(manager.backend_error(), "user32: boom")


class _FakeMirrorUser32:
    """Minimal user32 stand-in for mirror-dispatch tests (no real Win32).

    Windows: 111 (source, 800x600 at screen offset 100,50), 222 (800x600 at
    200,50), 333 (1600x1200 at 300,50). Virtual screen is 1920x1080 at 0,0.
    """

    def __init__(self):
        self.foreground = 111
        self.posted = []      # (hwnd, message, wparam, lparam)
        self.activated = []   # hwnd order passed to SetForegroundWindow
        self.cursor = (640, 480)
        self.cursor_sets = []  # (x, y) order passed to SetCursorPos
        self._client_sizes = {111: (800, 600), 222: (800, 600), 333: (1600, 1200)}
        self._offsets = {111: (100, 50), 222: (200, 50), 333: (300, 50)}
        self._metrics = {76: 0, 77: 0, 78: 1920, 79: 1080}

    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowThreadProcessId(self, hwnd, pid_ref):
        return 999  # every fake window lives on the same thread

    def AttachThreadInput(self, first, second, attached):
        return True

    def BringWindowToTop(self, hwnd):
        return True

    def SetForegroundWindow(self, hwnd):
        value = int(hwnd.value if isinstance(hwnd, ctypes.c_void_p) else hwnd)
        self.foreground = value
        self.activated.append(value)
        return True

    def GetCursorPos(self, point_ref):
        pointer = ctypes.cast(point_ref, ctypes.POINTER(ctypes.c_int32))
        pointer[0] = self.cursor[0]
        pointer[1] = self.cursor[1]
        return True

    def SetCursorPos(self, x, y):
        self.cursor = (int(x), int(y))
        self.cursor_sets.append((int(x), int(y)))
        return True

    def MapVirtualKeyW(self, vk, map_type):
        return vk + 0x100  # deterministic fake scan code

    def GetClientRect(self, hwnd, rect_ref):
        rect = ctypes.cast(rect_ref, ctypes.POINTER(_RECT)).contents
        width, height = self._client_sizes[int(hwnd)]
        rect.left, rect.top, rect.right, rect.bottom = 0, 0, width, height
        return True

    def ScreenToClient(self, hwnd, point_ref):
        point = ctypes.cast(point_ref, ctypes.POINTER(_POINT)).contents
        offset_x, offset_y = self._offsets[int(hwnd)]
        point.x -= offset_x
        point.y -= offset_y
        return True

    def ClientToScreen(self, hwnd, point_ref):
        point = ctypes.cast(point_ref, ctypes.POINTER(_POINT)).contents
        offset_x, offset_y = self._offsets[int(hwnd)]
        point.x += offset_x
        point.y += offset_y
        return True

    def GetSystemMetrics(self, index):
        return self._metrics[index]

    def PostMessageW(self, hwnd, message, wparam, lparam):
        self.posted.append((int(hwnd), int(message),
                            int(wparam or 0), int(lparam or 0)))
        return True


def _make_mirror_backend(mode: str, refresh_ms: int = 0) -> Win32Backend:
    """A Win32Backend shell wired to the fake user32 (dispatch-only tests)."""
    backend = Win32Backend.__new__(Win32Backend)  # available via fake _user32/_kernel32
    backend._user32 = _FakeMirrorUser32()
    backend._kernel32 = types.SimpleNamespace(GetCurrentThreadId=lambda: 4242)
    backend._mirror_provider = lambda: (111, 222, 333)
    backend._mirror_mode = mode
    backend._mirror_refresh_ms = refresh_ms
    backend._mirror_stats_count = 0
    backend._mirror_error = ""
    backend._mirror_held_keys = {}
    backend._mirror_held_buttons = {}
    backend._mirror_last_source = 0
    backend._mirror_last_sweep = 0.0
    backend._mirror_last_point = None
    backend._mirror_last_targets = []
    backend._mirror_key_retry_after = {}
    backend._mirror_dropped_count = 0
    backend.sent_inputs = []
    backend.sent_batches = []

    def _fake_send(events):
        events = list(events)
        backend.sent_batches.append(events)
        backend.sent_inputs.extend(events)
        return True

    backend._send_input = _fake_send
    return backend


class InputMirrorTests(unittest.TestCase):
    def test_mirror_client_point_scales_and_clamps(self):
        self.assertEqual(
            mirror_client_point(100, 100, 200, 200, 400, 300), (200, 150))
        self.assertEqual(mirror_client_point(0, 0, 200, 200, 400, 300), (0, 0))
        self.assertEqual(
            mirror_client_point(199, 199, 200, 200, 400, 300), (398, 298))
        self.assertEqual(
            mirror_client_point(250, -5, 200, 200, 400, 300), (399, 0))
        # Same size keeps the exact pixel.
        self.assertEqual(
            mirror_client_point(37, 91, 800, 600, 800, 600), (37, 91))
        # Degenerate sizes fall back to the raw point.
        self.assertEqual(mirror_client_point(10, 20, 0, 0, 400, 300), (10, 20))

    def test_mirror_key_lparam_bits(self):
        down = mirror_key_lparam(0x11, False, False)
        self.assertEqual(down & 0xFFFF, 1)
        self.assertEqual((down >> 16) & 0xFF, 0x11)
        self.assertEqual(down & (1 << 24), 0)
        self.assertEqual(down & (3 << 30), 0)
        up = mirror_key_lparam(0x11, True, True)
        self.assertTrue(up & (1 << 24))
        self.assertTrue(up & (1 << 30))
        self.assertTrue(up & (1 << 31))

    def test_mirror_char_for_vk(self):
        self.assertEqual(mirror_char_for_vk(0x57), ord("w"))  # VK_W
        self.assertEqual(mirror_char_for_vk(0x41), ord("a"))  # VK_A
        self.assertEqual(mirror_char_for_vk(0x35), ord("5"))  # VK_5
        self.assertEqual(mirror_char_for_vk(VK_SPACE), 0x20)
        self.assertEqual(mirror_char_for_vk(0x10), 0)  # VK_SHIFT: no char

    def test_backend_mirror_inert_without_win32(self):
        backend = Win32Backend()
        if backend.available:  # real Windows: hook install is manual-test territory
            self.assertTrue(backend.set_input_mirror(False))
            return
        self.assertFalse(backend.set_input_mirror(True, lambda: (1, 2)))
        self.assertTrue(backend.set_input_mirror(False))
        self.assertFalse(backend.input_mirror_active())
        self.assertEqual(backend.input_mirror_stats(), 0)
        self.assertEqual(backend.input_mirror_error_text(), "")
        self.assertEqual(backend.input_mirror_held(), ())

    def test_manager_delegates_to_backend_setter(self):
        fake = FakeBackend()
        calls = []

        def fake_setter(enabled, provider=None, mode="focus", hold_refresh_ms=0):
            calls.append((enabled, provider, mode, hold_refresh_ms))
            return True

        fake.set_input_mirror = fake_setter
        fake.input_mirror_active = lambda: True
        manager = RobloxWindowManager(backend=fake)
        provider = lambda: (111, 222)
        self.assertTrue(manager.set_input_mirror(True, provider))
        self.assertEqual(calls, [(True, provider, "focus", 0)])
        self.assertTrue(manager.set_input_mirror(True, provider, "message", 150))
        self.assertEqual(calls[-1], (True, provider, "message", 150))
        self.assertTrue(manager.input_mirror_active())

    def test_manager_without_backend_mirror_support_fails_cleanly(self):
        manager = RobloxWindowManager(backend=FakeBackend())  # no mirror API
        self.assertFalse(manager.set_input_mirror(True, lambda: ()))
        self.assertFalse(manager.input_mirror_active())

    def test_mirror_mouse_button_flag_mapping(self):
        self.assertEqual(mirror_mouse_button_flag(WM_LBUTTONDOWN),
                         MOUSEEVENTF_LEFTDOWN)
        self.assertNotEqual(mirror_mouse_button_flag(WM_LBUTTONUP), 0)
        self.assertEqual(mirror_mouse_button_flag(WM_MOUSEWHEEL), 0)
        self.assertEqual(mirror_mouse_button_flag(WM_MOUSEMOVE), 0)

    def test_mirror_wheel_delta_sign(self):
        self.assertEqual(mirror_wheel_delta(120 << 16), 120)
        self.assertEqual(mirror_wheel_delta(((-120) & 0xFFFF) << 16), -120)
        self.assertEqual(mirror_wheel_delta(0), 0)

    def test_mirror_xbutton_data(self):
        self.assertEqual(mirror_xbutton_data(1 << 16), 1)
        self.assertEqual(mirror_xbutton_data(2 << 16), 2)
        self.assertEqual(mirror_xbutton_data(7 << 16), 0)

    def test_mirror_absolute_point_normalisation(self):
        self.assertEqual(mirror_absolute_point(960, 540, 0, 0, 1920, 1080),
                         (32768, 32768))
        self.assertEqual(mirror_absolute_point(100, 50, 100, 50, 1920, 1080),
                         (0, 0))
        self.assertEqual(mirror_absolute_point(99999, -50, 0, 0, 1920, 1080),
                         (65535, 0))

    def test_focus_key_edge_delivered_once_and_repeat_ignored(self):
        backend = _make_mirror_backend("focus")
        fake = backend._user32
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))  # W down
        self.assertEqual(len(backend.sent_batches), 2)
        for batch in backend.sent_batches:
            self.assertEqual(len(batch), 1)
            event = batch[0]
            self.assertEqual(event.type, INPUT_KEYBOARD)
            self.assertEqual(event.u.ki.wVk, 0x57)
            self.assertEqual(event.u.ki.wScan, 0x157)
            self.assertTrue(event.u.ki.dwFlags & KEYEVENTF_SCANCODE)
            self.assertFalse(event.u.ki.dwFlags & KEYEVENTF_KEYUP)
        # Each target was foregrounded in turn, then focus returned to source.
        self.assertEqual(fake.activated, [222, 333, 111])
        self.assertEqual(backend._mirror_stats_count, 2)
        self.assertEqual(backend.input_mirror_held(), (0x57,))
        # Auto-repeat while held: state already mirrored, zero delivery work
        # (this is what made v1.0.10 stutter: a focus cycle per repeat).
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        self.assertEqual(len(backend.sent_batches), 2)
        self.assertEqual(fake.activated, [222, 333, 111])
        # Release: exactly one more edge per target.
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, True, False))  # W up
        self.assertEqual(len(backend.sent_batches), 4)
        self.assertTrue(all(batch[0].u.ki.dwFlags & KEYEVENTF_KEYUP
                            for batch in backend.sent_batches[2:]))
        self.assertEqual(backend._mirror_stats_count, 4)
        self.assertEqual(backend.input_mirror_held(), ())
        # Stray second release: nothing happens.
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, True, False))
        self.assertEqual(len(backend.sent_batches), 4)

    def test_focus_click_batch_maps_position_and_restores_cursor(self):
        backend = _make_mirror_backend("focus")
        fake = backend._user32
        # Screen (500, 350) in source 111 is client (400, 300) of 800x600.
        backend._dispatch_mirror_event(("mouse", WM_LBUTTONDOWN, 500, 350, 0))
        self.assertEqual(len(backend.sent_batches), 2)
        first, second = backend.sent_batches
        # Each target receives ONE atomic [move, button] batch.
        for batch in (first, second):
            self.assertEqual(len(batch), 2)
            self.assertEqual(batch[0].type, INPUT_MOUSE)
            self.assertEqual(batch[1].type, INPUT_MOUSE)
            self.assertTrue(batch[1].u.mi.dwFlags & MOUSEEVENTF_LEFTDOWN)
            self.assertTrue(batch[1].u.mi.dwFlags & MOUSEEVENTF_ABSOLUTE)
            self.assertEqual(batch[0].u.mi.dx, batch[1].u.mi.dx)
            self.assertEqual(batch[0].u.mi.dy, batch[1].u.mi.dy)
        # Target 222: client (400, 300) -> screen (600, 350).
        self.assertEqual(first[0].u.mi.dx, round(600 * 65535 / 1920))
        self.assertEqual(first[0].u.mi.dy, round(350 * 65535 / 1080))
        # Target 333 is 1600x1200: client (800, 600) -> screen (1100, 650).
        self.assertEqual(second[0].u.mi.dx, round(1100 * 65535 / 1920))
        self.assertEqual(second[0].u.mi.dy, round(650 * 65535 / 1080))
        self.assertEqual(fake.activated, [222, 333, 111])
        self.assertEqual(backend._mirror_stats_count, 2)
        # The user's real cursor was put back exactly where it started.
        self.assertEqual(fake.cursor_sets, [(640, 480)])
        self.assertEqual(fake.cursor, (640, 480))
        backend._dispatch_mirror_event(("mouse", WM_LBUTTONUP, 500, 350, 0))
        self.assertEqual(len(backend.sent_batches), 4)
        self.assertTrue(all(batch[1].u.mi.dwFlags & MOUSEEVENTF_LEFTUP
                            for batch in backend.sent_batches[2:]))
        self.assertEqual(fake.cursor_sets, [(640, 480), (640, 480)])

    def test_focus_dispatch_ignores_pure_moves_and_outside_clicks(self):
        backend = _make_mirror_backend("focus")
        backend._dispatch_mirror_event(("mouse", WM_MOUSEMOVE, 500, 350, 0))
        backend._dispatch_mirror_event(("mouse", WM_LBUTTONDOWN, 50, 25, 0))
        backend._dispatch_mirror_event(("mouse", WM_MOUSEMOVE, 500, 350, 0))
        backend._dispatch_mirror_event(("mouse", WM_LBUTTONUP, 50, 25, 0))
        self.assertEqual(backend.sent_batches, [])
        self.assertEqual(backend._mirror_stats_count, 0)
        self.assertEqual(backend._mirror_held_buttons, {})

    def test_message_key_edge_posts_once_and_repeat_ignored(self):
        backend = _make_mirror_backend("message")
        fake = backend._user32
        backend._dispatch_mirror_event(("key", 0x57, 0x11, 0, False, False))
        posted = {(hwnd, message) for hwnd, message, _w, _l in fake.posted}
        self.assertEqual(posted, {(222, WM_KEYDOWN), (333, WM_KEYDOWN),
                                  (222, WM_CHAR), (333, WM_CHAR)})
        self.assertEqual(backend.sent_batches, [])
        self.assertEqual(backend._mirror_stats_count, 2)
        # Auto-repeat posts nothing extra; the single keydown holds state.
        backend._dispatch_mirror_event(("key", 0x57, 0x11, 0, False, False))
        self.assertEqual(len(fake.posted), 4)
        backend._dispatch_mirror_event(("key", 0x57, 0x11, 0, True, False))
        keys_up = {(hwnd, message) for hwnd, message, _w, _l in fake.posted
                   if message == WM_KEYUP}
        self.assertEqual(keys_up, {(222, WM_KEYUP), (333, WM_KEYUP)})
        self.assertEqual(backend._mirror_stats_count, 4)

    def test_press_outside_tracked_window_ignored_release_still_cleans(self):
        backend = _make_mirror_backend("focus")
        fake = backend._user32
        fake.foreground = 999  # user is interacting with another app
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        self.assertEqual(backend.sent_batches, [])
        self.assertEqual(backend.input_mirror_held(), ())
        fake.foreground = 111  # back in the source Roblox window, press W
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        self.assertEqual(len(backend.sent_batches), 2)
        fake.foreground = 999  # Alt-Tab away mid-hold, then release W
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, True, False))
        self.assertEqual(len(backend.sent_batches), 4)
        self.assertTrue(all(batch[0].u.ki.dwFlags & KEYEVENTF_KEYUP
                            for batch in backend.sent_batches[2:]))
        self.assertEqual(backend.input_mirror_held(), ())

    def test_failed_keydown_is_retried_by_repeat_after_window(self):
        backend = _make_mirror_backend("focus")
        attempts = []
        backend.force_foreground = lambda hwnd: attempts.append(hwnd) or False
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))  # W down
        # Both targets refused foreground: nothing delivered, key NOT held.
        self.assertEqual(attempts, [222, 333])
        self.assertEqual(backend.sent_batches, [])
        self.assertEqual(backend.input_mirror_held(), ())
        # Immediate auto-repeat is rate-limited by the retry window: no retry yet.
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        self.assertEqual(attempts, [222, 333])
        # Window opens and targets accept foreground again: repeat delivers.
        backend._mirror_key_retry_after[0x57] = 0.0
        del backend.force_foreground
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        self.assertEqual(len(backend.sent_batches), 2)
        self.assertEqual(backend.input_mirror_held(), (0x57,))

    def test_flush_uses_last_targets_when_provider_goes_empty(self):
        backend = _make_mirror_backend("focus")
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))  # W held
        self.assertEqual(backend.input_mirror_held(), (0x57,))
        backend._mirror_provider = lambda: ()
        backend.sent_batches.clear()
        backend._mirror_flush_held()
        # Keyup still reaches the last targets that accepted input.
        self.assertEqual(len(backend.sent_batches), 2)
        self.assertTrue(all(batch[0].u.ki.dwFlags & KEYEVENTF_KEYUP
                            for batch in backend.sent_batches))
        self.assertEqual(backend.input_mirror_held(), ())

    def test_mirror_dropped_defaults_to_zero(self):
        backend = _make_mirror_backend("focus")
        self.assertEqual(backend.input_mirror_dropped(), 0)
        backend._mirror_dropped_count = 3
        self.assertEqual(backend.input_mirror_dropped(), 3)
        manager = RobloxWindowManager(backend=FakeBackend())
        self.assertEqual(manager.input_mirror_dropped(), 0)

    def test_flush_held_releases_all_held_keys(self):
        backend = _make_mirror_backend("focus")
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))  # W
        backend._dispatch_mirror_event(("key", 0x41, 0, 0, False, False))  # A
        self.assertEqual(backend.input_mirror_held(), (0x41, 0x57))
        backend.sent_batches.clear()
        backend._mirror_flush_held()
        self.assertEqual(len(backend.sent_batches), 2)  # one batch per target
        for batch in backend.sent_batches:
            self.assertEqual(len(batch), 2)
            self.assertTrue(all(e.u.ki.dwFlags & KEYEVENTF_KEYUP for e in batch))
            self.assertEqual({e.u.ki.wVk for e in batch}, {0x41, 0x57})
        self.assertEqual(backend.input_mirror_held(), ())

    def test_hold_refresh_sweep_reasserts_held_keys(self):
        backend = _make_mirror_backend("focus", refresh_ms=150)
        backend._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        backend.sent_batches.clear()
        backend._mirror_last_sweep = 0.0  # long overdue
        backend._mirror_maybe_sweep()
        self.assertEqual(len(backend.sent_batches), 2)
        self.assertTrue(all(batch[0].u.ki.wVk == 0x57
                            and not batch[0].u.ki.dwFlags & KEYEVENTF_KEYUP
                            for batch in backend.sent_batches))
        # Immediate second sweep: still within the refresh interval, no-op.
        backend._mirror_maybe_sweep()
        self.assertEqual(len(backend.sent_batches), 2)
        # Refresh disabled: never sweeps.
        backend2 = _make_mirror_backend("focus", refresh_ms=0)
        backend2._dispatch_mirror_event(("key", 0x57, 0, 0, False, False))
        backend2.sent_batches.clear()
        backend2._mirror_last_sweep = 0.0
        backend2._mirror_maybe_sweep()
        self.assertEqual(backend2.sent_batches, [])

    def test_message_mode_mirrors_drag_moves_only(self):
        backend = _make_mirror_backend("message")
        fake = backend._user32
        backend._dispatch_mirror_event(("mouse", WM_MOUSEMOVE, 500, 350, 0))
        self.assertEqual(fake.posted, [])  # pure move, nothing held
        backend._dispatch_mirror_event(("mouse", WM_LBUTTONDOWN, 500, 350, 0))
        fake.posted.clear()
        backend._dispatch_mirror_event(("mouse", WM_MOUSEMOVE, 600, 400, 0))
        messages = {message for _hwnd, message, _w, _l in fake.posted}
        self.assertEqual(messages, {WM_MOUSEMOVE})
        self.assertEqual(len(fake.posted), 2)

    def test_manager_mirror_stats_and_error_delegate(self):
        fake = FakeBackend()
        fake.input_mirror_stats = lambda: 7
        fake.input_mirror_error_text = lambda: "hook failed"
        fake.input_mirror_held = lambda: (0x41, 0x57)
        manager = RobloxWindowManager(backend=fake)
        self.assertEqual(manager.input_mirror_stats(), 7)
        self.assertEqual(manager.input_mirror_error(), "hook failed")
        self.assertEqual(manager.input_mirror_held(), (0x41, 0x57))
        bare = RobloxWindowManager(backend=FakeBackend())  # no mirror API
        self.assertEqual(bare.input_mirror_stats(), 0)
        self.assertEqual(bare.input_mirror_error(), "")
        self.assertEqual(bare.input_mirror_held(), ())


class RegistryTests(unittest.TestCase):
    def test_tracker_match_wins_over_order(self):
        registry = InstanceRegistry()
        registry.add_pending("a", "trk-a", 100.0, frozenset())
        registry.add_pending("b", "trk-b", 101.0, frozenset())
        windows = [WindowInfo(9, 900, "Roblox", Rect(0, 0, 800, 600))]
        adopted = registry.adopt(
            windows, lambda pid: "RobloxPlayerBeta.exe -b trk-b", {900: 102.0}, 102.0)
        self.assertEqual([i.account_id for i in adopted], ["b"])
        self.assertEqual(registry.account_for_pid(900), "b")

    def test_fallback_adopts_oldest_pending_for_new_pid(self):
        registry = InstanceRegistry()
        registry.add_pending("a", "", 100.0, frozenset({50}))
        registry.add_pending("b", "", 105.0, frozenset({50}))
        windows = [WindowInfo(9, 900, "Roblox", Rect(0, 0, 800, 600))]
        adopted = registry.adopt(windows, lambda pid: "", {900: 110.0}, 110.0)
        self.assertEqual([i.account_id for i in adopted], ["a"])

    def test_preexisting_pid_is_never_adopted(self):
        registry = InstanceRegistry()
        registry.add_pending("a", "trk", 100.0, frozenset({900}))
        windows = [WindowInfo(9, 900, "Roblox", Rect(0, 0, 800, 600))]
        adopted = registry.adopt(windows, lambda pid: "trk", {900: 90.0}, 110.0)
        self.assertEqual(adopted, [])

    def test_forget_account_and_prune(self):
        registry = InstanceRegistry()
        registry.track("a", 900, "", 0.0)
        registry.add_pending("a", "t", 10.0, frozenset())
        self.assertEqual(registry.forget_account("a"), [900])
        self.assertIsNone(registry.instance_for_pid(900))
        registry.add_pending("b", "t", 0.0, frozenset())
        expired = registry.prune_pending(1000.0)
        self.assertEqual([p.account_id for p in expired], ["b"])


class BreakerTests(unittest.TestCase):
    def test_breaker_gives_up_and_cools_down(self):
        breaker = RelaunchBreaker(max_times=2, window_seconds=600, cooldown_seconds=60)
        self.assertTrue(breaker.allows("a", 0.0))
        self.assertFalse(breaker.record("a", 0.0))
        self.assertTrue(breaker.record("a", 10.0))  # tipped over
        self.assertFalse(breaker.allows("a", 20.0))
        self.assertEqual(breaker.gave_up_keys(20.0), ["a"])
        self.assertTrue(breaker.allows("a", 80.0))  # cooldown elapsed

    def test_breaker_window_expiry_resets_count(self):
        breaker = RelaunchBreaker(max_times=2, window_seconds=100, cooldown_seconds=60)
        breaker.record("a", 0.0)
        breaker.record("a", 50.0)  # gave up at 50
        breaker.clear("a")
        breaker.record("a", 60.0)
        self.assertTrue(breaker.allows("a", 200.0))  # window expired, count reset
        self.assertFalse(breaker.record("a", 200.0))


class ClientSettingsTests(unittest.TestCase):
    def test_client_settings_path_stays_out_of_exe_install_dir(self):
        with tempfile.TemporaryDirectory() as temp:
            local = Path(temp)
            path = client_settings_path(
                "/games/Roblox/Versions/version-fake/RobloxPlayerBeta.exe",
                local_appdata=local)
            self.assertEqual(
                path,
                local / "Roblox" / "ClientSettings" / "ClientAppSettings.json")
            self.assertNotIn("Versions", path.parts)

    def test_clear_legacy_exe_client_settings_removes_only_managed_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            exe_dir = Path(temp) / "Versions" / "version-fake"
            settings_dir = exe_dir / "ClientSettings"
            settings_dir.mkdir(parents=True)
            target = settings_dir / "ClientAppSettings.json"
            target.write_text(json.dumps({
                "DFFlagTextureQualityOverrideEnabled": "True",
                "UserOwnFlag": "keep",
            }), encoding="utf-8")
            exe = str(exe_dir / "RobloxPlayerBeta.exe")
            managed = ["DFFlagTextureQualityOverrideEnabled"]
            self.assertTrue(clear_legacy_exe_client_settings(exe, managed))
            remaining = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(remaining, {"UserOwnFlag": "keep"})
            self.assertFalse(clear_legacy_exe_client_settings(exe, managed))
            self.assertFalse(clear_legacy_exe_client_settings("", managed))

    def test_preset_flags_are_allowlisted(self):
        for preset in ("light", "lowcpu", "lowest"):
            self.assertTrue(build_gfx_flags(preset))
        self.assertEqual(build_gfx_flags("bogus"), {})

    def test_merge_preserves_unknown_user_keys(self):
        merged, managed = merge_managed_flags(
            {"MyOwnFlag": "True", "DFIntTextureQualityOverride": "3"},
            {"DFIntTextureQualityOverride": "2"},
            ["DFIntTextureQualityOverride", "StaleKey"],
        )
        self.assertEqual(merged["MyOwnFlag"], "True")
        self.assertEqual(merged["DFIntTextureQualityOverride"], "2")
        self.assertEqual(managed, ["DFIntTextureQualityOverride"])

    def test_write_settings_merges_and_removes_only_managed(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ClientAppSettings.json"
            path.write_text(json.dumps({"MyOwnFlag": "True"}), encoding="utf-8")
            result = write_client_settings(path, "light", [])
            self.assertTrue(result.ok)
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["MyOwnFlag"], "True")
            self.assertIn("DFIntTextureQualityOverride", data)
            result2 = write_client_settings(path, "default", list(result.managed_flags))
            self.assertTrue(result2.ok)
            data2 = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data2, {"MyOwnFlag": "True"})

    def test_write_settings_refuses_invalid_existing_json(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "ClientAppSettings.json"
            path.write_text("{ not json", encoding="utf-8")
            result = write_client_settings(path, "light", [])
            self.assertFalse(result.ok)
            self.assertEqual(path.read_text(encoding="utf-8"), "{ not json")

    def test_fps_cap_and_volume_write_with_backup(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "Roblox"
            directory.mkdir()
            target = directory / "GlobalBasicSettings_13.xml"
            target.write_text(
                '<Settings><int name="FramerateCap">-1</int>'
                '<float name="MasterVolume">0.8</float></Settings>',
                encoding="utf-8")
            (directory / "GlobalBasicSettings_9.xml").write_text("<x/>", encoding="utf-8")
            self.assertEqual(find_basic_settings_file(Path(temp)), target)

            backup_dir = Path(temp) / "ram-backups"
            settings: dict = {"fps_cap": 60, "volume_percent": 50}
            messages = apply_performance_file_settings(
                settings, exe_path="", local_appdata=Path(temp), backup_dir=backup_dir)
            xml = target.read_text(encoding="utf-8")
            self.assertIn('<int name="FramerateCap">60</int>', xml)
            self.assertIn('<float name="MasterVolume">0.5</float>', xml)
            # Backup lives in RAM's own dir now — nothing extra in Roblox's folder.
            self.assertTrue((backup_dir / "GlobalBasicSettings_13.xml.ram-backup").exists())
            self.assertFalse((directory / "GlobalBasicSettings_13.xml.ram-backup").exists())
            self.assertTrue(settings["fps_cap_written"])
            self.assertTrue(settings["volume_written"])
            self.assertTrue(any("FPS cap 60" in m for m in messages))

            settings["fps_cap"] = 0
            settings["volume_percent"] = -1
            apply_fps_cap(settings, Path(temp), backup_dir=backup_dir)
            apply_volume(settings, Path(temp), backup_dir=backup_dir)
            xml = target.read_text(encoding="utf-8")
            self.assertIn('<int name="FramerateCap">-1</int>', xml)
            self.assertIn('<float name="MasterVolume">0</float>', xml)
            self.assertFalse(settings["fps_cap_written"])

    def test_fps_cap_reports_missing_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "Roblox"
            directory.mkdir()
            (directory / "GlobalBasicSettings_1.xml").write_text(
                "<Settings></Settings>", encoding="utf-8")
            message = apply_fps_cap({"fps_cap": 30}, Path(temp))
            self.assertIsNotNone(message)
            self.assertIn("FramerateCap", message)

    def test_basic_values_equal_numeric(self):
        self.assertTrue(_basic_values_equal("float", "0.500000", "0.5"))
        self.assertTrue(_basic_values_equal("float", "0.5000004", "0.5"))
        self.assertFalse(_basic_values_equal("float", "0.500002", "0.5"))
        self.assertFalse(_basic_values_equal("float", "0.8", "0.5"))
        self.assertTrue(_basic_values_equal("int", "60", "60"))
        self.assertTrue(_basic_values_equal("int", "060", "60"))
        self.assertFalse(_basic_values_equal("int", "-1", "60"))
        self.assertFalse(_basic_values_equal("int", "abc", "60"))
        self.assertFalse(_basic_values_equal("float", "0.5", "abc"))

    def test_volume_float_formatting_difference_does_not_rewrite(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "Roblox"
            directory.mkdir()
            target = directory / "GlobalBasicSettings_13.xml"
            # Roblox writes floats in its own format; 0.500000 is our 50%.
            original = ('<Settings><float name="MasterVolume">0.500000</float>'
                        "</Settings>")
            target.write_text(original, encoding="utf-8")
            message = apply_volume({"volume_percent": 50}, Path(temp),
                                   backup_dir=Path(temp) / "ram-backups")
            self.assertEqual(message, "In-game volume 50% already set.")
            self.assertEqual(target.read_text(encoding="utf-8"), original)
            self.assertFalse((Path(temp) / "ram-backups").exists())

    def test_skip_basic_settings_leaves_xml_untouched(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp) / "Roblox"
            directory.mkdir()
            target = directory / "GlobalBasicSettings_13.xml"
            target.write_text(
                '<Settings><int name="FramerateCap">-1</int>'
                '<float name="MasterVolume">0.8</float></Settings>',
                encoding="utf-8")
            settings: dict = {"fps_cap": 60, "volume_percent": 50, "gfx_preset": "light"}
            messages = apply_performance_file_settings(
                settings, exe_path=str(Path(temp) / "RobloxPlayerBeta.exe"),
                local_appdata=Path(temp), backup_dir=Path(temp) / "ram-backups",
                skip_basic_settings=True)
            xml = target.read_text(encoding="utf-8")
            self.assertIn('<int name="FramerateCap">-1</int>', xml)
            self.assertIn('<float name="MasterVolume">0.8</float>', xml)
            self.assertFalse(settings.get("fps_cap_written"))
            self.assertFalse(settings.get("volume_written"))
            # Graphics preset (separate JSON) is still applied.
            self.assertTrue(any("Graphics preset" in m for m in messages))


class SettingsIntegrationTests(unittest.TestCase):
    def test_load_settings_sanitizes_window_keys(self):
        with tempfile.TemporaryDirectory() as temp:
            store = AccountStore(Path(temp), FakeCrypto())
            store.save_settings({
                "window_layout_mode": "evil",
                "window_scale": 5000,
                "window_cols": -2,
                "anti_afk_enabled": "yes",
                "anti_afk_interval": 999,
                "anti_afk_action": "dance",
                "auto_relaunch": 1,
                "relaunch_max": 0,
                "cpu_priority": "ludicrous",
                "fps_cap": -5,
                "volume_percent": 500,
                "gfx_preset": "ultra",
                "gfx_managed_keys": ["DFIntTextureQualityOverride", "EvilKey", 7],
            })
            loaded = store.load_settings()
        self.assertEqual(loaded["window_layout_mode"], "auto")
        self.assertEqual(loaded["window_scale"], 100)
        self.assertEqual(loaded["window_cols"], 0)
        self.assertTrue(loaded["anti_afk_enabled"])
        self.assertEqual(loaded["anti_afk_interval"], 19)
        self.assertEqual(loaded["anti_afk_action"], "nudge")
        self.assertTrue(loaded["auto_relaunch"])
        self.assertEqual(loaded["relaunch_max"], 1)
        self.assertEqual(loaded["cpu_priority"], "normal")
        self.assertEqual(loaded["fps_cap"], 0)
        self.assertEqual(loaded["volume_percent"], 100)
        self.assertEqual(loaded["gfx_preset"], "default")
        self.assertEqual(loaded["gfx_managed_keys"], ["DFIntTextureQualityOverride"])

    def test_direct_args_carry_tracker_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            exe = Path(temp) / "RobloxPlayerBeta.exe"
            exe.write_bytes(b"MZ")
            args = build_direct_args(str(exe), "ticket", LaunchTarget(None, "", "", "tracker"))
        self.assertEqual(args[-2:], ["-b", "tracker"])


FAKE_COOKIE = "_|WARNING:-DO-NOT-SHARE-THIS.--" + "x" * 48


class TransportRobustnessTests(unittest.TestCase):
    def test_transport_self_check_passes_in_source(self):
        ok, detail = transport_self_check()
        self.assertTrue(ok, detail)
        self.assertIn("idna", detail)

    def test_spec_bundles_encodings_for_frozen_builds(self):
        # Regression guard: http.client encodes hosts via the idna codec at
        # runtime; a frozen build without encodings.idna fails every request.
        spec = (Path(__file__).resolve().parent.parent
                / "RobloxAccountManager.spec").read_text(encoding="utf-8")
        self.assertIn("encodings.idna", spec)
        self.assertIn('collect_submodules("encodings")', spec)
        main = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
        self.assertIn("import encodings.idna", main)

    def test_spec_is_onedir_with_explicit_tcl_tk_data(self):
        # Regression guard for the onefile startup crash ("Tcl data directory
        # ..._tcl_data not found" in pyi_rth_tkinter): onedir keeps _internal
        # beside the EXE, and Tcl/Tk data is bundled explicitly.
        spec = (Path(__file__).resolve().parent.parent
                / "RobloxAccountManager.spec").read_text(encoding="utf-8")
        self.assertIn("exclude_binaries=True", spec)
        self.assertIn("COLLECT(", spec)
        self.assertIn("_tcl_data", spec)
        self.assertIn("_tk_data", spec)
        main = (Path(__file__).resolve().parent.parent / "main.py").read_text(encoding="utf-8")
        self.assertIn("tk.Tcl()", main)  # --self-check probes a real Tcl interpreter

    def test_lookup_error_maps_to_clean_transport_failure(self):
        class BrokenOpener:
            def open(self, *_args, **_kwargs):
                raise LookupError("unknown encoding: idna")

        api = RobloxAPI()
        with mock.patch("ram_app.core.urllib.request.build_opener",
                        return_value=BrokenOpener()):
            result = api._request(
                "GET", "https://users.roblox.com/v1/users/authenticated",
                cookie=FAKE_COOKIE)
        self.assertEqual(result.status, 0)
        self.assertIn("missing codec", result.error)

    def test_broken_transport_never_marks_session_expired(self):
        class BrokenTransportAPI(RobloxAPI):
            def _request(self, method, url, **_kwargs):
                return HttpResult(
                    error="Network request failed (unknown encoding: idna); "
                          "missing codec in this build.",
                    url=url)

        result = BrokenTransportAPI().validate_cookie_stable(FAKE_COOKIE)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.ok)
        self.assertIsNone(result.user)


@unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform.startswith("win"),
                     "Tk smoke tests need a display/Xvfb")
class WindowsPageSmokeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config_patch = mock.patch(
            "ram_app.ui.get_config_dir", return_value=Path(self.temp.name))
        self.config_patch.start()
        from ram_app.ui import App
        self.app = App(allow_insecure_dev=True)
        self.app.update()

    def tearDown(self):
        self.app._closing = True
        gc.collect()
        try:
            self.app.destroy()
        except Exception:  # noqa: S110
            pass
        self.config_patch.stop()
        _cleanup_temp_dir(self.temp)

    def test_windows_page_builds_and_settings_round_trip(self):
        app = self.app
        app.show_page("windows")
        app.update()
        self.assertTrue(app.nav_windows.winfo_exists())
        self.assertTrue(app.windows_list_text.winfo_exists())
        app.afk_interval_var.set("7")
        app.update()
        self.assertEqual(app.settings["anti_afk_interval"], 7)
        app.layout_mode_var.set("fixed")
        app.update()
        self.assertEqual(app.settings["window_layout_mode"], "fixed")
        # Inert backend off Windows: actions log instead of raising.
        app._arrange_windows_now()
        app._pulse_anti_afk_now()
        app._trim_client_memory_now()
        app._window_tick_inner()
        app._refresh_windows_list()
        app.show_page("accounts")
        app.update()


if __name__ == "__main__":
    unittest.main()
