# Obsidian's ordinary app launch restores the vaults in its native user registry.
function Assert-BootstrapObsidianClosed {
    if (Get-Process -Name Obsidian -ErrorAction SilentlyContinue) {
        throw 'Quit Obsidian before applying bootstrap vault configuration; the running app can overwrite its startup registry.'
    }
}

function ConvertFrom-BootstrapObsidianEvaluation {
    param([object[]]$Output)
    # Obsidian 1.12 prefixes eval results with '=> '; Electron startup logs can
    # appear before them. JSON.stringify keeps each requested result on one line.
    $result = @($Output | ForEach-Object { "$_" -split '\r?\n' } |
        Where-Object { $_.StartsWith('=> ') } | Select-Object -Last 1)
    if (-not $result.Count) { throw 'Obsidian CLI returned no evaluation result' }
    $result[0].Substring(3)
}

function Assert-BootstrapObsidianVaultReady {
    param([string]$VaultPath)
    $gitPath = Join-Path $VaultPath '.git'
    if (Test-Path -LiteralPath $gitPath -PathType Leaf) {
        $pointer = [IO.File]::ReadAllText($gitPath).Trim()
        if ($pointer -notmatch '^gitdir:\s*(.+)$') { throw "Invalid Git worktree pointer: $gitPath" }
        $gitPath = [IO.Path]::GetFullPath($Matches[1], $VaultPath)
    }
    foreach ($operation in @('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply')) {
        if (Test-Path -LiteralPath (Join-Path $gitPath $operation)) {
            throw "Obsidian vault has an unfinished Git operation ($operation): $VaultPath. Resolve it before bootstrap starts the app."
        }
    }
}

# Run inside Obsidian's renderer: copied settings alone do not prove that the
# app has applied them. The CLI eval command is documented by Obsidian.
function Get-BootstrapObsidianRuntimeCode {
    @'
(async()=>{
const errors=[],dir=app.vault.configDir,read=async p=>JSON.parse(await app.vault.adapter.read(dir+'/'+p));
const expectedVault=null;
const normalize=p=>p.replace(/\\/g,'/').replace(/\/$/,'').toLowerCase();
if(expectedVault&&normalize(app.vault.adapter.getBasePath())!==normalize(expectedVault))return JSON.stringify(['CLI targeted a different vault']);
if(dir!=='.obsidian')return JSON.stringify(['Override config folder is '+dir]);
const appearance=await read('appearance.json'),core=await read('core-plugins.json');
for(const id of await read('community-plugins.json'))if(!app.plugins.plugins[id])errors.push('community plugin '+id+' not loaded');
const same=(a,b)=>JSON.stringify(a)===JSON.stringify(b);
for(const [key,value] of Object.entries(appearance)){
 if(key==='enabledCssSnippets')continue;
 if(!same(app.vault.getConfig(key),value))errors.push('appearance '+key+' not applied');
}
const css=app.customCss;
if(css.theme!==(appearance.cssTheme||''))errors.push('active theme differs');
if(appearance.cssTheme&&!css.styleEl?.textContent?.trim())errors.push('theme CSS not loaded');
const snippets=appearance.enabledCssSnippets||[];
if(!same([...css.enabledSnippets].sort(),[...snippets].sort()))errors.push('enabled snippets differ');
if(css.extraStyleEls.filter(el=>el.textContent?.trim()).length<snippets.length)errors.push('snippet CSS not loaded');
for(const [id,enabled] of Object.entries(core)){
 const plugin=app.internalPlugins.plugins[id];
 if(Boolean(plugin?.enabled)!==enabled)errors.push('core plugin '+id+' differs');
}
const settingsPath=dir+'/plugins/obsidian-style-settings/data.json';
if(await app.vault.adapter.exists(settingsPath)){
 const wanted=JSON.parse(await app.vault.adapter.read(settingsPath));
 const actual=app.plugins.plugins['obsidian-style-settings']?.settingsManager?.settings;
 for(const [key,value] of Object.entries(wanted))if(!same(actual?.[key],value))errors.push('Style Settings '+key+' not applied');
}
return JSON.stringify(errors);
})()
'@
}

