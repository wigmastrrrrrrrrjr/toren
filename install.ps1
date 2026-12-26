# Toren Windows installer (PowerShell)
# Usage:
#   irm https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.ps1 | iex
#   .\install.ps1 -Version v2.0.1 -BinDir "$env:LOCALAPPDATA\Toren\bin"

param(
    [string]$Version = "latest",
    [string]$BinDir = "$env:LOCALAPPDATA\Toren\bin",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$Repo = "wigmastrrrrrrrrjr/toren"
$Asset = "toren.zip"

if ($Version -eq "latest") {
    $ReleaseApi = "https://api.github.com/repos/$Repo/releases/latest"
    $Release = Invoke-RestMethod -Uri $ReleaseApi -Headers @{ "User-Agent" = "toren-installer" }
    $Version = $Release.tag_name
    $AssetUrl = ($Release.assets | Where-Object { $_.name -eq $Asset }).browser_download_url
} else {
    $AssetUrl = "https://github.com/$Repo/releases/download/$Version/$Asset"
}

if (-not $AssetUrl) {
    throw "Could not find $Asset in release $Version"
}

$TempDir = Join-Path $env:TEMP ("toren-install-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $TempDir | Out-Null
try {
    $ZipPath = Join-Path $TempDir $Asset
    Write-Host "Downloading Toren $Version..."
    Invoke-WebRequest -Uri $AssetUrl -OutFile $ZipPath -UseBasicParsing

    $ExtractDir = Join-Path $TempDir "extracted"
    New-Item -ItemType Directory -Path $ExtractDir | Out-Null
    Expand-Archive -Path $ZipPath -DestinationPath $ExtractDir -Force

    $SourceDir = Join-Path $ExtractDir "toren"
    if (-not (Test-Path $SourceDir)) {
        $SourceDir = $ExtractDir
    }

    New-Item -ItemType Directory -Path $BinDir -Force | Out-Null
    Copy-Item -Path (Join-Path $SourceDir "*") -Destination $BinDir -Recurse -Force

    # Windows-friendly launcher for the Python entry point.
    $Launcher = @"
@echo off
python "%~dp0toren" %*
"@
    Set-Content -Path (Join-Path $BinDir "toren.cmd") -Value $Launcher -Encoding ASCII

    # Add BinDir to the user PATH if it is not already there.
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($UserPath -notlike "*$BinDir*") {
        [Environment]::SetEnvironmentVariable("Path", "$UserPath;$BinDir", "User")
        Write-Host "Added $BinDir to your user PATH. Open a new terminal to use it."
    }

    Write-Host "Installed Toren $Version to $BinDir"
    Write-Host "Run: toren --version"
} finally {
    Remove-Item -Recurse -Force $TempDir -ErrorAction SilentlyContinue
}
