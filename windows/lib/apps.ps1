# Desktop apps stay native; Linux owns the development environment.
. (Join-Path $PSScriptRoot 'obsidian.ps1')
. (Join-Path $PSScriptRoot 'notifications.ps1')

function Write-BootstrapJson {
    param([string]$Path, $Value, [switch]$DryRun)
    $json = (ConvertTo-Json -InputObject $Value -Depth 100) + "`n"
    if (Test-Path -LiteralPath $Path) {
        $file = Get-Item -LiteralPath $Path
        if ($file.LinkType) { throw "Refusing to replace linked app configuration: $Path" }
        if ([IO.File]::ReadAllText($Path) -ceq $json) { return }
    }
    if ($DryRun) { Write-Host "DRY RUN write $Path"; return }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Path) | Out-Null
    if (Test-Path -LiteralPath $Path) { Copy-Item -LiteralPath $Path -Destination "$Path.pre-bootstrap.$([DateTime]::UtcNow.ToString('yyyyMMddHHmmssfffffff'))" }
    [IO.File]::WriteAllText($Path, $json, [Text.UTF8Encoding]::new($false))
}

function ConvertTo-BootstrapTerminalKey {
    param([string]$Keys)
    # Terminal accepts modifier order variants; match them before removing collisions.
    (($Keys.ToLowerInvariant().Split('+') | Sort-Object) -join '+')
}

function ConvertTo-BootstrapTerminalComparison {
    param($Settings, [string]$FragmentPath, [string[]]$SchemeName, [string]$ProfileGuid)
    # Terminal rewrites equivalent action spellings, modifier order and fragment
    # provenance when saving. Compare effective settings, not its serialization.
    $value = $Settings | ConvertTo-Json -Depth 100 | ConvertFrom-Json -AsHashtable
    if ($null -eq $value.startupActions) { $value['startupActions'] = '' }
    foreach ($profile in $value.profiles.list) {
        if ($profile.guid -eq $ProfileGuid -and $profile.source -eq 'bootstrap') { $profile.Remove('source') | Out-Null }
    }
    if (Test-Path -LiteralPath $FragmentPath) {
        $fragment = Get-Content -Raw -LiteralPath $FragmentPath | ConvertFrom-Json -AsHashtable
        foreach ($name in $SchemeName) {
            if (-not @($value.schemes | Where-Object { $_.name -eq $name }).Count) {
                $value['schemes'] = @($value.schemes) + @($fragment.schemes | Where-Object { $_.name -eq $name })
            }
        }
    }
    $value['schemes'] = @($value.schemes | Sort-Object name)
    if ($value.Contains('themes')) { $value['themes'] = @($value.themes | Sort-Object name) }
    foreach ($entry in $value.actions) {
        if ($entry.command -is [string]) { $entry['command'] = @{ action = $entry.command } }
        if ($entry.command.action -eq 'splitPane') {
            if ($entry.command.split -eq 'horizontal') { $entry.command['split'] = 'down' }
            if ($entry.command.split -eq 'vertical') { $entry.command['split'] = 'right' }
        }
    }
    foreach ($collection in @('actions', 'keybindings')) {
        foreach ($entry in $value[$collection]) {
            if ($entry.Contains('keys')) {
                $keys = @($entry.keys | ForEach-Object { ConvertTo-BootstrapTerminalKey $_ } | Sort-Object)
                $entry['keys'] = $keys -join ','
            }
        }
        $value[$collection] = @($value[$collection] | Sort-Object id, keys)
    }
    function Sort-TerminalValue($Item) {
        if ($Item -is [System.Collections.IDictionary]) {
            $sorted = [ordered]@{}
            foreach ($key in @($Item.Keys | Sort-Object)) { $sorted[$key] = Sort-TerminalValue $Item[$key] }
            return $sorted
        }
        if ($Item -is [array]) { return ,@($Item | ForEach-Object { Sort-TerminalValue $_ }) }
        $Item
    }
    Sort-TerminalValue $value | ConvertTo-Json -Depth 100 -Compress
}

function Get-BootstrapTerminalHome {
    param([string]$Distro)
    # Ask WSL directly: newer PowerShell expands a native '~' argument to the
    # Windows home even when it came from an argument array.
    $result = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec', '/usr/bin/printenv', 'HOME')
    $lines = @($result.Output)
    if ($result.ExitCode -ne 0 -or $lines.Count -ne 1) { throw "Cannot resolve the Linux home directory for $Distro" }
    $linuxHome = [string]$lines[0]
    if (-not $linuxHome.StartsWith('/') -or $linuxHome -match '[\x00-\x1f\x7f]') { throw "Invalid Linux home directory for $Distro" }
    $linuxHome
}

