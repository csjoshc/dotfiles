# External commands receive argument arrays, never interpolated shell source.
function Assert-BootstrapDistro {
    param([string]$Distro)
    if ([string]::IsNullOrWhiteSpace($Distro) -or $Distro.StartsWith('-') -or $Distro.Contains("`n") -or $Distro.Contains("`r")) {
        throw 'Distro must be a nonempty WSL distribution name.'
    }
}

function Ensure-BootstrapMirroredNetworking {
    param([switch]$DryRun)
    $path = Join-Path $env:USERPROFILE '.wslconfig'
    if (-not (Test-Path -LiteralPath $path)) {
        if ($DryRun) { Write-Host "DRY RUN create $path with WSL mirrored networking (restart required)"; return }
        Set-Content -LiteralPath $path -Value "[wsl2]`r`nnetworkingMode=mirrored`r`n" -Encoding utf8NoBOM
        Write-Host 'WSL mirrored networking configured; restart WSL to activate it.'
        return
    }
    $content = Get-Content -LiteralPath $path -Raw
    if ($content -match '(?im)^\s*networkingMode\s*=\s*mirrored\s*$') { return }
    if ($content -match '(?im)^\s*networkingMode\s*=') {
        Write-Host "WSL mirrored networking required for native qwen-38; preserved existing $path."
        return
    }
    if ($DryRun) { Write-Host "DRY RUN add mirrored networking to $path (restart required); existing settings preserved"; return }
    $newline = if ($content.Contains("`r`n")) { "`r`n" } else { "`n" }
    $section = [regex]::Match($content, '(?im)^\[wsl2\][ \t]*$')
    if ($section.Success) {
        $insertAt = $section.Index + $section.Length
        $updated = $content.Insert($insertAt, $newline + 'networkingMode=mirrored')
    }
    else {
        $updated = $content.TrimEnd("`r", "`n") + $newline + $newline + '[wsl2]' + $newline + 'networkingMode=mirrored' + $newline
    }
    Set-Content -LiteralPath $path -Value $updated -Encoding utf8NoBOM
    Write-Host 'WSL mirrored networking configured; restart WSL to activate it.'
}

function Assert-BootstrapPrimaryCheckout {
    param([string]$RepoRoot)
    if (-not (Test-Path -LiteralPath (Join-Path $RepoRoot '.git') -PathType Leaf)) { return }
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
        throw 'Git is required to verify the primary checkout before updating live configuration.'
    }
    $directories = @(& git -C $RepoRoot rev-parse --path-format=absolute --git-dir --git-common-dir 2>$null)
    if ($LASTEXITCODE -ne 0 -or $directories.Count -ne 2 -or
        -not [string]::Equals($directories[0], $directories[1], [StringComparison]::OrdinalIgnoreCase)) {
        throw 'Run setup from the primary checkout; a linked worktree must not own live configuration.'
    }
}

# Each entry is one guard the Windows Git hooks exec by name from $HOME/.config/git.
function Get-BootstrapWindowsGitGuardPaths {
    param([string]$RepoRoot)
    if ([string]::IsNullOrWhiteSpace($env:USERPROFILE)) { throw 'USERPROFILE is missing; cannot locate the Windows Git guard path.' }
    @(
        [pscustomobject]@{
            Label = 'branch guard'
            Source = Join-Path $RepoRoot 'bin/guard/protect-branches.sh'
            Link = Join-Path $env:USERPROFILE '.config/git/protect-branches'
            Staged = Join-Path $env:USERPROFILE '.config/git/dotfiles-guards/protect-branches.sh'
        },
        [pscustomobject]@{
            Label = 'ref guard'
            Source = Join-Path $RepoRoot 'bin/guard/protect-refs.sh'
            Link = Join-Path $env:USERPROFILE '.config/git/protect-refs'
            Staged = Join-Path $env:USERPROFILE '.config/git/dotfiles-guards/protect-refs.sh'
        },
        [pscustomobject]@{
            Label = 'agent-trailer guard'
            Source = Join-Path $RepoRoot 'bin/guard/reject-agent-trailer.sh'
            Link = Join-Path $env:USERPROFILE '.config/git/reject-agent-trailer'
            Staged = Join-Path $env:USERPROFILE '.config/git/dotfiles-guards/reject-agent-trailer.sh'
        }
    )
}

