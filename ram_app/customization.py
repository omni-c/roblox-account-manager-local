"""Validated, data-only customization helpers.

No helper in this module evaluates Python from a theme or settings file.  PNGs
are copied into the app's own asset directory before they are referenced by
settings, which keeps saved configuration portable and avoids arbitrary paths.
"""
from __future__ import annotations

import json
import re
import secrets
import shutil
import struct
from pathlib import Path

COLOR_KEYS = (
    "bg", "sidebar", "panel", "panel_alt", "input", "border", "text",
    "muted", "accent", "accent_hover", "on_accent", "green", "red",
    "amber", "purple",
)
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
THEME_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")
MAX_THEME_BYTES = 1_000_000
MAX_PNG_BYTES = 8_000_000
MAX_PNG_DIMENSION = 4096
MAX_PNG_PIXELS = 16_000_000
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def clean_color(value: object, fallback: str = "#000000") -> str:
    text = str(value or "").strip()
    return text.lower() if COLOR_RE.fullmatch(text) else fallback


def clean_theme_name(value: object) -> str:
    text = str(value or "").strip()
    return text if THEME_NAME_RE.fullmatch(text) else ""


def clean_font_family(value: object) -> str:
    raw = str(value or "Segoe UI").strip()
    if any(ord(char) < 32 for char in raw):
        return "Segoe UI"
    text = " ".join(raw.split())
    if not text or len(text) > 64:
        return "Segoe UI"
    return text


def clean_font_size(value: object) -> int:
    try:
        return min(20, max(7, round(float(value))))
    except (TypeError, ValueError, OverflowError):
        return 9


def clean_button_padding(value: object) -> int:
    try:
        return min(16, max(1, round(float(value))))
    except (TypeError, ValueError, OverflowError):
        return 5


def clean_animation_speed(value: object) -> float:
    try:
        return min(3.0, max(0.25, float(value)))
    except (TypeError, ValueError, OverflowError):
        return 1.0


def clean_button_style(value: object) -> str:
    text = str(value or "flat").strip().lower()
    return text if text in {"flat", "outlined"} else "flat"


def clean_color_overrides(value: object, base: dict | None = None) -> dict:
    """Keep only known six-digit color keys; never accept Tk expressions."""
    if not isinstance(value, dict):
        return {}
    base = base or {}
    result = {}
    for key in COLOR_KEYS:
        if key in value:
            fallback = str(base.get(key, "#000000"))
            cleaned = clean_color(value[key], "")
            if cleaned:
                result[key] = cleaned
            elif fallback:
                # Invalid overrides are ignored rather than making a theme
                # unreadable or injecting arbitrary Tk options.
                continue
    return result


def normalize_theme_definition(raw: object, base_colors: dict, name: str = "") -> dict:
    """Validate one JSON theme and merge it over a complete base palette."""
    if not isinstance(raw, dict):
        raise TypeError("Theme must be a JSON object")
    theme_name = clean_theme_name(name or raw.get("name", ""))
    if not theme_name:
        raise ValueError("Theme name must be 1-40 letters, digits, _ or -")
    raw_colors = raw.get("colors", raw)
    if not isinstance(raw_colors, dict):
        raise TypeError("Theme colors must be an object")
    colors = {key: str(base_colors[key]) for key in COLOR_KEYS if key in base_colors}
    for key in COLOR_KEYS:
        if key in raw_colors:
            value = clean_color(raw_colors[key], "")
            if not value:
                raise ValueError(f"Invalid color for {key}; use #RRGGBB")
            colors[key] = value
    missing = [key for key in COLOR_KEYS if key not in colors]
    if missing:
        raise ValueError("Base theme is missing colors: " + ", ".join(missing))
    label = " ".join(str(raw.get("label", theme_name)).strip().split())[:40]
    if not label:
        label = theme_name
    definition = {"label": label, **colors}
    # Optional presentation defaults are data, not code.  ThemeManager applies
    # them only after passing through the same validators as Settings.
    if "font_family" in raw:
        definition["font_family"] = clean_font_family(raw["font_family"])
    if "font_size" in raw:
        definition["font_size"] = clean_font_size(raw["font_size"])
    if "button_style" in raw:
        definition["button_style"] = clean_button_style(raw["button_style"])
    if "button_padding" in raw:
        definition["button_padding"] = clean_button_padding(raw["button_padding"])
    if "animation_speed" in raw:
        definition["animation_speed"] = clean_animation_speed(raw["animation_speed"])
    return definition


