@echo off
chcp 65001 >nul
setlocal

where python >nul 2>nul
if not errorlevel 1 goto run
where py >nul 2>nul
if not errorlevel 1 goto run_py

echo.
echo [ERROR] Python was not found.
echo Please install Python 3.9+ and enable "Add Python to PATH".
echo Alternatively, use dist\veryLogicCheck.exe (GUI only).
echo.
pause
exit /b 1

:run
if "%~1"=="" (
    python "%~dp0verylogiccheck.py" "%CD%"
) else (
    python "%~dp0verylogiccheck.py" %*
)
goto finish

:run_py
if "%~1"=="" (
    py -3 "%~dp0verylogiccheck.py" "%CD%"
) else (
    py -3 "%~dp0verylogiccheck.py" %*
)

:finish
echo.
pause
