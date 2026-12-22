"""Formatting guarantees for source templates (no Tk required).

Regression covered here: ``Translator.tr`` returned the raw source template
when a string had no catalog entry, so an English (or not-yet-translated)
label rendered literal "{count}" / "{path}" placeholders in the UI.
"""
from __future__ import annotations

import unittest
from typing import ClassVar

from ram_app.i18n import CATALOGS, Translator

LANGUAGES = ("en", "vi", "ja", "ko", "zh")


class TemplateFallbackTests(unittest.TestCase):
    def test_uncatalogued_template_still_formats(self):
        for language in LANGUAGES:
            text = Translator(language).tr(
                "Uncatalogued probe {count} of {total}", count=2, total=5,
            )
            self.assertEqual(text, "Uncatalogued probe 2 of 5", language)

    def test_stray_braces_are_left_alone(self):
        source = "literal {not-a-placeholder} and 100% done"
        for language in LANGUAGES:
            self.assertEqual(Translator(language).tr(source), source, language)

    def test_missing_value_does_not_crash(self):
        source = "Missing {count} value"
        for language in LANGUAGES:
            self.assertEqual(Translator(language).tr(source), source, language)

    def test_dynamic_label_capture_still_translates(self):
        self.assertEqual(Translator("vi").tr("Total accounts   3"), "Tổng tài khoản   3")

    def test_every_language_has_a_catalog(self):
        for language in LANGUAGES:
            self.assertIn(language, CATALOGS)


class SessionTemplateTests(unittest.TestCase):
    """Session Health labels must never leak a placeholder or drop a value."""

    CASES: ClassVar[dict] = {
        "Last verified: {value}": {"value": "2026-12-22 10:00"},
        "Saved diagnosis report: {path}": {"path": "C:/report.txt"},
        "The network/IP changed since {count} session(s) were verified.": {"count": 3},
        "{valid} valid   •   {expired} expired   •   {checked} not checked": {
            "valid": 2, "expired": 1, "checked": 0,
        },
    }

    def test_templates_render_values(self):
        for language in LANGUAGES:
            translator = Translator(language)
            for source, values in self.CASES.items():
                rendered = translator.tr(source, **values)
                self.assertNotIn("{", rendered, (language, source))
                for value in values.values():
                    self.assertIn(str(value), rendered, (language, source))

    def test_session_dialog_labels_are_translated_for_vietnamese(self):
        translator = Translator("vi")
        for source in (
            "Export report",
            "Check them anyway?",
            "Session ended — sign in again",
        ):
            self.assertNotEqual(translator.tr(source), source, source)


if __name__ == "__main__":
    unittest.main()
