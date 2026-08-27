@echo off
REM Start the Timesheet Widget on Windows.
setlocal
cd /d "%~dp0"
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw -m timesheet_widget
) else (
    python -m timesheet_widget
)
endlocal
