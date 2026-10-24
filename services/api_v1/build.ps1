# build.ps1 — PowerShell equivalent of build.sh
# Run from services/api_v1: .\build.ps1
$ErrorActionPreference = "Stop"

$serviceDir = $PSScriptRoot
$rootDir    = Resolve-Path (Join-Path $serviceDir "..\..")

$python = Join-Path $rootDir ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "No venv python found at $python"
}

# 1. Stage libs/ and contracts/ (clean first for idempotence)
foreach ($name in @("libs", "contracts")) {
    $dest = Join-Path $serviceDir $name
    if (Test-Path $dest) { Remove-Item -Recurse -Force $dest }
    Copy-Item -Recurse -Path (Join-Path $rootDir $name) -Destination $dest
}

# 2. Vendor runtime deps for Lambda (Linux x86_64 / Python 3.11)
#    --platform / --python-version / --abi force pip to download
#    manylinux cp311 wheels instead of Windows wheels, even when pip
#    itself is running on Windows. --only-binary=:all: skips sdists.
$vendor = Join-Path $serviceDir "vendor"
if (Test-Path $vendor) { Remove-Item -Recurse -Force $vendor }
New-Item -ItemType Directory -Path $vendor | Out-Null

& $python -m pip install `
    -r (Join-Path $rootDir "requirements-dev.txt") `
    --target $vendor `
    --platform manylinux2014_x86_64 `
    --python-version 3.11 `
    --implementation cp `
    --abi cp311 `
    --only-binary=:all: `
    --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install failed with exit code $LASTEXITCODE" }

Write-Host "Staged libs/, contracts/, and vendor/ into $serviceDir"
Write-Host "Next: serverless deploy"