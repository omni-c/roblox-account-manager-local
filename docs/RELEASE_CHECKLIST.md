# Release checklist

A tag or executable is not “release verified” merely because it builds.

## First public GitHub repository

- Publish the **complete reviewed source tree or source ZIP**, not a diff against an internal baseline. A diff only applies to an exactly matching base tree; do not apply it to an empty repository.
- `1.2.1` is the current public release; `1.1.0` and `1.0.0` came before it. Bump `ram_app/core.py:VERSION`, the CI version gate and `.github/workflows/release.yml` together, then tag `vX.Y.Z`.
- Review the complete source and secret scan before pushing. Never include local account data, browser profiles, cookies, tokens, logs, screenshots, old executables, or internal build directories.
- Do not attach or tag an EXE as verified until its exact hash, archive, commands, and real Windows/Roblox checks are complete.

## Source and secret review

- [ ] Review the complete diff against the previous reviewed source, including docs and tests.
- [ ] Remove local data, browser profiles, exports, screenshots, logs, `accounts.json`, backups, cookies, tokens, and real account identifiers from the release branch.
- [ ] Search production source and packaged files for credential-like values. Test fixtures must be obviously synthetic and must never come from a real account.
- [ ] Confirm the license and third-party notices are present.
- [ ] Confirm no theme/settings loader evaluates Python or accepts arbitrary paths/Tk commands.

## Reproducible local gates

Run from the reviewed source and again from an independent clean copy:

```bash
python3 -m py_compile main.py web_login_helper.py ram_app/*.py tests/*.py
python3 -m ruff check .
xvfb-run -a python3 -m unittest discover -s tests
python3 main.py --version
```

- [ ] Compilation passes.
- [ ] Ruff passes.
- [ ] Every test passes; investigate Tk teardown warnings rather than ignoring them.
- [ ] Source and clean-copy recursive diff is empty.
- [ ] Record interpreter, Ruff, OS, test count, duration, and log paths in `VERIFICATION.md`.

## Windows candidate

- [ ] Build on clean Windows 10/11 x64 with Python 3.12 x64 and the pinned requirements.
- [ ] Use `RobloxAccountManager.spec`/`build_exe.bat`; inspect WebView2, Python.NET/clr_loader, EdgeChromium, helper, i18n, theme, and customization modules in the archive.
- [ ] Record exact size and SHA-256; verify the delivered copy with `cmp`/hash checking.
- [ ] Run the exact delivered hash with `--version` and helper dispatch.
- [ ] Test the actual GUI at supported resolutions/DPI, language switching, long translations, custom themes, PNGs, font/button settings, reduced motion, scrolling, and dialog teardown.
- [ ] Test WebView2/.NET login, DPAPI across reboot/user boundaries, mutex/cookie locks, launch/cancel, and process cleanup on disposable accounts.
- [ ] Test `/v1` maintenance only with informed consent on a disposable session; record sanitized side effects and verify opt-out stops new periodic and queued calls. Separately document that an already in-flight request may finish and its validated result may still be saved.
- [ ] Do not claim a live authentication fix without sanitized affected-account evidence and real Roblox results.

## Automated release (EXE + source)

`.github/workflows/release.yml` builds the Windows artifact on a real runner, so a tagged release
always contains the EXE, its SHA-256 sidecar, a Windows ZIP and the matching source archive.

- [ ] Every local gate above passes on the exact commit to be tagged.
- [ ] `ram_app/core.py` `VERSION`, `.github/workflows/ci.yml`, `build_exe.bat`, `README.md`, `README.vi.md` and `RELEASE_NOTES.md` all name the same version.
- [ ] Push the tag (`git tag vX.Y.Z && git push origin vX.Y.Z`) or run the workflow manually with `workflow_dispatch`.
- [ ] Confirm the workflow's version step passed: the onefile build has no console, so the EXE is asked to write its own `--version-out` file and that value is compared with the source.
- [ ] Download the published EXE, run `Get-FileHash ... -Algorithm SHA256`, and compare with the published `.sha256` before announcing.
- [ ] Only then describe the build as "built by CI"; still do not describe it as Windows/Roblox-certified.

## Publish

- [ ] For a source-only publication, publish the complete source ZIP, its SHA-256, and the limitations. Add an EXE and its own SHA-256 only after exact-artifact approval.
- [ ] Write a changelog that distinguishes implemented behavior from verified outcomes.
- [ ] Keep the previous reviewed artifact and rollback instructions.
- [ ] Never publish the local data directory or a real Activity export.
