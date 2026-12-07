[CmdletBinding()]
param(
    [string]$RomPath = '',
    [string]$MesenPath = 'C:\dev\helworks\emus\Mesen_2.2.1_Windows\Mesen.exe',
    [string]$OutputDirectory = 'C:\temp\helworks-snes',
    [int]$TimeoutSeconds = 30
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if ([string]::IsNullOrWhiteSpace($RomPath)) { $RomPath = Join-Path $root 'helengine_snes.sfc' }
$rom = (Resolve-Path -LiteralPath $RomPath).Path
if ((Get-Item -LiteralPath $rom).Length -le 0) { throw "ROM artifact is empty: $rom" }
if ([System.IO.Path]::GetExtension($rom) -ine '.sfc') { throw "Expected a .sfc artifact: $rom" }

$mesen = (Resolve-Path -LiteralPath $MesenPath).Path
$portableSettings = Join-Path (Split-Path -Parent $mesen) 'settings.json'
if (-not (Test-Path -LiteralPath $portableSettings)) {
    throw "MesenCE needs a portable settings.json next to Mesen.exe or its first-run wizard blocks test-runner mode. Create '$portableSettings' containing {} and retry."
}

# Resolve the frame counter's WRAM address from the linker map so the Lua
# check can prove the VBlank NMI is firing and time the fade. The symbol must
# be found; a missing map or symbol means the check cannot prove anything.
$mapPath = Join-Path $root 'build\helengine_snes.map'
if (-not (Test-Path -LiteralPath $mapPath)) {
    throw "Linker map not found: $mapPath; run the build first."
}
$counterAddress = 0
foreach ($line in Get-Content -LiteralPath $mapPath) {
    if ($line -match '^\s*([0-9a-fA-F]+)\s+[0-9a-fA-F]+\s+[0-9a-fA-F]+\s+\d+\s+HelengineSnesFrameCounter\s*$') {
        $counterAddress = [Convert]::ToInt32($Matches[1], 16)
        break
    }
}
if ($counterAddress -eq 0) {
    throw "Frame counter symbol HelengineSnesFrameCounter not found in $mapPath; run the build first."
}

New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
$outputFull = (Resolve-Path -LiteralPath $OutputDirectory).Path
$framePath = Join-Path $outputFull 'mesen_splash_frame.bmp'
$reportPath = Join-Path $outputFull 'mesen_splash_report.txt'
foreach ($stale in @($framePath, $reportPath)) {
    if (Test-Path -LiteralPath $stale) { Remove-Item -LiteralPath $stale }
}

# Embed the converter's reference render into the Lua check.
$generatedDir = Join-Path $root 'build'
New-Item -ItemType Directory -Force -Path $generatedDir | Out-Null
$generatedLua = Join-Path $generatedDir 'splash_check.generated.lua'
& python (Join-Path $root 'tools\mesen_check_script.py') `
    --template (Join-Path $root 'tools\mesen\splash_check.lua') `
    --reference (Join-Path $root 'assets\splash\splash_reference.png') `
    --frame-counter-address $counterAddress `
    --output-dir $outputFull `
    --out $generatedLua
if ($LASTEXITCODE -ne 0) { throw 'Generating the Lua check failed.' }

Write-Output "ROM=$rom"
Write-Output "FRAME_COUNTER_ADDRESS=0x$($counterAddress.ToString('X4'))"
# Test-runner mode is headless. allowIoOsAccess is a command-line override for
# this run only (settings.json is not modified); the check needs it to save
# the emulator's frame buffer and its report.
$arguments = @('--testrunner', "--timeout=$TimeoutSeconds", '--debug.scriptWindow.allowIoOsAccess=true', "`"$rom`"", "`"$generatedLua`"")
$process = Start-Process -FilePath $mesen -ArgumentList $arguments -PassThru -Wait -WindowStyle Hidden
$code = $process.ExitCode
if (Test-Path -LiteralPath $reportPath) { Get-Content -LiteralPath $reportPath | ForEach-Object { Write-Output "REPORT: $_" } }
if (Test-Path -LiteralPath $framePath) { Write-Output "FRAME=$framePath" }
switch ($code) {
    0 { Write-Output 'RESULT=pass (frame buffer equals the reference render, fade-in observed, frame counter advancing)' }
    2 { Write-Output 'RESULT=fail (Lua error inside the check)' }
    3 { Write-Output 'RESULT=fail (picture differs from the reference render)' }
    4 { Write-Output 'RESULT=fail (frame counter did not advance; NMI not firing)' }
    5 { Write-Output 'RESULT=fail (frame counter address unresolved)' }
    6 { Write-Output 'RESULT=fail (fade-in not observed mid-fade)' }
    7 { Write-Output 'RESULT=fail (could not write the frame or report; is Lua IO access allowed?)' }
    default { Write-Output "RESULT=fail (MesenCE exit code $code; timeout or ROM did not load)" }
}
exit $code