function Get-BootstrapTerminalAppearance {
    param([string]$Distro, [string]$LinuxHome)
    $query = Invoke-BootstrapCommand -File 'wsl.exe' -Arguments @('--distribution', $Distro, '--exec', '/usr/bin/zsh', '-lic', 'print -r -- BOOTSTRAP_STATE=${XDG_STATE_HOME:-$HOME/.local/state}')
    $lines = @($query.Output | Where-Object { $_ -like 'BOOTSTRAP_STATE=/*' })
    if ($query.ExitCode -ne 0 -or $lines.Count -ne 1) { throw "Cannot resolve WSL appearance directory for $Distro" }
    $state = ([string]$lines[0]).Substring('BOOTSTRAP_STATE='.Length)
    if ($state -match '[\x00-\x1f\x7f]') { throw "Invalid WSL appearance directory for $Distro" }
    $path = '\\wsl.localhost\' + $Distro + $state.Replace('/', '\') + '\dotfiles\appearance'
    if ((Test-Path -LiteralPath $path) -and (Get-Content -Raw -LiteralPath $path).Trim() -ceq 'light') { return 'light' }
    'dark'
}

function Set-BootstrapTerminalProfile {
    param([string]$Distro, [switch]$DryRun, [switch]$Status)
    $digest = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes("bootstrap:$Distro"))
    $guid = [Guid]::new([byte[]]$digest[0..15]).ToString('B')
    $desired = (Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../terminal.json')).Replace('__BOOTSTRAP_PROFILE__', $guid) | ConvertFrom-Json -AsHashtable
    $profile = $desired.profile
    $profile['guid'] = $guid
    $profile['name'] = "Bootstrap $Distro"
    # wsl.exe does not dequote its arguments (verified 2026-10-20: a quoted
    # distro name yields Wsl/Service/WSL_E_DISTRO_NOT_FOUND even though the
    # distro exists). Store-dist names contain no spaces, so the name is
    # passed unquoted here on purpose.
    # Keep the home default in startingDirectory so duplicate actions can replace
    # it with the cwd reported by the active pane. --cd ~ would override that cwd.
    $linuxHome = if ($DryRun) { '/<default-user-home>' } else { Get-BootstrapTerminalHome -Distro $Distro }
    $appearance = if ($DryRun) { 'dark' } else { Get-BootstrapTerminalAppearance -Distro $Distro -LinuxHome $linuxHome }
    $profile['startingDirectory'] = '\\wsl.localhost\' + $Distro + $linuxHome.Replace('/', '\')
    $profile['commandline'] = 'wsl.exe --distribution ' + $Distro + ' --exec zsh -l'
    $profile['hidden'] = $false
    $path = Join-Path $env:LOCALAPPDATA "Microsoft/Windows Terminal/Fragments/bootstrap/$($guid.Trim('{}')).json"
    $packaged = Join-Path $env:LOCALAPPDATA 'Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json'
    $unpackaged = Join-Path $env:LOCALAPPDATA 'Microsoft/Windows Terminal/settings.json'
    $settingsPaths = @(@($packaged, $unpackaged) | Where-Object { Test-Path -LiteralPath $_ })
    if (-not $settingsPaths.Count) {
        $settingsPaths = @(if (Test-Path -LiteralPath (Split-Path -Parent (Split-Path -Parent $packaged))) { $packaged } else { $unpackaged })
    }
    $managedKeys = @($desired.bindings | ForEach-Object { ConvertTo-BootstrapTerminalKey $_.keys })
    $managedBindingIds = @($desired.bindings | ForEach-Object { $_.id })
    $paletteActions = @($desired.paletteActions | Where-Object { $null -ne $_ })
    $managedIds = $managedBindingIds + @($paletteActions | ForEach-Object { $_.id })
    # Plan every real settings file before any writes. JSONC comments survive in backups.
    $plans = foreach ($settingsPath in $settingsPaths) {
        $settings = if (Test-Path -LiteralPath $settingsPath) { Get-Content -Raw -LiteralPath $settingsPath | ConvertFrom-Json -AsHashtable } else { @{} }
        if ($settings -isnot [System.Collections.IDictionary]) { throw "Invalid Terminal settings object: $settingsPath" }
        $before = ConvertTo-BootstrapTerminalComparison -Settings $settings -FragmentPath $path -SchemeName @($desired.scheme.name, $desired.lightScheme.name, $desired.dimDarkScheme.name, $desired.dimLightScheme.name) -ProfileGuid $guid
        $settings['defaultProfile'] = $guid
        $settings['firstWindowPreference'] = 'defaultProfile'
        $settings['startupActions'] = ''
        foreach ($key in $desired.settings.Keys) { $settings[$key] = $desired.settings[$key] }
        if ($appearance -eq 'light') { $settings['theme'] = $desired.uiThemeLight.name }
        $themeNames = @($desired.uiTheme.name, $desired.uiThemeLight.name)
        $settings['themes'] = @($settings.themes | Where-Object { $_.name -notin $themeNames }) + @($desired.uiTheme, $desired.uiThemeLight)
        if (-not $settings.profiles) { $settings['profiles'] = @{ list = @() } }
        if ($settings.profiles -isnot [System.Collections.IDictionary]) { throw "Unsupported Terminal profiles format: $settingsPath" }
        $otherProfiles = @($settings.profiles.list | Where-Object { $_.guid -ne $guid })
        $owned = @($settings.profiles.list | Where-Object { $_.guid -eq $guid })
        $merged = if ($owned.Count) { $owned[0] } else { @{} }
        if (-not $merged.font) { $merged['font'] = @{} }
        foreach ($key in $profile.font.Keys) { $merged.font[$key] = $profile.font[$key] }
        foreach ($key in $profile.Keys | Where-Object { $_ -ne 'font' }) { $merged[$key] = $profile[$key] }
        $merged.Remove('source') | Out-Null
        foreach ($key in @('background', 'foreground', 'cursorColor', 'selectionBackground', 'backgroundImage')) {
            $merged.Remove($key) | Out-Null
        }
        # Bootstrap is first in the profile menu as well as the default + button target.
        $settings.profiles['list'] = @($merged) + @($otherProfiles)
        $schemeNames = @($desired.scheme.name, $desired.lightScheme.name, $desired.dimDarkScheme.name, $desired.dimLightScheme.name)
        $settings['schemes'] = @($settings.schemes | Where-Object { $_.name -notin $schemeNames }) + @($desired.scheme, $desired.lightScheme, $desired.dimDarkScheme, $desired.dimLightScheme)
        foreach ($collection in @('actions', 'keybindings')) {
            $preserved = @(foreach ($entry in $settings[$collection]) {
                if ($entry.id -in $managedIds -and ($collection -eq 'actions' -or $entry.id -in $managedBindingIds)) { continue }
                if ($entry.Contains('keys')) {
                    $remaining = @($entry.keys | Where-Object { (ConvertTo-BootstrapTerminalKey $_) -notin $managedKeys })
                    if (-not $remaining.Count) { continue }
                    if ($entry.keys -is [string]) { $entry['keys'] = $remaining[0] } else { $entry['keys'] = $remaining }
                }
                $entry
            })
            $settings[$collection] = $preserved
        }
        # Current Terminal separates command definitions from keybindings. Remove old
        # inline bindings too so existing user keys cannot silently shadow these defaults.
        $settings['actions'] = @($settings.actions) + @($desired.bindings | Where-Object { $_.command -cne 'unbound' } | ForEach-Object {
            $label = [regex]::Replace(($_.id -replace '^Bootstrap\.', ''), '([a-z0-9])([A-Z])', '$1 $2')
            [ordered]@{ id = $_.id; command = $_.command; name = "Bootstrap: $label [$($_.keys)]" }
        }) + $paletteActions
        $settings['keybindings'] = @($settings.keybindings) + @($desired.bindings | ForEach-Object { [ordered]@{ keys = $_.keys; id = $(if ($_.command -ceq 'unbound') { 'unbound' } else { $_.id }) } })
        $after = ConvertTo-BootstrapTerminalComparison -Settings $settings -FragmentPath $path -SchemeName @($desired.scheme.name, $desired.lightScheme.name, $desired.dimDarkScheme.name, $desired.dimLightScheme.name) -ProfileGuid $guid
        if ($Status -and $before -cne $after) {
            throw "Windows Terminal launch/UI/shortcut defaults have drifted: $settingsPath"
        }
        @{ Path = $settingsPath; Value = $settings; Changed = ($before -cne $after) }
    }
    if ($Status) { Write-Host "OK Windows Terminal launch/UI/shortcut defaults for $Distro"; return }
    Write-BootstrapJson -Path $path -Value ([ordered]@{ profiles = @($profile); schemes = @($desired.scheme, $desired.lightScheme, $desired.dimDarkScheme, $desired.dimLightScheme) }) -DryRun:$DryRun
    foreach ($plan in $plans) { if ($plan.Changed) { Write-BootstrapJson -Path $plan.Path -Value $plan.Value -DryRun:$DryRun } }
}

