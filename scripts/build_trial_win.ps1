# Build the Windows x64 package on this PC. The counterpart of build_trial_mac.sh: the same steps, in the same
# order, as the packaging job of .github/workflows/release-28.yml.
#
#   powershell -ExecutionPolicy Bypass -File scripts\build_trial_win.ps1
#
# Run it from a Git clone in a folder of your own, in an ordinary PowerShell window (not as administrator).
# Result: dist\Huewright_<version>_Windows_x64.zip. Not done here: the workflow's readback checks
# (scripts/verify_beta_24.py), so this is a trial build, not a verified one.
# Everything is written inside the clone (.build-venv, seeds, weights, dist). Nothing is installed.
# Written for Windows PowerShell 5.1; ASCII only, because 5.1 reads a file without a BOM in the system's code page.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'        # (5.1 downloads many times slower with the progress bar)

function Say($text) { Write-Host "`n== $text" }
function Stop-Build($text) { Write-Host "`nSTOPPED: $text" -ForegroundColor Red; exit 1 }
function Invoke-Step($name, [string[]]$arguments) {
    # Tools write progress to stderr; only the exit code says whether a step failed.
    $ErrorActionPreference = 'Continue'
    & $name @arguments
    if ($LASTEXITCODE -ne 0) { Stop-Build "$name $($arguments -join ' ') ended with code $LASTEXITCODE. The lines above say why." }
}

$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$target = 'Windows_x64'

# --- this PC and this folder ---------------------------------------------------------------------------
if ($env:OS -ne 'Windows_NT') { Stop-Build 'This script builds the Windows package and must run on Windows.' }
if ($env:SystemRoot -and $root.StartsWith($env:SystemRoot, [StringComparison]::OrdinalIgnoreCase)) {
    Stop-Build "This clone is in a folder of Windows ($root). Clone it again in your own folder: cd `$HOME"
}
$missing = @()
foreach ($tool in 'git', 'cmake', 'gcc', 'windres') { if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { $missing += $tool } }
if ($missing) {
    Stop-Build ("Missing: " + ($missing -join ', ') + ". git: winget install Git.Git / cmake: winget install Kitware.CMake / " +
                "gcc and windres: winget install BrechtSanders.WinLibs.POSIX.UCRT. Then open a new PowerShell window.")
}
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio\Installer\vswhere.exe'
if (-not (Test-Path -LiteralPath $vswhere)) {
    Stop-Build 'Missing: Visual Studio Build Tools 2022 with "Desktop development with C++" (needed for the RAW engine).'
}

$python = $env:PYTHON
if (-not $python) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $ErrorActionPreference = 'Continue'
        $python = & py -3.12 -c 'import sys; print(sys.executable)' 2>$null
        $ErrorActionPreference = 'Stop'
    }
    if (-not $python -and (Get-Command python -ErrorAction SilentlyContinue)) { $python = 'python' }
}
if (-not $python) { Stop-Build 'Python 3.12 was not found: winget install Python.Python.3.12' }
$kind = & $python -c 'import sys, platform; print(*sys.version_info[:2], platform.machine())'
if ($kind -ne '3 12 AMD64') { Stop-Build "Python 3.12 (64 bit) is needed; $python is: $kind" }

# --- the source to build -------------------------------------------------------------------------------
& git diff --quiet --no-ext-diff HEAD --
if ($LASTEXITCODE -ne 0) { Stop-Build 'There are local changes to tracked files; the package records one exact commit (git status).' }
$commit = & git rev-parse HEAD
$branch = & git rev-parse --abbrev-ref HEAD
if ($commit -notmatch '^[0-9a-f]{40}$') { Stop-Build 'This folder is not a Git clone.' }
$free = [math]::Floor((Get-PSDrive -Name $root.Substring(0, 1)).Free / 1GB)
if ($free -lt 20) { Stop-Build "Only $free GB free on this drive; the build needs about 20 GB while it runs." }

Say "Building $target from $branch @ $($commit.Substring(0, 7)) with $python"
$started = Get-Date
New-Item -ItemType Directory -Force -Path dist, seeds | Out-Null

Say 'Python environment for the build (.build-venv)'
$py = Join-Path $root '.build-venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) { Invoke-Step $python @('-m', 'venv', '.build-venv') }
Invoke-Step $py @('-m', 'pip', 'install', '--disable-pip-version-check', '--quiet', 'numpy==2.3.5', 'opencv-python-headless==4.13.0.92')
$env:TR_TARGET = $target
$env:TONERELAY_OFFLINE = '1'
$env:PYTHONUTF8 = '1'

Say 'Native RAW CPU runtime (scripts/build_native_f.py; the longest step)'
# build_native_f.py only writes to a new folder; the one an earlier build left in this clone is made again.
$native = Join-Path $root "seeds\native_f\$target"
if (Test-Path -LiteralPath $native) { Remove-Item -Recurse -Force -LiteralPath $native }
Invoke-Step $py @('scripts/build_native_f.py', $target, 'seeds')

Say 'Pinned 1.8.1 runtime seeds (GitHub release v1.8.1; their SHA-256 is checked by the package builder)'
foreach ($name in "ToneRelay_1.8.1_$target.zip", 'ToneRelay_1.8.1_Mac_AppleSilicon.zip') {
    $seed = Join-Path $root "seeds\$name"
    if (-not (Test-Path -LiteralPath $seed)) {
        $url = "https://github.com/BC8051/Huewright-Studio/releases/download/v1.8.1/$name"
        Write-Host "Downloading $name (about 450 MB)"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile "$seed.partial"
        Move-Item -Force -LiteralPath "$seed.partial" -Destination $seed
    }
}

Say 'Pinned, licensed models (scripts/stage_models.py)'
Invoke-Step $py @('scripts/stage_models.py', 'weights')

Say 'Package: build and hash (scripts/build_desktop.py)'
$version = & $py -c 'import tone_relay as t; print(t.__version__)'
Invoke-Step $py @('scripts/build_desktop.py', '--seeds', 'seeds', '--out', 'dist', '--target', $target, '--full-models', 'weights', '--commit', $commit)

$package = Join-Path $root "dist\Huewright_${version}_$target.zip"
if (-not (Test-Path -LiteralPath $package)) { Stop-Build "The builder finished without $package." }
Say ("Done in {0:N0} minutes" -f ((Get-Date) - $started).TotalMinutes)
Write-Host "Package: $package"
Write-Host "Commit:  $commit ($branch)"
Write-Host "SHA-256: $((Get-FileHash -Algorithm SHA256 -LiteralPath $package).Hash.ToLower())"
Write-Host "`nBuilt on this PC; the workflow readback checks were not run."