function Test-BootstrapWslCheckout {
    param([string]$RepoRoot)
    $RepoRoot -match '^\\\\wsl(?:\.localhost|\$)\\'
}

function Test-BootstrapSameFile {
    param([string]$Left, [string]$Right)
    if (-not (Test-Path -LiteralPath $Left -PathType Leaf) -or -not (Test-Path -LiteralPath $Right -PathType Leaf)) { return $false }
    (Get-FileHash -LiteralPath $Left -Algorithm SHA256).Hash -eq
        (Get-FileHash -LiteralPath $Right -Algorithm SHA256).Hash
}

function Assert-BootstrapWindowsGitStage {
    param($Guard)
    $directory = Split-Path -Parent $Guard.Staged
    $directoryItem = Get-Item -LiteralPath $directory -Force -ErrorAction SilentlyContinue
    if ($directoryItem -and ($directoryItem.LinkType -or -not $directoryItem.PSIsContainer)) {
        throw "Windows Git guard staging directory is not a real directory; preserved: $directory"
    }
    $stageItem = Get-Item -LiteralPath $Guard.Staged -Force -ErrorAction SilentlyContinue
    if ($stageItem -and ($stageItem.LinkType -or $stageItem.PSIsContainer)) {
        throw "Windows Git guard staging path is not a regular file; preserved: $($Guard.Staged)"
    }
}

function Get-BootstrapWindowsGitGuardState {
    param([string]$RepoRoot, $Guard)
    $gitMetadata = Get-Item -LiteralPath (Join-Path $RepoRoot '.git') -Force -ErrorAction SilentlyContinue
    if (-not $gitMetadata -or -not $gitMetadata.PSIsContainer) { return 'not-primary' }
    if (-not (Test-Path -LiteralPath $Guard.Source -PathType Leaf)) { throw "Git guard is missing: $($Guard.Source)" }
    $item = Get-Item -LiteralPath $Guard.Link -Force -ErrorAction SilentlyContinue
    if (-not $item) { return 'missing' }
    if ($item.LinkType -ne 'SymbolicLink') { return 'drift' }
    $linkTargets = @($item.Target)
    if ($linkTargets.Count -ne 1 -or -not $linkTargets[0]) { return 'drift' }
    $linkTarget = [string]$linkTargets[0]
    # A relative target follows the checkout; an absolute one is drift, like a foreign whole-store link.
    $rooted = [IO.Path]::IsPathRooted($linkTarget)
    if (-not $rooted) { $linkTarget = Join-Path (Split-Path -Parent $Guard.Link) $linkTarget }
    try { $target = [IO.Path]::GetFullPath($linkTarget) }
    catch { return 'drift' }
    $source = [IO.Path]::GetFullPath($Guard.Source)
    if (Test-BootstrapWslCheckout -RepoRoot $RepoRoot) {
        $staged = [IO.Path]::GetFullPath($Guard.Staged)
        if ([string]::Equals($target, $staged, [StringComparison]::OrdinalIgnoreCase)) {
            $stagedItem = Get-Item -LiteralPath $Guard.Staged -Force -ErrorAction SilentlyContinue
            if (-not $stagedItem) { return 'staged-missing' }
            if ($stagedItem.LinkType -or $stagedItem.PSIsContainer) { return 'drift' }
            if (Test-BootstrapSameFile -Left $Guard.Source -Right $Guard.Staged) { return 'ready' }
            return 'staged-stale'
        }
    }
    if (-not [string]::Equals($target, $source, [StringComparison]::OrdinalIgnoreCase)) {
        # The guard moves in PRs 297/298 left dangling links in existing Windows profiles.
        foreach ($retired in @('git/guard', 'utils/bin/guard')) {
            $previous = [IO.Path]::GetFullPath((Join-Path $RepoRoot "$retired/$([IO.Path]::GetFileName($source))"))
            if ([string]::Equals($target, $previous, [StringComparison]::OrdinalIgnoreCase)) { return 'retired' }
        }
        if (Test-BootstrapWslCheckout -RepoRoot $RepoRoot) {
            $oldCheckout = [IO.Path]::GetFullPath((Join-Path $env:USERPROFILE "dotfiles/bin/guard/$([IO.Path]::GetFileName($source))"))
            if ([string]::Equals($target, $oldCheckout, [StringComparison]::OrdinalIgnoreCase)) { return 'retired' }
        }
        return 'drift'
    }
    if (-not $rooted) { return 'ready' }
    # A checkout on another drive (CI runs the repo from D:, the profile is on C:) has no relative
    # path to the profile, so that absolute link is the only possible one and counts as ready.
    try { $relative = [IO.Path]::GetRelativePath((Split-Path -Parent $Guard.Link), $Guard.Source) }
    catch { return 'absolute' }
    if ([IO.Path]::IsPathRooted($relative)) { return 'ready' }
    'absolute'
}

