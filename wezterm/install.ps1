# Windows install for the WezTerm config in this checkout. The Windows counterpart of the
# `wezterm` program in bootstrap.sh; nothing else in bootstrap runs on Windows.
#   1. winget installs WezTerm (nightly, the same channel bootstrap.sh pins) and Git if missing.
#   2. %USERPROFILE%\.config\wezterm becomes a directory junction to <checkout>\wezterm, so
#      editing the repo edits the live config. A junction needs no developer mode or admin, which
#      a symlink does. An existing real directory is moved aside, never deleted.
#      %USERPROFILE%\.config\herdr and \wsl become junctions to <checkout>\herdr and \wsl too: a
#      junction's `..` is lexical on Windows, so the config reaches those folders only through them.
#   3. A local.lua is created for per-machine overrides if there is none.
#   4. -AgentHooks: the Windows side of harness/claude.py (same managed.json data). Adds Claude Code's Notification (waiting),
#      StopFailure (error) and Stop (done) hooks running notify.ps1 to %USERPROFILE%\.claude\
#      settings.json, keeping everything already there; a backup is written first.
# Usage: pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1 [-DryRun] [-Check] [-AgentHooks]
#   -Check  read-only report; exits 1 when something is missing or points elsewhere.
# WSL setup (distro, zsh, hook links) is in BOM.md; this script does not touch WSL.
[CmdletBinding()]
param(
    [switch] $DryRun,
    [switch] $Check,
    [switch] $AgentHooks
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$target = Join-Path $HOME '.config\wezterm'
# Top-level folders the config climbs to with `..` (tests/repo/windows_reach_test.py holds this to the Lua).
$siblings = 'herdr', 'wsl'
$links = [ordered]@{ $target = $here }
foreach ($name in $siblings) { $links[(Join-Path $HOME ".config\$name")] = Join-Path (Split-Path -Parent $here) $name }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$problems = 0

# A feature worktree can disappear; it must never become the owner of live links or hooks.
if (-not $DryRun -and -not $Check) {
    $repoRoot = Split-Path -Parent $here
    . (Join-Path $repoRoot 'windows/lib/host.ps1')
    Assert-BootstrapPrimaryCheckout -RepoRoot $repoRoot
}

function Say($line) { Write-Output $line }
function Run($what, [scriptblock] $block) {
    if ($DryRun) { Say "[dry-run] $what" } else { Say $what; & $block }
}

# WezTerm reads this file first if it exists and would shadow the linked config.
$shadow = Join-Path $HOME '.wezterm.lua'

function Link-State($link, $want) {
    $item = Get-Item -LiteralPath $link -ErrorAction SilentlyContinue
    if (-not $item) { return 'MISSING' }
    if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
        $dest = ($item.Target | Select-Object -First 1)
        if ($dest -and ((Resolve-Path $dest).Path -eq (Resolve-Path $want).Path)) { return 'ok' }
        return "WRONG -> $dest"
    }
    return 'REPLACED (real directory)'
}

# A wrong link is removed, not moved: moving a junction moves the link, not the files.
function Ensure-Link($link, $want) {
    $state = Link-State $link $want
    if ($state -eq 'ok') { Say "ok       $link -> $want"; return }
    if ($state -ne 'MISSING') {
        $aside = "$link.pre-bootstrap.$stamp"
        Run "move     $link -> $aside" {
            $item = Get-Item -LiteralPath $link
            if ($item.LinkType) { $item.Delete() } else { Move-Item -LiteralPath $link -Destination $aside }
        }
    }
    Run "junction $link -> $want" {
        New-Item -ItemType Directory -Path (Split-Path -Parent $link) -Force | Out-Null
        New-Item -ItemType Junction -Path $link -Target $want | Out-Null
    }
}

# Claude Code hooks: event -> the notify.ps1 command for it. The events, command and matcher come
# from harness/managed.json, the same data harness/claude.py applies on macOS and WSL.
$settingsPath = Join-Path $HOME '.claude\settings.json'
$matcher = $null
$hookCommands = [ordered]@{}

