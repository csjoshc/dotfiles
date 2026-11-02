# Opt-in Windows adapter. Never launches Wave or changes the default terminal.
#Requires -Version 7.0
[CmdletBinding()]
param(
    [string]$Distro,
    [switch]$DryRun,
    [Alias('Check')][switch]$Status,
    [switch]$ReplaceOwned
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
. (Join-Path $repoRoot 'windows/lib/host.ps1')

if ($Status -and ($DryRun -or $ReplaceOwned)) { throw 'Status runs alone with optional Distro.' }
if (-not $Distro) {
    foreach ($name in @('BOOTSTRAP_WSL_DISTRO', 'WEZTERM_WSL_DISTRO')) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ($value) { $Distro = $value; break }
    }
}
if (-not $Distro) {
    $distros = @(Get-ChildItem 'HKCU:/Software/Microsoft/Windows/CurrentVersion/Lxss' -ErrorAction Stop |
        ForEach-Object { (Get-ItemProperty -LiteralPath $_.PSPath).DistributionName } |
        Where-Object { $_ -and $_ -notlike 'docker-desktop*' })
    if ($distros.Count -ne 1) { throw 'Specify -Distro: WSL distribution selection is ambiguous.' }
    $Distro = $distros[0]
}
if ([string]::IsNullOrWhiteSpace($Distro) -or $Distro.StartsWith('-') -or $Distro -match '[\x00-\x1f\x7f]') {
    throw 'Distro must be a nonempty WSL distribution name.'
}
Assert-BootstrapWsl -Distro $Distro
foreach ($executable in @('/usr/bin/zsh', '/usr/bin/python3')) {
    $result = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec', '/usr/bin/test', '-x', $executable)
    if ($result.ExitCode -ne 0) { throw "Missing WSL prerequisite $executable in $Distro" }
}
$fontNames = foreach ($key in @('HKCU:/Software/Microsoft/Windows NT/CurrentVersion/Fonts',
                                'HKLM:/Software/Microsoft/Windows NT/CurrentVersion/Fonts')) {
    if (Test-Path -LiteralPath $key) { (Get-ItemProperty -LiteralPath $key).PSObject.Properties.Name }
}
if (-not @($fontNames | Where-Object { $_ -like 'JetBrainsMono NF Regular*' -or $_ -like 'JetBrainsMonoNerdFont-Regular*' }).Count) {
    . (Join-Path $repoRoot 'windows/lib/fonts.ps1')
    Install-BootstrapUserFont -DryRun:$DryRun -Status:$Status
}

$candidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs/waveterm/Wave.exe'),
    (Join-Path $env:ProgramFiles 'waveterm/Wave.exe'),
    (Join-Path $env:ProgramFiles 'Wave/Wave.exe')
)
$waveExe = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $waveExe) {
    if ($Status) { throw 'Wave is missing (opt-in package CommandLine.Wave).' }
    if ($DryRun) { Write-Output 'DRY RUN install CommandLine.Wave 0.14.5 silently; do not launch' }
    else {
        $winget = Resolve-BootstrapHostExecutable -Name 'winget.exe'
        # Verified v0.14.5 MSI runAfterFinish requires UILevel >= 4; --silent prevents launch.
        $result = Invoke-BootstrapCommand -File $winget -Arguments @('install', '--id', 'CommandLine.Wave', '--exact',
            '--version', '0.14.5', '--source', 'winget', '--silent', '--no-upgrade', '--accept-package-agreements',
            '--accept-source-agreements', '--disable-interactivity')
        if ($result.ExitCode -ne 0) { throw "Wave install failed (exit $($result.ExitCode))." }
        $waveExe = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
        if (-not $waveExe) { throw 'Wave executable missing after installation.' }
    }
}
if ($waveExe) {
    $version = (Get-Item -LiteralPath $waveExe).VersionInfo.FileVersion
    if ($version -ne '0.14.5') { throw "Wave $version is unverified; this adapter targets 0.14.5. Existing install preserved." }
    Write-Output "ok Wave $version at $waveExe"
}

