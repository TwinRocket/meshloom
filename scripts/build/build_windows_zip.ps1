<#
.SYNOPSIS
Builds meshloom-X.Y.Z-windows-x64.zip and the installer, on Windows x64.

.DESCRIPTION
Needs uv, the Rust toolchain of updater/rust-toolchain.toml (rustup installs it) and, unless
-SkipFrontend is given, Node. Nothing is installed on this computer and nothing is signed.

Writes to -OutputDir: the zip, Meshloom-Setup.exe, and SHA256SUMS with the line of the zip
(for a test by hand: a release has its own, signed). Releases run it through
.github/workflows/windows-package.yml.
Testing the result in a virtual machine, with a throwaway key:
docs/dev/windows.md, "Test a build".

.PARAMETER SkipFrontend
Reuses frontend/dist.

.PARAMETER TestKeyring
A throwaway public key (binary). With -TestFingerprint, the programs trust it instead of the
release key, and say so: such a build must never be published.

.PARAMETER TestOrigin
Where a test build downloads from (https only), instead of GitHub.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-rc\.[1-9]\d*)?$')]
    [string]$Version,
    [string]$OutputDir,
    [switch]$SkipFrontend,
    [string]$TestKeyring,
    [string]$TestFingerprint,
    [string]$TestOrigin
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

# The interpreter ships in the package, so it is pinned like a dependency in uv.lock. The
# same version as scripts/build/build_nfpm_packages.sh; the digest is the one of the release
# assets on astral-sh/python-build-standalone.
$PyVersion = '3.13.13'
$PyDate = '20260408'
$PySha256 = 'd8dad87f274a6e50423ad7d5d01807c87ac6fec6eaff133eff76dabf135eb101'
# "C:\Program Files\Meshloom\versions\.new-X.Y.Z-rc.N\" comes before, in 260 characters.
$MaxPath = 180
# The updater and the installer refuse a larger one: MAX_ZIP in crates/windows/src/engine.rs.
$MaxZip = 500MB

$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).ProviderPath
if (-not $OutputDir) { $OutputDir = Join-Path $Repo 'dist' }
$OutputDir = (New-Item -ItemType Directory -Force $OutputDir).FullName

function Invoke-Tool {
    param([string]$Program, [string[]]$Arguments)
    # Windows PowerShell takes what a program writes to stderr for an error.
    $ErrorActionPreference = 'Continue'
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program failed ($LASTEXITCODE)" }
}

function Write-Text {
    param([string]$Path, [string]$Text)
    # UTF-8 without a mark at the start, whatever the PowerShell.
    [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding $false))
}

$isTest = [bool]$TestKeyring
if ($isTest -ne [bool]$TestFingerprint) { throw '-TestKeyring and -TestFingerprint go together' }
if ($TestOrigin -and -not $isTest) { throw '-TestOrigin needs -TestKeyring' }

if (-not $SkipFrontend) {
    Push-Location (Join-Path $Repo 'frontend')
    try {
        Invoke-Tool 'npm.cmd' @('ci')
        Invoke-Tool 'npm.cmd' @('run', 'build')
    } finally { Pop-Location }
}
if (-not (Test-Path (Join-Path $Repo 'frontend\dist\index.html'))) {
    throw 'frontend\dist is missing: build the frontend or omit -SkipFrontend'
}

