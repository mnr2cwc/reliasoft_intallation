@echo off
setlocal
cd /d "%~dp0"
py -3.12 -c "import sys" >nul 2>&1
if errorlevel 1 (
    python -I launcher.py --tests
) else (
    py -3.12 -I launcher.py --tests
)
set "result=%errorlevel%"
echo.
if not "%result%"=="0" echo Tests or setup failed. See the output above.
pause
exit /b %result%
