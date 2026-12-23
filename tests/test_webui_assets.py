"""Asset contracts for the animated window.

No browser runs here, so these tests pin the things a browser would otherwise
have to catch: the CSP, ids the JavaScript reaches for, classes the CSS defines,
theme tokens that exist in every theme, and text contrast. They are cheap and
they fail loudly when a rename breaks the window.
"""
from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

WEBUI = Path(__file__).resolve().parent.parent / "ram_app" / "webui"
HTML = (WEBUI / "index.html").read_text(encoding="utf-8")
CSS = (WEBUI / "css" / "app.css").read_text(encoding="utf-8")
JS = {name: (WEBUI / "js" / name).read_text(encoding="utf-8")
      for name in ("state.js", "api.js", "ui.js", "main.js")}


def _ids_in_html() -> list[str]:
    return re.findall(r'\bid="([^"]+)"', HTML)


def _css_classes() -> set[str]:
    names = set()
    for match in re.finditer(r"\.([A-Za-z][\w-]*)", CSS):
        names.add(match.group(1))
    return names


def _css_rules() -> list[tuple[str, str]]:
    """Top-level rules as (selector, body). Nested at-rules are skipped whole, so
    a keyframe or media block never looks like a duplicate selector."""
    rules: list[tuple[str, str]] = []
    index, length = 0, len(CSS)
    while index < length:
        brace = CSS.find("{", index)
        if brace == -1:
            break
        selector = CSS[index:brace].strip()
        # Drop a leading comment-only chunk so the selector is real.
        selector = re.sub(r"/\*.*?\*/", "", selector, flags=re.DOTALL).strip()
        depth, cursor = 1, brace + 1
        while cursor < length and depth:
            depth += {"{": 1, "}": -1}.get(CSS[cursor], 0)
            cursor += 1
        body = CSS[brace + 1:cursor - 1]
        if selector and not selector.startswith("@"):
            rules.append((selector, body))
        index = cursor
    return rules


def _class_tokens(text: str) -> set[str]:
    """Class names in ``class="…"`` / ``class: `…` `` literals, including the
    ones inside a template placeholder (``row${busy ? " is-busy" : ""}``)."""
    names: set[str] = set()
    literals = re.findall(r'class(?:Name)?\s*[:=]\s*"([^"]*)"', text)
    literals += re.findall(r"class(?:Name)?\s*[:=]\s*`([^`]*)`", text)
    for literal in literals:
        quoted = " ".join(re.findall(r'"([^"]*)"', literal))
        flat = re.sub(r"\$\{[^}]*\}", " ", literal)
        for chunk in (flat, quoted):
            for token in chunk.split():
                if re.fullmatch(r"[a-z][\w-]*", token):
                    names.add(token)
    return names


def _keyframes() -> dict[str, str]:
    """Brace-matched @keyframes bodies (single-line keyframes are legal CSS)."""
    blocks: dict[str, str] = {}
    for match in re.finditer(r"@keyframes\s+([\w-]+)\s*\{", CSS):
        depth, index = 1, match.end()
        while index < len(CSS) and depth:
            depth += {"{": 1, "}": -1}.get(CSS[index], 0)
            index += 1
        blocks[match.group(1)] = CSS[match.end():index - 1]
    return blocks


def _theme_blocks() -> dict[str, dict[str, str]]:
    blocks: dict[str, dict[str, str]] = {}
    for match in re.finditer(r'\[data-theme="([\w-]+)"\]\s*\{([^}]*)\}', CSS):
        name, body = match.group(1), match.group(2)
        tokens = dict(re.findall(r"--([\w-]+)\s*:\s*([^;]+);", body))
        blocks[name] = {key: value.strip() for key, value in tokens.items()}
    return blocks


