@echo off
rem Rebuilds zen5_smu_bridge.exe and zen5_stress.exe with MinGW-w64 g++ (GCC 12+).
rem The release ZIP already ships prebuilt engines - this is only needed after changing the C++ sources.
rem   -lwevtapi                      : native WHEA event-log reader (EvtQuery/EvtNext/EvtRender)
rem   -Wa,-muse-unaligned-vector-move: guards against the MinGW Win64 stack-alignment bug for AVX/AVX-512 spills
setlocal
cd /d "%~dp0"

where g++ >nul 2>&1
if errorlevel 1 (
    echo ERROR: MinGW-w64 g++ not found in PATH ^(e.g. winget install BrechtSanders.WinLibs.POSIX.UCRT^).
    exit /b 1
)
set "FLAGS=-O2 -s -Wall -Wextra -std=c++17 -static -Wa,-muse-unaligned-vector-move"

echo [1/3] zen5_smu_bridge.exe ...
g++ %FLAGS% zen5_smu_bridge.cpp -o zen5_smu_bridge.exe -lwevtapi
if errorlevel 1 exit /b 1

echo [2/3] zen5_stress.exe ^(runtime-dispatched SSE2 / AVX2 / AVX-512F / VNNI^) ...
g++ %FLAGS% zen5_stress.cpp -o zen5_stress.exe
if errorlevel 1 exit /b 1

echo [3/3] Kernel fault-injection self-test ...
g++ -O2 -std=c++17 -DZEN5_STRESS_NO_MAIN -DZEN5_FAULT_TEST tests\kernel_check.cpp -o tests\kernel_check.exe
if errorlevel 1 exit /b 1
tests\kernel_check.exe
if errorlevel 1 (
    echo KERNEL CHECK FAILED - do not ship this build.
    exit /b 1
)
del /q tests\kernel_check.exe 2>nul
echo Built zen5_smu_bridge.exe and zen5_stress.exe successfully.