$legacy = if ($env:WAVETERM_HOME) { $env:WAVETERM_HOME } else { Join-Path $HOME '.waveterm' }
$configDir = if (Test-Path -LiteralPath (Join-Path $legacy 'wave.lock')) { Join-Path $legacy 'config' }
elseif ($env:WAVETERM_CONFIG_HOME) { $env:WAVETERM_CONFIG_HOME }
elseif ($env:XDG_CONFIG_HOME) { Join-Path $env:XDG_CONFIG_HOME 'waveterm' }
else { Join-Path $HOME '.config/waveterm' }
$configDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($configDir)
$deploymentRoot = Join-Path $env:LOCALAPPDATA 'dotfiles/wave'
# AppData may be unavailable through this host's WSL mount; keep runtime in the shared user home.
$runtimeRoot = Join-Path $HOME '.local/share/dotfiles/wave'
$deployArgs = @('-X', 'utf8', '-B', (Join-Path $PSScriptRoot 'deploy.py'), '--repo-root', $repoRoot, '--destination', $runtimeRoot)
if ($DryRun -or $Status) { $deployArgs += '--dry-run' }
$snapshot = & python @deployArgs
if ($LASTEXITCODE -ne 0 -or -not $snapshot) { throw 'Committed Wave runtime deployment failed.' }
$snapshot = [string]$snapshot
$linuxSnapshot = ConvertTo-BootstrapWslPath -Distro $Distro -Path $snapshot
if (-not $DryRun) {
    foreach ($asset in @('wave/wsl.zsh', 'wave/cli.py', 'wsl/terminal_target.py')) {
        $visible = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec',
            '/usr/bin/test', '-r', "$linuxSnapshot/$asset")
        if ($visible.ExitCode -ne 0) { throw "Deployed Wave asset is not readable inside WSL: $linuxSnapshot/$asset" }
    }
    $visible = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec',
        '/usr/bin/test', '-x', "$linuxSnapshot/wave/notify.sh")
    if ($visible.ExitCode -ne 0) { throw 'Deployed Wave notification adapter is not executable inside WSL.' }
}
$configArgs = @('-X', 'utf8', '-B', (Join-Path $PSScriptRoot 'config.py'), '--config-dir', $configDir, '--distro', $Distro,
    '--runtime-root', $linuxSnapshot)
if ($Status) { $configArgs += '--status' }
elseif ($DryRun) { $configArgs += '--dry-run' }
if ($ReplaceOwned) { $configArgs += '--replace-owned' }
$created = @('settings.json', 'connections.json', 'termthemes.json', 'widgets.json') |
    ForEach-Object { Join-Path $configDir $_ } | Where-Object { -not (Test-Path -LiteralPath $_) }
$configurationOutput = @(& python @configArgs)
$configExit = $LASTEXITCODE
$configurationOutput | Write-Output
if ($configExit -ne 0) { throw 'Wave configuration drift or conflict; existing values preserved where conflicting.' }

$launcher = Join-Path $deploymentRoot 'launch.ps1'
$launcherSource = Join-Path $snapshot 'wave/start.ps1'
if ($Status) {
    if (-not (Test-Path -LiteralPath $snapshot -PathType Container)) { throw "Wave runtime snapshot missing: $snapshot" }
    if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw "Wave launcher missing: $launcher" }
    if ([IO.File]::ReadAllText($launcher) -cne [IO.File]::ReadAllText($launcherSource)) { throw 'Wave launcher drift.' }
    Write-Output 'ok Wave trial configuration and runtime; native GUI acceptance remains pending'
    exit 0
}
if ($DryRun) { Write-Output "DRY RUN launcher $launcher; snapshot $snapshot"; exit 0 }
$launcherItem = Get-Item -LiteralPath $launcher -ErrorAction SilentlyContinue
if ($launcherItem -and $launcherItem.LinkType) { throw "Refusing linked launcher: $launcher" }
$launcherBackup = $null
if ($launcherItem -and [IO.File]::ReadAllText($launcher) -cne [IO.File]::ReadAllText($launcherSource)) {
    if (-not $ReplaceOwned) { throw "Existing launcher differs; preserved: $launcher" }
    $launcherBackup = "$launcher.pre-wave.$([DateTime]::UtcNow.ToString('yyyyMMddTHHmmssfffffffZ'))"
    Copy-Item -LiteralPath $launcher -Destination $launcherBackup
}
if (-not $launcherItem) { $created += $launcher }
Copy-Item -LiteralPath $launcherSource -Destination $launcher
$record = Join-Path $deploymentRoot 'installation.json'
$prior = if (Test-Path -LiteralPath $record) {
    if ((Get-Item -LiteralPath $record).LinkType) { throw "Refusing linked installation record: $record" }
    Get-Content -Raw -LiteralPath $record | ConvertFrom-Json -AsHashtable
} else { @{} }
$state = [ordered]@{
    source_commit = Split-Path $snapshot -Leaf
    snapshot = $snapshot
    config_directory = $configDir
    created = @(@($prior['created']) + @($created) | Where-Object { $_ } | Sort-Object -Unique)
    backups = @(@($prior['backups']) + @($configurationOutput | Where-Object { $_ -like 'BACKUP *' } |
        ForEach-Object { $_.Substring(7) }) | Where-Object { $_ } | Sort-Object -Unique)
    launcher_backups = @(@($prior['launcher_backups']) + @($launcherBackup) | Where-Object { $_ } | Sort-Object -Unique)
}
[IO.File]::WriteAllText($record, ($state | ConvertTo-Json -Depth 10) + "`n", [Text.UTF8Encoding]::new($false))
Write-Output "LIVE Wave trial assets from $(Split-Path $snapshot -Leaf); config $configDir"
Write-Output "Launch manually: pwsh -NoProfile -File `"$launcher`""
Write-Output 'Select the Dotfiles WSL widget. No Wave process was launched; GUI acceptance remains pending.'
