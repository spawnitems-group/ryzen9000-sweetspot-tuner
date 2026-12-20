@echo off
rem Ryzen 9000 Sweet-Spot Tuner - Step A quick check (changes NOTHING on the system).
rem Writes everything into quick_check_report.txt for the GitLab thread.
cd /d "%~dp0"
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
set "OUT=quick_check_report.txt"
echo Ryzen 9000 Sweet-Spot Tuner - Quick Check (Step A) > "%OUT%"
echo Date: %DATE% %TIME% >> "%OUT%"
echo. >> "%OUT%"

echo [1/6] Engine version ...
echo === zen5_stress --version === >> "%OUT%"
zen5_stress.exe --version >> "%OUT%" 2>&1

echo [2/6] Self-test ...
echo === zen5_stress --selftest === >> "%OUT%"
zen5_stress.exe --selftest >> "%OUT%" 2>&1

echo [3/6] AVX-512 on CCD0 core 0 (10 s) ...
echo === avx512_fma core 0 === >> "%OUT%"
zen5_stress.exe --mode avx512_fma --core 0 --seconds 10 >> "%OUT%" 2>&1

echo [4/6] AVX-512 on CCD1 core 8 (10 s) ...
echo === avx512_fma core 8 === >> "%OUT%"
zen5_stress.exe --mode avx512_fma --core 8 --seconds 10 >> "%OUT%" 2>&1

echo [5/6] SHA-3 Keccak (AVX-512) on CCD0 core 0 (5 s) ...
echo === sha3_keccak core 0 === >> "%OUT%"
zen5_stress.exe --mode sha3_keccak --core 0 --seconds 5 >> "%OUT%" 2>&1

echo [6/6] Bridge info (read-only) ...
echo === zen5_smu_bridge --info === >> "%OUT%"
zen5_smu_bridge.exe --info >> "%OUT%" 2>&1

echo. >> "%OUT%"
set "FAIL=0"
findstr /c:"\"ok\":false" "%OUT%" >nul && set "FAIL=1"
findstr /c:"\"is_supported\":false" "%OUT%" >nul && set "FAIL=1"
if "%FAIL%"=="1" (
    echo RESULT: at least one check FAILED - please post this file before tuning >> "%OUT%"
    echo.
    echo At least one check FAILED - please post quick_check_report.txt before tuning.
) else (
    findstr /c:"\"pawnio_ready\":false" "%OUT%" >nul
    if errorlevel 1 (
        echo RESULT: all checks ok >> "%OUT%"
        echo.
        echo All checks OK. Continue with the 10-min stability check in the app.
    ) else (
        echo RESULT: hardware ^& stress engine OK, but PawnIO / RyzenSMU.bin is not set up yet >> "%OUT%"
        echo.
        echo Hardware ^& stress engine OK, but PawnIO / RyzenSMU.bin is not installed yet.
        echo Open the app -^> Stress Pack ^& PawnIO -^> Set up, then re-run Quick_Check.bat.
    )
)
echo Report: %CD%\%OUT%
pause
