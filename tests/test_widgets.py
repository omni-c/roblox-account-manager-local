import os
import sys
import time
import tkinter as tk
import unittest
from types import SimpleNamespace

from ram_app.theme import THEMES
from ram_app.widgets import ModernButton, ScrollFrame


@unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform.startswith("win"), "Tk tests cần display/Xvfb")
class ScrollFrameTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("500x240+0+0")
        colors = {"bg": "#000000", "panel": "#111111", "border": "#333333"}
        self.first = ScrollFrame(self.root, colors)
        self.second = ScrollFrame(self.root, colors)
        self.first.pack(side="left", fill="both", expand=True)
        self.second.pack(side="left", fill="both", expand=True)
        for scroll in (self.first, self.second):
            for index in range(40):
                tk.Label(scroll.interior, text=f"Row {index}", bg=colors["bg"], fg="white").pack(fill="x")
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _event_over(self, scroll, num=5):
        return SimpleNamespace(
            num=num,
            delta=-120,
            x_root=scroll.winfo_rootx() + max(0, scroll.winfo_width() // 2),
            y_root=scroll.winfo_rooty() + max(0, scroll.winfo_height() // 2),
        )

    def test_wheel_event_only_scrolls_frame_under_pointer(self):
        first_event = self._event_over(self.first)
        second_event = self._event_over(self.second)
        self.first._on_linux_wheel(first_event)
        self.root.update()
        self.assertGreater(self.first.canvas.yview()[0], 0)
        self.assertEqual(self.second.canvas.yview()[0], 0)

        self.second._on_linux_wheel(second_event)
        self.root.update()
        self.assertGreater(self.second.canvas.yview()[0], 0)

        first_pos = self.first.canvas.yview()[0]
        outside = SimpleNamespace(num=5, delta=-120, x_root=-1000, y_root=-1000)
        self.first._on_linux_wheel(outside)
        self.second._on_linux_wheel(outside)
        self.assertEqual(self.first.canvas.yview()[0], first_pos)

    def test_destroy_unbinds_only_its_own_all_bindings(self):
        first_ids = list(self.first._wheel_bindings)
        second_ids = list(self.second._wheel_bindings)
        self.assertEqual(len(first_ids), 3)
        self.assertEqual(len(second_ids), 3)
        first_commands = {funcid for _, funcid in first_ids}
        second_commands = {funcid for _, funcid in second_ids}
        self.assertTrue(first_commands.isdisjoint(second_commands))

        self.first.destroy()
        self.root.update()
        for sequence, funcid in second_ids:
            script = self.root.tk.call("bind", "all", sequence)
            self.assertIn(f"[{funcid} ", script)
        for sequence, funcid in first_ids:
            script = self.root.tk.call("bind", "all", sequence)
            self.assertNotIn(f"[{funcid} ", script)

        self.second._on_linux_wheel(self._event_over(self.second))
        self.assertGreater(self.second.canvas.yview()[0], 0)
        self.second.destroy()
        self.root.update()
        for sequence, _funcid in second_ids:
            self.assertNotIn("ScrollFrame", self.root.tk.call("bind", "all", sequence))


@unittest.skipUnless(os.environ.get("DISPLAY") or sys.platform.startswith("win"), "Tk tests cần display/Xvfb")
class ModernButtonTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.settings = {"animations": True}
        self.button = ModernButton(self.root, "Test", colors=dict(THEMES["midnight"]), kind="primary")
        self.button.pack()
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def test_hover_transition_is_bounded_and_can_be_disabled(self):
        idle = self.button.cget("bg")
        self.button._on_enter()
        self.assertNotEqual(self.button.cget("bg"), idle)
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            self.root.update()
            if self.button.cget("bg").lower() == THEMES["midnight"]["accent_hover"].lower():
                break
            time.sleep(0.01)
        self.assertEqual(self.button.cget("bg").lower(), THEMES["midnight"]["accent_hover"].lower())
        self.assertIsNone(self.button._motion_id)

        self.root.settings["animations"] = False
        self.button._on_leave()
        self.assertEqual(self.button.cget("bg").lower(), THEMES["midnight"]["accent"].lower())


if __name__ == "__main__":
    unittest.main()
