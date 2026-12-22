import unittest

from ram_app.i18n import (
    CATALOGS,
    LANGUAGE_LABELS,
    Translator,
    language_code,
    normalize_language,
)


class LocalizationTests(unittest.TestCase):
    def test_five_languages_and_locale_fallback(self):
        self.assertEqual(set(LANGUAGE_LABELS), {"en", "vi", "ja", "ko", "zh"})
        self.assertEqual(normalize_language("vi-VN"), "vi")
        self.assertEqual(normalize_language("ja_JP"), "ja")
        self.assertEqual(normalize_language("not-a-locale"), "en")
        self.assertEqual(language_code("日本語"), "ja")
        self.assertEqual(language_code("unknown"), "en")

    def test_core_labels_and_dynamic_templates_translate(self):
        expected = {
            "en": "Accounts",
            "vi": "Tài khoản",
            "ja": "アカウント",
            "ko": "계정",
            "zh": "账户",
        }
        for code, label in expected.items():
            with self.subTest(code=code):
                translator = Translator(code)
                self.assertEqual(translator.tr("Accounts"), label)
                rendered = translator.tr("Total accounts   7")
                self.assertIn("7", rendered)
                self.assertNotEqual(rendered, "Total accounts   7") if code != "en" else None

    def test_unknown_and_user_text_are_not_invented(self):
        translator = Translator("vi")
        self.assertEqual(translator.tr("player_name_123"), "player_name_123")
        self.assertEqual(translator.tr("  Accounts  "), "  Tài khoản  ")
        self.assertEqual(translator.tr("● Valid"), "● Hợp lệ")

    def test_legacy_vietnamese_alias_has_english_fallback(self):
        self.assertEqual(Translator("en").tr("Tài khoản"), "Accounts")
        self.assertEqual(Translator("ja").tr("Tài khoản"), "アカウント")

    def test_every_catalog_has_core_settings_labels(self):
        keys = {"Settings", "Language", "Theme", "Save settings", "Cancel", "Valid", "Expired"}
        for code, catalog in CATALOGS.items():
            with self.subTest(code=code):
                if code != "en":
                    self.assertTrue(keys.issubset(catalog))


if __name__ == "__main__":
    unittest.main()
