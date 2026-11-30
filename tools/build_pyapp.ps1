param(
    [string]$PyAppDir = "",
    [switch]$SkipWheel
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Get-Command cargo -ErrorAction SilentlyContinue)) {
    throw "cargo not found. Install Rust from https://rustup.rs and reopen the shell."
}

$version = python -c "import tomllib,pathlib;print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])"
Write-Host "[*] opensploit $version"

if (-not $SkipWheel) {
    python -m pip wheel . --no-deps --wheel-dir dist | Out-Host
}
$wheel = Get-ChildItem "dist\opensploit-$version-*.whl" | Select-Object -First 1
if (-not $wheel) { throw "wheel not produced in dist\" }
Write-Host "[*] wheel: $($wheel.Name)"

if (-not $PyAppDir) {
    $PyAppDir = Join-Path $root ".pyapp-src"
    if (-not (Test-Path (Join-Path $PyAppDir "Cargo.toml"))) {
        $zip = Join-Path $env:TEMP "pyapp-source.zip"
        if (-not (Test-Path $zip)) {
            Write-Host "[*] downloading pyapp source"
            Invoke-WebRequest "https://github.com/ofek/pyapp/releases/latest/download/source.zip" -OutFile $zip
        }
        Write-Host "[*] extracting pyapp source -> $PyAppDir"
        Remove-Item $PyAppDir -Recurse -Force -ErrorAction SilentlyContinue
        New-Item -ItemType Directory -Path $PyAppDir | Out-Null
        Expand-Archive -Path $zip -DestinationPath $PyAppDir -Force
        $inner = Get-ChildItem $PyAppDir -Directory | Select-Object -First 1
        if ($inner) {
            Get-ChildItem $inner.FullName -Force | Move-Item -Destination $PyAppDir -Force
            Remove-Item $inner.FullName -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
if (-not (Test-Path (Join-Path $PyAppDir "Cargo.toml"))) {
    throw "no Cargo.toml in $PyAppDir (pass -PyAppDir <path to pyapp source>)"
}

$env:PYAPP_PROJECT_NAME = "opensploit"
$env:PYAPP_PROJECT_VERSION = $version
$env:PYAPP_PROJECT_PATH = $wheel.FullName
$env:PYAPP_EXEC_MODULE = "opensploit"
$env:PYAPP_PYTHON_VERSION = "3.12"
$env:PYAPP_DISTRIBUTION_EMBED = "1"
$env:PYAPP_IS_GUI = "0"

Write-Host "[*] cargo build --release (this takes a while on first run)"
Push-Location $PyAppDir
try {
    cargo build --release
} finally {
    Pop-Location
}

$built = Join-Path $PyAppDir "target\release\pyapp.exe"
if (-not (Test-Path $built)) { throw "build did not produce $built" }

$out = Join-Path $root "opensploit.exe"
Copy-Item $built $out -Force
$mb = [math]::Round((Get-Item $out).Length / 1MB, 1)
Write-Host "[+] $out  ($mb MB)"
Write-Host "[*] first launch unpacks the embedded interpreter once, then the UI opens."
exit 0
