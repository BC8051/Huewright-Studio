@echo off
setlocal DisableDelayedExpansion
set "TR_PATCH_DIR=%~dp0"
set "TR_SOURCE=%~1"
if not exist "%~dp0install.py" goto missing
if not exist "%~dp0ToneRelay_payload.zip" goto missing
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoLogo -NoProfile -STA -Command "$ErrorActionPreference='Stop'; try { if (Get-Process -Name ToneRelay -ErrorAction SilentlyContinue) { throw 'Close ToneRelay first.' }; $root=$env:TR_SOURCE; if (-not $root) { Add-Type -AssemblyName System.Windows.Forms; $dlg=New-Object System.Windows.Forms.FolderBrowserDialog; $dlg.Description='Choose the extracted ToneRelay folder containing ToneRelay.exe'; if ($dlg.ShowDialog() -ne [System.Windows.Forms.DialogResult]::OK) { exit 2 }; $root=$dlg.SelectedPath }; if (-not (Test-Path -LiteralPath (Join-Path $root 'ToneRelay.exe') -PathType Leaf)) { $root=Join-Path $root 'ToneRelay' }; $py=Join-Path $root 'runtime\python\python.exe'; if (-not (Test-Path -LiteralPath $py -PathType Leaf)) { throw 'Select the extracted Windows ToneRelay folder, not the ZIP.' }; if ((Get-FileHash -LiteralPath $py -Algorithm SHA256).Hash -ne '0714129961f2b79817291a6b23a625d0083395289c3b0f16616c6e6df66603da') { throw 'Unsupported Python runtime; use the original Windows 1.8.1 or 2.0 package.' }; $dll=Join-Path $root 'runtime\python\python312.dll'; if ((Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash -ne 'e966b4c9894c43ecac3120408caa791cd39a8cbf24561af8a85c4237e58d4e0c') { throw 'Unsupported Python DLL.' }; & $py -I -B (Join-Path $env:TR_PATCH_DIR 'install.py') $root; exit $LASTEXITCODE } catch { Write-Host ('UPDATE FAILED: '+$_.Exception.Message); exit 1 }"
set "TR_EXIT=%ERRORLEVEL%"
if "%TR_EXIT%"=="0" goto success
if "%TR_EXIT%"=="2" goto cancelled
echo Update failed. The old version was preserved. Read the error above.
pause
exit /b %TR_EXIT%
:missing
echo Extract the entire update ZIP first.
pause
exit /b 1
:cancelled
echo Cancelled.
pause
exit /b 2
:success
echo Update complete. Open ToneRelay.exe in the new folder.
pause
exit /b 0
