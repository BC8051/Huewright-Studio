@echo off
setlocal DisableDelayedExpansion
set "ROOT=%~dp0"
set "RUNTIME=%ROOT%runtime\python\python.exe"
set "VALIDATOR=%ROOT%resources\scripts\validate_hardware.py"
if not exist "%RUNTIME%" goto missing
if not exist "%VALIDATOR%" goto missing
set "PYTHONHOME="
set "PYTHONPATH="
set "QT_PLUGIN_PATH="
"%RUNTIME%" -B -s -X utf8 "%VALIDATOR%" --reveal-report --raw-dir "%ROOT%validation-raw" %*
set "RESULT=%ERRORLEVEL%"
echo.
echo Reports are in %USERPROFILE%\Huewright-Validation unless overridden.
exit /b %RESULT%
:missing
echo Keep this script beside the extracted Huewright.exe.
exit /b 1
