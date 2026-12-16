@echo off
setlocal
set "RUNTIME=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%RUNTIME%" goto bundled
where py.exe >nul 2>nul
if not errorlevel 1 goto launcher
python -X utf8 "%~dpn0.py" %*
exit /b %errorlevel%
:launcher
py -3 -X utf8 "%~dpn0.py" %*
exit /b %errorlevel%
:bundled
"%RUNTIME%" -X utf8 "%~dpn0.py" %*
exit /b %errorlevel%
