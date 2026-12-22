import json
import tempfile
import unittest
from pathlib import Path

from ram_app.core import DEFAULT_SETTINGS, AccountStore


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
        self.assertEqual(settings["theme"], "midnight")
        self.assertEqual(settings["theme_overrides"], {"accent": "#a1b2c3"})
        self.assertEqual(settings["logo_png"], "")

    def test_every_builtin_theme_moves_to_sam_once(self):
        for legacy in ("midnight", "aurora", "sunset", "forest", "light", "catppuccin"):
            self.store.settings_path.write_text(
                json.dumps({"theme": legacy}), encoding="utf-8",
            )
            settings = self.store.load_settings()
            self.assertEqual(settings["theme"], "sam", legacy)
            self.assertEqual(settings["ui_rev"], 3, legacy)

    def test_theme_choice_is_kept_after_the_migration(self):
        for choice in ("sam", "aurora", "midnight", "forest", "custom:mine"):
            self.store.settings_path.write_text(
                json.dumps({"theme": choice, "ui_rev": 3}), encoding="utf-8",
            )
            self.assertEqual(self.store.load_settings()["theme"], choice, choice)

    def test_custom_theme_is_never_migrated(self):
        self.store.settings_path.write_text(
            json.dumps({"theme": "custom:mine"}), encoding="utf-8",
        )
        self.assertEqual(self.store.load_settings()["theme"], "custom:mine")

    def test_sam_is_a_builtin_theme(self):
        self.store.settings_path.write_text(json.dumps({"theme": "sam"}), encoding="utf-8")
        self.assertEqual(self.store.load_settings()["theme"], "sam")
        self.assertEqual(DEFAULT_SETTINGS["theme"], "sam")


if __name__ == "__main__":
    unittest.main()
