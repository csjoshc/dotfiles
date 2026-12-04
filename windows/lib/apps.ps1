# Desktop apps stay native; Linux owns the development environment.
. (Join-Path $PSScriptRoot 'obsidian.ps1')
. (Join-Path $PSScriptRoot 'rex.ps1')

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
    $source = Join-Path $RepoRoot 'git/gitconfig'
    $wslSource = Test-BootstrapWslCheckout -RepoRoot $RepoRoot
    $shared = if ($wslSource) { Join-Path $env:USERPROFILE '.config/git/dotfiles.gitconfig' } else { $source }
    $shared = $shared.Replace('\', '/')
    $git = Get-Command git -ErrorAction SilentlyContinue
    if (-not $git) {
        $candidate = Join-Path $env:ProgramFiles 'Git/cmd/git.exe'
        if (Test-Path -LiteralPath $candidate) { $git = Get-Item -LiteralPath $candidate }
        elseif ($DryRun) { Write-Host 'DRY RUN configure native Git after installation'; return }
        else { throw 'Native Git missing; Obsidian Git requires Git for Windows' }
    }
    # -Force: pwsh on Linux treats a dotfile as hidden and Get-Item misses it without it (the tests run there).
    if ((Test-Path -LiteralPath $path) -and (Get-Item -LiteralPath $path -Force).LinkType) { throw "Native .gitconfig must be a physical file: $path" }
    $file = if ($git.Path) { $git.Path } else { $git.FullName }
    $configArgs = @('-C', $env:USERPROFILE, 'config', '--file', $path)
    $query = Invoke-BootstrapCommand -File $file -Arguments ($configArgs + @('--get-all', 'include.path'))
    if ($query.ExitCode -notin @(0, 1)) { throw 'Cannot read native Git configuration' }
    $old = if ($wslSource) { (Join-Path $env:USERPROFILE 'dotfiles/git/gitconfig').Replace('\', '/') }
    $current = $query.Output -contains $shared
    $legacy = $old -and $query.Output -ccontains $old
    $refresh = $wslSource -and -not (Test-BootstrapSameFile -Left $source -Right $shared)
    if ($current -and -not $legacy -and -not $refresh) { Write-Host 'OK native Git shared include'; return }
    if ($Status) { throw 'Native Git shared include missing or stale' }
    if ($DryRun) { Write-Host "DRY RUN include $shared in native Git config"; return }
    if ($refresh) {
        New-Item -ItemType Directory -Path (Split-Path -Parent $shared) -Force | Out-Null
        $staged = "$shared.$([guid]::NewGuid().ToString('N')).tmp"
        try {
            Copy-Item -LiteralPath $source -Destination $staged
            Move-Item -LiteralPath $staged -Destination $shared -Force
        } finally {
            if (Test-Path -LiteralPath $staged) { Remove-Item -LiteralPath $staged -Force }
        }
    }
    if ($current -and -not $legacy) { return }
    if (Test-Path -LiteralPath $path) { Copy-Item -LiteralPath $path -Destination "$path.pre-bootstrap.$([DateTime]::UtcNow.ToString('yyyyMMddHHmmssfffffff'))" }
    $arguments = $configArgs
    if ($legacy -and $current) { $arguments += @('--fixed-value', '--unset-all', 'include.path', $old) }
    elseif ($legacy) { $arguments += @('--fixed-value', '--replace-all', 'include.path', $shared, $old) }
    else { $arguments += @('--add', 'include.path', $shared) }
    $write = Invoke-BootstrapCommand -File $file -Arguments $arguments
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
    Set-BootstrapNativeGit -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Set-BootstrapVSCodeDefaults -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Set-BootstrapVSCodeKeybindings -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Set-BootstrapRexKeymap -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Install-BootstrapVSCodeExtensions -RepoRoot $RepoRoot -DryRun:$DryRun -Status:$Status
    Invoke-BootstrapObsidianVaults -RepoRoot $RepoRoot -Distro $Distro -DryRun:$DryRun -Status:$Status
}
