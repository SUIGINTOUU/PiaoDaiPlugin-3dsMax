@echo off
chcp 65001 >nul
setlocal EnableDelayedExpansion
set "ROOT=%~dp0"
set "SRC=%ROOT%piaodai_max\native\piaodai_core.cpp"
set "OUT=%ROOT%piaodai_max\native\piaodai_core.dll"
set "TMP_OBJ=%TEMP%\piaodai_core_v261.obj"
set "TMP_LIB=%TEMP%\piaodai_core_v261.lib"
set "TMP_EXP=%TEMP%\piaodai_core_v261.exp"
set "GPP="
set "USE_AVX2=0"

for %%A in (%*) do (
    if /i "%%~A"=="--avx2" set "USE_AVX2=1"
)

echo ============================================================
echo   PiaoDaiPlugin v2.6.2 - Build Native C++17 Core DLL (x64)
echo ============================================================
echo SRC: %SRC%
echo OUT: %OUT%
if "%USE_AVX2%"=="1" (
    echo ISA: x64 AVX2 + FMA ^(optional --avx2^)
) else (
    echo ISA: x64 Universal SSE2 ^(default, zero illegal-instruction crashes^)
)
echo.

if not exist "%SRC%" goto :err_nosrc

:: 1. Prefer 64-bit MinGW-w64 g++.exe if found in PATH or common install folders
where g++.exe >nul 2>&1
if not errorlevel 1 (
    for /f "delims=" %%T in ('g++.exe -dumpmachine 2^>nul') do (
        echo %%T | findstr /i "x86_64" >nul && set "GPP=g++.exe"
    )
)
if defined GPP goto :build_mingw

for %%D in (
    "C:\mingw64\bin"
    "C:\msys64\ucrt64\bin"
    "C:\msys64\mingw64\bin"
    "C:\WinLibs\mingw64\bin"
    "D:\mingw64\bin"
    "D:\msys64\ucrt64\bin"
    "D:\msys64\mingw64\bin"
    "C:\TDM-GCC-64\bin"
) do (
    if not defined GPP if exist "%%~D\g++.exe" (
        for /f "delims=" %%T in ('"%%~D\g++.exe" -dumpmachine 2^>nul') do (
            echo %%T | findstr /i "x86_64" >nul && set "GPP=%%~D\g++.exe"
        )
    )
)
if defined GPP goto :build_mingw

:: 2. Try 64-bit MSVC cl.exe already in current PATH
where cl.exe >nul 2>&1
if not errorlevel 1 (
    cl.exe 2>&1 | findstr /i "x64 AMD64" >nul
    if not errorlevel 1 goto :build_msvc
    echo [Info] cl.exe in PATH is not targeting x64; searching Visual Studio vcvars64.bat...
)

:: 3. Try locating Visual Studio Build Tools via vswhere.exe
set "VSWHERE=%ProgramFiles(x86)%\Microsoft Visual Studio\Installer\vswhere.exe"
if not exist "%VSWHERE%" goto :err_nocompiler
set "VSINSTALL="
for /f "usebackq tokens=*" %%I in (`"%VSWHERE%" -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath`) do set "VSINSTALL=%%I"
if "%VSINSTALL%"=="" goto :err_nocompiler
if not exist "%VSINSTALL%\VC\Auxiliary\Build\vcvars64.bat" goto :err_nocompiler
echo Initializing MSVC x64 environment from: %VSINSTALL%
call "%VSINSTALL%\VC\Auxiliary\Build\vcvars64.bat" >nul
where cl.exe >nul 2>&1
if not errorlevel 1 (
    cl.exe 2>&1 | findstr /i "x64 AMD64" >nul
    if not errorlevel 1 goto :build_msvc
)
goto :err_nocompiler

:build_mingw
echo [Compiler] MinGW-w64 (x86_64): %GPP%
if "%USE_AVX2%"=="1" (
    echo [Build] Compiling with -O3 -mavx2 -mfma + static runtime...
    "%GPP%" -std=c++17 -O3 -mavx2 -mfma -shared -static -static-libgcc -static-libstdc++ -Wl,--kill-at "%SRC%" -o "%OUT%"
) else (
    echo [Build] Compiling with -O3 -msse2 + static runtime...
    "%GPP%" -std=c++17 -O3 -msse2 -shared -static -static-libgcc -static-libstdc++ -Wl,--kill-at "%SRC%" -o "%OUT%"
)
if not errorlevel 1 goto :verify_out
goto :err_compile

:build_msvc
echo [Compiler] MSVC cl.exe (x64)
if "%USE_AVX2%"=="1" (
    echo [Build] Compiling with /MT /O2 /arch:AVX2 /std:c++17...
    cl.exe /nologo /LD /MT /O2 /EHsc /std:c++17 /arch:AVX2 /Fo:"%TMP_OBJ%" "%SRC%" /link /OUT:"%OUT%" /IMPLIB:"%TMP_LIB%"
) else (
    echo [Build] Compiling with /MT /O2 /std:c++17 ^(Universal x64 SSE2^)...
    cl.exe /nologo /LD /MT /O2 /EHsc /std:c++17 /Fo:"%TMP_OBJ%" "%SRC%" /link /OUT:"%OUT%" /IMPLIB:"%TMP_LIB%"
)
if not errorlevel 1 goto :msvc_cleanup_ok
del /q "%TMP_OBJ%" "%TMP_LIB%" "%TMP_EXP%" >nul 2>&1
goto :err_compile

:msvc_cleanup_ok
del /q "%TMP_OBJ%" "%TMP_LIB%" "%TMP_EXP%" >nul 2>&1
goto :verify_out

:verify_out
if not exist "%OUT%" goto :err_compile
echo.
echo [SUCCESS] Built standalone x64 DLL (pd_core_version=262):
echo   %OUT%
for %%F in ("%OUT%") do echo   Size: %%~zF bytes
echo.
echo Next step: Re-drag the .ms installer into 3ds Max viewport to update,
echo or copy piaodai_core.dll into your installed piaodai_max\native\ folder.
echo.
pause
endlocal
exit /b 0

:err_nosrc
echo [ERROR] Source file not found: %SRC%
echo Please extract the full zip archive before running this script.
echo.
pause
endlocal
exit /b 1

:err_nocompiler
echo [ERROR] Neither 64-bit MinGW-w64 g++.exe nor 64-bit MSVC cl.exe was found.
echo Please add 64-bit MinGW-w64 bin folder to PATH, or install Visual Studio C++ x64 Build Tools.
echo.
pause
endlocal
exit /b 1

:err_compile
echo.
echo [ERROR] Compilation failed. See compiler messages above.
echo.
pause
endlocal
exit /b 1
