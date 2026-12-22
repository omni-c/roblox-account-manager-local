import base64
import json
import struct
import tempfile
import unittest
from pathlib import Path

from ram_app.customization import (
    clean_color,
    import_png,
    load_custom_themes,
    normalize_theme_definition,
    resolve_png,
)
from ram_app.theme import THEMES

# Valid 1x1 transparent PNG; tests never use a real user image.
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAAFElEQVR4nGMU0bD5z8DAwMDEAAUAFYABe3P1OxMAAAAASUVORK5CYII=",
)


class CustomizationTests(unittest.TestCase):
    def test_colors_are_strict_data(self):
        self.assertEqual(clean_color("#A1b2C3"), "#a1b2c3")
        self.assertEqual(clean_color("red; destroy .", "#000000"), "#000000")
        self.assertEqual(clean_color("#fff", ""), "")

    def test_theme_definition_merges_and_validates(self):
        definition = normalize_theme_definition(
            {"name": "mine", "label": "Mine", "colors": {"accent": "#A1B2C3"}},
            THEMES["midnight"],
        )
        self.assertEqual(definition["accent"], "#a1b2c3")
        self.assertEqual(definition["bg"], THEMES["midnight"]["bg"])
        with self.assertRaises(ValueError):
            normalize_theme_definition(
                {"name": "bad", "colors": {"accent": "blue; evil"}}, THEMES["midnight"],
            )
        with self.assertRaises(ValueError):
            normalize_theme_definition({"name": "../bad"}, THEMES["midnight"])

    def test_json_theme_loader_ignores_bad_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "good.json").write_text(json.dumps({
                "name": "good", "label": "Good", "colors": {"bg": "#010203"},
            }), encoding="utf-8")
            (root / "bad.json").write_text("{not json", encoding="utf-8")
            (root / "invalid-name.json").write_text(json.dumps({"name": "../bad"}), encoding="utf-8")
            themes, warnings = load_custom_themes(root, THEMES["midnight"])
            self.assertIn("custom:good", themes)
            self.assertEqual(themes["custom:good"]["bg"], "#010203")
            self.assertEqual(len(warnings), 2)

    def test_png_import_and_path_traversal_protection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "source.png"
            source.write_bytes(PNG)
            assets = root / "assets"
            name = import_png(source, assets)
            self.assertEqual(Path(name).name, name)
            self.assertEqual(resolve_png(name, assets), assets / name)
            self.assertIsNone(resolve_png("../source.png", assets))
            self.assertIsNone(resolve_png(str(source), assets))
            fake = root / "fake.png"
            fake.write_bytes(b"not a png")
            with self.assertRaises(ValueError):
                import_png(fake, assets)

    def test_png_dimension_bomb_is_rejected_before_copy(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "huge.png"
            source.write_bytes(
                b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR"
                + struct.pack(">II", 5000, 5000),
            )
            with self.assertRaises(ValueError):
                import_png(source, root / "assets")
            self.assertFalse((root / "assets").exists())


if __name__ == "__main__":
    unittest.main()
