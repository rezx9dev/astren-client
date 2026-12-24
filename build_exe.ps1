$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

& cmd /c "build_rust_core.bat"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$Python = if (Test-Path ".\.venv\Scripts\python.exe") { ".\.venv\Scripts\python.exe" } else { "python" }

$env:PYTHONOPTIMIZE = "2"
$PyiArgs = @("-m", "PyInstaller", "--noconfirm")
if ($env:ASTREN_CLEAN_BUILD -eq "1") { $PyiArgs += "--clean" }
$PyiArgs += "AstrenClient.spec"
& $Python @PyiArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$ExePath = Join-Path $PSScriptRoot "dist\AstrenClient.exe"

# Optional Authenticode code signing (set ASTREN_SIGN_PFX + ASTREN_SIGN_PASS, or ASTREN_SIGN_THUMBPRINT)
if ($env:ASTREN_SIGN_PFX -and (Test-Path $env:ASTREN_SIGN_PFX)) {
    Write-Host "Signing AstrenClient.exe with PFX certificate..." -ForegroundColor Green
    signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /f $env:ASTREN_SIGN_PFX /p $env:ASTREN_SIGN_PASS $ExePath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} elseif ($env:ASTREN_SIGN_THUMBPRINT) {
    Write-Host "Signing AstrenClient.exe with certificate store thumbprint..." -ForegroundColor Green
    signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /sha1 $env:ASTREN_SIGN_THUMBPRINT $ExePath
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

$Hash = (Get-FileHash -Path $ExePath -Algorithm SHA256).Hash.ToLower()
"$Hash  AstrenClient.exe" | Out-File -FilePath (Join-Path $PSScriptRoot "dist\SHA256SUMS.txt") -Encoding ascii
Write-Host "Built Astren Client executable: $ExePath" -ForegroundColor Cyan
Write-Host "SHA-256: $Hash" -ForegroundColor Yellow
