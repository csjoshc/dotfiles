# Windows counterpart of notify.sh: flag the calling WezTerm pane as waiting, failed (error) or done.
# A hook here has no tty to write escapes to and ConPTY strips OSC 1337, so the flag is a file
# per pane under $env:LOCALAPPDATA\wezterm-agent-status (see wezterm/lib/status_files.lua), which
# agent_status.lua reads on every tick. Silent no-op outside WezTerm, so hooks can call it anywhere.
#
# Usage: notify.ps1 waiting|error|done  (the pane this process runs in, from $env:WEZTERM_PANE)
#        notify.ps1 clear <pane id>     (drop the flag)
# Hook command: pwsh -NoProfile -ExecutionPolicy Bypass -File <checkout>\wezterm\notify.ps1 waiting
#
# Windows CLI verification (2026-10-22): waiting/done/clear writes were read back through the
# nightly WezTerm Lua status_files module. The rendered tab tint still needs GUI verification.
[CmdletBinding()]
param(
    [Parameter(Position = 0)] [string] $Verb,
    [Parameter(Position = 1)] [string] $PaneId
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'SilentlyContinue'

if ($Verb -notin @('waiting', 'error', 'done', 'clear')) { exit 0 }
if (-not $PaneId) { $PaneId = $env:WEZTERM_PANE }
if (-not $PaneId -or $PaneId -notmatch '^\d+$') { exit 0 }

$base = if ($env:WEZTERM_AGENT_STATUS_DIR) { $env:WEZTERM_AGENT_STATUS_DIR }
        elseif ($env:LOCALAPPDATA) { Join-Path $env:LOCALAPPDATA 'wezterm-agent-status' }
        else { Join-Path $HOME 'wezterm-agent-status' }
$path = Join-Path $base $PaneId

if ($Verb -eq 'clear') {
    Remove-Item -LiteralPath $path -Force
    exit 0
}

New-Item -ItemType Directory -Path $base -Force | Out-Null
# "<kind>:<unix ts>", the same value notify.sh puts in the agent_status user var. The timestamp
# makes a repeat of the same state a new value, so the tab re-flags.
$ts = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
# Write-then-rename so agent_status.lua never reads a half-written file.
$tmp = "$path.$PID.tmp"
[System.IO.File]::WriteAllText($tmp, "${Verb}:${ts}`n")
Move-Item -LiteralPath $tmp -Destination $path -Force
exit 0
