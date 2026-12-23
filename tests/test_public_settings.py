import json
import tempfile
import unittest
from pathlib import Path

from ram_app.core import BUILTIN_THEMES, DEFAULT_SETTINGS, AccountStore


class PublicSettingsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.store = AccountStore(self.root, object())

    def tearDown(self):
        self.temp.cleanup()

    def test_public_defaults_are_safe_and_complete(self):
        settings = self.store.load_settings()
        self.assertFalse(settings["session_maintenance"])
        self.assertFalse(DEFAULT_SETTINGS["session_maintenance"])
        self.assertEqual(settings["language"], "en")
        self.assertEqual(settings["font_family"], "Segoe UI")
        self.assertEqual(settings["font_size"], 9)
        self.assertEqual(settings["button_style"], "flat")
        self.assertEqual(settings["animation_speed"], 1.0)

    def test_explicit_maintenance_opt_in_is_preserved(self):
        self.store.settings_path.write_text(json.dumps({"session_maintenance": True}), encoding="utf-8")
        self.assertTrue(self.store.load_settings()["session_maintenance"])
        self.store.settings_path.write_text(json.dumps({"session_maintenance": "false"}), encoding="utf-8")
        self.assertFalse(self.store.load_settings()["session_maintenance"])

    def test_new_settings_are_validated_on_load(self):
        self.store.settings_path.write_text(json.dumps({
            "language": "ja-JP",
            "font_size": 999,
            "font_family": "bad\nfont",
            "button_style": "invalid",
            "button_padding": -4,
            "animation_speed": 100,
            "accent_color": "red; invalid",
            "theme": "custom:not valid",
            "theme_overrides": {"accent": "#A1B2C3", "bg": "invalid"},
            "logo_png": "../secret.png",
        }), encoding="utf-8")
        settings = self.store.load_settings()
        self.assertEqual(settings["language"], "ja")
        self.assertEqual(settings["font_size"], 20)
        self.assertEqual(settings["font_family"], "Segoe UI")
        self.assertEqual(settings["button_style"], "flat")
        self.assertEqual(settings["button_padding"], 1)
        self.assertEqual(settings["animation_speed"], 3.0)
        self.assertEqual(settings["accent_color"], "")
        self.assertEqual(settings["theme"], DEFAULT_SETTINGS["theme"])
        self.assertEqual(settings["theme_overrides"], {"accent": "#a1b2c3"})
        self.assertEqual(settings["logo_png"], "")

    def test_every_builtin_theme_survives_a_reload(self):
        for choice in ("aurora", "midnight", "sunset", "forest", "light", "catppuccin"):
            self.store.settings_path.write_text(
                json.dumps({"theme": choice}), encoding="utf-8",
            )
            self.assertEqual(self.store.load_settings()["theme"], choice, choice)

    def test_the_retired_glass_theme_moves_to_the_default(self):
        # A settings file from the abandoned glass-blue build still says "sam";
        # it must open styled instead of falling over to a missing palette.
        for stale in ({"theme": "sam"}, {"theme": "sam", "ui_rev": 3}):
            self.store.settings_path.write_text(json.dumps(stale), encoding="utf-8")
            self.assertEqual(self.store.load_settings()["theme"], "aurora", stale)

    def test_an_unknown_theme_falls_back_to_the_default(self):
        self.store.settings_path.write_text(
            json.dumps({"theme": "does-not-exist"}), encoding="utf-8",
        )
        self.assertEqual(self.store.load_settings()["theme"], "aurora")

    def test_custom_theme_is_kept(self):
        self.store.settings_path.write_text(
            json.dumps({"theme": "custom:mine"}), encoding="utf-8",
        )
        self.assertEqual(self.store.load_settings()["theme"], "custom:mine")

    def test_custom_theme_is_never_migrated(self):
        self.store.settings_path.write_text(
            json.dumps({"theme": "custom:mine"}), encoding="utf-8",
        )
        self.assertEqual(self.store.load_settings()["theme"], "custom:mine")

    def test_the_default_theme_is_a_builtin(self):
        self.store.settings_path.write_text(json.dumps({}), encoding="utf-8")
        default = DEFAULT_SETTINGS["theme"]
        self.assertEqual(self.store.load_settings()["theme"], default)
        self.assertIn(default, BUILTIN_THEMES)
        self.assertNotIn("sam", BUILTIN_THEMES)


if __name__ == "__main__":
    unittest.main()
