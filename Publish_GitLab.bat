@echo off
rem Publishes the Ryzen 9000 Sweet-Spot Tuner to GitLab.
rem   1. Makes sure the build matches the current source (otherwise runs Build_Windows.bat automatically).
rem      Build_Windows.bat is the ONLY place that creates the release ZIP + SHA256 -> no duplicate packaging.
rem   2. Pushes the public source tree (no binaries, no internal test notes) to GitLab via Portable_Release\.
rem   3. Opens docs\release_notes\RELEASE_NOTES_<ver>.md (plain-Markdown template: download link first, placeholders for
rem      SHA256 and VirusTotal) and release\SHA256SUMS_<ver>.txt in Notepad, plus the GitLab release page.
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "REPO=https://gitlab.com/spawnitems-group/ryzen9000-sweetspot-tuner"
set "NAME=Ryzen9000_SweetSpot_Tuner"

for /f "tokens=2 delims==" %%v in ('findstr /b /c:"APP_VERSION = " app_ui.py') do set "VER=%%~v"
set "VER=%VER: =%"
set "VER=%VER:"=%"
set "NOTESVER=%VER:-alpha=%"
set "NOTESVER=%NOTESVER:-beta=%"
set "PKG=release\Ryzen9000-SweetSpot-Tuner-%VER%-windows.zip"
set "SUMS=release\SHA256SUMS_%VER%.txt"
echo === Publish %VER% to %REPO% ===

where git >nul 2>&1
if errorlevel 1 (
    echo FEHLER: git nicht gefunden. Bitte Git for Windows installieren.
    if not defined SWEETSPOT_AUTO pause
    exit /b 1
)

rem ---- 1) Build up to date? ZIP + SHA must be newer than EVERY source/resource file and every binary.
powershell -NoProfile -Command ^
  "$pkg='%PKG%'; if (-not (Test-Path '%NAME%.exe') -or -not (Test-Path '_internal') -or -not (Test-Path $pkg) -or -not (Test-Path '%SUMS%')) { exit 1 }" ^
  "$zipT=(Get-Item $pkg).LastWriteTime;" ^
  "$src=Get-ChildItem -File -Include *.py,*.cpp,*.h,*.rc,*.manifest,*.bat,*.md -Path .\*;" ^
  "$bin=Get-Item '%NAME%.exe','zen5_stress.exe','zen5_smu_bridge.exe';" ^
  "if (($src + $bin | Sort-Object LastWriteTime | Select-Object -Last 1).LastWriteTime -gt $zipT) { exit 1 }" ^
  "if ((Get-Item zen5_stress.exe).LastWriteTime -lt (Get-Item zen5_stress.cpp).LastWriteTime) { exit 1 }" ^
  "if ((Get-Item zen5_smu_bridge.exe).LastWriteTime -lt (Get-Item zen5_smu_bridge.cpp).LastWriteTime) { exit 1 }; exit 0"
if errorlevel 1 (
    echo Build fehlt oder ist aelter als der Quellcode - starte Build_Windows.bat ...
    call Build_Windows.bat nopause
    if errorlevel 1 (
        echo BUILD FEHLGESCHLAGEN - nichts veroeffentlicht.
        if not defined SWEETSPOT_AUTO pause
        exit /b 1
    )
)
if not exist "%PKG%" (
    echo FEHLER: %PKG% fehlt nach dem Build.
    if not defined SWEETSPOT_AUTO pause
    exit /b 1
)

rem ---- 2) Public source tree -> Portable_Release (git working copy)
if not exist "Portable_Release\.git" git init -b main Portable_Release >nul
for %%f in (README.md CHANGELOG.md TESTER_GUIDE.md LICENSE .gitignore .gitlab-ci.yml CODE_SIGNING_POLICY.md PRIVACY.md) do if exist "%%f" copy /y "%%f" "Portable_Release\" >nul
for %%f in (app_ui.py autotuner.py smart_engine.py stress_pack.py preflight.py make_version_info.py) do if exist "%%f" copy /y "%%f" "Portable_Release\" >nul
for %%f in (i18n.py i18n_de.py i18n_es.py i18n_fr.py i18n_pt.py i18n_uk.py i18n_zh.py i18n_ja.py i18n_hi.py i18n_ar.py) do if exist "%%f" copy /y "%%f" "Portable_Release\" >nul
for %%f in (zen5_smu_bridge.cpp zen5_pm_compat.h zen5_stress.cpp zen5_smu_bridge.rc zen5_stress.rc zen5_engines.manifest) do if exist "%%f" copy /y "%%f" "Portable_Release\" >nul
for %%f in (Build_Windows.bat Build_Engines.bat Publish_GitLab.bat Start_Tuner.bat Quick_Check.bat verify.ps1) do if exist "%%f" copy /y "%%f" "Portable_Release\" >nul
if exist "docs\release_notes\RELEASE_NOTES_%NOTESVER%.md" copy /y "docs\release_notes\RELEASE_NOTES_%NOTESVER%.md" "Portable_Release\" >nul
robocopy "tests" "Portable_Release\tests" *.py *.cpp /XD __pycache__ /NFL /NDL /NJH /NJS /NP >nul
if exist "assets" robocopy "assets" "Portable_Release\assets" *.* /NFL /NDL /NJH /NJS /NP >nul
robocopy "probe" "Portable_Release\probe" *.cpp *.bat *.md /NFL /NDL /NJH /NJS /NP >nul
robocopy "alpha_test" "Portable_Release\alpha_test" *.bat *.md /NFL /NDL /NJH /NJS /NP >nul