def _luminance(color: str) -> float:
    color = color.strip()
    if not color.startswith("#"):
        raise AssertionError(f"expected a hex colour, got {color!r}")
    digits = color[1:]
    if len(digits) == 3:
        digits = "".join(ch * 2 for ch in digits)
    channels = [int(digits[index:index + 2], 16) / 255 for index in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _contrast(foreground: str, background: str) -> float:
    high, low = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class HtmlTests(unittest.TestCase):
    def test_csp_is_locked_down(self):
        self.assertIn('http-equiv="Content-Security-Policy"', HTML)
        for directive in (
            "default-src 'none'",
            "script-src 'self'",
            "style-src 'self'",
            "connect-src 'self'",
            "form-action 'none'",
            "base-uri 'none'",
        ):
            self.assertIn(directive, HTML)

    def test_no_inline_script_or_event_handlers(self):
        self.assertIsNone(re.search(r"<script(?![^>]*\bsrc=)[^>]*>", HTML), "inline script")
        self.assertIsNone(re.search(r"<script[^>]*>[^<]", HTML), "inline script body")
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", HTML), "inline event handler")
        self.assertNotIn("javascript:", HTML)

    def test_assets_are_local_relative_paths(self):
        for pattern in (r'(?:href|src)="([^"]+)"',):
            for target in re.findall(pattern, HTML):
                self.assertFalse(target.startswith(("http://", "https://", "//")), target)
                self.assertFalse(target.startswith("/"), f"absolute path {target}")
        # An inline SVG's xmlns is not a fetch; any other remote URL is.
        for source in (HTML, CSS):
            for target in re.findall(r"url\(([^)]+)\)", source):
                target = target.strip("\"' ")
                self.assertTrue(
                    target.startswith(("data:", "#", "var(")) or not target.startswith("//"),
                    target,
                )
        self.assertIsNone(re.search(r"@import", CSS))

    def test_ids_are_unique_and_complete(self):
        ids = _ids_in_html()
        self.assertEqual(len(ids), len(set(ids)), "duplicate id")
        for required in (
            "account-list", "session-list", "log-list", "toasts", "bubbles",
            "stat-total", "stat-valid", "stat-expired", "stat-running",
            "page-title", "page-sub", "net", "banner", "accounts-empty",
            "sessions-empty", "sessions-summary", "search", "check-all",
            "theme-btn", "relogin-expired", "sessions-refresh",
            "dlg-add", "dlg-launch", "dlg-confirm", "dlg-settings",
            "form-add", "form-launch", "add-submit", "launch-submit",
            "add-error", "launch-error", "confirm-yes", "confirm-no",
            "confirm-text", "set-theme", "set-language", "set-animations",
            "settings-save", "launch-who",
        ):
            self.assertIn(required, ids)

    def test_every_id_javascript_looks_up_exists(self):
        ids = set(_ids_in_html())
        missing: list[str] = []
        for name, source in JS.items():
            lookups = re.findall(r'\$\("([^"$]+)"\)', source)
            lookups += re.findall(r'getElementById\("([^"$]+)"\)', source)
            lookups += re.findall(r'openDialog\("([^"$]+)"\)', source)
            lookups += re.findall(r'closeDialog\("([^"$]+)"\)', source)
            lookups += re.findall(r'setError\("([^"$]+)"', source)
            for found in lookups:
                if found not in ids:
                    missing.append(f"{name}: #{found}")
        self.assertEqual(missing, [])

    def test_pages_match_the_navigation(self):
        pages = set(re.findall(r'<section[^>]*id="page-([\w-]+)"', HTML))
        targets = set(re.findall(r'data-goto="([\w-]+)"', HTML))
        self.assertEqual(pages, targets)
        self.assertEqual(pages, {"accounts", "sessions", "activity"})
        # Every page must be named in the JS title table and slide order.
        for page in pages:
            self.assertIn(page, JS["ui.js"])
            self.assertIn(f'"{page}"', JS["state.js"])

    def test_every_dialog_button_can_close_it(self):
        for dialog in re.findall(r'<dialog[^>]*id="([\w-]+)"', HTML):
            block = re.search(rf'id="{dialog}".*?</dialog>', HTML, re.DOTALL).group(0)
            closes = "data-close" in block or f'closeDialog("{dialog}")' in JS["main.js"]
            self.assertTrue(closes, f"{dialog} has no way out")


class CssTests(unittest.TestCase):
    def test_hidden_attribute_always_wins(self):
        """`hidden` must beat component `display` rules.

        Without this, `.banner { display: flex }` and `.empty { display: grid }`
        keep painting after JavaScript sets `hidden`, so an empty banner and a
        "No accounts yet" card sat on top of a full list.
        """
        self.assertRegex(CSS, r"\[hidden\]\s*\{[^}]*display:\s*none\s*!important")

    def test_inactive_pages_are_out_of_flow(self):
        """Only the active page may hold layout space.

        `visibility: hidden` kept all three pages as flex children, so the visible
        page was one third of the window and the rest looked like blank gradient.
        """
        page = next(body for selector, body in _css_rules()
                    if selector.replace("\n", " ").strip() == ".page")
        self.assertIn("display: none", page)
        self.assertNotIn("visibility: hidden", page)
        self.assertNotIn("position: absolute", page)

    def test_no_class_is_styled_twice(self):
        """A duplicate selector silently overrides an earlier layout.

        `.row` was defined for account rows, then again for the two fields inside
        the launch dialog; the second one won and every account row became a
        two-column, full-height card.
        """
        seen: dict[str, int] = {}
        for selector, _body in _css_rules():
            for part in selector.split(","):
                part = " ".join(part.split())
                # A plain class selector must appear once; descendant selectors
                # (".field textarea") may legitimately be split across rules.
                if re.fullmatch(r"\.[\w-]+", part):
                    seen[part] = seen.get(part, 0) + 1
        duplicates = {name: count for name, count in seen.items() if count > 1}
        self.assertEqual(duplicates, {})

    def test_dialog_rows_use_their_own_class(self):
        self.assertIn('class="field-row"', HTML)
        self.assertNotIn('class="row"', HTML)
        defined = {selector.strip() for selector, _body in _css_rules()}
        self.assertIn(".field-row", defined)

    def test_icons_carry_a_stroke_definition(self):
        # Path-only icons vanish when an svg is filled instead of stroked.
        rail_rule = next(body for selector, body in _css_rules()
                         if " ".join(selector.split()) == ".rail-btn svg")
        self.assertIn("stroke:", rail_rule)
        self.assertIn("fill: none", rail_rule)

    def test_the_content_column_is_capped(self):
        """Rows must not stretch across a 4K monitor.

        The account list, the statistics and the banner share one column, capped
        by `--content` and centred, so a wide window keeps a readable measure
        instead of a name on the left and its buttons a screen away.
        """
        self.assertRegex(CSS, r"--content:\s*\d{3,4}px")
        capped = [body for selector, body in _css_rules()
                  if "max-width: var(--content)" in body]
        self.assertTrue(capped, "nothing uses the capped content column")
        selectors = " ".join(
            selector for selector, body in _css_rules() if "max-width: var(--content)" in body
        )
        for part in (".list", ".stats", ".banner"):
            self.assertIn(part, selectors)
        for body in capped:
            self.assertIn("margin-inline: auto", body)

    def test_static_classes_used_by_the_ui_exist(self):
        defined = _css_classes()
        used = _class_tokens(HTML + "".join(JS.values()))
        missing = sorted(name for name in used if name not in defined)
        self.assertEqual(missing, [])

    def test_themes_are_complete_and_match_the_picker(self):
        blocks = _theme_blocks()
        picker = set(re.findall(r'"([a-z]+)"', re.search(r"const THEMES = \[(.*?)\];",
                                                         JS["main.js"], re.DOTALL).group(1)))
        self.assertEqual(set(blocks), picker)
        reference = set(blocks["midnight"])
        for name, tokens in blocks.items():
            self.assertEqual(set(tokens), reference, f"{name} is missing tokens")

    def test_text_contrast_holds_in_every_theme(self):
        # Rows sit on --bg-3 (the list surface); the important text is --ink and
        # status colours. Small text needs 4.5:1, status pills are bold and only
        # need 3:1, and --muted is secondary but should stay readable.
        for name, tokens in _theme_blocks().items():
            surface = tokens["bg-3"]
            self.assertGreaterEqual(
                _contrast(tokens["ink"], surface), 4.5, f"{name}: --ink on --bg-3")
            self.assertGreaterEqual(
                _contrast(tokens["muted"], surface), 3.5, f"{name}: --muted on --bg-3")
            for token in ("ok", "bad", "warn"):
                self.assertGreaterEqual(
                    _contrast(tokens[token], surface), 3.0, f"{name}: --{token} on --bg-3")

    def test_buttons_keep_their_label_readable(self):
        for name, tokens in _theme_blocks().items():
            self.assertGreaterEqual(
                _contrast(tokens["on-accent"], tokens["accent"]), 4.5,
                f"{name}: --on-accent on --accent")

    def test_motion_can_be_turned_off(self):
        self.assertIn("body.no-motion", CSS)
        self.assertIn("prefers-reduced-motion: reduce", CSS)
        no_motion = CSS[CSS.index("body.no-motion"):]
        self.assertIn("animation", no_motion)
        self.assertIn("transition", no_motion)

    def test_animation_only_touches_transform_and_opacity(self):
        # Animating layout properties is what makes a "smooth" window janky.
        risky = {"width", "height", "top", "left", "right", "bottom", "margin",
                 "padding", "font-size", "box-shadow", "filter", "background"}
        frames = _keyframes()
        self.assertTrue(frames, "expected the UI to animate something")
        for name, body in frames.items():
            for prop in re.findall(r"([a-z-]+)\s*:", body):
                self.assertNotIn(prop, risky, f"@keyframes {name} animates {prop}")

    def test_window_geometry_stays_compact(self):
        # The user's rule: the window must never cover the screen.
        from ram_app import webapp
        self.assertLessEqual(webapp.WINDOW_SIZE[0], 1100)
        self.assertLessEqual(webapp.WINDOW_SIZE[1], 720)
        self.assertLessEqual(webapp.MIN_SIZE[0], 780)
        self.assertLessEqual(webapp.MIN_SIZE[1], 500)


class JavaScriptTests(unittest.TestCase):
    def test_every_module_parses(self):
        """`node --check` on a .mjs copy: a stray bracket fails the build, not the user."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed here")
        with tempfile.TemporaryDirectory() as tmp:
            for name, source in JS.items():
                copy = Path(tmp) / (name.replace(".js", "") + ".mjs")
                copy.write_text(source, encoding="utf-8")
                result = subprocess.run(
                    [node, "--check", str(copy)],
                    check=False, capture_output=True, text=True, timeout=60,
                )
                self.assertEqual(result.returncode, 0, f"{name}: {result.stderr.strip()}")

    def test_the_ui_module_imports_without_a_document(self):
        """Importing ui.js must not touch the DOM: only its functions may."""
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed here")
        # Windows paths are not ESM specifiers; file:// URLs are portable.
        module_url = (WEBUI / "js" / "ui.js").as_uri()
        result = subprocess.run(
            [node, "-e", f"await import({module_url!r})"],
            check=False, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.returncode, 0, result.stderr.strip())

    def test_no_dynamic_html(self):
        for name, source in JS.items():
            for match in re.finditer(r"html:\s*(`[^`]*`|\"[^\"]*\"|'[^']*')", source):
                self.assertNotIn("${", match.group(1), f"{name}: dynamic innerHTML")

    def test_no_remote_fetch_or_storage_of_secrets(self):
        self.assertNotIn("localStorage", JS["api.js"] + JS["main.js"] + JS["ui.js"])
        # One innerHTML, inside el(), reachable only through the static `html:` prop.
        self.assertEqual(JS["ui.js"].count("node.innerHTML"), 1)
        self.assertIn("X-RAM-Token", JS["api.js"])
        # The token is read from the URL once and never written back anywhere.
        self.assertNotIn("history.replaceState", "".join(JS.values()))

    def test_fetch_uses_relative_urls(self):
        for target in re.findall(r'request\("([^"]+)"', JS["api.js"]):
            self.assertFalse(target.startswith("/"), target)
        self.assertNotIn("http://", "".join(JS.values()))
        self.assertNotIn("127.0.0.1", "".join(JS.values()))


if __name__ == "__main__":
    unittest.main()