# Short, because paths inside are long.
$work = Join-Path ([IO.Path]::GetTempPath()) ('mlw-' + [guid]::NewGuid().ToString('N').Substring(0, 6))
$stage = Join-Path $work 's'
New-Item -ItemType Directory $stage | Out-Null
$saved = @{}
try {
    Write-Host '[windows] Programs'
    $names = @('meshloom-service.exe', 'meshloom-updater.exe', 'Meshloom-Setup.exe')
    $build = @('build', '--release', '--locked', '-p', 'meshloom-windows')
    # A folder of its own: a test build must not be taken for a real one later.
    # PYTHONDONTWRITEBYTECODE: the Python of the package writes no compiled file of its own
    # while it builds; compileall below writes them all.
    $environment = @{
        CARGO_TARGET_DIR = Join-Path $work 't'; MESHLOOM_RELEASE_VERSION = $Version
        PYTHONDONTWRITEBYTECODE = '1'
    }
    if ($isTest) {
        $build += @('--features', 'test-build')
        $environment.MESHLOOM_TEST_KEYRING = (Resolve-Path $TestKeyring).ProviderPath
        $environment.MESHLOOM_TEST_FINGERPRINT = $TestFingerprint
        if ($TestOrigin) { $environment.MESHLOOM_TEST_ORIGIN = $TestOrigin.TrimEnd('/') }
    }
    $environment.UV_PROJECT_ENVIRONMENT = Join-Path $work 'v'
    foreach ($name in $environment.Keys) {
        $saved[$name] = [Environment]::GetEnvironmentVariable($name)
        [Environment]::SetEnvironmentVariable($name, $environment[$name])
    }
    Push-Location (Join-Path $Repo 'updater')
    try { Invoke-Tool 'cargo' $build } finally { Pop-Location }
    $bin = New-Item -ItemType Directory (Join-Path $stage 'bin')
    foreach ($name in $names) { Copy-Item (Join-Path $work "t\release\$name") $bin }

    Write-Host "[windows] Python $PyVersion"
    $archive = Join-Path $work 'python.tar.gz'
    $url = 'https://github.com/astral-sh/python-build-standalone/releases/download/' +
        "$PyDate/cpython-$PyVersion+$PyDate-x86_64-pc-windows-msvc-install_only_stripped.tar.gz"
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    Invoke-WebRequest -UseBasicParsing $url -OutFile $archive
    $hash = (Get-FileHash -Algorithm SHA256 $archive).Hash
    if ($hash -ne $PySha256) { throw "unexpected Python archive: sha256 $hash" }
    # The tar of Windows, not one that takes "C:" for a host name.
    Invoke-Tool (Join-Path $env:SystemRoot 'System32\tar.exe') @('-xzf', $archive, '-C', $stage)
    $python = Join-Path $stage 'python\python.exe'

    Write-Host '[windows] Dependencies'
    foreach ($name in @('pyproject.toml', 'uv.lock')) { Copy-Item (Join-Path $Repo $name) $stage }
    Push-Location $stage
    try {
        Invoke-Tool 'uv' @('venv', '--python', $python, $environment.UV_PROJECT_ENVIRONMENT)
        Invoke-Tool 'uv' @('sync', '--frozen', '--no-dev', '--no-install-project', '--link-mode', 'copy')
    } finally { Pop-Location }
    # A virtual environment holds absolute paths, so its packages move to the interpreter
    # itself, which can be anywhere.
    $site = Join-Path $stage 'python\Lib\site-packages'
    Get-ChildItem $site -Force | Remove-Item -Recurse -Force
    Get-ChildItem (Join-Path $environment.UV_PROJECT_ENVIRONMENT 'Lib\site-packages') -Force |
        Where-Object { $_.Name -notlike '_virtualenv*' } | Copy-Item -Destination $site -Recurse

    Write-Host '[windows] Meshloom'
    foreach ($name in @('app', 'meshloom_plugin', 'LICENSES')) {
        Copy-Item (Join-Path $Repo $name) $stage -Recurse
    }
    foreach ($name in @('LICENSE.md', 'LICENSES.md')) { Copy-Item (Join-Path $Repo $name) $stage }
    New-Item -ItemType Directory (Join-Path $stage 'frontend') | Out-Null
    Copy-Item (Join-Path $Repo 'frontend\dist') (Join-Path $stage 'frontend') -Recurse
    Copy-Item (Join-Path $Repo 'frontend\src\data\meshcoreChannels.snapshot.json') (Join-Path $stage 'app\data')
    $keys = New-Item -ItemType Directory (Join-Path $stage 'keys')
    $keyring = if ($isTest) { $TestKeyring } else { Join-Path $Repo 'pkg\keys\meshloom-archive-keyring.gpg' }
    Copy-Item $keyring (Join-Path $keys 'meshloom-archive-keyring.gpg')

    $commit = & git -C $Repo rev-parse --short HEAD
    if ($LASTEXITCODE -ne 0) { $commit = 'unknown' }
    $source = if ($isTest) { 'test-build' } else { 'prebuilt-release' }
    $info = [ordered]@{ version = $Version; commit_hash = "$commit"; build_source = $source }
    Write-Text (Join-Path $stage 'build_info.json') (($info | ConvertTo-Json) + "`n")

    # The service cannot write to its folder, and unpacking changes the dates the usual
    # compiled files are checked against. -f: compileall would keep a file it takes for up to
    # date, such as one of the modules it runs on (scripts/build/check_windows_bytecode.py).
    Get-ChildItem $stage -Recurse -Force -Directory -Filter '__pycache__' | Remove-Item -Recurse -Force
    Invoke-Tool $python @('-m', 'compileall', '-q', '-f', '-j', '0', '--invalidation-mode', 'unchecked-hash',
        (Join-Path $stage 'python\Lib'), (Join-Path $stage 'app'), (Join-Path $stage 'meshloom_plugin'))

    $tooLong = Get-ChildItem $stage -Recurse -Force |
        Where-Object { $_.FullName.Length - $stage.Length - 1 -gt $MaxPath }
    if ($tooLong) { throw "paths over $MaxPath characters: $($tooLong.FullName -join ', ')" }
    # The check that each computer runs before it installs this version.
    Invoke-Tool $python @((Join-Path $Repo 'updater\crates\windows\src\check.py'))
    # Last, once nothing runs this Python any more.
    Invoke-Tool $python @((Join-Path $Repo 'scripts\build\check_windows_bytecode.py'), $stage)

    Write-Host '[windows] Zip'
    $name = "meshloom-$Version-windows-x64.zip"
    $zip = Join-Path $OutputDir $name
    if (Test-Path $zip) { Remove-Item $zip }
    Push-Location $stage
    try {
        $top = Get-ChildItem -Force | ForEach-Object { $_.Name }
        Invoke-Tool $python (@('-m', 'zipfile', '-c', $zip) + $top)
    } finally { Pop-Location }
    $size = (Get-Item $zip).Length
    if ($size -gt $MaxZip) { throw "$name is too large for the updater: $size bytes" }
    Copy-Item (Join-Path $bin 'Meshloom-Setup.exe') $OutputDir -Force
    $hash = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLowerInvariant()
    Write-Text (Join-Path $OutputDir 'SHA256SUMS') "$hash  $name`n"
    Write-Host "[windows] $zip"
    if ($isTest) { Write-Host '[windows] TEST BUILD: trusts a throwaway key, never publish it' }
} finally {
    foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name]) }
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
}
