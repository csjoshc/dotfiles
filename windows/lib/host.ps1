# External commands receive argument arrays, never interpolated shell source.
function Get-BootstrapWindowsGitGuardPaths {
    param([string]$RepoRoot)
    if ([string]::IsNullOrWhiteSpace($env:USERPROFILE)) { throw 'USERPROFILE is missing; cannot locate the Windows Git guard path.' }
    [pscustomobject]@{
        Source = Join-Path $RepoRoot 'git/guard/protect-branches.sh'
        Link = Join-Path $env:USERPROFILE '.config/git/protect-branches'
    }
}

function Get-BootstrapWindowsGitGuardStatus {
    param([string]$RepoRoot)
    $paths = Get-BootstrapWindowsGitGuardPaths -RepoRoot $RepoRoot
    $gitMetadata = Get-Item -LiteralPath (Join-Path $RepoRoot '.git') -Force -ErrorAction SilentlyContinue
    if (-not $gitMetadata -or -not $gitMetadata.PSIsContainer) { return 'not-primary' }
    if (-not (Test-Path -LiteralPath $paths.Source -PathType Leaf)) { throw "Git branch guard is missing: $($paths.Source)" }
    $item = Get-Item -LiteralPath $paths.Link -Force -ErrorAction SilentlyContinue
    if (-not $item) { return 'missing' }
    if ($item.LinkType -ne 'SymbolicLink') { return 'drift' }
    $linkTargets = @($item.Target)
    if ($linkTargets.Count -ne 1 -or -not $linkTargets[0]) { return 'drift' }
    $linkTarget = [string]$linkTargets[0]
    if (-not [IO.Path]::IsPathRooted($linkTarget)) { $linkTarget = Join-Path (Split-Path -Parent $paths.Link) $linkTarget }
    try { $target = [IO.Path]::GetFullPath($linkTarget) }
    catch { return 'drift' }
    $source = [IO.Path]::GetFullPath($paths.Source)
    if ([string]::Equals($target, $source, [StringComparison]::OrdinalIgnoreCase)) { return 'ready' }
    $legacySource = [IO.Path]::GetFullPath((Join-Path $env:USERPROFILE 'bootstrap/git/guard/protect-branches.sh'))
    if ([string]::Equals($target, $legacySource, [StringComparison]::OrdinalIgnoreCase)) { return 'legacy' }
    'drift'
}

function Ensure-BootstrapWindowsGitGuard {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    $paths = Get-BootstrapWindowsGitGuardPaths -RepoRoot $RepoRoot
    $state = Get-BootstrapWindowsGitGuardStatus -RepoRoot $RepoRoot
    if ($state -eq 'not-primary') {
        if ($Status) { Write-Host 'Windows Git branch guard: not-primary (manage links from the primary checkout)'; return }
        Write-Host 'SKIPPED Windows Git guard link from a worktree; bootstrap from the primary checkout to manage it.'
        return
    }
    if ($Status) { Write-Host "Windows Git branch guard: $state ($($paths.Link))"; return }
    if ($state -eq 'ready') { return }
    if ($state -eq 'legacy') {
        if ($DryRun) { Write-Host "DRY RUN migrate Windows Git guard link from $($paths.Link)"; return }
        Remove-Item -LiteralPath $paths.Link -Force
        $state = 'missing'
    }
    if (Test-Path -LiteralPath $paths.Link) { throw "Windows Git guard destination exists and differs; preserved: $($paths.Link)" }
    $relativeTarget = [IO.Path]::GetRelativePath((Split-Path -Parent $paths.Link), $paths.Source)
    if ($DryRun) { Write-Host "DRY RUN link Windows Git guard $($paths.Link) -> $relativeTarget"; return }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $paths.Link) | Out-Null
    try { New-Item -ItemType SymbolicLink -Path $paths.Link -Target $relativeTarget | Out-Null }
    catch { throw "Could not link the Windows Git branch guard at $($paths.Link): $($_.Exception.Message)" }
    if ((Get-BootstrapWindowsGitGuardStatus -RepoRoot $RepoRoot) -ne 'ready') { throw "Windows Git guard link did not resolve: $($paths.Link)" }
    Write-Host "LINKED Windows Git branch guard $($paths.Link) -> $relativeTarget"
}

function Resolve-BootstrapHostExecutable {
    param([string]$Name)
    $command = Get-Command $Name -ErrorAction SilentlyContinue
    if ($command) { return $(if ($command.Source -and $command.CommandType -eq 'Application') { $command.Source } else { $command.Name }) }
    # Some Windows accounts omit the App Execution Alias directory from PATH.
    $alias = Join-Path $env:LOCALAPPDATA "Microsoft/WindowsApps/$Name"
    if (Test-Path -LiteralPath $alias -PathType Leaf) { return $alias }
    throw "$Name is missing. Install Microsoft App Installer and re-run bootstrap."
}

function Get-BootstrapObsidianExecutable {
    param([switch]$Cli)
    $name = if ($Cli) { 'Obsidian.com' } else { 'Obsidian.exe' }
    @((Join-Path $env:LOCALAPPDATA "Programs/Obsidian/$name"),
      (Join-Path $env:ProgramFiles "Obsidian/$name")) |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
}

