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
set "FLAGS=-O2 -Wall -Wextra -std=c++17 -static -Wa,-muse-unaligned-vector-move"

rem Version info + manifest resources (publisher, purpose, source link). Unsigned, resource-less static
rem MinGW binaries trigger antivirus heuristics (v1.1.1 bridge: Kaspersky VHO:Trojan.Win32.Khalesi.gen).
set "RES_B="
set "RES_S="
where windres >nul 2>&1
if errorlevel 1 (
    echo WARNING: windres not found - engines are built WITHOUT version info/manifest ^(higher AV false-positive risk^).
) else (
    windres zen5_smu_bridge.rc -O coff -o zen5_smu_bridge.res.o || exit /b 1
    windres zen5_stress.rc -O coff -o zen5_stress.res.o || exit /b 1
    set "RES_B=zen5_smu_bridge.res.o"
    set "RES_S=zen5_stress.res.o"
)

echo [1/3] zen5_smu_bridge.exe ^(not stripped^) ...
g++ %FLAGS% zen5_smu_bridge.cpp %RES_B% -o zen5_smu_bridge.exe -lwevtapi
if errorlevel 1 exit /b 1

echo [2/3] zen5_stress.exe ^(runtime-dispatched SSE2 / AVX2 / AVX-512F / VNNI^) ...
g++ %FLAGS% -s zen5_stress.cpp %RES_S% -o zen5_stress.exe
if errorlevel 1 exit /b 1
del /q zen5_smu_bridge.res.o zen5_stress.res.o 2>nul

echo [3/3] Kernel fault-injection self-test ...
g++ -O2 -std=c++17 -DZEN5_STRESS_NO_MAIN -DZEN5_FAULT_TEST tests\kernel_check.cpp -o tests\kernel_check.exe
if errorlevel 1 exit /b 1
tests\kernel_check.exe
if errorlevel 1 (
    echo KERNEL CHECK FAILED - do not ship this build.
    exit /b 1
)
del /q tests\kernel_check.exe 2>nul
g++ -O2 -std=c++17 tests\pm_compat_check.cpp -o tests\pm_compat_check.exe
if errorlevel 1 exit /b 1
tests\pm_compat_check.exe
if errorlevel 1 (
    echo PM-TABLE COMPATIBILITY CHECK FAILED - do not ship this build.
    exit /b 1
)
del /q tests\pm_compat_check.exe 2>nul
echo Built zen5_smu_bridge.exe and zen5_stress.exe successfully.