function Assert-BootstrapObsidianRuntime {
    param([string]$Command, [string]$VaultId, [string]$VaultPath)
    $code = Get-BootstrapObsidianRuntimeCode
    if ($VaultPath) { $code = $code.Replace('const expectedVault=null;', "const expectedVault=$(ConvertTo-Json -Compress -InputObject $VaultPath);") }
    $errors = @('Obsidian appearance has not finished loading')
    for ($attempt = 0; $attempt -lt 15; $attempt++) {
        $query = Invoke-BootstrapCommand -File $Command -Arguments @("vault=$VaultId", 'eval', "code=$code")
        if ($query.ExitCode -ne 0) { throw "Obsidian CLI failed to verify appearance (exit $($query.ExitCode))" }
        $errors = @((ConvertFrom-BootstrapObsidianEvaluation -Output $query.Output) | ConvertFrom-Json)
        if (-not $errors.Count) { return }
        if ($attempt -lt 14) { Start-Sleep -Seconds 1 }
    }
    throw "Obsidian runtime configuration differs in vault ${VaultId}: $($errors -join '; ')"
}

function Invoke-BootstrapObsidianVaults {
    param([string]$RepoRoot, [string]$Distro, [switch]$DryRun, [switch]$Status,
          [string]$VaultPath, [switch]$RegisterOnly)
    $path = Join-Path $env:APPDATA 'obsidian/obsidian.json'
    $registry = @{}
    if (Test-Path -LiteralPath $path) {
        if ((Get-Item -LiteralPath $path).LinkType) { throw "Obsidian registry must be a physical file: $path" }
        $registry = Get-Content -Raw -LiteralPath $path | ConvertFrom-Json -AsHashtable
        if ($registry -isnot [System.Collections.IDictionary]) { throw "Invalid Obsidian registry: $path" }
    }
    if (-not $registry.Contains('vaults')) { $registry['vaults'] = @{} }
    if ($registry.vaults -isnot [System.Collections.IDictionary]) { throw "Invalid Obsidian vault registry: $path" }
    foreach ($entry in $registry.vaults.Values) {
        if ($entry -isnot [System.Collections.IDictionary] -or $entry.path -isnot [string] -or
            -not [IO.Path]::IsPathFullyQualified($entry.path)) { throw "Invalid Obsidian vault entry: $path" }
    }
    $selected = @()
    if ($VaultPath) {
        $VaultPath = [IO.Path]::GetFullPath($VaultPath)
        $selected = @($registry.vaults.Keys | Where-Object { $registry.vaults[$_].path -eq $VaultPath } | Select-Object -First 1)
    } else {
        $selected = @($registry.vaults.Keys | Where-Object { $registry.vaults[$_].open -eq $true })
        if (-not $selected.Count) {
            $selected = @($registry.vaults.Keys | Where-Object { Test-Path -LiteralPath $registry.vaults[$_].path -PathType Container } |
                Sort-Object { $registry.vaults[$_].ts } -Descending | Select-Object -First 1)
        }
    }
    if (-not $selected.Count) {
        if (-not $VaultPath) { $VaultPath = Join-Path $env:USERPROFILE 'Documents/Obsidian/Main' }
        $hash = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($VaultPath.ToLowerInvariant()))
        $id = [Convert]::ToHexString($hash).Substring(0, 16).ToLowerInvariant()
        if ($registry.vaults.Contains($id)) { throw 'Obsidian vault identifier collision; registry was not changed' }
        $registry.vaults[$id] = @{ path = $VaultPath; ts = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds(); open = $true }
        $selected = @($id)
        if ($Status) { throw 'Obsidian startup vault is not registered; run bootstrap to configure it' }
    }
    if (-not $VaultPath) {
        foreach ($id in $selected) {
            if (-not (Test-Path -LiteralPath $registry.vaults[$id].path -PathType Container)) {
                throw "Obsidian startup vault is missing: $($registry.vaults[$id].path). Restore it or explicitly choose another vault with -AddVault."
            }
        }
    }
    foreach ($id in $selected) { Assert-BootstrapObsidianVaultReady -VaultPath $registry.vaults[$id].path }
    if ($Status) {
        if ($registry.cli -ne $true) { throw 'Obsidian CLI is not enabled; run bootstrap to configure it' }
        $linuxRepo = ConvertTo-BootstrapWslPath -Path $RepoRoot -Distro $Distro
        # Reuse the portable engine's ordered layer resolution without writes.
        $sourceQuery = @'
BOOTSTRAP_SKIP_PLUGINS=$1 BOOTSTRAP_REMOVE_PLUGINS=$2
REPO=$3
VAULT=$4
PACKS_LIB=$REPO/utils/lib/packs.sh  # link-ok: the caller names the shared packs library
. "$REPO/lib/shell/common.sh"  # link-ok: base package owns the shared shell library
. "$REPO/lib/platform/packs.sh"  # link-ok: base package owns the platform library
. "$REPO/lib/shell/vaults.sh"  # link-ok: base package owns the shared shell library
plugins=
while IFS=$'\t' read -r rel src; do
  if [[ $rel == vault.gitignore ]]; then
    if ! vault_gitignore_matches "$src" "$VAULT/.gitignore"; then
      printf 'Obsidian configuration differs from bootstrap: vault.gitignore\n' >&2
      exit 1
    fi
    continue
  fi
  if ! vault_same "$rel" "$src" "$VAULT/.obsidian/$rel"; then
    printf 'Obsidian configuration differs from bootstrap: %s\n' "$rel" >&2
    exit 1
  fi
  [[ $rel != community-plugins.json ]] || plugins=$src
done < <(vault_files)
[[ -n $plugins ]] || exit 1
jq ". - $REMOVE_PLUGINS_JSON" "$plugins"
'@
        foreach ($id in $selected) {
            $vault = $registry.vaults[$id].path
            $linuxVault = ConvertTo-BootstrapWslPath -Path $vault -Distro $Distro
            $query = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec', 'bash', '-c', $sourceQuery,
                'bootstrap-obsidian-status', ($script:BootstrapObsidianSkippedPlugins -join ','),
                ($script:BootstrapObsidianRemovedPlugins -join ','), $linuxRepo, $linuxVault)
            if ($query.ExitCode -ne 0) { throw "Obsidian startup configuration differs from bootstrap layers or cannot be read: $($query.Output -join ' ')" }
            $wanted = @(($query.Output -join "`n") | ConvertFrom-Json |
                Where-Object { $_ -notin $script:BootstrapObsidianSkippedPlugins } | Sort-Object)
            if ($registry.vaults[$id].open -ne $true) { throw "Obsidian startup vault is not selected: $vault" }
            $config = Join-Path $vault '.obsidian'
            foreach ($required in @('community-plugins.json', 'appearance.json', 'core-plugins.json')) {
                if (-not (Test-Path -LiteralPath (Join-Path $config $required) -PathType Leaf)) { throw "Obsidian bootstrap configuration missing: $vault/$required" }
            }
            $appearance = Get-Content -Raw -LiteralPath (Join-Path $config 'appearance.json') | ConvertFrom-Json -AsHashtable
            $assets = @()
            if ($appearance.cssTheme) {
                $assets += "themes/$($appearance.cssTheme)/manifest.json", "themes/$($appearance.cssTheme)/theme.css"
            }
            foreach ($snippet in $appearance.enabledCssSnippets) { $assets += "snippets/$snippet.css" }
            foreach ($asset in $assets) {
                if (-not (Test-Path -LiteralPath (Join-Path $config $asset) -PathType Leaf)) {
                    throw "Obsidian appearance file missing in ${vault}: $asset"
                }
            }
            $enabled = @(Get-Content -Raw -LiteralPath (Join-Path $config 'community-plugins.json') | ConvertFrom-Json)
            $comparable = @($enabled | Where-Object { $_ -notin $script:BootstrapObsidianSkippedPlugins } | Sort-Object)
            if (($wanted -join "`n") -cne ($comparable -join "`n")) { throw "Obsidian enabled community plugins differ from bootstrap layers: $vault" }
            foreach ($plugin in $wanted) {
                foreach ($file in @('manifest.json', 'main.js')) {
                    if (-not (Test-Path -LiteralPath (Join-Path $config "plugins/$plugin/$file") -PathType Leaf)) { throw "Obsidian plugin file missing in ${vault}: $plugin/$file" }
                }
            }
            Write-Host "OK Obsidian startup vault $vault"
        }
        return
    }
    $command = $null
    if (-not $DryRun) {
        Assert-BootstrapObsidianClosed
        $command = Get-BootstrapObsidianExecutable -Cli
        if (-not $command) { throw 'Obsidian CLI missing; install Obsidian 1.12.7 or newer with the current Windows installer.' }
        if (-not (Test-Path -LiteralPath ([IO.Path]::ChangeExtension($command, '.exe')) -PathType Leaf)) {
            throw 'Obsidian native app executable is missing beside its CLI; reinstall Obsidian.'
        }
    }
    # Keep per-vault skipped plugins separate from ids the shared engine removes.
    $skipped = @($script:BootstrapObsidianSkippedPlugins)
    foreach ($id in $selected) {
        $vault = $registry.vaults[$id].path
        if (-not $RegisterOnly) {
            if ($DryRun) { Write-Host "DRY RUN update bootstrap Obsidian configuration in $vault" }
            else {
                # The portable engine requires the parent even when creating a new vault.
                New-Item -ItemType Directory -Force -Path (Split-Path -Parent $vault) | Out-Null
                $linuxRepo = ConvertTo-BootstrapWslPath -Path $RepoRoot -Distro $Distro
                $linuxVault = ConvertTo-BootstrapWslPath -Path $vault -Distro $Distro
                $skipArg = 'BOOTSTRAP_SKIP_PLUGINS=' + ($skipped -join ',')
                $removeArg = 'BOOTSTRAP_REMOVE_PLUGINS=' + ($script:BootstrapObsidianRemovedPlugins -join ',')
                & wsl.exe --distribution $Distro --exec env $skipArg $removeArg python3 -B "$linuxRepo/utils/tools/dt.py" vault add $linuxVault --update
                if ($LASTEXITCODE -ne 0) { throw "Obsidian vault bootstrap failed for $vault (exit $LASTEXITCODE)" }
            }
        }
        if (-not $DryRun) {
        }
        $registry.vaults[$id]['open'] = $true
    }
    if ($VaultPath) {
        foreach ($id in @($registry.vaults.Keys)) {
            if ($id -notin $selected) { $registry.vaults[$id]['open'] = $false }
        }
    }
    # The official CLI is the supported way to change Restricted mode. Its
    # enablement is persisted by Obsidian's main process in this native registry.
    $registry['cli'] = $true
    Write-BootstrapJson -Path $path -Value $registry -DryRun:$DryRun
    if ($DryRun) { Write-Host 'DRY RUN enable community plugins and verify them through the native Obsidian CLI'; return }
    # A vault cloned from another machine can carry active Git timers. Starting
    # its plugin on a newly enrolled Windows installation must not pull, merge,
    # commit or push notes before the owner has reviewed that machine's checkout.
    # Record enrollment outside the portable vault; later user choices survive.
    $enrollmentPath = Join-Path $env:LOCALAPPDATA 'bootstrap/obsidian-vaults.json'
    $enrolled = @()
    if (Test-Path -LiteralPath $enrollmentPath) {
        $receipt = Get-Content -Raw -LiteralPath $enrollmentPath | ConvertFrom-Json -AsHashtable
        if ($receipt -isnot [System.Collections.IDictionary] -or -not $receipt.Contains('vaults')) { throw 'Invalid bootstrap Obsidian enrollment registry' }
        $enrolled = @($receipt.vaults)
        if (@($enrolled | Where-Object { $_ -isnot [string] }).Count) { throw 'Invalid bootstrap Obsidian enrollment registry' }
    }
    $linuxRepo = ConvertTo-BootstrapWslPath -Path $RepoRoot -Distro $Distro
    $syncKeysSource = 'REPO=$1; . "$REPO/lib/shell/vaults.sh"; vault_git_sync_keys'
    $syncKeysQuery = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec', 'bash', '-c', $syncKeysSource,
        'bootstrap-obsidian-sync-keys', $linuxRepo)
    if ($syncKeysQuery.ExitCode -ne 0) { throw "Cannot read Obsidian Git sync keys from the shared vault engine: $($syncKeysQuery.Output -join ' ')" }
    $gitSyncKeys = @(($syncKeysQuery.Output -join "`n") | ConvertFrom-Json)
    if (@($gitSyncKeys | Where-Object { $_ -isnot [string] }).Count) { throw 'Invalid Obsidian Git sync keys from the shared vault engine' }
    foreach ($id in $selected) {
        $vault = $registry.vaults[$id].path
        if ($vault -in $enrolled) { continue }
        $gitSettingsPath = Join-Path $vault '.obsidian/plugins/obsidian-git/data.json'
        if (Test-Path -LiteralPath $gitSettingsPath -PathType Leaf) {
            $gitSettings = Get-Content -Raw -LiteralPath $gitSettingsPath | ConvertFrom-Json -AsHashtable
            if ($gitSettings -isnot [System.Collections.IDictionary]) { throw "Invalid Obsidian Git settings: $gitSettingsPath" }
            foreach ($key in $gitSyncKeys) {
                if ($key -match 'Interval$') { $gitSettings[$key] = 0 }
                elseif ($key -ceq 'disablePush') { $gitSettings[$key] = $true }
                else { $gitSettings[$key] = $false }
            }
            $backup = Join-Path $env:LOCALAPPDATA "bootstrap/obsidian-git/$id.pre-bootstrap.json"
            if (-not (Test-Path -LiteralPath $backup)) {
                New-Item -ItemType Directory -Force -Path (Split-Path -Parent $backup) | Out-Null
                Copy-Item -LiteralPath $gitSettingsPath -Destination $backup
            }
            Write-BootstrapJson -Path $gitSettingsPath -Value $gitSettings
            Write-Host "Paused automatic Obsidian Git operations for first Windows launch: $vault"
        }
    }
    # Windows' CLI redirector needs the native app running before it can connect.
    # Launch without arguments, exactly as the normal app icon does, only after
    # every registry write so Electron cannot overwrite a later registry edit.
    Start-Process -FilePath ([IO.Path]::ChangeExtension($command, '.exe'))
    foreach ($id in $selected) {
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            $query = Invoke-BootstrapCommand -File $command -Arguments @("vault=$id", 'eval', 'code=app.vault.configDir')
            if ($query.ExitCode -eq 0) { break }
            if (($query.Output -join ' ') -notmatch 'The CLI is unable to find Obsidian') {
                throw "Obsidian CLI failed to inspect vault $id (exit $($query.ExitCode)): $($query.Output -join ' ')"
            }
            if ($attempt -lt 19) { Start-Sleep -Milliseconds 500 }
        }
        if ($query.ExitCode -ne 0) { throw "Obsidian did not become ready for CLI verification in vault $id" }
        $configDir = ConvertFrom-BootstrapObsidianEvaluation -Output $query.Output
        if ($configDir -ne '.obsidian') { throw "Obsidian Override config folder is '$configDir' for vault $id; restore .obsidian before applying bootstrap." }
        $enable = Invoke-BootstrapCommand -File $command -Arguments @("vault=$id", 'plugins:restrict', 'off')
        if ($enable.ExitCode -ne 0) { throw "Obsidian CLI failed to enable community plugins in vault $id (exit $($enable.ExitCode))" }
        $pluginList = Join-Path $registry.vaults[$id].path '.obsidian/community-plugins.json'
        $wanted = @(Get-Content -Raw -LiteralPath $pluginList | ConvertFrom-Json)
        $missing = @($wanted)
        # Restricted-mode changes reload the app asynchronously. Check plugin
        # instances, rather than the desired enabled list, before claiming success.
        for ($attempt = 0; $attempt -lt 15; $attempt++) {
            $query = Invoke-BootstrapCommand -File $command -Arguments @("vault=$id", 'eval', 'code=JSON.stringify(Object.keys(app.plugins.plugins))')
            if ($query.ExitCode -ne 0) { throw "Obsidian CLI failed to verify community plugins in vault $id (exit $($query.ExitCode))" }
            $loaded = @((ConvertFrom-BootstrapObsidianEvaluation -Output $query.Output) | ConvertFrom-Json)
            $missing = @($wanted | Where-Object { $loaded -notcontains $_ })
            if (-not $missing.Count) { break }
            if ($attempt -lt 14) { Start-Sleep -Seconds 1 }
        }
        if ($missing.Count) { throw "Obsidian community plugins not loaded in vault ${id}: $($missing -join ', ')" }
        Assert-BootstrapObsidianRuntime -Command $command -VaultId $id -VaultPath $registry.vaults[$id].path
        Write-Host 'OK Obsidian theme, snippets, core plugins and Style Settings applied'
        Write-Host "OK Obsidian community plugins loaded in $($registry.vaults[$id].path)"
    }
    $enrolled = @(@($enrolled) + @($selected | ForEach-Object { $registry.vaults[$_].path }) | Select-Object -Unique)
    Write-BootstrapJson -Path $enrollmentPath -Value @{ vaults = @($enrolled) }
}
