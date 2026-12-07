@echo off
setlocal EnableDelayedExpansion
title SpawnItems Ryzen 9000 Alpha Test (Write-Verify + Zen 5 AVX-512)

rem Elevate to Administrator automatically (required for PawnIO SMU access)
net session >nul 2>&1
if errorlevel 1 (
    echo Requesting Administrator privileges for PawnIO SMU verification...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

cd /d "%~dp0"

echo =================================================================
echo  SpawnItems Ryzen 9000 Alpha Verification (v0.2)
echo  1) 100%% Crash-Safe Reversible SMU Write Test:
echo     - CO +1 SAFER (higher voltage!) on CCD0 C0 ^& CCD1 C8, then restored
echo     - PPT/TDC/EDC -5W/-5A LOWER, verified via PM table, then restored
echo  2) Bit-Exact Zen 5 AVX-512 Stress Engine Verification (~10 s total)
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
    echo Downloading official signed PawnIO driver...
    if not exist "%~dp0pawnio" mkdir "%~dp0pawnio"
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
        "$ProgressPreference='SilentlyContinue'; " ^
        "$hdr = @{ 'User-Agent' = 'SpawnItems-Zen5-Alpha/0.2' }; " ^
        "$url = 'https://github.com/namazso/PawnIO.Setup/releases/latest/download/PawnIO_setup.exe'; " ^
        "Invoke-WebRequest -UseBasicParsing -Headers $hdr -Uri $url -OutFile '%~dp0pawnio\PawnIO_setup.exe' -TimeoutSec 60"
    if exist "%~dp0pawnio\PawnIO_setup.exe" (
        "%~dp0pawnio\PawnIO_setup.exe" -install -silent
        timeout /t 2 /nobreak >nul
    )
)

if "!HAS_MOD!"=="0" (
    echo Downloading latest signed RyzenSMU.bin...
    if not exist "%~dp0pawnio" mkdir "%~dp0pawnio"
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
        "$ProgressPreference='SilentlyContinue'; " ^
        "$hdr = @{ 'User-Agent' = 'SpawnItems-Zen5-Alpha/0.2' }; " ^
        "$dst = '%~dp0pawnio\RyzenSMU.bin'; " ^
        "$rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/namazso/PawnIO.Modules/releases/latest' -Headers $hdr -TimeoutSec 20; " ^
        "$bin = $rel.assets | Where-Object { $_.name -ieq 'RyzenSMU.bin' } | Select-Object -First 1; " ^
        "if ($bin) { Invoke-WebRequest -UseBasicParsing -Headers $hdr -Uri $bin.browser_download_url -OutFile $dst -TimeoutSec 45 } else { " ^
        "$zip = $rel.assets | Where-Object { $_.name -like '*.zip' } | Select-Object -First 1; " ^
        "$zpath = '%~dp0pawnio\modules.zip'; " ^
        "Invoke-WebRequest -UseBasicParsing -Headers $hdr -Uri $zip.browser_download_url -OutFile $zpath -TimeoutSec 60; " ^
        "Add-Type -AssemblyName System.IO.Compression.FileSystem; " ^
        "$za = [System.IO.Compression.ZipFile]::OpenRead($zpath); " ^
        "try { $e = $za.Entries | Where-Object { $_.Name -ieq 'RyzenSMU.bin' } | Select-Object -First 1; " ^
        "[System.IO.Compression.ZipFileExtensions]::ExtractToFile($e, $dst, $true) } finally { $za.Dispose() }; " ^
        "Remove-Item -Force $zpath -ErrorAction SilentlyContinue }"
)

echo.
echo [1/6] Reading CPU/CCD/CO info...
for /f "delims=" %%a in ('"%~dp0zen5_smu_bridge.exe" --info') do set "J_INFO=%%a"
echo       Done.

echo [2/6] Running crash-safe reversible SMU write verification...
for /f "delims=" %%a in ('"%~dp0zen5_smu_bridge.exe" --verify-write') do set "J_VERIFY=%%a"
echo       !J_VERIFY!

echo [3/6] Reading live PM-table 0x00620205 telemetry...
for /f "delims=" %%a in ('"%~dp0zen5_smu_bridge.exe" --telemetry') do set "J_TELE=%%a"
echo       Done.

echo [4/6] Running bit-exact Zen 5 stress selftest (all kernels + AVX-512)...
for /f "delims=" %%a in ('"%~dp0zen5_stress.exe" --selftest') do set "J_SELF=%%a"
echo       !J_SELF!

echo [5/6] Running native 512-bit AVX-512 FMA check on CCD0 (C0) ^& CCD1 (C8)...
for /f "delims=" %%a in ('"%~dp0zen5_stress.exe" --mode avx512_fma --core 0 --seconds 2') do set "J_AVX0=%%a"
echo       CCD0 C0: !J_AVX0!
for /f "delims=" %%a in ('"%~dp0zen5_stress.exe" --mode avx512_fma --core 8 --seconds 2') do set "J_AVX8=%%a"
echo       CCD1 C8: !J_AVX8!

echo [6/6] Running 2-second all-core 32T Zen 5 AVX-512 benchmark...
for /f "delims=" %%a in ('"%~dp0zen5_stress.exe" --mode bench --core -1 --smt --seconds 2') do set "J_BENCH=%%a"
echo       All-Core: !J_BENCH!

if not defined J_INFO set "J_INFO=null"
if not defined J_VERIFY set "J_VERIFY=null"
if not defined J_TELE set "J_TELE=null"
if not defined J_SELF set "J_SELF=null"
if not defined J_AVX0 set "J_AVX0=null"
if not defined J_AVX8 set "J_AVX8=null"
if not defined J_BENCH set "J_BENCH=null"

set "OUT=%~dp0zen5_alpha_test_report.json"
(
echo {
echo   "alpha_version": "0.2.0",
echo   "info": !J_INFO!,
echo   "verify_write": !J_VERIFY!,
echo   "telemetry": !J_TELE!,
echo   "stress_selftest": !J_SELF!,
echo   "stress_avx512_c0": !J_AVX0!,
echo   "stress_avx512_c8": !J_AVX8!,
echo   "stress_bench_all": !J_BENCH!
echo }
) > "%OUT%"

echo.
echo =================================================================
echo  DONE! Your original CO and PPT/TDC/EDC limits were restored.
echo  Report saved to:
echo    %OUT%
echo  Please drop zen5_alpha_test_report.json into our GitLab thread!
echo =================================================================
explorer /select,"%OUT%"
pause
