# Toren Windows installer (PowerShell)
# Usage:
#   irm https://github.com/wigmastrrrrrrrrjr/toren/releases/latest/download/install.ps1 | iex
#   .\install.ps1 -Version v2.0.1 -BinDir "$env:LOCALAPPDATA\Toren\bin"

param(
    [string]$Version = "latest",
    [string]$BinDir = "$env:LOCALAPPDATA\Toren\bin",
    [switch]$Force,
    [string]$PublicKey = $env:TOREN_RELEASE_PUBLIC_KEY
)

$ErrorActionPreference = "Stop"
$Repo = "wigmastrrrrrrrrjr/toren"
$Asset = "toren.zip"
$PinnedPublicKey = "7c568a969cf5d07e3a6c09a71f1b7eb748aa1ef6d588e30412a17ab29f2512ef"
if (-not $PublicKey) { $PublicKey = $PinnedPublicKey }
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "python is required to verify the Toren release signature and run Toren"
}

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
    $SigPath = Join-Path $TempDir ($Asset + ".sig")
    Write-Host "Downloading Toren $Version..."
    Invoke-WebRequest -Uri $AssetUrl -OutFile $ZipPath -UseBasicParsing
    Write-Host "Downloading release signature..."
    Invoke-WebRequest -Uri ($AssetUrl + ".sig") -OutFile $SigPath -UseBasicParsing

    $VerifyScript = Join-Path $TempDir "verify_release.py"
    $Verifier = @'
import base64
import binascii
import hashlib
import sys

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, P - 2, P) % P
I = pow(2, (P - 1) // 4, P)


def xrecover(y):
    xx = (y * y - 1) * pow(D * y * y + 1, P - 2, P)
    x = pow(xx, (P + 3) // 8, P)
    if (x * x - xx) % P != 0:
        x = x * I % P
    if x % 2 != 0:
        x = P - x
    return x


BY = 4 * pow(5, P - 2, P) % P
BX = xrecover(BY)
B = (BX, BY, 1, BX * BY % P)


def add(p, q):
    x1, y1, z1, t1 = p
    x2, y2, z2, t2 = q
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = t1 * 2 * D * t2 % P
    d = z1 * 2 * z2 % P
    e = (b - a) % P
    f = (d - c) % P
    g = (d + c) % P
    h = (b + a) % P
    return (e * f % P, g * h % P, f * g % P, e * h % P)


def mul(s, point):
    result = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            result = add(result, point)
        point = add(point, point)
        s >>= 1
    return result


def decompress(data):
    if len(data) != 32:
        return None
    y = int.from_bytes(data, "little")
    sign = y >> 255
    y &= (1 << 255) - 1
    if y >= P:
        return None
    x = xrecover(y)
    if x == 0 and sign:
        return None
    if (x & 1) != sign:
        x = P - x
    return (x, y, 1, x * y % P)


def equal(p, q):
    x1, y1, z1, _ = p
    x2, y2, z2, _ = q
    return (x1 * z2 - x2 * z1) % P == 0 and (y1 * z2 - y2 * z1) % P == 0


def verify(public_key, message, signature):
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_point = decompress(public_key)
    r_point = decompress(signature[:32])
    if a_point is None or r_point is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= L:
        return False
    challenge = int.from_bytes(
        hashlib.sha512(signature[:32] + public_key + message).digest(), "little"
    ) % L
    return equal(mul(s, B), add(r_point, mul(challenge, a_point)))


def fail(message):
    print("install.sh: " + message, file=sys.stderr)
    raise SystemExit(1)


archive_path, signature_path, public_hex = sys.argv[1:4]
try:
    public_key = bytes.fromhex(public_hex.strip())
except ValueError:
    fail("pinned release signing key is invalid")
if len(public_key) != 32 or not any(public_key):
    fail("pinned release signing key is not configured")
try:
    with open(signature_path, "r", encoding="ascii") as handle:
        text = handle.read()
except (OSError, UnicodeDecodeError):
    fail("release signature is not valid ASCII")
compact = "".join(text.split())
signature = b""
if len(compact) == 128:
    try:
        signature = bytes.fromhex(compact)
    except ValueError:
        signature = b""
if len(signature) != 64:
    try:
        signature = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError):
        fail("release signature is not valid base64")
if len(signature) != 64:
    fail("release signature has the wrong length")
with open(archive_path, "rb") as handle:
    data = handle.read()
digest = hashlib.sha256(data).hexdigest().encode("ascii")
message = b"toren-release-sha256-v1:" + digest
if not verify(public_key, message, signature):
    fail("release signature verification failed")
'@
    Set-Content -Path $VerifyScript -Value $Verifier -Encoding ASCII
    $SignatureSize = (Get-Item $SigPath).Length
    if ($SignatureSize -le 0 -or $SignatureSize -gt 4096) {
        throw "Release signature has an invalid size"
    }
    & python $VerifyScript $ZipPath $SigPath $PublicKey
    if ($LASTEXITCODE -ne 0) {
        throw "Release signature verification failed; refusing to install."
    }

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

    $DataDir = Join-Path $env:LOCALAPPDATA "Toren"
    $ConfigDir = Join-Path $DataDir "config"
    $SessionsDir = Join-Path $DataDir "sessions"
    $CheckpointsDir = Join-Path $DataDir "checkpoints"
    $PluginsDir = Join-Path $DataDir "plugins"
    foreach ($dir in @($DataDir, $ConfigDir, $SessionsDir, $CheckpointsDir, $PluginsDir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }

    # Keep Toren's mutable data under AppData instead of the default home profile path.
    [Environment]::SetEnvironmentVariable("TOREN_CONFIG", (Join-Path $ConfigDir "config.json"), "User")
    [Environment]::SetEnvironmentVariable("TOREN_SESSIONS_DIR", $SessionsDir, "User")
    [Environment]::SetEnvironmentVariable("TOREN_CHECKPOINTS_DIR", $CheckpointsDir, "User")
    [Environment]::SetEnvironmentVariable("TOREN_PLUGINS_DIR", $PluginsDir, "User")

    # Add BinDir to the user PATH if it is not already there.
    $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
    if ($UserPath -notlike "*$BinDir*") {
        [Environment]::SetEnvironmentVariable("Path", "$UserPath;$BinDir", "User")
        Write-Host "Added $BinDir to your user PATH."
    }

    Write-Host "Installed Toren $Version to $BinDir"
    Write-Host "Data directory: $DataDir"
    Write-Host "Starting Toren account setup in a new terminal..."
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k set `"TOREN_CONFIG=$(Join-Path $ConfigDir 'config.json')`" && set `"TOREN_SESSIONS_DIR=$SessionsDir`" && set `"TOREN_CHECKPOINTS_DIR=$CheckpointsDir`" && set `"TOREN_PLUGINS_DIR=$PluginsDir`" && toren signup && toren"
} finally {
    Remove-Item -Recurse -Force $TempDir -ErrorAction SilentlyContinue
}