function Ensure-BootstrapWindowsGitGuard {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    $guards = Get-BootstrapWindowsGitGuardPaths -RepoRoot $RepoRoot
    if ((Get-BootstrapWindowsGitGuardState -RepoRoot $RepoRoot -Guard $guards[0]) -eq 'not-primary') {
        if ($Status) { Write-Host 'Windows Git guards: not-primary (manage links from the primary checkout)'; return }
        Write-Host 'SKIPPED Windows Git guard links from a worktree; bootstrap from the primary checkout to manage them.'
        return
    }
    foreach ($guard in $guards) {
        $state = Get-BootstrapWindowsGitGuardState -RepoRoot $RepoRoot -Guard $guard
        if ($Status) { Write-Host "Windows Git $($guard.Label): $state ($($guard.Link))"; continue }
        if ($state -eq 'ready') { continue }
        # Anything that is not this guard's own link belongs to the owner: report it, never replace it.
        if ($state -eq 'drift') { throw "Windows Git guard destination exists and differs; preserved: $($guard.Link)" }
        $useStaged = Test-BootstrapWslCheckout -RepoRoot $RepoRoot
        if ($useStaged) {
            Assert-BootstrapWindowsGitStage -Guard $guard
            $stageExists = Test-Path -LiteralPath $guard.Staged -PathType Leaf
            if ($stageExists -and $state -notin @('staged-stale') -and
                -not (Test-BootstrapSameFile -Left $guard.Source -Right $guard.Staged)) {
                throw "Windows Git guard staging path exists and differs; preserved: $($guard.Staged)"
            }
        }
        $linkSource = if ($useStaged) { $guard.Staged } else { $guard.Source }
        $relativeTarget = [IO.Path]::GetRelativePath((Split-Path -Parent $guard.Link), $linkSource)
        $relink = $state -in @('absolute', 'retired', 'staged-stale', 'staged-missing')
        if ($relink) { $word = 'relink'; $done = 'RELINKED' } else { $word = 'link'; $done = 'LINKED' }
        if ($DryRun) { Write-Host "DRY RUN $word Windows Git $($guard.Label) $($guard.Link) -> $relativeTarget"; continue }
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $guard.Link) | Out-Null
        if ($useStaged) {
            $stageDirectory = Split-Path -Parent $guard.Staged
            if (-not (Test-Path -LiteralPath $stageDirectory -PathType Container)) {
                New-Item -ItemType Directory -Force -Path $stageDirectory | Out-Null
            }
            if (-not (Test-BootstrapSameFile -Left $guard.Source -Right $guard.Staged)) {
                $stagedCopy = "$($guard.Staged).$([guid]::NewGuid().ToString('N')).tmp"
                try {
                    Copy-Item -LiteralPath $guard.Source -Destination $stagedCopy
                    Move-Item -LiteralPath $stagedCopy -Destination $guard.Staged -Force
                }
                finally { Remove-Item -LiteralPath $stagedCopy -Force -ErrorAction SilentlyContinue }
            }
        }
        # Create the replacement before removing this checkout's absolute or retired link.
        $staged = "$($guard.Link).$([guid]::NewGuid().ToString('N')).tmp"
        try {
            New-Item -ItemType SymbolicLink -Path $staged -Target $relativeTarget | Out-Null
            if ($relink) { Remove-Item -LiteralPath $guard.Link -Force }
            Move-Item -LiteralPath $staged -Destination $guard.Link
        }
        catch {
            Remove-Item -LiteralPath $staged -Force -ErrorAction SilentlyContinue
            throw "Could not $word the Windows Git $($guard.Label) at $($guard.Link): $($_.Exception.Message)"
        }
        if ((Get-BootstrapWindowsGitGuardState -RepoRoot $RepoRoot -Guard $guard) -ne 'ready') { throw "Windows Git guard link did not resolve: $($guard.Link)" }
        Write-Host "$done Windows Git $($guard.Label) $($guard.Link) -> $relativeTarget"
    }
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
