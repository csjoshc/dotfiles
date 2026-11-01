#Requires -Version 7.3
# Opt-in real renderer acceptance. Launch Obsidian normally from Start/taskbar
# first, so the CLI cannot create a different launch path for this check.
param([string]$VaultId)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
. (Join-Path $repo 'windows/lib/host.ps1')
. (Join-Path $repo 'windows/lib/obsidian.ps1')
if (-not (Get-Process -Name Obsidian -ErrorAction SilentlyContinue)) {
    throw 'Launch Obsidian from its ordinary Start menu or taskbar icon before running acceptance.'
}
$registry = Get-Content -Raw -LiteralPath (Join-Path $env:APPDATA 'obsidian/obsidian.json') | ConvertFrom-Json -AsHashtable
if ($registry.cli -ne $true) { throw 'Obsidian CLI is not enabled; run bootstrap first.' }
$selected = @($registry.vaults.Keys | Where-Object { $registry.vaults[$_].open -eq $true })
if ($VaultId) {
    if ($VaultId -notin $selected) { throw 'Requested vault is not an ordinary startup vault.' }
    $selected = @($VaultId)
}
if (-not $selected.Count) { throw 'No ordinary startup vault is registered.' }
$command = Get-BootstrapObsidianExecutable -Cli
if (-not $command) { throw 'Native Obsidian CLI is not installed.' }
foreach ($id in $selected) {
    Assert-BootstrapObsidianRuntime -Command $command -VaultId $id -VaultPath $registry.vaults[$id].path
    Write-Host "OK native Obsidian renderer: $($registry.vaults[$id].path)"
}
