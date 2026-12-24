# Contributing to RAM

Thanks for improving RAM. This project handles authentication material, so correctness and redaction matter more than feature count.

## Development setup

Use Python 3.12 x64 on Windows for the target build:

```bat
python -m pip install -r requirements.txt
python main.py
```

For Linux source tests, install the runtime/test dependencies available on that platform and use Xvfb:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
```

## Before a pull request

- Keep changes focused and update `CHANGELOG.md` and relevant docs.
- Add regression tests for behavior changes; do not delete a failing test merely to make CI green.
- Run compilation, Ruff, and the complete test suite. Check for Tk `Variable.__del__`/teardown warnings.
- Test long translations and small/low-DPI windows when changing UI layout.
- Never commit real cookies, tokens, account exports, browser profiles, logs, or personal screenshots.
- Do not add built-in/shared VPN or proxy servers, fake-IP services, region/age verification bypass, credential theft, or security-control evasion features. (The opt-in Singapore route forwards RAM's own WebView/API traffic through a proxy the user supplies; it must stay user-supplied, default OFF, and fail-closed.)
- Preserve exact-cookie validation/provenance and fail-closed DPAPI persistence in authentication changes.

## Translations and themes

See `docs/I18N.md` and `docs/CUSTOMIZATION.md`. Theme contributions must be JSON data, not executable Python. Check color contrast and keep placeholders unchanged in translations.

## Release artifacts

Follow `docs/RELEASE_CHECKLIST.md`. A clean build, Wine `--version`, or mock test is not proof of a live Roblox fix. Record exact evidence and untested boundaries in `VERIFICATION.md`.

## License

By contributing, you agree that your contribution is distributed under the project's GPL-3.0 license and that you have the right to submit it.