function Set-BootstrapVSCodeDefaults {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    $path = Join-Path $env:APPDATA 'Code/User/settings.json'
    if (Test-Path -LiteralPath $path) { Write-Host 'PRESERVED VS Code user settings'; return }
    if ($Status) { throw "VS Code settings missing: $path" }
    $settings = Get-Content -Raw -LiteralPath (Join-Path $RepoRoot 'vscode/settings.json') | ConvertFrom-Json -AsHashtable
    $settings.Remove('python.defaultInterpreterPath') | Out-Null
    $settings.Remove('terminal.integrated.defaultProfile.osx') | Out-Null
    $settings['terminal.integrated.defaultProfile.linux'] = 'zsh'
    $settings['terminal.integrated.profiles.linux'] = @{ zsh = @{ path = '/usr/bin/zsh'; args = @('-l') } }
    $settings['terminal.integrated.fontFamily'] = 'JetBrainsMono Nerd Font'
    Write-BootstrapJson -Path $path -Value $settings -DryRun:$DryRun
}

function Set-BootstrapVSCodeKeybindings {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    $path = Join-Path $env:APPDATA 'Code/User/keybindings.json'
    $desired = @(Get-Content -Raw -LiteralPath (Join-Path $RepoRoot 'windows/vscode-keybindings.json') | ConvertFrom-Json -AsHashtable)
    $bindings = [Collections.Generic.List[object]]::new()
    if (Test-Path -LiteralPath $path) {
        $existing = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($path)) -AsHashtable -NoEnumerate
        if ($existing -isnot [Array]) { throw "VS Code keybindings must be an array; preserved: $path" }
        foreach ($binding in $existing) {
            if ($binding -isnot [Collections.IDictionary] -or -not $binding.Contains('key')) {
                throw "Invalid VS Code keybinding; preserved: $path"
            }
            $bindings.Add($binding)
        }
    }
    $changed = $false
    foreach ($binding in $desired) {
        $matches = @($bindings | Where-Object { $_.key -ieq $binding.key })
        if ($matches.Count) {
            if (@($matches | Where-Object { $_.command -cne $binding.command -or $_.when -cne $binding.when }).Count) {
                throw "VS Code keybinding collision for $($binding.key); personal binding preserved"
            }
            continue
        }
        if ($Status) { throw "VS Code keybinding missing: $($binding.key)" }
        $bindings.Add($binding)
        $changed = $true
    }
    if ($changed) { Write-BootstrapJson -Path $path -Value ($bindings.ToArray()) -DryRun:$DryRun }
    else { Write-Host 'OK VS Code keybindings' }
}