# Only the hook paths need harness/managed.json, so link install and -Check work without it.
function Load-Managed {
    try {
        $managed = (Get-Content -LiteralPath (Join-Path $here '..\harness\managed.json') -Raw | ConvertFrom-Json).claude
        $checkout = Split-Path -Parent $here
        $notifyBase = $managed.notify.windows.command.Replace('{checkout}', $checkout)
        $script:matcher = $managed.notification_matcher
        foreach ($entry in $managed.notify.windows.events.PSObject.Properties) {
            $script:hookCommands[$entry.Name] = "$notifyBase $($entry.Value)"
        }
    } catch {
        throw "cannot read harness/managed.json: $($_.Exception.Message)"
    }
}

# Notification hooks only count inside the matcher group, so idle prompts never flag a pane.
function Want-Matcher($event) { if ($event -eq 'Notification') { return $matcher } return $null }

function Has-Hook($settings, $event, $cmd) {
    if (-not ($settings.PSObject.Properties.Name -contains 'hooks') -or $null -eq $settings.hooks) { return $false }
    if (-not ($settings.hooks.PSObject.Properties.Name -contains $event)) { return $false }
    $want = Want-Matcher $event
    foreach ($group in @($settings.hooks.$event)) {
        if ($want -and -not ($group.PSObject.Properties.Name -contains 'matcher' -and $group.matcher -eq $want)) { continue }
        if (-not ($group.PSObject.Properties.Name -contains 'hooks')) { continue }
        foreach ($hook in @($group.hooks)) { if ($hook.command -eq $cmd) { return $true } }
    }
    return $false
}

# Appends our hook as a new group, as harness/claude.py does; returns whether anything changed.
function Ensure-Hook($settings, $event, $cmd) {
    if (Has-Hook $settings $event $cmd) { return $false }
    if (-not ($settings.PSObject.Properties.Name -contains 'hooks') -or $null -eq $settings.hooks) {
        $settings | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{}) -Force
    }
    $groups = @()
    if ($settings.hooks.PSObject.Properties.Name -contains $event) { $groups = @($settings.hooks.$event) }
    $want = Want-Matcher $event
    if ($want) {
        # An older unmatched copy of our hook would still flag idle prompts; other tools' hooks stay.
        foreach ($old in $groups) {
            if ($old.PSObject.Properties.Name -contains 'matcher' -and $old.matcher -eq $want) { continue }
            # StrictMode throws on a foreign group without a hooks property.
            if (-not ($old.PSObject.Properties.Name -contains 'hooks')) { continue }
            $old.hooks = @(@($old.hooks) | Where-Object { $_.command -ne $cmd })
        }
        $groups = @($groups | Where-Object { -not ($_.PSObject.Properties.Name -contains 'hooks') -or @($_.hooks).Count -gt 0 })
    }
    $group = [ordered]@{}
    if ($want) { $group.matcher = $want }
    $group.hooks = @([pscustomobject]@{ type = 'command'; command = $cmd })
    $groups += [pscustomobject]$group
    $settings.hooks | Add-Member -NotePropertyName $event -NotePropertyValue $groups -Force
    return $true
}

if ($Check) {
    foreach ($exe in 'wezterm-gui', 'git') {
        if (Get-Command $exe -ErrorAction SilentlyContinue) { Say "ok       $exe on PATH" }
        else { Say "MISSING  $exe not on PATH"; $problems++ }
    }
    foreach ($link in $links.Keys) {
        $state = Link-State $link $links[$link]
        if ($state -eq 'ok') { Say "ok       $link -> $($links[$link])" } else { Say "$state  $link (want a junction to $($links[$link]))"; $problems++ }
    }
    if (Test-Path -LiteralPath $shadow) { Say "SHADOW   $shadow exists; WezTerm loads it instead of the linked config"; $problems++ }
    if (Test-Path -LiteralPath (Join-Path $target 'local.lua')) { Say "ok       local.lua present" } else { Say "note     no local.lua (optional)" }
    if (Test-Path -LiteralPath $settingsPath) {
        Load-Managed
        $settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
        foreach ($event in $hookCommands.Keys) {
            if (Has-Hook $settings $event $hookCommands[$event]) { Say "ok       Claude Code $event hook runs notify.ps1" }
            else { Say "MISSING  Claude Code $event hook (install.ps1 -AgentHooks)"; $problems++ }
        }
    } else { Say "note     no $settingsPath; start Claude Code once, then install.ps1 -AgentHooks" }
    exit ([int]($problems -gt 0))
}

