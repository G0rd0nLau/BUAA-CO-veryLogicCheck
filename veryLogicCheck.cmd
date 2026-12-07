@echo off
chcp 65001 >nul
setlocal

where python >nul 2>nul
if not errorlevel 1 goto run_python
where py >nul 2>nul
if not errorlevel 1 goto run_py

echo.
echo [ERROR] Python was not found.
echo Please install Python 3.9+ and enable "Add Python to PATH".
echo Alternatively, run dist\veryLogicCheck.exe (no Python required).
echo.
pause
exit /b 1

:run_python
python "%~dp0verylogiccheck.py" --gui %*
set "CODE=%ERRORLEVEL%"
goto finish

:run_py
py -3 "%~dp0verylogiccheck.py" --gui %*
set "CODE=%ERRORLEVEL%"

:finish
if not "%CODE%"=="0" pause
exit /b %CODE%
