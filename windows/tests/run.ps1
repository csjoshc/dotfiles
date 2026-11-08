#Requires -Version 7.0
param([switch]$AllFrontends, [string]$Distro = 'Ubuntu-24.04')
$ErrorActionPreference = 'Stop'
# Deterministic syntax gate: every PowerShell script parses before any test runs.
foreach ($script in @(Get-ChildItem (Join-Path $PSScriptRoot '..'), (Join-Path $PSScriptRoot '../../tests/terminal') -Recurse -Filter '*.ps1')) {
    $errors = $null
    [System.Management.Automation.Language.Parser]::ParseFile($script.FullName, [ref]$null, [ref]$errors) | Out-Null
    if ($errors.Count) {
        $messages = ($errors | Select-Object -First 3 | ForEach-Object { $_.Message }) -join '; '
        Write-Host "syntax error in $($script.FullName): $messages"
        exit 1
    }
}
python -m unittest discover -s $PSScriptRoot -p 'test_*.py' -v
$failures = [int]($LASTEXITCODE -ne 0)
python -m unittest discover -s (Join-Path $PSScriptRoot '../../tests/terminal/unit') -p 'test_*.py' -v
if ($LASTEXITCODE -ne 0) { $failures++ }
# Off Windows this would repeat the Linux run wsl/tests/run.sh already does.
if ($IsWindows) {
    python -B (Join-Path $PSScriptRoot '../../tests/dt/dt_platform_test.py') -v
    if ($LASTEXITCODE -ne 0) { $failures++ }
}
if ($AllFrontends) {
    # Shared Linux policy runs once; each native frontend keeps its own transport gate.
    # Desktop UAT remains a separate explicit operator action.
    $root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
    $savedDistro = $env:WEZTERM_WSL_DISTRO
    try {
        $env:WEZTERM_WSL_DISTRO = $Distro
        & (Join-Path $root 'wezterm/tests/run.ps1')
        if ($LASTEXITCODE -ne 0) { $failures++ }
    } finally { $env:WEZTERM_WSL_DISTRO = $savedDistro }
    $savedBridgeDistro = $env:BOOTSTRAP_TEST_DISTRO
    try {
        $env:BOOTSTRAP_TEST_DISTRO = $Distro
        & python (Join-Path $PSScriptRoot 'wsl_bridge.py') -v
        if ($LASTEXITCODE -ne 0) { $failures++ }
    } finally { $env:BOOTSTRAP_TEST_DISTRO = $savedBridgeDistro }
    $linuxRoot = (& wsl.exe --distribution $Distro --exec wslpath -u $root).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $linuxRoot.StartsWith('/')) { throw 'Cannot resolve the WSL checkout' }
    & wsl.exe --distribution $Distro --cd $linuxRoot --exec zsh -lic 'bash wsl/tests/run.sh'
    if ($LASTEXITCODE -ne 0) { $failures++ }
}
exit ([int]($failures -gt 0))