function Set-BootstrapNativeGit {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    $path = Join-Path $env:USERPROFILE '.gitconfig'
    $shared = (Join-Path $RepoRoot 'git/gitconfig').Replace('\', '/')
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) {
        $candidate = Join-Path $env:ProgramFiles 'Git/cmd/git.exe'
        if (Test-Path -LiteralPath $candidate) { $git = Get-Item -LiteralPath $candidate }
        elseif ($DryRun) { Write-Host 'DRY RUN configure native Git after installation'; return }
        else { throw 'Native Git missing; Obsidian Git requires Git for Windows' }
    }
    if ((Test-Path -LiteralPath $path) -and (Get-Item -LiteralPath $path).LinkType) { throw "Native .gitconfig must be a physical file: $path" }
    $file = if ($git.Path) { $git.Path } else { $git.FullName }
    $query = Invoke-BootstrapCommand -File $file -Arguments @('config', '--file', $path, '--get-all', 'include.path')
    if ($query.ExitCode -notin @(0, 1)) { throw 'Cannot read native Git configuration' }
    if ($query.Output -contains $shared) { Write-Host 'OK native Git shared include'; return }
    if ($Status) { throw 'Native Git shared include missing' }
    if ($DryRun) { Write-Host "DRY RUN include $shared in native Git config"; return }
    if (Test-Path -LiteralPath $path) { Copy-Item -LiteralPath $path -Destination "$path.pre-bootstrap.$([DateTime]::UtcNow.ToString('yyyyMMddHHmmssfffffff'))" }
    $write = Invoke-BootstrapCommand -File $file -Arguments @('config', '--file', $path, '--add', 'include.path', $shared)
    if ($write.ExitCode -ne 0) { throw 'Failed to add native Git shared include' }
    Write-Host 'Native Git identity/credentials remain local; configure them separately from WSL if missing.'
}

