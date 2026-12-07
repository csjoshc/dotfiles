# The Windows Rex client serves its own keymap from %APPDATA%\rex\init.lua and ignores the one the
# WSL server serves, so rex/init.lua never reaches it (rex/client-keys.lua says why).

function Set-BootstrapRexKeymap {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    $exe = Join-Path $env:LOCALAPPDATA 'Superlogical/Rex/rex.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        if ($Status) { Write-Host 'PRESERVED Rex client keymap: Rex client not installed' }
        else { Write-Host 'skip     rex.keymap (Windows client not installed)' }
        return
    }
    $path = Join-Path $env:APPDATA 'rex/init.lua'
    # link-ok: the client keymap is authored beside the WSL server's and copied out by this install.
    $desired = [IO.File]::ReadAllText((Join-Path $RepoRoot 'rex/client-keys.lua'))
    if (Test-Path -LiteralPath $path) {
        $file = Get-Item -LiteralPath $path
        if ($file.LinkType) { throw "Refusing to replace linked Rex config: $path" }
        if ([IO.File]::ReadAllText($path) -ceq $desired) { Write-Host "ok       rex.keymap: $path"; return }
        if ($Status) { throw "Rex client keymap differs: $path; rerun bootstrap.ps1" }
        if ($DryRun) { Write-Host "DRY RUN write $path"; return }
        Copy-Item -LiteralPath $path -Destination "$path.pre-bootstrap.$([DateTime]::UtcNow.ToString('yyyyMMddHHmmssfffffff'))"
    } else {
        if ($Status) { throw "Rex client keymap missing: $path; rerun bootstrap.ps1" }
        if ($DryRun) { Write-Host "DRY RUN write $path"; return }
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $path) | Out-Null
    [IO.File]::WriteAllText($path, $desired, [Text.UTF8Encoding]::new($false))
    Write-Host "wrote    rex.keymap: $path"
}
