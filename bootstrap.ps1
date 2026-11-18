#Requires -Version 7.3
<# Windows host setup. Development tools and dotfiles are owned by WSL2.
Run from PowerShell 7: ./bootstrap.ps1 [-DryRun] [-SkipApps] [-NoPackages] [-NoSync] [-LocalLlm]
The pack, vault and hooks switches run the Linux dt verbs (dt pack, dt vault, dt hooks) in WSL.
WSL must already be initialized; this script never resets or converts a distro.
#>
[CmdletBinding()]
param(
    [switch]$DryRun,
    [string]$Distro = 'Ubuntu-24.04',
    [switch]$NoSync,
    [switch]$NoPackages,
    [switch]$LocalLlm,
    [switch]$SkipApps,
    [string]$AddPack,
    [string]$RemovePack,
    [string]$Order,
    [string]$AddVault,
    [string]$CaptureVault,
    [string]$RemoveVault,
    [switch]$Update,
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
    $standalone = @([bool]$RemovePack, [bool]$AddVault, [bool]$CaptureVault, [bool]$RemoveVault).Where({ $_ }).Count
    if ($standalone -gt 1 -or ($standalone -and ($AddPack -or $NoSync -or $NoPackages -or $LocalLlm -or $SkipApps -or $GitHooks -or $AgentHooks))) {
        throw 'RemovePack and vault actions run alone (with Distro and optional DryRun).'
    }
    if (-not $DryRun) { Assert-BootstrapPrimaryCheckout -RepoRoot $PSScriptRoot }
    if ($LocalLlm) { Ensure-BootstrapMirroredNetworking -DryRun:$DryRun }
    $appsModule = Join-Path $PSScriptRoot 'windows/lib/apps.ps1'
    if (Test-Path -LiteralPath $appsModule) {
        . $appsModule
        if (-not $DryRun -and ($AddVault -or (-not $standalone -and -not $SkipApps))) {
            Assert-BootstrapObsidianClosed
        }
    }
    Assert-BootstrapWsl -Distro $Distro
    $linuxRepo = ConvertTo-BootstrapWslPath -Distro $Distro -Path $PSScriptRoot
    $setupFlags = @()
    if ($NoSync) { $setupFlags += '--no-sync' }
    if ($NoPackages) { $setupFlags += '--no-packages' }
    if ($AgentHooks) { $setupFlags += '--agent-hooks' }
    if ($LocalLlm) { $setupFlags += '--local-llm' }
    $dry = @(if ($DryRun) { '--dry-run' })
    # The admin switches are Linux dt verbs; dt pack add registers the pack, then runs bootstrap-wsl.sh itself.
    $dt = @('python3', '-B', "$linuxRepo/utils/tools/dt.py")
    $linuxCommand = if ($RemovePack) { $dt + @('pack', 'remove', $RemovePack) + $dry }
    elseif ($AddVault -or $CaptureVault -or $RemoveVault) {
        $action, $path = if ($AddVault) { 'add', $AddVault } elseif ($CaptureVault) { 'capture', $CaptureVault } else { 'remove', $RemoveVault }
        $dt + @('vault', $action, (ConvertTo-BootstrapWslPath -Distro $Distro -Path $path)) + @(if ($Update) { '--update' }) + $dry
    }
    elseif ($AddPack) {
        $dt + @('pack', 'add', (ConvertTo-BootstrapWslPath -Distro $Distro -Path $AddPack)) +
            @(if ($Order) { '--order', $Order }) + $dry + $setupFlags
    }
    else { @('bash', "$linuxRepo/bootstrap-wsl.sh") + $dry + $setupFlags }
    # Windows drops the Importer plugin from vault seeds, comparisons and engine status.
    $skipArg = 'BOOTSTRAP_SKIP_PLUGINS=' + ($script:BootstrapObsidianSkippedPlugins -join ',')
    $removeArg = 'BOOTSTRAP_REMOVE_PLUGINS=' + ($script:BootstrapObsidianRemovedPlugins -join ',')
    $wslPrefix = @('--distribution', $Distro, '--exec', 'env', $skipArg, $removeArg, 'BOOTSTRAP_WSL_WINDOWS_HOST=1')
    $linuxSteps = @(, $linuxCommand)
    if ($GitHooks) { $linuxSteps += , ($dt + @('hooks') + $dry) }
    foreach ($step in $linuxSteps) {
        $commandArgs = $wslPrefix + $step
        if ($DryRun) {
            Write-Host ('DRY RUN wsl.exe ' + (ConvertTo-Json -Compress -InputObject $commandArgs))
        }
        else {
            # Inherit the console so sudo prompts and install progress stay visible.
            $global:LASTEXITCODE = 0
            & wsl.exe @commandArgs
            $what = if ($step[0] -eq 'bash') { 'bootstrap' } else { "dt $($step[3])" }
            if ($LASTEXITCODE -ne 0) { throw "WSL $what failed (exit $LASTEXITCODE)." }
        }
    }
    if ($DryRun) { Write-Host 'Linux package/configuration plan: run the command above inside WSL for details.' }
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
        $weztermInstaller = Join-Path $PSScriptRoot 'windows/install-wezterm.ps1'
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
