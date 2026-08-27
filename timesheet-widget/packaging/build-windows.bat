@echo off
REM Build the Windows app and its installer.
REM
REM Needs: Python 3.9+ on PATH, and (for the Setup.exe) Inno Setup 6 -
REM   https://jrsoftware.org/isinfo.php
REM
REM Run from anywhere:  packaging\build-windows.bat
REM Output:             dist\TimesheetWidget-Setup-<version>.exe

setlocal
cd /d "%~dp0.."

echo === Installing build dependencies ===
python -m pip install --upgrade pyinstaller pywin32 pillow || goto :error

echo === Drawing the icon ===
python packaging\make_icon.py || goto :error

echo === Building the app (PyInstaller) ===
python -m PyInstaller --noconfirm --clean packaging\timesheet_widget.spec || goto :error

for /f "delims=" %%v in ('python -c "from timesheet_widget import __version__; print(__version__)"') do set APPVERSION=%%v
echo === App version %APPVERSION% ===

set ISCC="%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% set ISCC="%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist %ISCC% (
    echo.
    echo PyInstaller build finished: "dist\Timesheet Widget\Timesheet Widget.exe"
    echo Inno Setup was not found, so no Setup.exe was made.
    echo Install it from https://jrsoftware.org/isinfo.php and re-run this script.
    goto :end
)

echo === Building the installer (Inno Setup) ===
%ISCC% /DMyAppVersion=%APPVERSION% packaging\windows\installer.iss || goto :error

echo.
echo Done: dist\TimesheetWidget-Setup-%APPVERSION%.exe
goto :end

:error
echo.
echo Build failed - see the messages above.
exit /b 1

:end
endlocal
