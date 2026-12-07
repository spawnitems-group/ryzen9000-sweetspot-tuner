@echo off
rem Compiles zen5_probe.exe (100% read-only Zen 5 hardware probe) via MinGW-w64 g++ or MSVC.
setlocal
cd /d "%~dp0"

where g++ >nul 2>&1
if not errorlevel 1 goto build_gcc

set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
set "VSDIR="
if exist "%VSWHERE%" for /f "usebackq tokens=*" %%i in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSDIR=%%i"
if defined VSDIR (
    call "%VSDIR%\VC\Auxiliary\Build\vcvars64.bat" >nul
    cl.exe /nologo /EHsc /O2 /MT /std:c++17 zen5_probe.cpp advapi32.lib /Fe:zen5_probe.exe
    goto done
)
echo ERROR: No C++17 compiler (g++ or MSVC) found.
exit /b 1

:build_gcc
g++ -O2 -s -Wall -Wextra -std=c++17 -static zen5_probe.cpp -ladvapi32 -o zen5_probe.exe
if errorlevel 1 (
    echo BUILD FAILED.
    exit /b 1
)

:done
echo Built zen5_probe.exe successfully.
