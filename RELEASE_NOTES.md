# Roblox Account Manager v1.4.1 — the glass card works, and the hero stops clipping

v1.4.0 shipped a Tk error on every repaint: `wrong # args: should be "…canvas
lower tagOrId ?belowThis?"`. The hero and the rounded cards never finished
painting, and the app showed an "Interface error" dialog on startup. This build
fixes that, then finishes the parts of the redesign that were still rough.

## What was broken

`RoundCard.redraw()` / `GlassCard.redraw()` pushed their painted canvas behind
the content frame with `self.canvas.lower()`. On a **Canvas**, `lower()` is the
*canvas item* command (`lower tagOrId ?belowThis?`), not the window stacking
order — so calling it without an argument raised on every `<Configure>` event.
The app routes callback exceptions through `report_callback_exception`, which
logs and shows a dialog, so the window survived while the painting did not.

Fix: `ui_kit.send_to_back(widget)` → `tk.call("lower", widget._w)`.

Why CI missed it: the test suite patches `messagebox`, so a raising Tk callback
only produced a hidden dialog. `test_no_widget_callback_errors_while_switching_pages`
now replaces `report_callback_exception` with a recorder, rebuilds the view and
switches pages, and fails if anything raised.

## What is better than v1.4.0

- **Hero layout:** three letter-spaced pills overflowed the 434 px card and
  clipped each other. The card now carries two pills — *Re-login expired* (dark)
  and *Check all* (white) — and *Sessions* / *Session Doctor* / *Activity log*
  became the reference's letter-spaced micro links.
- **Stat block:** `valid / expired / open` sits on a dark rounded plate, so the
  white numerals are readable against the petals instead of vanishing into a
  light fold.
- **Backdrop:** darker navy → royal gradient, six dithered petals, three creases
  and three bright rim arcs; the oversized white glow (which read as a beach
  ball) is gone.
- **`ui_rev` 3:** every *built-in* theme moves to `sam` once, because the
  glass-blue redesign is the point of 1.4.x and a saved *Sunset* would otherwise
  hide it. Custom themes are never migrated; after this generation your theme
  choice sticks for good.

## Still true about fidelity

Tk has no alpha, no blur and no anti-aliased vector drawing, so the glass card is
a light `#EFF2FC` surface with four stacked shadow polygons, and the petals are
stipple patterns. The composition, palette and type treatment follow the
reference; it is not a pixel-identical render of it, and there is no image-diff
test.

## Verify

```bat
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version   :: expect 1.4.1
```

```powershell
Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256
```

Compare that hash with `RAM-1.4.1-windows-x64.exe.sha256` from the same release.
The binary is not code-signed, so Windows SmartScreen may still warn.
