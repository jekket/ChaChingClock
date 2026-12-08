@echo off
setlocal
cd /d "%~dp0"
title Build ChaChing Clock

echo.
echo  Building ChaChing Clock as a single .exe
echo  The first time this downloads PyInstaller and takes a minute or two.
echo.

set PY=python
%PY% --version >nul 2>nul
if errorlevel 1 set PY=py -3
%PY% --version >nul 2>nul
if errorlevel 1 (
    echo  Python was not found.
    echo  Install it from https://www.python.org/downloads/ and tick
    echo  "Add python.exe to PATH" in the installer, then run this file again.
    echo.
    pause
    exit /b 1
)

%PY% -m pip install --upgrade pyinstaller
if errorlevel 1 (
    echo.
    echo  Could not install PyInstaller. Check your internet connection and try again.
    pause
    exit /b 1
)

rem Fonts next to this file are packed into the exe.
set EXTRA=
if exist "*.otf" set EXTRA=%EXTRA% --add-data "%~dp0*.otf;."
if exist "*.ttf" set EXTRA=%EXTRA% --add-data "%~dp0*.ttf;."

rem The coin icon is drawn by the app itself, so the exe always gets the same coin as the window.
%PY% chaching_clock.py --make-icon
set ICON=
if exist "chaching_clock.ico" set ICON=--icon "%~dp0chaching_clock.ico"

rem Build in a folder that OneDrive and antivirus leave alone. Inside a synced folder they lock
rem the freshly made files and the build stops with "Access is denied".
set WORK=%LOCALAPPDATA%\ChaChingClockBuild
rmdir /s /q "%WORK%" >nul 2>nul

%PY% -m PyInstaller --noconfirm --onefile --windowed --name ChaChingClock --workpath "%WORK%\build" --distpath "%WORK%\dist" --specpath "%WORK%" %ICON% %EXTRA% "%~dp0chaching_clock.py"
if errorlevel 1 (
    echo.
    echo  The build failed. The messages above say why.
    pause
    exit /b 1
)

copy /y "%WORK%\dist\ChaChingClock.exe" "%~dp0ChaChingClock.exe" >nul
if errorlevel 1 goto copyfailed

echo.
echo  Done. ChaChingClock.exe is now next to this file.
echo  Its data, chaching_clock.json, is saved next to the exe wherever you put it.
echo.
echo  You can delete the old build and dist folders and ChaChingClock.spec here.
echo  They are left over from earlier tries and are not needed any more.
echo.
pause
exit /b 0

:copyfailed
echo.
echo  The exe was built but could not be copied next to this file.
echo  Opening the folder that holds it, copy ChaChingClock.exe from there.
explorer "%WORK%\dist"
pause
exit /b 1
