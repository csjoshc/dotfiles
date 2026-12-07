#Requires -Version 7.0
# The windows suite: the PowerShell syntax gate, then the offline unittest files of windows/tests and
# tests/terminal/unit. One test file (windows/tests/test_apps.py), -Syntax for the gate or -List for the
# files runs or names that check alone. test-impact.toml makes each a unit inside the `windows` unit:
# started in that unit's clone with none, this script hands over to `test-impact run --inside windows`,
# which runs only the checks whose inputs changed.
param([string]$Only, [switch]$Syntax, [switch]$List, [switch]$AllFrontends, [string]$Distro = 'Ubuntu-24.04')
$ErrorActionPreference = 'Stop'
$repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
# Ubuntu has no `python`; the container and a synced checkout keep the test deps in the project venv.
$venvPython = if ($env:UV_PROJECT_ENVIRONMENT) { Join-Path $env:UV_PROJECT_ENVIRONMENT 'bin/python' } else { Join-Path $repo '.venv/bin/python' }
$python = if ($IsWindows) { 'python' } elseif (Test-Path $venvPython) { $venvPython } else { 'python3' }
# The suite's test files, by where each runs. tests/repo/runner_test.py holds test-impact.toml to -List.
# The checks that run only here (dt_platform_test.py, terminal_bindings_test.py, the -AllFrontends files)
# are not units: the suite's container is Linux.
$own = @(Get-ChildItem -Path $PSScriptRoot -Filter 'test_*.py' | ForEach-Object { "windows/tests/$($_.Name)" })
$terminalDir = Join-Path $repo 'tests/terminal/unit'
$shared = @(Get-ChildItem -Path $terminalDir -Filter 'test_*.py' | ForEach-Object { "tests/terminal/unit/$($_.Name)" })
if ($List) {
    $own + $shared
    exit 0
}
# Deterministic syntax gate: every PowerShell script parses before any test runs.
function Test-PowerShellSyntax {
    foreach ($script in @(Get-ChildItem (Join-Path $PSScriptRoot '..'), (Join-Path $PSScriptRoot '../../tests/terminal') -Recurse -Filter '*.ps1')) {
        $errors = $null
        [System.Management.Automation.Language.Parser]::ParseFile($script.FullName, [ref]$null, [ref]$errors) | Out-Null
        if ($errors.Count) {
            $messages = ($errors | Select-Object -First 3 | ForEach-Object { $_.Message }) -join '; '
            Write-Host "syntax error in $($script.FullName): $messages"
            return $false
        }
    }
    return $true
}
# The checks are unittest files that import pytest. On a Linux host `python` is the system interpreter and has
# none, so prefer the checkout's venv; a tree without one keeps `python`, or `python3` when only that exists
# (a Pi 400's Ubuntu has no `python`), which a test may stand in for.
function Resolve-Python {
    foreach ($candidate in @((Join-Path $repo '.venv/Scripts/python.exe'), (Join-Path $repo '.venv/bin/python'))) {
        if (Test-Path $candidate) { return $candidate }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) { return 'python' }
    return 'python3'
}
if ($Syntax) { exit ([int](-not (Test-PowerShellSyntax))) }
$python = Resolve-Python
if ($Only) {
    $Only = $Only -replace '\\', '/'
    if ($own -contains $Only) {
        & $python -m unittest discover -s $PSScriptRoot -p (Split-Path $Only -Leaf) -v
        exit $LASTEXITCODE
    }
    if ($shared -contains $Only) {
        & $python -m unittest discover -s $terminalDir -p (Split-Path $Only -Leaf) -v
        exit $LASTEXITCODE
    }
    [Console]::Error.WriteLine("windows/tests/run.ps1: no check runs $Only")
    exit 2
}
# A test-impact unit's clone hands over: run the suite's checks there as the units they are.
if ($env:TEST_IMPACT_READS -and $env:TEST_IMPACT_ROOT -and
        ([IO.Path]::GetFullPath($env:TEST_IMPACT_ROOT).TrimEnd('/') -eq $repo)) {
    Set-Location $repo
    python3 -B lib/tools/impact.py run --inside windows  # link-ok: base package owns the repository tooling
    exit $LASTEXITCODE
}
if (-not (Test-PowerShellSyntax)) { exit 1 }
# Each file in its own process, four at a time: one discover per directory paid every file's module import
# and every PowerShell start serially (192 s of file time on ext4, 2026-12-04). Files share no port or
# directory, and a failure keeps its file name in the order the log lists them.
$results = @($own + $shared) | ForEach-Object -ThrottleLimit 4 -Parallel {
    $file = $_
    $dir = if ($file.StartsWith('windows/')) { Join-Path $using:repo 'windows/tests' } else { Join-Path $using:repo 'tests/terminal/unit' }
    $ran = & $using:python -m unittest discover -s $dir -p (Split-Path $file -Leaf) 2>&1
    [pscustomobject]@{ File = $file; Status = $LASTEXITCODE; Output = ($ran -join "`n") }
}
$failures = 0
foreach ($result in $results) {
    if ($result.Status -eq 0) { Write-Host "pass $($result.File)"; continue }
    $failures++
    Write-Host "FAIL $($result.File)"
    Write-Host $result.Output
}
# Off Windows this would repeat the Linux run wsl/tests/run.sh already does.
if ($IsWindows) {
    & $python -B (Join-Path $PSScriptRoot '../../tests/dt/dt_platform_test.py') -v
    if ($LASTEXITCODE -ne 0) { $failures++ }
    & $python -X utf8 -B -I (Join-Path $repo 'tests/terminal_bindings_test.py')
    if ($LASTEXITCODE -ne 0) { $failures++ }
}
if ($AllFrontends) {
    # WezTerm keeps its own transport gate; shared Linux policy runs once after it.
    # Desktop UAT remains a separate explicit operator action.
    $savedDistro = $env:WEZTERM_WSL_DISTRO
    try {
        $env:WEZTERM_WSL_DISTRO = $Distro
        & (Join-Path $repo 'wezterm/tests/run.ps1')
        if ($LASTEXITCODE -ne 0) { $failures++ }
    } finally { $env:WEZTERM_WSL_DISTRO = $savedDistro }
    $savedBridgeDistro = $env:BOOTSTRAP_TEST_DISTRO
    try {
        $env:BOOTSTRAP_TEST_DISTRO = $Distro
        & $python (Join-Path $PSScriptRoot 'wsl_bridge.py') -v
        if ($LASTEXITCODE -ne 0) { $failures++ }
    } finally { $env:BOOTSTRAP_TEST_DISTRO = $savedBridgeDistro }
    $linuxRoot = (& wsl.exe --distribution $Distro --exec wslpath -u $repo).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $linuxRoot.StartsWith('/')) { throw 'Cannot resolve the WSL checkout' }
    & wsl.exe --distribution $Distro --cd $linuxRoot --exec zsh -lic 'bash wsl/tests/run.sh'
    if ($LASTEXITCODE -ne 0) { $failures++ }
}
exit ([int]($failures -gt 0))
