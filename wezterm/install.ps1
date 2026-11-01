# Windows install for the WezTerm config in this checkout. The Windows counterpart of the
# `wezterm` program in bootstrap.sh; nothing else in bootstrap runs on Windows.
#   1. winget installs WezTerm (nightly, the same channel bootstrap.sh pins) and Git if missing.
#   2. %USERPROFILE%\.config\wezterm becomes a directory junction to <checkout>\wezterm, so
#      editing the repo edits the live config. A junction needs no developer mode or admin, which
#      a symlink does. An existing real directory is moved aside, never deleted.
#   3. A local.lua is created for per-machine overrides if there is none.
#   4. -AgentHooks: the Windows agent-hooks.sh. Adds Claude Code's Notification (waiting),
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
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$problems = 0

function Say($line) { Write-Output $line }
function Run($what, [scriptblock] $block) {
    if ($DryRun) { Say "[dry-run] $what" } else { Say $what; & $block }
}

# WezTerm reads this file first if it exists and would shadow the linked config.
$shadow = Join-Path $HOME '.wezterm.lua'

function Link-State {
    $item = Get-Item -LiteralPath $target -ErrorAction SilentlyContinue
    if (-not $item) { return 'MISSING' }
    if ($item.LinkType -in @('Junction', 'SymbolicLink')) {
        $dest = ($item.Target | Select-Object -First 1)
        if ($dest -and ((Resolve-Path $dest).Path -eq (Resolve-Path $here).Path)) { return 'ok' }
        return "WRONG -> $dest"
    }
    return 'REPLACED (real directory)'
}

# Claude Code hooks: event -> the notify.ps1 command for it. Same three events as agent-hooks.sh.
$settingsPath = Join-Path $HOME '.claude\settings.json'
$notify = Join-Path $here 'notify.ps1'
$hookCommands = [ordered]@{
    Notification = "pwsh -NoProfile -ExecutionPolicy Bypass -File `"$notify`" waiting"
    StopFailure  = "pwsh -NoProfile -ExecutionPolicy Bypass -File `"$notify`" error"
    Stop         = "pwsh -NoProfile -ExecutionPolicy Bypass -File `"$notify`" done"
}

function Has-Hook($settings, $event, $cmd) {
    if (-not ($settings.PSObject.Properties.Name -contains 'hooks') -or $null -eq $settings.hooks) { return $false }
    if (-not ($settings.hooks.PSObject.Properties.Name -contains $event)) { return $false }
    foreach ($group in @($settings.hooks.$event)) {
        foreach ($hook in @($group.hooks)) { if ($hook.command -eq $cmd) { return $true } }
    }
    return $false
}

# Appends our hook as a new group, as agent-hooks.sh does; returns whether anything changed.
function Ensure-Hook($settings, $event, $cmd) {
    if (Has-Hook $settings $event $cmd) { return $false }
    if (-not ($settings.PSObject.Properties.Name -contains 'hooks') -or $null -eq $settings.hooks) {
        $settings | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{}) -Force
    }
    $groups = @()
    if ($settings.hooks.PSObject.Properties.Name -contains $event) { $groups = @($settings.hooks.$event) }
    $groups += [pscustomobject]@{ hooks = @([pscustomobject]@{ type = 'command'; command = $cmd }) }
    $settings.hooks | Add-Member -NotePropertyName $event -NotePropertyValue $groups -Force
    return $true
}

if ($Check) {
    foreach ($exe in 'wezterm-gui', 'git') {
        if (Get-Command $exe -ErrorAction SilentlyContinue) { Say "ok       $exe on PATH" }
        else { Say "MISSING  $exe not on PATH"; $problems++ }
    }
    $state = Link-State
    if ($state -eq 'ok') { Say "ok       $target -> $here" } else { Say "$state  $target (want a junction to $here)"; $problems++ }
    if (Test-Path -LiteralPath $shadow) { Say "SHADOW   $shadow exists; WezTerm loads it instead of the linked config"; $problems++ }
    if (Test-Path -LiteralPath (Join-Path $target 'local.lua')) { Say "ok       local.lua present" } else { Say "note     no local.lua (optional)" }
    if (Test-Path -LiteralPath $settingsPath) {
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

$state = Link-State
if ($state -eq 'ok') {
    Say "ok       $target -> $here"
} else {
    if ($state -ne 'MISSING') {
        $aside = "$target.pre-bootstrap.$stamp"
        Run "move     $target -> $aside" {
            # A wrong junction is removed, not moved: moving a junction moves the link, not the files.
            $item = Get-Item -LiteralPath $target
            if ($item.LinkType) { $item.Delete() } else { Move-Item -LiteralPath $target -Destination $aside }
        }
    }
    Run "junction $target -> $here" {
        New-Item -ItemType Directory -Path (Split-Path -Parent $target) -Force | Out-Null
        New-Item -ItemType Junction -Path $target -Target $here | Out-Null
    }
}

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
