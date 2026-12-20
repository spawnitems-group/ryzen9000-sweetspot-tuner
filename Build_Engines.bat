@echo off
rem Rebuilds zen5_smu_bridge.exe and zen5_stress.exe.
rem Prefers MSVC (cl.exe /O2 /MT, matching the sibling 5800X3D & RDNA 4 tuners) for clean standard
rem Windows PE binaries with drastically fewer antivirus false positives than static MinGW-w64 builds.
rem Falls back to MinGW-w64 g++ if Visual Studio Build Tools are not installed.
setlocal
cd /d "%~dp0"

set "VSDIR="
where cl.exe >nul 2>&1
if not errorlevel 1 goto build_msvc

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if exist "%VSWHERE%" for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSDIR=%%i"
if not defined VSDIR for %%d in ("%ProgramFiles(x86)%\Microsoft Visual Studio\18\BuildTools" "%ProgramFiles%\Microsoft Visual Studio\18\Community" "%ProgramFiles(x86)%\Microsoft Visual Studio\2022\BuildTools" "%ProgramFiles%\Microsoft Visual Studio\2022\Community") do if not defined VSDIR if exist "%%~d\VC\Auxiliary\Build\vcvars64.bat" set "VSDIR=%%~d"
if defined VSDIR (
    call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul
    goto build_msvc
)

where g++ >nul 2>&1
if not errorlevel 1 goto build_gcc
echo ERROR: Neither MSVC (cl.exe) nor MinGW-w64 (g++) found.
exit /b 1

:build_msvc
echo === Building C++ engines with MSVC (cl.exe /O2 /MT) ===
set "RES_B="
set "RES_S="
where rc.exe >nul 2>&1
if not errorlevel 1 (
    rc.exe /nologo /fo zen5_smu_bridge.res zen5_smu_bridge.rc || exit /b 1
    rc.exe /nologo /fo zen5_stress.res zen5_stress.rc || exit /b 1
    set "RES_B=zen5_smu_bridge.res"
    set "RES_S=zen5_stress.res"
)
echo [1/3] zen5_smu_bridge.exe (MSVC /O2 /MT + icon + manifest) ...
cl.exe /nologo /EHsc /O2 /MT /W3 /std:c++17 zen5_smu_bridge.cpp %RES_B% advapi32.lib wevtapi.lib /Fe:zen5_smu_bridge.exe /link /MANIFEST:EMBED /MANIFESTINPUT:zen5_engines.manifest
if errorlevel 1 exit /b 1

echo [2/3] zen5_stress.exe (MSVC /O2 /MT runtime-dispatched SSE2/AVX2/AVX-512F/VNNI) ...
cl.exe /nologo /EHsc /O2 /MT /W3 /std:c++17 zen5_stress.cpp %RES_S% /Fe:zen5_stress.exe /link /MANIFEST:EMBED /MANIFESTINPUT:zen5_engines.manifest
if errorlevel 1 exit /b 1

del /q zen5_smu_bridge.obj zen5_stress.obj zen5_smu_bridge.res zen5_stress.res 2>nul

echo [3/3] Kernel fault-injection ^& PM-table self-tests (MSVC) ...
cl.exe /nologo /EHsc /O2 /MT /std:c++17 /DZEN5_STRESS_NO_MAIN /DZEN5_FAULT_TEST tests\kernel_check.cpp /Fe:tests\kernel_check.exe
if errorlevel 1 exit /b 1
tests\kernel_check.exe
if errorlevel 1 (
    echo KERNEL CHECK FAILED - do not ship this build.
    exit /b 1
)
del /q tests\kernel_check.exe kernel_check.obj 2>nul

cl.exe /nologo /EHsc /O2 /MT /std:c++17 tests\pm_compat_check.cpp /Fe:tests\pm_compat_check.exe
if errorlevel 1 exit /b 1
tests\pm_compat_check.exe
if errorlevel 1 (
    echo PM-TABLE COMPATIBILITY CHECK FAILED - do not ship this build.
    exit /b 1
)
del /q tests\pm_compat_check.exe pm_compat_check.obj 2>nul
echo Built zen5_smu_bridge.exe and zen5_stress.exe successfully (MSVC).
exit /b 0

:build_gcc
echo === Building C++ engines with MinGW-w64 g++ (fallback) ===
set "FLAGS=-O2 -Wall -Wextra -std=c++17 -static -Wa,-muse-unaligned-vector-move"
set "RES_B="
set "RES_S="
where windres >nul 2>&1
if errorlevel 1 (
    echo WARNING: windres not found - engines are built WITHOUT version info/icon.
) else (
    windres zen5_smu_bridge.rc -O coff -o zen5_smu_bridge.res.o || exit /b 1
    windres zen5_stress.rc -O coff -o zen5_stress.res.o || exit /b 1
    set "RES_B=zen5_smu_bridge.res.o"
    set "RES_S=zen5_stress.res.o"
)

echo [1/3] zen5_smu_bridge.exe (not stripped) ...
g++ %FLAGS% zen5_smu_bridge.cpp %RES_B% -o zen5_smu_bridge.exe -lwevtapi
if errorlevel 1 exit /b 1

echo [2/3] zen5_stress.exe (not stripped, runtime-dispatched SSE2/AVX2/AVX-512F/VNNI) ...
g++ %FLAGS% zen5_stress.cpp %RES_S% -o zen5_stress.exe
if errorlevel 1 exit /b 1
del /q zen5_smu_bridge.res.o zen5_stress.res.o 2>nul

echo [3/3] Kernel fault-injection ^& PM-table self-tests (MinGW) ...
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
echo Built zen5_smu_bridge.exe and zen5_stress.exe successfully (MinGW).
exit /b 0
