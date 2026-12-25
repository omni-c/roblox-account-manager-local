@echo off
setlocal
chcp 65001 >nul
title Build Roblox Account Manager v1.0.10
cd /d "%~dp0"

echo ============================================
echo  Roblox Account Manager - Windows x64/ARM64 (onedir)
echo ============================================
echo.

python -c "import struct,sys; raise SystemExit(0 if sys.version_info[:2] == (3,12) and struct.calcsize('P') == 8 else 1)"
if errorlevel 1 (
  echo [ERROR] Install Python 3.12 matching this machine (x64 on Intel/AMD, ARM64 on Snapdragon/ARM) from python.org and select Add python.exe to PATH.
  pause
  exit /b 1
)

python -m pip install --upgrade pip
if errorlevel 1 goto :pip_error
python -m pip install -r requirements.txt
if errorlevel 1 goto :pip_error

:: Remove stale outputs before gates so a failed build cannot leave a misleading EXE.
:: Keep the spec: it contains WebView2/Python.NET assets and helper hidden imports.
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist

echo Running compilation, Ruff and the complete local test suite...
python -m compileall -q main.py web_login_helper.py ram_app tests
if errorlevel 1 goto :test_error
python -m ruff check .
if errorlevel 1 goto :test_error
python -m unittest discover -s tests
if errorlevel 1 goto :test_error
python -c "import ram_app.core as core; raise SystemExit(0 if core.VERSION == '1.0.10' else 1)"
if errorlevel 1 goto :test_error
python main.py --version
if errorlevel 1 goto :test_error

:: Set RAM_ONEFILE=1 before running this script to build a single-file EXE (dist\RobloxAccountManager.exe) instead of the onedir folder.
echo Building the Windows candidate with PyInstaller...
python -m PyInstaller --clean --noconfirm RobloxAccountManager.spec
if errorlevel 1 (
  echo.
  echo [ERROR] Build failed. Review the PyInstaller output above.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  DONE: dist\RobloxAccountManager\RobloxAccountManager.exe (+ _internal folder beside it)
echo  Verify the exact artifact before release:
echo    dist\RobloxAccountManager\RobloxAccountManager.exe --version  (expected: 1.0.10)
echo    Keep the _internal folder beside the EXE; do not move the EXE alone.
echo  Web login requires WebView2 Runtime and .NET Framework 4.7.2+.
echo  A successful build is not Windows/Roblox certification.
echo ============================================
pause
exit /b 0

:test_error
echo.
echo [ERROR] Compile/lint/tests/version check failed. Build stopped; no executable was produced.
pause
exit /b 1

:pip_error
echo.
echo [ERROR] Could not install dependencies. Check Python x64/ARM64 matching this machine, network access and pip.
pause
exit /b 1
