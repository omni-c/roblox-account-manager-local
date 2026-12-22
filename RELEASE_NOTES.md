# Roblox Account Manager v1.4.0 — the "Sam" glass-blue redesign

v1.4.0 rebuilds the look around one reference: the *Sam* agent-widget shot by
Milkinside (deep blue, one glass card, one dark pill, letter-spaced micro type).
Behaviour is unchanged — cookie validation, the egress guard, Re-login, launch
and the Running sessions page all work exactly as in v1.3.0.

## What the new face is made of

| Piece | Implementation (all plain Tk) |
| --- | --- |
| Navy → royal-blue backdrop with folded petals | `ui_kit.paint_backdrop()`: gradient bands, dithered ovals, two bright rim arcs |
| Light glass card | `ui_kit.GlassCard`: rounded canvas surface + four darkening shadow polygons |
| Near-black primary pill | `PillButton(kind="ink", caps=True)` |
| White secondary pill | `PillButton(kind="glass", caps=True)` |
| Ribbon mark | `ui_kit.draw_logo_mark()` |
| Letter-spaced caps links | `ui_kit.draw_caps_link()` / `ui_kit.tracked()` |

No Pillow, no bundled images, no new dependency — and Tk cannot blur, so the
shadow is four stacked polygons and the petals are stipple patterns rather than
translucent glass.

## Where you see it

- **Accounts page:** the hero is the reference composition as a working panel —
  the glass card carries the greeting, `accounts · running · net <code>`, an
  *ink* pill (*Re-login expired*), two *glass* pills (*Check all*, *Sessions*),
  and micro links to *Session Doctor* / *Activity log*. Three stat blocks
  (`valid / expired / open`) sit on the petals.
- **New “Introducing RAM” card:** the same shot as its own window — frameless,
  draggable, ✕/Esc to close, *Get started* (back to Accounts), *Sign in* (opens
  the Web login flow), *Visit the repo*. Reopen it from the **?** button in the
  header. It never opens itself, so it cannot interrupt a check or a login.
- **Every page:** the new `sam` palette (near-black navy type on white glass,
  royal-blue accent, periwinkle canvas) is the default for fresh installs.

## Theme migration

An untouched `midnight` or `aurora` install moves to `sam` **once**
(`ui_rev` 2 in `settings.json`). Pick any theme afterwards — the choice sticks,
and the header theme button still cycles Sam → Aurora → Midnight → … → custom.

## Fixed in this build

- **Session Doctor no longer wipes the running-sessions state.** The v1.3.0
  state initialiser was accidentally duplicated inside the debounced doctor
  refresh, clearing `sessions_rows` / `session_cards` / `session_signature` and
  the refresh timer on every doctor repaint. It now lives only in `__init__`.

## Verify before you trust it

```bat
python -m compileall -q main.py web_login_helper.py ram_app tests
python -m ruff check .
python -m unittest discover -s tests
python main.py --version   :: expect 1.4.0
```

CI runs those gates on `windows-latest` with a real Tk display, and the release
workflow rebuilds the EXE, compares its `--version` with `ram_app.core.VERSION`,
then publishes the EXE, its SHA-256 sidecar, a Windows ZIP and a source archive.

```powershell
Get-FileHash .\RobloxAccountManager.exe -Algorithm SHA256
```

## Boundaries

- Fidelity is by construction, not by image diff: there is no screenshot
  comparison test, and Tk offers no anti-aliased blur/alpha, so petals and
  shadows are approximations of the reference.
- Tk tests cover the welcome card, the hero and the sessions page on a real
  display; they do not prove how it looks on your specific monitor or scaling.
- The binary is not code-signed; Windows SmartScreen may warn.
