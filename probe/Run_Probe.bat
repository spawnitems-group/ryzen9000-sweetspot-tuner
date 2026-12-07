@echo off
setlocal EnableDelayedExpansion
title SpawnItems Zen 5 Read-Only Hardware Probe

rem Elevate to Administrator automatically (required by PawnIO driver to read SMU telemetry)
net session >nul 2>&1
if errorlevel 1 (
    echo Requesting Administrator privileges for read-only PawnIO SMU query...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"

echo =================================================================
echo  SpawnItems Zen 5 / Ryzen 9000 Read-Only Hardware Probe
echo  - Strictly READ-ONLY: zero voltage, CO, or BIOS changes.
echo  - Uses official WHQL-signed PawnIO + RyzenSMU.bin only.
echo =================================================================
echo.

set "HAS_DLL=0"
if exist "%~dp0pawnio\PawnIOLib.dll" set "HAS_DLL=1"
if exist "C:\Program Files\PawnIO\PawnIOLib.dll" set "HAS_DLL=1"
if exist "C:\Program Files (x86)\PawnIO\PawnIOLib.dll" set "HAS_DLL=1"

set "HAS_MOD=0"
if exist "%~dp0pawnio\RyzenSMU.bin" set "HAS_MOD=1"
if exist "C:\Program Files\PawnIO\modules\RyzenSMU.bin" set "HAS_MOD=1"

if "!HAS_DLL!"=="0" (
    echo PawnIO signed kernel driver not detected.
    echo Downloading official PawnIO_setup.exe from github.com/namazso/PawnIO.Setup ...
    if not exist "%~dp0pawnio" mkdir "%~dp0pawnio"
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
        "$ProgressPreference='SilentlyContinue'; " ^
        "$hdr = @{ 'User-Agent' = 'SpawnItems-Zen5-Probe/1.0' }; " ^
        "$url = 'https://github.com/namazso/PawnIO.Setup/releases/latest/download/PawnIO_setup.exe'; " ^
        "try { $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/namazso/PawnIO.Setup/releases/latest' -Headers $hdr -TimeoutSec 20; " ^
        "$a = $rel.assets | Where-Object { $_.name -match 'pawnio.*\.exe$' } | Select-Object -First 1; " ^
        "if ($a) { $url = $a.browser_download_url } } catch {}; " ^
        "Invoke-WebRequest -UseBasicParsing -Headers $hdr -Uri $url -OutFile '%~dp0pawnio\PawnIO_setup.exe' -TimeoutSec 60"
    if exist "%~dp0pawnio\PawnIO_setup.exe" (
        echo Installing signed PawnIO driver silently...
        "%~dp0pawnio\PawnIO_setup.exe" -install -silent
        timeout /t 2 /nobreak >nul
    ) else (
        echo Trying winget fallback for namazso.PawnIO...
        winget install -e --id namazso.PawnIO --silent --accept-package-agreements --accept-source-agreements
    )
)

if "!HAS_MOD!"=="0" (
    echo Downloading latest signed RyzenSMU.bin from github.com/namazso/PawnIO.Modules ...
    if not exist "%~dp0pawnio" mkdir "%~dp0pawnio"
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
        "$ProgressPreference='SilentlyContinue'; " ^
        "$hdr = @{ 'User-Agent' = 'SpawnItems-Zen5-Probe/1.0' }; " ^
        "$dst = '%~dp0pawnio\RyzenSMU.bin'; " ^
        "$rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/namazso/PawnIO.Modules/releases/latest' -Headers $hdr -TimeoutSec 20; " ^
        "$bin = $rel.assets | Where-Object { $_.name -ieq 'RyzenSMU.bin' } | Select-Object -First 1; " ^
        "if ($bin) { " ^
        "  Invoke-WebRequest -UseBasicParsing -Headers $hdr -Uri $bin.browser_download_url -OutFile $dst -TimeoutSec 45 " ^
        "} else { " ^
        "  $zip = $rel.assets | Where-Object { $_.name -like '*.zip' } | Select-Object -First 1; " ^
        "  if (-not $zip) { throw 'No RyzenSMU asset found in latest PawnIO.Modules release' }; " ^
        "  $zpath = '%~dp0pawnio\modules.zip'; " ^
        "  Invoke-WebRequest -UseBasicParsing -Headers $hdr -Uri $zip.browser_download_url -OutFile $zpath -TimeoutSec 60; " ^
        "  Add-Type -AssemblyName System.IO.Compression.FileSystem; " ^
        "  $za = [System.IO.Compression.ZipFile]::OpenRead($zpath); " ^
        "  try { " ^
        "    $e = $za.Entries | Where-Object { $_.Name -ieq 'RyzenSMU.bin' } | Select-Object -First 1; " ^
        "    if (-not $e) { throw 'RyzenSMU.bin missing inside modules.zip' }; " ^
        "    [System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, $dst, $true) " ^
        "  } finally { $za.Dispose() }; " ^
        "  Remove-Item -Force $zpath -ErrorAction SilentlyContinue " ^
        "}"
)

echo.
if not exist "%~dp0zen5_probe.exe" (
    echo ERROR: zen5_probe.exe is missing in %~dp0
    pause
    exit /b 1
)

"%~dp0zen5_probe.exe"
echo.
if exist "%~dp0zen5_probe_report.json" (
    echo Opening folder so you can grab zen5_probe_report.json easily...
    explorer /select,"%~dp0zen5_probe_report.json"
)
pause
