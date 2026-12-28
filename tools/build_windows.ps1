# SPDX-License-Identifier: GPL-3.0-only
# Builds and tests the Windows downloads. Everything to publish ends up in dist\release.
# Needs Python with requirements.txt and pyinstaller, and Inno Setup (https://jrsoftware.org) for the installer.
param([string]$Python = "python", [switch]$TestInstaller)
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot)

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    Write-Host "== $What"
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What failed (code $LASTEXITCODE)" }
}

function Start-Checked([string]$What, [string]$File, [string[]]$Arguments) {
    Write-Host "== $What"
    Remove-Item ferroview_selftest.log -ErrorAction SilentlyContinue
    $p = Start-Process $File -ArgumentList $Arguments -Wait -PassThru
    if (Test-Path ferroview_selftest.log) { Get-Content ferroview_selftest.log }
    if ($p.ExitCode -ne 0) { throw "$What failed (code $($p.ExitCode))" }
}

$version = (Select-String -Path app.py -Pattern '^VERSION = "([^"]+)"').Matches[0].Groups[1].Value
Write-Host "FerroView $version"
Remove-Item dist -Recurse -Force -ErrorAction SilentlyContinue

$files = Join-Path ([IO.Path]::GetTempPath()) "FerroView test files"
$test = "--selftest", "`"$files`""
Invoke-Checked "Make test files" { & $Python tests/made_up.py $files }
Invoke-Checked "Collect licenses" { & $Python tools/third_party_notices.py }
Invoke-Checked "Build the program" { & $Python -m PyInstaller --noconfirm --clean FerroView.spec }
Start-Checked "Test the portable program" "dist\FerroView.exe" $test
Start-Checked "Test the program folder" "dist\FerroView_app\FerroView.exe" $test

New-Item dist\release -ItemType Directory -Force | Out-Null
Copy-Item dist\FerroView.exe "dist\release\FerroView_${version}_Portable.exe"

$places = "${env:ProgramFiles(x86)}\Inno Setup *\ISCC.exe", "$env:ProgramFiles\Inno Setup *\ISCC.exe", "$env:LOCALAPPDATA\Programs\Inno Setup *\ISCC.exe"
$iscc = Get-ChildItem $places -ErrorAction SilentlyContinue | Sort-Object FullName | Select-Object -Last 1
if ($iscc) {
    Invoke-Checked "Build the installer" { & $iscc.FullName /Q "/DAppVersion=$version" FerroView.iss }
} elseif ($TestInstaller) {
    throw "Inno Setup was not found."
} else {
    Write-Host "Inno Setup is not installed, so only the portable program was made."
}

if ($TestInstaller) {
    $target = Join-Path ([IO.Path]::GetTempPath()) "FerroView installer test"
    $quiet = "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"
    $before = "$target before"
    $settings = "HKCU:\Software\FerroView\FerroView"
    Remove-ItemProperty $settings language -ErrorAction SilentlyContinue
    Start-Checked "Install in a first folder, in Chinese" "dist\release\FerroView_${version}_Setup.exe" ($quiet + "/CURRENTUSER" + "/LANG=zh" + "/DIR=`"$before`"")
    if (-not (Test-Path "$before\FerroView.exe")) { throw "The first installation is missing." }
    if ((Get-ItemProperty $settings).language -ne "zh") { throw "FerroView would not start in the language chosen in Setup." }
    Set-ItemProperty $settings language "en"           # as if switched in FerroView
    $desktop = [Environment]::GetFolderPath("Desktop")
    $icon = "$desktop\FerroView $version.lnk"
    if (-not (Test-Path $icon)) { throw "The desktop icon with the version is missing." }
    Copy-Item $icon "$desktop\FerroView.lnk"            # as made by 1.10 and older
    Copy-Item $icon "$desktop\FerroView 1.0.lnk"
    Start-Checked "Install in another folder" "dist\release\FerroView_${version}_Setup.exe" ($quiet + "/CURRENTUSER" + "/DIR=`"$target`"")
    if ((Get-ItemProperty $settings).language -ne "en") { throw "An update changed the language of FerroView." }
    if (Test-Path "$before\FerroView.exe") { throw "Two versions are installed: the first one was not removed." }
    if (-not (Test-Path $icon)) { throw "The desktop icon with the version is missing after the second installation." }
    if ((Test-Path "$desktop\FerroView.lnk") -or (Test-Path "$desktop\FerroView 1.0.lnk")) { throw "The desktop icon of an older version is still there." }
    Start-Checked "Test the installed program" "$target\FerroView.exe" $test
    Start-Checked "Uninstall" "$target\unins000.exe" $quiet
    for ($i = 0; $i -lt 30 -and (Test-Path "$target\FerroView.exe"); $i++) { Start-Sleep 1 }
    if (Test-Path "$target\FerroView.exe") { throw "Uninstalling left the program behind." }
}

$sums = Get-ChildItem dist\release\*.exe | ForEach-Object { (Get-FileHash $_ -Algorithm SHA256).Hash.ToLower() + "  " + $_.Name }
$sums | Out-File dist\release\SHA256SUMS.txt -Encoding ascii
$sums
