$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
$DistApp = Join-Path $Root "dist\OriginIsland"
$ToolsDir = Join-Path $DistApp "tools"

Write-Host "[1/4] Generating multi-size OriginIsland.ico..."
python (Join-Path $PSScriptRoot "make_icon.py")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[2/4] Freezing OriginIsland.exe via PyInstaller..."
Push-Location $Root
python -m PyInstaller --noconfirm --clean (Join-Path $PSScriptRoot "OriginIsland.spec")
Pop-Location
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[3/4] Staging standalone tools (mpv.exe + vulkan-1.dll + ffmpeg.exe)..."
New-Item -ItemType Directory -Force -Path $ToolsDir | Out-Null

$mpv = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\*mpv*" -Recurse -Filter "mpv.exe" -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $mpv) {
    $cmd = Get-Command mpv.exe -ErrorAction SilentlyContinue
    if ($cmd) { $mpv = Get-Item $cmd.Source }
}
if (-not $mpv) { throw "mpv.exe not found to bundle!" }
Copy-Item $mpv.FullName (Join-Path $ToolsDir "mpv.exe") -Force
$vk = Join-Path $mpv.DirectoryName "vulkan-1.dll"
if (Test-Path $vk) { Copy-Item $vk (Join-Path $ToolsDir "vulkan-1.dll") -Force }

$ffmpeg = (Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\*FFmpeg*" -Recurse -Filter "ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1)
if (-not $ffmpeg) {
    $cmd = Get-Command ffmpeg.exe -ErrorAction SilentlyContinue
    if ($cmd) { $ffmpeg = Get-Item $cmd.Source }
}
if (-not $ffmpeg) { throw "ffmpeg.exe not found to bundle!" }
Copy-Item $ffmpeg.FullName (Join-Path $ToolsDir "ffmpeg.exe") -Force

Write-Host "[4/4] Building OriginIslandSetup.exe via Inno Setup 6..."
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    $cmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) { throw "Inno Setup 6 ISCC.exe not found!" }

& $iscc (Join-Path $PSScriptRoot "OriginIsland.iss")
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$setupExe = Join-Path $Root "dist\OriginIslandSetup.exe"
$sz = [math]::Round((Get-Item $setupExe).Length / 1MB, 1)
Write-Host "SUCCESS: Built $setupExe ($sz MB)"
