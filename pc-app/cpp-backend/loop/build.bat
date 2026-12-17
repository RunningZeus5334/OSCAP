@echo off
setlocal
cd /d "%~dp0"

echo Compiling standalone oscap_core.dll ...
g++ -O3 -std=c++20 -shared -static -I.. -o oscap_core.dll ^
    ..\oscap_core.cpp ..\platform\win\dxgi_downscaler.cpp ..\platform\win\serial_port.cpp ^
    -ld3d11 -ldxgi -ld3dcompiler -lwinmm -lpsapi

if %errorlevel% neq 0 (
    echo [FAILED] Could not build oscap_core.dll
    exit /b %errorlevel%
)

copy /Y oscap_core.dll ..\..\oscap_core.dll >nul

echo Compiling oscap_daemon.exe (System Tray Background Service) ...
g++ -O3 -std=c++20 -mwindows -static -I.. -o oscap_daemon.exe ^
    ..\oscap_daemon.cpp oscap_core.dll -lshell32 -ladvapi32

if %errorlevel% neq 0 (
    echo [FAILED] Could not build oscap_daemon.exe
    exit /b %errorlevel%
)

copy /Y oscap_daemon.exe ..\..\oscap_daemon.exe >nul

echo Compiling oscap_cli.exe ...
g++ -O3 -std=c++20 -static -I.. -o oscap_cli.exe ^
    main_cli.cpp oscap_core.dll

if %errorlevel% neq 0 (
    echo [FAILED] Could not build oscap_cli.exe
    exit /b %errorlevel%
)

echo [SUCCESS] Built oscap_core.dll, oscap_daemon.exe and oscap_cli.exe!
