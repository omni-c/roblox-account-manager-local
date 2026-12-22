# ruff: noqa: BLE001
"""Geometry/paint helpers behind the v1.3.0 rounded, gradientless-image UI."""
from __future__ import annotations

import os
import sys
import unittest

try:  # tkinter is absent from some headless Linux images
    import tkinter as tk

    from ram_app.ui_kit import (
        GlassCard,
        GradientCanvas,
        PillButton,
        RoundCard,
        gradient_color,
        hex_to_rgb,
        mix,
        rounded_points,
        send_to_back,
        tracked,
    )
    TK_IMPORT_ERROR = ""
except Exception as exc:  # pragma: no cover - depends on the machine
    TK_IMPORT_ERROR = str(exc)


TkAvailable = unittest.skipIf(bool(TK_IMPORT_ERROR), f"tkinter unavailable: {TK_IMPORT_ERROR}")
HasDisplay = unittest.skipUnless(
    os.environ.get("DISPLAY") or sys.platform.startswith("win"),
    "Tk widget tests cần display/Xvfb",
)


class ColorMathTests(unittest.TestCase):
    def test_hex_to_rgb_accepts_short_and_long_forms(self):
        self.assertEqual(hex_to_rgb("#fff"), (255, 255, 255))
        self.assertEqual(hex_to_rgb("#6C5CE7"), (108, 92, 231))
        self.assertEqual(hex_to_rgb("  #000000 "), (0, 0, 0))

    def test_mix_walks_between_the_endpoints(self):
        self.assertEqual(mix("#000000", "#ffffff", 0.0).lower(), "#000000")
        self.assertEqual(mix("#000000", "#ffffff", 1.0).lower(), "#ffffff")
        self.assertEqual(mix("#000000", "#ffffff", 0.5).lower(), "#808080")
        # Out-of-range ratios are clamped instead of raising: themes are user data.
        self.assertEqual(mix("#000000", "#ffffff", -3).lower(), "#000000")
        self.assertEqual(mix("#000000", "#ffffff", 7).lower(), "#ffffff")

    def test_gradient_color_interpolates_between_stops(self):
        stops = ("#000000", "#808080", "#ffffff")
        self.assertEqual(gradient_color(stops, 0.0).lower(), "#000000")
        self.assertEqual(gradient_color(stops, 1.0).lower(), "#ffffff")
        middle = gradient_color(stops, 0.25).lower()
        self.assertNotIn(middle, {"#000000", "#808080", "#ffffff"})
        # A single stop must not divide by zero.
        self.assertEqual(gradient_color(("#123456",), 0.7).lower(), "#123456")


class TrackingTests(unittest.TestCase):
    def test_tracked_letter_spaces_each_word(self):
        self.assertEqual(tracked("GET STARTED"), "G E T   S T A R T E D")
        self.assertEqual(tracked("SIGN IN"), "S I G N   I N")
        self.assertEqual(tracked("A"), "A")

    def test_tracked_keeps_single_char_words_and_empty_input(self):
        self.assertEqual(tracked(""), "")
        self.assertEqual(tracked("A B"), "A   B")


class RoundedGeometryTests(unittest.TestCase):
    def test_rounded_points_start_and_end_at_the_radius(self):
        points = rounded_points(0, 0, 90, 40, 8)
        self.assertEqual(len(points) % 2, 0)
        xs = points[0::2]
        ys = points[1::2]
        self.assertAlmostEqual(min(xs), 0, places=3)
        self.assertAlmostEqual(max(xs), 90, places=3)
        self.assertAlmostEqual(min(ys), 0, places=3)
        self.assertAlmostEqual(max(ys), 40, places=3)

    def test_radius_is_clamped_to_half_the_short_side(self):
        tall = rounded_points(0, 0, 100, 20, 500)
        self.assertTrue(all(0 <= value <= 100 for value in tall[0::2]))
        self.assertTrue(all(0 <= value <= 20 for value in tall[1::2]))

    def test_degenerate_box_still_returns_a_polygon(self):
        points = rounded_points(5, 5, 5, 5, 0)
        self.assertGreaterEqual(len(points), 6)
        self.assertEqual(set(points), {5})