def load_custom_themes(directory: Path, base_colors: dict) -> tuple[dict, list[str]]:
    """Load ``custom:<name>`` themes from JSON files, returning warnings.

    Invalid files are ignored and reported; one bad community theme must not
    prevent RAM from starting.  Symlinks and files outside the directory are
    rejected.  The caller decides whether to show the warnings in Activity.
    """
    directory = Path(directory)
    themes: dict[str, dict] = {}
    warnings: list[str] = []
    try:
        files = sorted(directory.glob("*.json"))
    except OSError as exc:
        return themes, [f"Could not read themes folder: {exc}"]
    root = directory.resolve()
    for path in files[:64]:
        try:
            if path.is_symlink() or not path.is_file():
                raise ValueError("not a regular file")
            if path.resolve().parent != root:
                raise ValueError("outside themes folder")
            if path.stat().st_size > MAX_THEME_BYTES:
                raise ValueError("theme file is too large")
            raw = json.loads(path.read_text(encoding="utf-8"))
            raw_name = raw.get("name", path.stem) if isinstance(raw, dict) else ""
            name = clean_theme_name(raw_name)
            if not name:
                raise ValueError("invalid theme name")
            definition = normalize_theme_definition(raw, base_colors, name)
            key = "custom:" + name
            if key in themes:
                raise ValueError("duplicate theme name")
            themes[key] = definition
        except (OSError, ValueError, TypeError, OverflowError) as exc:
            warnings.append(f"Ignored theme {path.name}: {exc}")
    return themes, warnings


def png_dimensions(path: Path) -> tuple[int, int]:
    """Read and bound the PNG IHDR before Tk/Pillow allocates an image."""
    with Path(path).open("rb") as handle:
        header = handle.read(24)
    if len(header) < 24 or header[:8] != PNG_SIGNATURE or header[12:16] != b"IHDR":
        raise ValueError("File is not a valid PNG")
    width, height = struct.unpack(">II", header[16:24])
    if (not width or not height or width > MAX_PNG_DIMENSION
            or height > MAX_PNG_DIMENSION or width * height > MAX_PNG_PIXELS):
        raise ValueError("PNG dimensions exceed the 4096px/16MP safety limit")
    return width, height


def import_png(source: str | Path, assets_dir: Path) -> str:
    """Copy a validated PNG into ``assets_dir`` and return its relative name."""
    source = Path(source)
    assets_dir = Path(assets_dir)
    try:
        if source.is_symlink() or not source.is_file() or source.suffix.lower() != ".png":
            raise ValueError("Choose a regular .png file")
        if source.stat().st_size > MAX_PNG_BYTES:
            raise ValueError("PNG is larger than 8 MB")
        png_dimensions(source)
        assets_dir.mkdir(parents=True, exist_ok=True)
        destination = assets_dir / f"{secrets.token_hex(12)}.png"
        shutil.copyfile(source, destination)
        return destination.name
    except (OSError, ValueError) as exc:
        raise ValueError(f"Could not import PNG: {exc}") from exc


def resolve_png(value: object, assets_dir: Path) -> Path | None:
    """Resolve only a previously imported basename inside ``assets_dir``."""
    text = str(value or "").strip()
    if not text:
        return None
    if Path(text).name != text or text in {".", ".."}:
        return None
    assets_dir = Path(assets_dir)
    candidate = assets_dir / text
    try:
        if candidate.is_symlink() or not candidate.is_file():
            return None
        if candidate.resolve().parent != assets_dir.resolve():
            return None
        if candidate.suffix.lower() != ".png" or candidate.stat().st_size > MAX_PNG_BYTES:
            return None
        png_dimensions(candidate)
    except (OSError, ValueError, struct.error):
        return None
    return candidate
