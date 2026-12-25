# punchstrip-draft setup: creates .venv next to this file and installs the pinned packages.
#   .\setup-draft.ps1            NVIDIA GPU build of torch (CUDA 12.8)
#   .\setup-draft.ps1 -Cpu       CPU-only torch (no GPU needed; separation and GAME then take minutes per song)
#   .\setup-draft.ps1 -Dev       also pytest (to run the tests)
#   .\setup-draft.ps1 -FetchModels   then download the model weights (prints each licence)
# Needs Python 3.11 (py launcher) and about 6 GB of free disk for the GPU build (about 2 GB for -Cpu).
param([switch]$Cpu, [switch]$Dev, [switch]$FetchModels, [string]$Python = "3.11")
$ErrorActionPreference = "Stop"
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
# everything below runs in this folder, never in the one the setup was started from; every python call is isolated
# (-I: no current folder on the import path, no PYTHON* variables, no user site-packages)
Set-Location $here
# pip keeps the downloaded wheels here (about 3 GB with the GPU torch), not in the user profile: delete
# draft\.cache\pip after the setup to get the space back (the next setup downloads them again)
$env:PIP_CACHE_DIR = Join-Path $here ".cache\pip"

$drive = (Get-Item $here).PSDrive.Name
$free = [math]::Round((Get-PSDrive $drive).Free / 1GB, 1)
Write-Host "Free disk on ${drive}: $free GB"
if ($free -lt 20) { Write-Host "Less than 20 GB free: stopping. Free some space and run again."; exit 1 }

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    Write-Host "Creating .venv with Python $Python ..."
    # the py launcher by its full path, found in the PATH folders only (Get-Command never looks in the current folder)
    $pyLauncher = Get-Command -Name "py.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -eq $pyLauncher) { Write-Host "The py launcher (py.exe) was not found. Install Python $Python from python.org."; exit 1 }
    & $pyLauncher.Source "-$Python" -I -m venv (Join-Path $here ".venv")
    if ($LASTEXITCODE -ne 0) { Write-Host "Python $Python not found by the py launcher. Install it from python.org."; exit 1 }
}
$py = Join-Path $here ".venv\Scripts\python.exe"

$torchReq = if ($Cpu) { "requirements-torch-cpu.txt" } else { "requirements-torch-gpu.txt" }
Write-Host "Installing torch ($torchReq) ..."
& $py -I -m pip install --disable-pip-version-check -r $torchReq
if ($LASTEXITCODE -ne 0) { exit 1 }
Write-Host "Installing the other packages (requirements.txt) ..."
& $py -I -m pip install --disable-pip-version-check -r requirements.txt
if ($LASTEXITCODE -ne 0) { exit 1 }
if ($Dev) {
    & $py -I -m pip install --disable-pip-version-check -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { exit 1 }
}
& $py -I -m pip install --disable-pip-version-check --no-deps -e .
if ($LASTEXITCODE -ne 0) { exit 1 }
& $py -I -c "import torch, demucs, beat_this, librosa, mido; print('ok: torch', torch.__version__, 'cuda', torch.cuda.is_available())"

if ($FetchModels) {
    & $py -P -X utf8 -m punchstrip_draft fetch-models
}
Write-Host ""
Write-Host "Done. Next: .\fetch-models.cmd (once), then .\run-draft.cmd <audio> --out <folder> --game-dir <GAME folder>"