# Plugins the Windows setup never enables: excalidraw stays per-vault (not in the layers),
# and the Importer plugin is excluded by request so it cannot raise the required Obsidian
# version. Mac keeps bootstrap defaults.
$script:BootstrapObsidianSkippedPlugins = @('obsidian-excalidraw-plugin')
# The shared engine removes these IDs from Windows vaults on update.
$script:BootstrapObsidianRemovedPlugins = @('obsidian-importer')

function Get-BootstrapObsidianMinimumVersion {
    param([string]$RepoRoot)
    $required = [version]'1.12.7'
    $skipped = @($script:BootstrapObsidianSkippedPlugins) + @($script:BootstrapObsidianRemovedPlugins)
    foreach ($manifest in Get-ChildItem -LiteralPath (Join-Path $RepoRoot 'obsidian/plugins') -Filter manifest.json -Recurse) {
        $data = Get-Content -Raw -LiteralPath $manifest.FullName | ConvertFrom-Json
        if ($data.id -and $data.id -in $skipped) { continue }
        $minimum = $data.minAppVersion
        if ($minimum -and [version]$minimum -gt $required) { $required = [version]$minimum }
    }
    $required
}

function Invoke-BootstrapCommand {
    param([string]$File, [string[]]$Arguments)
    $PSNativeCommandArgumentPassing = 'Standard'
    $global:LASTEXITCODE = 0
    $output = @(& $File @Arguments 2>&1)
    [pscustomobject]@{ Output = $output; ExitCode = $LASTEXITCODE }
}

function Assert-BootstrapWsl {
    param([string]$Distro)
    $help = "Run wsl --install -d $Distro, reboot if requested, then launch the distro once to create your Linux user. Re-run bootstrap afterward."
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { throw "WSL is missing. $help" }
    $result = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--list', '--verbose')
    if ($result.ExitCode -ne 0) { throw "WSL query failed (exit $($result.ExitCode)). $help" }
    $rows = ($result.Output -join "`n").Replace("`0", '')
    $pattern = '(?m)^\s*\*?\s*' + [regex]::Escape($Distro) + '\s+\S+\s+(\d+)\s*$'
    $match = [regex]::Match($rows, $pattern)
    if (-not $match.Success) { throw "Distribution '$Distro' is missing. $help" }
    if ($match.Groups[1].Value -ne '2') {
        throw "Distribution '$Distro' must use WSL2. Review wsl --set-version $Distro 2 and back up important files before converting."
    }
}

function ConvertTo-BootstrapWslPath {
    param([string]$Distro, [string]$Path)
    # Resolve relative Windows paths without requiring the destination to exist.
    $absolute = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path)
    $result = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec', 'wslpath', '-a', $absolute)
    if ($result.ExitCode -ne 0) { throw "wslpath failed (exit $($result.ExitCode)): $Path" }
    $converted = ($result.Output -join "`n").TrimEnd("`r", "`n")
    if (-not $converted.StartsWith('/') -or $converted.Contains("`n") -or $converted.Contains("`r")) { throw "wslpath returned an invalid Linux path: $Path" }
    $converted
}

function Install-BootstrapHostApps {
    param([string]$RepoRoot, [switch]$DryRun)
    $manifest = Get-Content -Raw -LiteralPath (Join-Path $RepoRoot 'windows/packages.json') | ConvertFrom-Json
    foreach ($app in $manifest.apps) {
        if ($DryRun) { Write-Host "DRY RUN ensure host app $($app.id) (preserve existing installs)"; continue }
        $winget = Resolve-BootstrapHostExecutable -Name winget.exe
        $query = Invoke-BootstrapCommand -File $winget -Arguments @('list', '--id', $app.id, '--exact', '--source', 'winget', '--accept-source-agreements', '--disable-interactivity')
        if ($query.ExitCode -eq 0) { Write-Host "PRESERVED $($app.id)"; continue }
        # APPINSTALLER_CLI_ERROR_NO_APPLICATIONS_FOUND, signed HRESULT.
        if ($query.ExitCode -ne -1978335212) { throw "winget query failed for $($app.id) (exit $($query.ExitCode))." }
        $result = Invoke-BootstrapCommand -File $winget -Arguments @('install', '--id', $app.id, '--exact', '--source', 'winget', '--no-upgrade', '--accept-package-agreements', '--accept-source-agreements', '--disable-interactivity')
        $result.Output | ForEach-Object { Write-Host $_ }
        if ($result.ExitCode -ne 0) { throw "winget install failed for $($app.id) (exit $($result.ExitCode))." }
        $verification = Invoke-BootstrapCommand -File $winget -Arguments @('list', '--id', $app.id, '--exact', '--source', 'winget', '--accept-source-agreements', '--disable-interactivity')
        if ($verification.ExitCode -ne 0) { throw "winget post-install verification failed for $($app.id) (exit $($verification.ExitCode))." }
    }
    $fontModule = Join-Path $RepoRoot 'windows/lib/fonts.ps1'
    if (Test-Path -LiteralPath $fontModule) {
        . $fontModule
        Install-BootstrapUserFont -DryRun:$DryRun
    }
}
