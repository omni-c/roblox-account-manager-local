# Customization guide

RAM customization is **data-only**. Theme JSON and PNG files are never evaluated as Python, and saved settings do not accept arbitrary Tk commands.

## Built-in themes

`sam`, `aurora`, `midnight`, `catppuccin`, `light`, `forest`, and `sunset` are included. The header **Theme** button cycles through built-in, JSON, and runtime-registered themes. **Sam** is the default for a fresh install: near-black navy type on white glass cards, royal-blue accent, periwinkle canvas — the palette the v1.4.0 glass-blue dashboard was drawn for. An untouched install is migrated to it once (`ui_rev` in `settings.json`).

The dashboard layout (pill navigation, gradient hero, rounded cards) is the same in every theme. The only theme-specific part is the hero gradient, chosen by `ram_app.theme.theme_gradient(name)`:

| Theme | Hero gradient |
| --- | --- |
| sam | periwinkle → pale blue (the hero itself paints its own navy backdrop) |
| aurora | soft pink → lavender → ice blue |
| light | near-white → light lavender |
| sunset | warm peach → rose |
| catppuccin | mauve → blue |
| midnight, forest | dark, low-contrast (the layout stays flat and readable) |

A custom theme without an entry in `THEME_GRADIENTS` falls back to `DEFAULT_GRADIENT`, so no theme can end up with an unpainted banner.

## JSON themes

1. Open **Settings → Open themes folder**. The folder is normally:

   ```text
   %LOCALAPPDATA%\RobloxAccountManager\themes\
   ```

2. Copy `docs/custom-theme.example.json` into that folder and edit it.
3. Return to Settings and click **Reload themes**, select the theme, then **Save settings**.

A minimal file is:

```json
{
  "name": "my-theme",
  "label": "My theme",
  "colors": {
    "bg": "#101214",
    "accent": "#8EA7C1",
    "text": "#E6E8EB"
  }
}
```

- `name` is 1–40 letters, digits, `_`, or `-`, and must start with a letter/digit. Its settings value is `custom:my-theme`.
- Colors use exactly `#RRGGBB`. Missing colors inherit the complete Midnight palette; specify a full `colors` object when creating a light theme so text/background contrast remains readable.
- Known color keys are `bg`, `sidebar`, `panel`, `panel_alt`, `input`, `border`, `text`, `muted`, `accent`, `accent_hover`, `on_accent`, `green`, `red`, `amber`, and `purple`.
- At most 64 JSON files are read, each at most 1 MB. Symlinks, files outside the theme folder, duplicate names, malformed JSON, and invalid colors are ignored with an Activity warning.
- Optional `font_family`, `font_size`, `button_style`, `button_padding`, and `animation_speed` values are validated presentation defaults for that custom theme. While that custom theme is selected, they take precedence over the corresponding global values. Cycling back to a built-in restores the global values.
- `accent_color` and `theme_overrides` in Settings are applied after the selected palette, so an explicit global accent/override wins over the theme color.

Example with presentation defaults:

```json
{
  "name": "compact-contrast",
  "label": "Compact contrast",
  "font_family": "Segoe UI",
  "font_size": 10,
  "button_style": "outlined",
  "button_padding": 4,
  "animation_speed": 1.5,
  "colors": {
    "bg": "#FFFFFF",
    "sidebar": "#EEF2F7",
    "panel": "#FFFFFF",
    "panel_alt": "#E2E8F0",
    "input": "#F8FAFC",
    "border": "#94A3B8",
    "text": "#0F172A",
    "muted": "#475569",
    "accent": "#0369A1",
    "accent_hover": "#075985",
    "on_accent": "#FFFFFF"
  }
}
```

## Code API

Source users can register a theme at runtime. Runtime registrations survive **Reload themes** and **Apply settings**; they win if a JSON file uses the same name.

```python
key = app.register_theme("my-code-theme", {
    "label": "My code theme",
    "colors": {
        "bg": "#101214",
        "panel": "#1E2126",
        "text": "#E6E8EB",
        "accent": "#8EA7C1",
    },
    "font_size": 10,
    "button_style": "outlined",
})
app.settings["theme"] = key
app.apply_settings()
```

`ThemeManager.register_theme()` is also available for standalone Tk integrations. Both APIs call the same validator as JSON themes; they do not evaluate strings as code.

## UI kit (source API)

`ram_app/ui_kit.py` holds the drawing helpers the v1.3.0 layout is built from. They are plain Tk and need no Pillow, image files, or extra dependencies:

| Helper | What it does |
| --- | --- |
| `GradientCanvas(parent, background, stops)` | Vertical gradient plus two dithered light blobs; redraws on resize. `add_overlay(hook)` / `clear_overlays()` paint content on top and re-run it on every repaint. |
| `RoundCard(parent, colors, radius=..., pad=...)` | Rounded surface with a normal `Frame` in `.body`, so ordinary widgets size the card. |
| `PillButton(parent, text, command, colors, kind, small, background=...)` | Pill-shaped button drawn on a canvas; supports the used Button API (`configure`/`config`, `cget("text")`, `invoke`, `state`, `set_colors`) and `localize(translator)` so a language switch retranslates the drawn label. |
| `mix`, `gradient_color`, `rounded_points`, `hex_to_rgb` | Colour and geometry helpers; out-of-range ratios and radii are clamped instead of raising. |
| `paint_backdrop(canvas, w, h)` | The navy → royal-blue backdrop with dithered petals and rim arcs (v1.4.0 "Sam" look). |
| `GlassCard(parent, radius, pad, width, height)` | Light glass surface with four stacked shadow polygons and a normal `.body` Frame. |
| `PillButton(..., kind="ink"\|"glass", caps=True)` | The near-black primary and white secondary pills of the reference; `caps` letter-spaces the drawn label while `cget("text")` keeps the plain string. |
| `draw_logo_mark(canvas, cx, cy, size)` | The ribbon mark, three smoothed lines with a shadow offset. |
| `draw_caps_link(canvas, x, y, text, command)` / `tracked(text)` | Letter-spaced upper-case links and the letter-spacing helper. |

The welcome card lives in `ram_app/welcome.py` (`WelcomeOverlay`): a frameless, draggable Toplevel built from exactly these helpers. Open it from the **?** button; it is never auto-shown.

Pill buttons are canvases, so `localize_tree()` cannot reach their text; the app calls `_localize_pills()` after a language change. If you add your own pill button, keep a reference or call `ui_kit.pill_buttons()` — destroyed widgets are skipped automatically.

## PNG logo/header images

Use **Settings → PNG assets → Browse**. RAM copies the selected file into:

```text
%LOCALAPPDATA%\RobloxAccountManager\assets\
```

Only the generated basename is saved in `settings.json`. The loader rejects absolute/parent paths, symlinks, non-PNG data, files over 8 MB, dimensions over 4096 px per side, and images over 16 MP. Settings import also decodes/verifies the image and removes a broken copy. Pillow resized images are used when available; Tk's PNG loader is the fallback. Images remain local and are not uploaded.

## Accessibility and troubleshooting

- Check text/background contrast after changing a palette; RAM cannot prove that every custom combination is readable.
- Use font size 9–12 and animation speed 1.0 if a low-DPI or remote-desktop session feels unstable.
- Disable animations if your Windows accessibility settings prefer reduced motion.
- Invalid PNG/theme values are ignored or reported rather than preventing the main app from starting.
- Delete only the specific custom file/asset you no longer want; never delete `accounts.json` or its backup as a theme troubleshooting step.
