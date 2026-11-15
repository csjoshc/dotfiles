#Requires -Version 7.3
# Read-only adapter for dt; setup stays in bootstrap.ps1.
[CmdletBinding()]
param([string]$Distro = 'Ubuntu-24.04')
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$PSNativeCommandArgumentPassing = 'Standard'
function Quote-Bash([string] $value) { return "'" + $value.Replace("'", "'\''") + "'" }
try {
    if (-not $IsWindows) { throw 'Run the Windows check in PowerShell on Windows; use dt inside WSL.' }
    $repo = Split-Path -Parent $PSScriptRoot
    . (Join-Path $PSScriptRoot 'lib/host.ps1')
    . (Join-Path $PSScriptRoot 'lib/apps.ps1')
    Assert-BootstrapDistro -Distro $Distro
    Assert-BootstrapWsl -Distro $Distro
    $linuxRepo = ConvertTo-BootstrapWslPath -Distro $Distro -Path $repo
    # A login shell supplies ~/.local/bin, where dt finds yq and herdr; wsl.exe --exec alone
    # does not, so a real host reads false drift that dt inside WSL does not.
    $linuxCommand = 'exec env -u DT_REPO -u DT_STATE -u DT_MANIFEST ' +
        'BOOTSTRAP_SKIP_PLUGINS=' + (Quote-Bash ($script:BootstrapObsidianSkippedPlugins -join ',')) + ' ' +
        'BOOTSTRAP_REMOVE_PLUGINS=' + (Quote-Bash ($script:BootstrapObsidianRemovedPlugins -join ',')) + ' ' +
        'BOOTSTRAP_WSL_WINDOWS_HOST=1 python3 -B ' + (Quote-Bash "$linuxRepo/utils/tools/dt.py")
    $commandArgs = @('--distribution', $Distro, '--exec', 'bash', '-lc', $linuxCommand)
    & wsl.exe @commandArgs
    $wslExit = $LASTEXITCODE
    if ($wslExit -ne 0) { Write-Host "DRIFT    WSL dt reported drift or unapplied configuration (exit $wslExit); run dt inside $Distro." }
    Ensure-BootstrapWindowsGitGuard -RepoRoot $repo -Status
    Invoke-BootstrapApps -RepoRoot $repo -Distro $Distro -Status
    if ($wslExit -ne 0) { exit 1 }
} catch {
    Write-Host "DRIFT    Windows host: $_"
    Write-Error -Message $_ -ErrorAction Continue
    exit 1
}
