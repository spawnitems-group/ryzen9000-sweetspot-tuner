@echo off
rem Builds the one-folder Ryzen9000_SweetSpot_Tuner.exe (PyInstaller) and the tester ZIP.
rem C++ engines: prebuilt zen5_smu_bridge.exe / zen5_stress.exe are used; rebuilt only if g++ is present.
rem Usage: Build_Windows.bat [nopause]   (Publish_GitLab.bat calls it with nopause)
setlocal
cd /d "%~dp0"
set "PY=C:\Program Files\Python\python.exe"
if not exist "%PY%" set "PY=python"
set "NAME=Ryzen9000_SweetSpot_Tuner"

echo === 1/4 Verify (syntax, unit tests, translations, simulation) ===
"%PY%" -W error -m py_compile app_ui.py autotuner.py smart_engine.py stress_pack.py preflight.py i18n.py
if errorlevel 1 goto fail
"%PY%" tests\test_engine.py
if errorlevel 1 goto fail
"%PY%" tests\test_i18n.py
if errorlevel 1 goto fail
"%PY%" tests\run_sim.py --seeds 8
if errorlevel 1 goto fail

echo === 2/4 C++ engines ===
call Build_Engines.bat
if errorlevel 1 (
    echo WARNING: C++ engine build failed or no compiler found.
    if not exist zen5_smu_bridge.exe goto fail
    if not exist zen5_stress.exe goto fail
    goto fail
)
if not exist zen5_smu_bridge.exe goto fail
if not exist zen5_stress.exe goto fail
zen5_stress.exe --selftest
if errorlevel 1 (
    echo zen5_stress selftest failed on this PC.
    goto fail
)

echo === 3/4 PyInstaller (one-folder, no UPX) ===
"%PY%" make_version_info.py
"%PY%" -m pip show pyinstaller >nul 2>&1 || "%PY%" -m pip install --quiet "pyinstaller>=6.10,<7"
rem certifi = Mozilla root bundle for the downloads (Windows store alone misses newer roots, e.g. Let's Encrypt YR / Sectigo R46)
"%PY%" -m pip show certifi >nul 2>&1 || "%PY%" -m pip install --quiet certifi
set "ICON_ARGS="
if exist "assets\spawnitems.ico" set "ICON_ARGS=--icon assets\spawnitems.ico --add-data assets;assets"
"%PY%" -m PyInstaller --noconfirm --clean --onedir --noupx --windowed --uac-admin --version-file version_info.txt %ICON_ARGS% ^
  --hidden-import i18n_de --hidden-import i18n_es --hidden-import i18n_fr --hidden-import i18n_pt ^
  --hidden-import certifi ^
  --hidden-import i18n_uk --hidden-import i18n_zh --hidden-import i18n_ja --hidden-import i18n_hi --hidden-import i18n_ar ^
  --exclude-module PIL --exclude-module numpy --exclude-module setuptools --exclude-module pkg_resources ^
  --name %NAME% app_ui.py
if errorlevel 1 goto fail
if exist _internal rmdir /s /q _internal
robocopy dist\%NAME%\_internal _internal /E /NFL /NDL /NJH /NJS /NP >nul
copy /y dist\%NAME%\%NAME%.exe . >nul
rmdir /s /q build 2>nul
rmdir /s /q dist 2>nul
del /q *.spec version_info.txt 2>nul

echo === 4/4 Tester package ===
for /f "tokens=2 delims==" %%v in ('findstr /b /c:"APP_VERSION = " app_ui.py') do set "VER=%%~v"
set "VER=%VER: =%"
set "VER=%VER:"=%"
if not exist release mkdir release
set "PKG=release\Ryzen9000-SweetSpot-Tuner-%VER%-windows.zip"
powershell -NoProfile -Command ^
  "$ProgressPreference='SilentlyContinue'; $f='%NAME%.exe','_internal','zen5_smu_bridge.exe','zen5_stress.exe','Start_Tuner.bat','Quick_Check.bat','README.md','TESTER_GUIDE.md','CHANGELOG.md','LICENSE';" ^
  "Compress-Archive -Path $f -DestinationPath '%PKG%' -Force;" ^
  "('%NAME%.exe','zen5_smu_bridge.exe','zen5_stress.exe','%PKG%') | ForEach-Object { '{0}  {1}' -f (Get-FileHash $_ -Algorithm SHA256).Hash.ToLower(), (Split-Path $_ -Leaf) } | Set-Content -Encoding ascii 'release\SHA256SUMS_%VER%.txt'"
type release\SHA256SUMS_%VER%.txt
echo.
echo DONE: %PKG%
if /i not "%~1"=="nopause" pause
exit /b 0

:fail
echo.
echo BUILD FAILED - see messages above.
if /i not "%~1"=="nopause" pause
exit /b 1