cd Portable_Release
git rm -q --cached *.exe 2>nul
del /q *.exe 2>nul
git remote get-url gitlab >nul 2>&1 || git remote add gitlab %REPO%.git
rem after a history cleanup on GitLab (same files, new commit IDs): adopt GitLab's history - files stay as they are, no force-push
git fetch -q gitlab --tags --force >nul 2>&1
git merge-base --is-ancestor gitlab/main HEAD >nul 2>&1
if errorlevel 1 (
  git diff --quiet HEAD gitlab/main -- >nul 2>&1
  if not errorlevel 1 (
    echo GitLab-Historie wurde bereinigt - der lokale Stand wird angepasst ^(deine Dateien bleiben unveraendert^).
    git reset -q --mixed gitlab/main
  )
)
rem privacy guard: internal notes, AI-assistant context, editor settings and private config never go public (they stay on this PC)
git rm -r -q --cached --ignore-unmatch -- "*_llm_kontextdatei*" "*CLAUDE.md" "*AGENTS.md" "*GEMINI.md" ".cursorrules" ".vscode" ".idea" "*.local.*" ".env" "*Token*.txt" "*token*.txt" "keys.dat" >nul 2>&1
git add -A
git commit -q -m "%VER%: see CHANGELOG.md / RELEASE_NOTES_%NOTESVER%.md" 2>nul
git push gitlab HEAD:main
if errorlevel 1 (
    echo.
    echo Hochladen abgelehnt: auf GitLab gibt es Commits, die hier fehlen.
    echo Es wird NICHTS ueberschrieben ^(kein Force-Push^). Bitte pruefen: cd Portable_Release ^& git fetch gitlab ^& git log HEAD..gitlab/main
    cd ..
    if not defined SWEETSPOT_AUTO pause
    exit /b 1
)
rem optional GitHub mirror (more visibility, same source): set GITHUB_MIRROR=https://github.com/<user>/ryzen9000-sweetspot-tuner.git
rem once (setx GITHUB_MIRROR ...). Never force-pushes; a failure here does not stop the GitLab release.
if defined GITHUB_MIRROR (
    git remote get-url github >nul 2>&1 || git remote add github %GITHUB_MIRROR%
    git push github HEAD:main
    if errorlevel 1 (echo WARNUNG: GitHub-Spiegel nicht aktualisiert - GitLab ist trotzdem aktuell.) else (echo GitHub-Spiegel aktualisiert.)
)
cd ..

rem Release_OneClick.bat (SWEETSPOT_AUTO=1) creates the GitLab release, uploads and runs VirusTotal itself
if defined SWEETSPOT_AUTO exit /b 0

rem ---- 3) Release page: notes template (placeholders) + SHA256 file open in Notepad
echo.
echo ================================================================================
echo  Quellcode ist hochgeladen. Release auf GitLab anlegen (Seite oeffnet sich):
echo   1. Tag name: %VER%     Release title: Ryzen 9000 Sweet-Spot Tuner %VER%
echo   2. Release notes: Inhalt von docs\release_notes\RELEASE_NOTES_%NOTESVER%.md einfuegen (oeffnet sich im Editor)
echo   3. ^<add download link^>       : ZIP hochladen, Link einsetzen (ganz oben)
echo      %PKG%
echo   4. ^<paste release/SHA256SUMS^> : Inhalt von %SUMS% einsetzen (oeffnet sich im Editor)
echo   5. ^<add VirusTotal link^>     : ZIP UND zen5_smu_bridge.exe auf https://www.virustotal.com pruefen, Link einsetzen
echo   6. "Create release" - den Release-Link an den Tester schicken
echo ================================================================================
start "" notepad "%~dp0docs\release_notes\RELEASE_NOTES_%NOTESVER%.md"
start "" notepad "%~dp0%SUMS%"
start "" "%REPO%/-/releases/new"
start "" explorer "%~dp0release"
if not defined SWEETSPOT_AUTO pause