function Install-BootstrapVSCodeExtensions {
    param([string]$RepoRoot, [switch]$DryRun, [switch]$Status)
    if ($DryRun) { Write-Host 'DRY RUN ensure VS Code extensions including Remote WSL'; return }
    $code = Get-Command code -ErrorAction SilentlyContinue
    $file = if ($code) { $code.Name } else { $null }
    if (-not $file) {
        foreach ($candidate in @((Join-Path $env:LOCALAPPDATA 'Programs/Microsoft VS Code/bin/code.cmd'), (Join-Path $env:ProgramFiles 'Microsoft VS Code/bin/code.cmd'))) {
            if (Test-Path -LiteralPath $candidate) { $file = $candidate; break }
        }
    }
    if (-not $file) { throw 'VS Code CLI missing; restart the terminal after app installation' }
    $query = Invoke-BootstrapCommand -File $file -Arguments @('--list-extensions')
    if ($query.ExitCode -ne 0) { throw 'Cannot list VS Code extensions' }
    $have = @($query.Output | ForEach-Object { "$_".ToLowerInvariant() })
    $wanted = @('ms-vscode-remote.remote-wsl') + @(Get-Content -LiteralPath (Join-Path $RepoRoot 'vscode/extensions.txt') | Where-Object { $_ -and -not $_.StartsWith('#') })
    foreach ($id in $wanted) {
        if ($have -contains $id.ToLowerInvariant()) { continue }
        if ($Status) { throw "VS Code extension missing: $id" }
        $install = Invoke-BootstrapCommand -File $file -Arguments @('--install-extension', $id)
        if ($install.ExitCode -ne 0) { throw "VS Code extension install failed: $id" }
    }
    $verification = Invoke-BootstrapCommand -File $file -Arguments @('--list-extensions')
    $actual = @($verification.Output | ForEach-Object { "$_".ToLowerInvariant() })
    if ($verification.ExitCode -ne 0 -or @($wanted | Where-Object { $actual -notcontains $_.ToLowerInvariant() }).Count) {
        throw 'VS Code extension post-install verification failed'
    }
}

function Assert-BootstrapObsidianVersion {
    param([string]$RepoRoot, [string]$InstalledVersion)
    # The native CLI is required to enable and verify community plugins in the app.
    $required = Get-BootstrapObsidianMinimumVersion -RepoRoot $RepoRoot
    if (-not ($InstalledVersion -match '\d+\.\d+\.\d+') -or [version]$Matches[0] -lt $required) {
        throw "Obsidian $required or newer is required by the shared plugins; update the existing app first"
    }
}

function Invoke-BootstrapApps {
    param([string]$RepoRoot, [string]$Distro, [switch]$DryRun, [switch]$Status)
    if (-not $DryRun) {
        $obsidian = Get-BootstrapObsidianExecutable
        if (-not $obsidian) { throw 'Obsidian executable missing after app installation' }
        Assert-BootstrapObsidianVersion -RepoRoot $RepoRoot -InstalledVersion (Get-Item -LiteralPath $obsidian).VersionInfo.ProductVersion
    }
    Set-BootstrapNotificationIdentity -DryRun:$DryRun -Status:$Status
    Set-BootstrapTerminalProfile -Distro $Distro -DryRun:$DryRun -Status:$Status
    Set-BootstrapNativeGit -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Set-BootstrapVSCodeDefaults -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Set-BootstrapVSCodeKeybindings -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Install-BootstrapVSCodeExtensions -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Invoke-BootstrapObsidianVaults -RepoRoot $RepoRoot -Distro $Distro -DryRun:$DryRun -Status:$Status
}