if ($AgentHooks) {
    if (-not (Test-Path -LiteralPath $settingsPath)) {
        Say "skip     $settingsPath does not exist yet; start Claude Code once, then run this again"
        exit 0
    }
    Load-Managed
    # ConvertFrom-Json throws on invalid JSON, and $ErrorActionPreference stops us before any write.
    $settings = Get-Content -LiteralPath $settingsPath -Raw | ConvertFrom-Json
    $changed = $false
    foreach ($event in $hookCommands.Keys) {
        if (Ensure-Hook $settings $event $hookCommands[$event]) { $changed = $true }
    }
    if (-not $changed) { Say "ok       notify.ps1 hooks already in $settingsPath"; exit 0 }
    Run "hooks    add notify.ps1 to $settingsPath (backup: $settingsPath.pre-bootstrap.$stamp)" {
        Copy-Item -LiteralPath $settingsPath -Destination "$settingsPath.pre-bootstrap.$stamp"
        $settings | ConvertTo-Json -Depth 32 | Set-Content -LiteralPath $settingsPath -Encoding utf8
    }
    exit 0
}

$wingetCommand = Get-Command winget -ErrorAction SilentlyContinue
$winget = if ($wingetCommand) { $wingetCommand.Name } else {
    # The App Execution Alias directory can be absent from an inherited PATH.
    $alias = Join-Path $env:LOCALAPPDATA 'Microsoft/WindowsApps/winget.exe'
    if (Test-Path -LiteralPath $alias -PathType Leaf) { $alias }
}
if (-not $winget) {
    Say 'winget missing; install "App Installer" from the Microsoft Store, then re-run.'
    exit 1
}
# --exact and --accept-* keep winget from prompting; an already-installed package is a no-op.
if (-not (Get-Command wezterm-gui -ErrorAction SilentlyContinue)) {
    Run 'winget install --exact --id wez.wezterm.nightly --accept-source-agreements --accept-package-agreements' {
        & $winget install --exact --id wez.wezterm.nightly --accept-source-agreements --accept-package-agreements
        if ($LASTEXITCODE -ne 0) { throw "WezTerm installation failed (winget exit $LASTEXITCODE)." }
    }
} else { Say 'ok       WezTerm installed' }
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
    Run 'winget install --exact --id Git.Git --accept-source-agreements --accept-package-agreements' {
        & $winget install --exact --id Git.Git --accept-source-agreements --accept-package-agreements
        if ($LASTEXITCODE -ne 0) { throw "Git installation failed (winget exit $LASTEXITCODE)." }
    }
} else { Say 'ok       git installed' }

foreach ($link in $links.Keys) { Ensure-Link $link $links[$link] }

if (Test-Path -LiteralPath $shadow) {
    Say "SHADOW   $shadow exists; WezTerm loads it instead of the linked config. Move it into local.lua."
    $problems++
}

$local = Join-Path $here 'local.lua'
if (-not (Test-Path -LiteralPath $local)) {
    Run "create   $local" {
        @(
            '-- Per-machine WezTerm overrides (untracked). Return a function that edits config.',
            'return function(config)',
            'end'
        ) | Set-Content -LiteralPath $local -Encoding utf8
    }
}

Say ''
Say 'Agent hooks: install.ps1 -AgentHooks wires Claude Code''s Notification, StopFailure and Stop hooks to'
Say "  pwsh -NoProfile -ExecutionPolicy Bypass -File `"$here\notify.ps1`" waiting|error|done"
Say 'Then open WezTerm; Alt+/ lists every shortcut.'
exit ([int]($problems -gt 0))