@TkAvailable
@HasDisplay
class PillButtonTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        from ram_app.theme import THEMES
        self.colors = dict(THEMES["aurora"])
        self.clicks = []
        self.pill = PillButton(
            self.root, "Refresh", lambda: self.clicks.append(1), self.colors,
            "soft", True, background=self.colors["panel"],
        )
        self.pill.pack()
        self.root.update()

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:  # noqa: S110 - teardown of a torn-down Tk root
            pass

    def test_button_api_subset(self):
        self.assertEqual(self.pill.cget("text"), "Refresh")
        self.pill.configure(text="Check session")
        self.root.update()
        self.assertEqual(self.pill.cget("text"), "Check session")
        self.pill.invoke()
        self.assertEqual(self.clicks, [1])
        self.pill.configure(state="disabled")
        self.pill.invoke()
        self.assertEqual(self.clicks, [1])
        self.assertEqual(self.pill.cget("state"), "disabled")

    def test_paint_uses_the_pill_palette(self):
        self.pill.kind = "primary"
        self.pill.redraw()
        shapes = [self.pill.itemcget(item, "fill") for item in self.pill.find_all()]
        self.assertIn(self.colors["accent"].lower(), {value.lower() for value in shapes})

    def test_localize_keeps_the_source_string(self):
        from ram_app.i18n import Translator
        self.pill.localize(Translator("vi"))
        self.assertEqual(self.pill.cget("text"), "Làm mới")
        # Switching back must not translate an already-translated string.
        self.pill.localize(Translator("en"))
        self.assertEqual(self.pill.cget("text"), "Refresh")


@TkAvailable
@HasDisplay
class RoundCardTests(unittest.TestCase):
    def test_body_frame_is_usable_by_legacy_widgets(self):
        # Mapped on purpose: a withdrawn root has no real geometry, so
        # winfo_width() == 1 and the card legitimately paints nothing.
        root = tk.Tk()
        root.geometry("420x220+0+0")
        try:
            from ram_app.theme import THEMES
            colors = dict(THEMES["aurora"])
            card = RoundCard(root, colors, radius=16, pad=10, parent_bg=colors["bg"])
            card.pack(fill="both", expand=True)
            tk.Label(card.body, text="hello", bg=colors["panel"]).pack()
            root.update()
            # Regression: Canvas.lower() is an item command, so the card used to
            # raise "wrong # args ... lower tagOrId ?belowThis?" on every redraw.
            card.redraw()
            self.assertTrue(card.canvas.find_withtag("card"))
            self.assertTrue(card.body.winfo_exists())
            self.assertEqual(len(card.body.winfo_children()), 1)
        finally:
            root.destroy()


@TkAvailable
@HasDisplay
class GlassCardTests(unittest.TestCase):
    def test_glass_card_paints_and_stacks_behind_its_body(self):
        root = tk.Tk()
        root.geometry("520x260+0+0")
        try:
            card = GlassCard(root, radius=24, pad=18, width=400, height=180)
            card.pack(pady=20)
            tk.Label(card.body, text="inside", bg="#EFF2FC").pack()
            root.update()
            card.redraw()
            # Shadow rings + the card face are tagged "card" and painted at all.
            self.assertGreaterEqual(len(card.canvas.find_withtag("card")), 5)
            self.assertTrue(card.body.winfo_exists())
            send_to_back(card.canvas)  # must not raise
        finally:
            root.destroy()


@TkAvailable
@HasDisplay
class GradientCanvasTests(unittest.TestCase):
    def test_backdrop_paints_petals_without_a_display_error(self):
        root = tk.Tk()
        root.geometry("320x160+0+0")
        try:
            from ram_app.ui_kit import paint_backdrop
            canvas = tk.Canvas(root, width=300, height=150, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            root.update()
            paint_backdrop(canvas, 300, 150)
            self.assertGreater(len(canvas.find_all()), 20)
            paint_backdrop(canvas, 1, 1)  # degenerate size must be a no-op
        finally:
            root.destroy()

    def test_overlays_are_repainted_on_resize(self):
        # A withdrawn root never gets a real geometry (winfo_width() == 1), so
        # the gradient has nothing to paint; keep this one mapped.
        root = tk.Tk()
        root.geometry("320x160+0+0")
        try:
            from ram_app.theme import THEMES
            colors = dict(THEMES["aurora"])
            canvas = GradientCanvas(root, colors["bg"], ("#ffffff", "#d8ccff"))
            canvas.pack(fill="both", expand=True)
            painted = []
            canvas.add_overlay(lambda surface: painted.append(surface))
            root.update()
            canvas.configure(width=260, height=120)
            root.update()
            self.assertTrue(painted)
            self.assertIs(painted[-1], canvas)
            canvas.clear_overlays()
            count = len(painted)
            canvas.redraw()
            self.assertEqual(len(painted), count)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
