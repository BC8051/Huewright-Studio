@echo off
rem ToneRelay Lens Blur GPU acceptance (2.4.1 round). Keep beside the extracted ToneRelay.exe.
setlocal DisableDelayedExpansion
set "ROOT=%~dp0"
set "RUNTIME=%ROOT%runtime\python\python.exe"
set "KIT=%ROOT%resources\scripts\lens_gpu_acceptance.py"
if not exist "%RUNTIME%" goto missing
if not exist "%KIT%" goto missing
set "PYTHONHOME="
set "PYTHONPATH="
set "QT_PLUGIN_PATH="
"%RUNTIME%" -B -s -X utf8 "%KIT%" --raw-dir "%ROOT%validation-raw" --out "%ROOT%." %*
set "RESULT=%ERRORLEVEL%"
echo.
echo Send back the results-lensgpu-*.zip file in %ROOT%
pause
exit /b %RESULT%
:missing
echo Keep this script beside the extracted ToneRelay.exe.
exit /b 1
