#Requires -Version 7.3
<# Windows host setup. Development tools and dotfiles are owned by WSL2.
Run from PowerShell 7: ./bootstrap.ps1 [-DryRun] [-SkipApps] [-NoPackages] [-NoSync]
WSL must already be initialized; this script never resets or converts a distro.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [string]$Distro = 'Ubuntu-24.04',
    [switch]$NoSync,
    [switch]$NoPackages,
    [switch]$SkipApps,
    [string]$AddPack,
    [string]$RemovePack,
    [string]$Order,
    [string]$AddVault,
    [string]$CaptureVault,
    [string]$RemoveVault,
    [switch]$Update,
    [switch]$Secrets,
    [switch]$GitHooks,
    [switch]$AgentHooks
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$PSNativeCommandArgumentPassing = 'Standard'
try {
    if (-not $IsWindows) { throw 'Run bootstrap.ps1 in PowerShell 7.3+ on Windows; use bootstrap-wsl.sh inside WSL.' }
    . (Join-Path $PSScriptRoot 'windows/lib/host.ps1')
    Assert-BootstrapDistro -Distro $Distro
    foreach ($key in 'AddPack', 'RemovePack', 'AddVault', 'CaptureVault', 'RemoveVault', 'Order') {
        if ($PSBoundParameters.ContainsKey($key) -and [string]::IsNullOrWhiteSpace($PSBoundParameters[$key])) {
            throw "$key needs a nonempty value."
        }
    }
    if ($Order -and (-not $AddPack -or $Order -notmatch '^[0-9]{2}$')) { throw 'Order needs AddPack and exactly two digits.' }
    if ($Update -and -not $AddVault) { throw 'Update only goes with AddVault.' }
    $standalone = @([bool]$RemovePack, [bool]$AddVault, [bool]$CaptureVault, [bool]$RemoveVault, $Secrets).Where({ $_ }).Count
    if ($standalone -gt 1 -or ($standalone -and ($AddPack -or $NoSync -or $NoPackages -or $SkipApps -or $GitHooks -or $AgentHooks))) {
        throw 'RemovePack, vault actions and Secrets run alone (with Distro and optional DryRun).'
    }
    if (-not $DryRun) { Assert-BootstrapPrimaryCheckout -RepoRoot $PSScriptRoot }
    $appsModule = Join-Path $PSScriptRoot 'windows/lib/apps.ps1'
    if (Test-Path -LiteralPath $appsModule) {
        . $appsModule
        if (-not $DryRun -and ($AddVault -or (-not $standalone -and -not $SkipApps))) {
            Assert-BootstrapObsidianClosed
        }
    }
    Assert-BootstrapWsl -Distro $Distro
    $linuxRepo = ConvertTo-BootstrapWslPath -Distro $Distro -Path $PSScriptRoot
    $linuxArgs = @()
    if ($DryRun) { $linuxArgs += '--dry-run' }
    if ($NoSync) { $linuxArgs += '--no-sync' }
    if ($NoPackages) { $linuxArgs += '--no-packages' }
    foreach ($pair in @(@('AddPack', '--add-pack'), @('RemovePack', '--remove-pack'), @('Order', '--order'),
                        @('AddVault', '--add-vault'), @('CaptureVault', '--capture-vault'), @('RemoveVault', '--remove-vault'))) {
        $value = Get-Variable -Name $pair[0] -ValueOnly
        if ($value) {
            if ($pair[0] -in @('AddPack', 'AddVault', 'CaptureVault', 'RemoveVault')) {
                $value = ConvertTo-BootstrapWslPath -Distro $Distro -Path $value
            }
            $linuxArgs += @($pair[1], $value)
        }
    }
    if ($Update) { $linuxArgs += '--update' }
    if ($Secrets) { $linuxArgs += '--secrets' }
    if ($GitHooks) { $linuxArgs += '--git-hooks' }
    if ($AgentHooks) { $linuxArgs += '--agent-hooks' }
    # Windows drops the Importer plugin from vault seeds, comparisons and engine status.
    $skipArg = 'BOOTSTRAP_SKIP_PLUGINS=' + ($script:BootstrapObsidianSkippedPlugins -join ',')
    $removeArg = 'BOOTSTRAP_REMOVE_PLUGINS=' + ($script:BootstrapObsidianRemovedPlugins -join ',')
    $commandArgs = @('--distribution', $Distro, '--exec', 'env', $skipArg, $removeArg,
                     'BOOTSTRAP_WSL_WINDOWS_HOST=1', 'bash', "$linuxRepo/bootstrap-wsl.sh") + $linuxArgs
    if ($DryRun) {
        Write-Host ('DRY RUN wsl.exe ' + (ConvertTo-Json -Compress -InputObject $commandArgs))
        Write-Host 'Linux package/configuration plan: run bootstrap-wsl.sh --dry-run inside WSL for details.'
    }
    else {
        # Inherit the console so sudo prompts and install progress stay visible.
        $global:LASTEXITCODE = 0
        & wsl.exe @commandArgs
        if ($LASTEXITCODE -ne 0) { throw "WSL bootstrap failed (exit $LASTEXITCODE)." }
    }
    if (-not $standalone) {
        Ensure-BootstrapWindowsGitGuard -RepoRoot $PSScriptRoot -DryRun:$DryRun
    }
    if ($AddVault -and (Test-Path -LiteralPath $appsModule)) {
        Invoke-BootstrapObsidianVaults -RepoRoot $PSScriptRoot -Distro $Distro -VaultPath $AddVault -RegisterOnly -DryRun:$DryRun
    }
    if (-not $standalone -and -not $SkipApps) {
        Install-BootstrapHostApps -RepoRoot $PSScriptRoot -DryRun:$DryRun
    }
    # App configuration follows the successful Linux foundation.
    if ((-not $standalone) -and -not $SkipApps -and (Test-Path -LiteralPath $appsModule)) {
        Invoke-BootstrapApps -RepoRoot $PSScriptRoot -Distro $Distro -DryRun:$DryRun
    }
    # WezTerm's installer owns its package, config junction and local.lua. It runs last because
    # it exits 1 on a shadow ~/.wezterm.lua, which must not skip the app configuration above.
    if (-not $standalone -and -not $SkipApps) {
        $weztermInstaller = Join-Path $PSScriptRoot 'wezterm/install.ps1'
        if ($DryRun) {
            Write-Host "DRY RUN configure native WezTerm via $weztermInstaller"
        } else {
            if (-not (Test-Path -LiteralPath $weztermInstaller -PathType Leaf)) {
                throw "WezTerm installer missing: $weztermInstaller"
            }
            $global:LASTEXITCODE = 0
            & $weztermInstaller
            if ($LASTEXITCODE -ne 0) { throw "WezTerm installation failed (exit $LASTEXITCODE)." }
        }
    }
} catch {
    Write-Error -Message $_ -ErrorAction Continue
    exit 1
}
