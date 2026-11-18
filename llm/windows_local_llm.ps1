#Requires -Version 7.3
[CmdletBinding()]
param([Parameter(Position = 0)][ValidateSet('install', 'install-server', 'pull', 'up', 'stop', 'status', 'check', 'has-model', 'plan', 'auto-up', 'fallback-check')][string]$Command = 'status',
    [Parameter(Position = 1)][ValidateSet('up', 'status', 'auto-up')][string]$Mode,
    [string]$ModelPath)

$ErrorActionPreference = 'Stop'
$pin = Get-Content (Join-Path $PSScriptRoot 'models.json') -Raw | ConvertFrom-Json
$provider = Get-Content (Join-Path $PSScriptRoot 'provider.json') -Raw | ConvertFrom-Json -AsHashtable
$release = $pin.servers.polystrata
$root = Join-Path $env:LOCALAPPDATA "local-llm/polystrata/$($release.tag)"
$data = Join-Path $env:LOCALAPPDATA 'local-llm/models'
$state = Join-Path $env:LOCALAPPDATA 'local-llm/state/polystrata'
$pidFile = Join-Path $state 'server.pid'
$errorLogFile = Join-Path $root 'strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.log'
$port = ([Uri]$provider.settings.baseURL).Port
$alias = @($provider.models.Keys)[0]
$context = $provider.models[$alias].limit.context
$modelName = 'Qwen3.6-35B-A3B-UD-Q3_K_M.gguf'

function Get-ModelPath {
    $target = Join-Path $data $modelName
    if (Test-Path -LiteralPath $target -PathType Leaf) { return $target }
    if ($ModelPath) {
        if (-not (Test-Path -LiteralPath $ModelPath -PathType Leaf)) { throw "Model path is missing: $ModelPath" }
        return $ModelPath
    }
    return $null
}

function Get-VerifiedReleaseFile([string]$name, [string]$url, [string]$expected, [string]$destination) {
    Invoke-WebRequest -Uri $url -OutFile $destination
    if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
        throw "PolyStrata release file SHA-256 mismatch: $name"
    }
}

function Test-Installed {
    $filesPresent = (Test-Path -LiteralPath (Join-Path $root 'START-HERE.bat')) -and
        (Test-Path -LiteralPath (Join-Path $root 'engine-poly/strata-poly.exe')) -and
        (Test-Path -LiteralPath (Join-Path $root '.venv/Scripts/python.exe')) -and
        (Test-Path -LiteralPath (Join-Path $root '.venv/Lib/site-packages/nvidia/cu13/bin/x86_64')) -and
        (Test-Path -LiteralPath (Join-Path $root 'serve/server.py')) -and
        (Test-Path -LiteralPath (Join-Path $root 'strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json'))
    if (-not $filesPresent) { return $false }
    try {
        $config = Get-Content (Join-Path $root 'strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json') -Raw | ConvertFrom-Json
        return $config.host -eq '127.0.0.1' -and $config.port -eq $port -and $config.context -eq $context -and
            $config.env.STRATA_ROUTE_TAIL_SKIP -eq '0' -and @($config.lib_dirs).Count -gt 0 -and
            (Test-Path -LiteralPath $config.lib_dirs[0])
    }
    catch { return $false }
}

function Assert-Model {
    $source = Get-ModelPath
    if (-not $source) { throw "Qwen model missing; run qwen-38-llama pull first." }
    if ((Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant() -ne $release.model_sha256) {
        throw 'Qwen model SHA-256 mismatch; refusing to start PolyStrata.'
    }
    New-Item -ItemType Directory -Path $data -Force | Out-Null
    $target = Join-Path $data $modelName
    if (-not (Test-Path -LiteralPath $target)) {
        try { New-Item -ItemType HardLink -Path $target -Target $source | Out-Null }
        catch {
            $partial = "$target.$([guid]::NewGuid().ToString('N')).partial"
            try {
                Copy-Item -LiteralPath $source -Destination $partial
                if ((Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash.ToLowerInvariant() -ne $release.model_sha256) {
                    throw 'Copied Qwen model SHA-256 mismatch.'
                }
                Move-Item -LiteralPath $partial -Destination $target
            }
            finally { Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue }
        }
    }
    return $target
}

function Test-ModelPresent {
    $model = Get-ModelPath
    return $model -and (Get-Item -LiteralPath $model).Length -eq $release.model_size
}

function Set-RuntimeSettings([string]$config) {
    $settings = Get-Content $config -Raw | ConvertFrom-Json -AsHashtable
    $settings.port = $port
    $settings.host = '127.0.0.1'
    $settings.context = $context
    $settings.aliases = @($alias)
    $settings.idle_unload_s = $pin.idle_seconds
    if (-not $settings.ContainsKey('env')) { $settings.env = @{} }
    $settings.env.STRATA_ROUTE_TAIL_SKIP = '0'
    $settings.lib_dirs = @((Join-Path $root '.venv/Lib/site-packages/nvidia/cu13/bin/x86_64'))
    $settings | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $config -Encoding utf8NoBOM
}

function Install-Runtime {
    if (Test-Installed) {
        $target = Join-Path $data $modelName
        if ((Test-Path -LiteralPath $target -PathType Leaf) -and (Get-Item -LiteralPath $target).Length -eq $release.model_size) { return }
        if (Test-OwnedRuntime) { throw 'Stop PolyStrata before repairing its model.' }
        Assert-Model | Out-Null
        return
    }
    if (Test-OwnedRuntime) { throw 'Stop PolyStrata before repairing its installation.' }
    $model = Assert-Model
    $stage = Join-Path $env:TEMP "polystrata-$([guid]::NewGuid().ToString('N'))"
    $archive = Join-Path $stage 'source.zip'
    $engine = Join-Path $stage 'engine.zip'
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    try {
        Get-VerifiedReleaseFile 'source-v0.1.45-poly.8.zip' $release.source_url $release.source_sha256 $archive
        Get-VerifiedReleaseFile 'strata-poly-windows-x64-d4ca732e5d7b9b42.zip' $release.engine_url $release.engine_sha256 $engine
        $unpack = Join-Path $stage 'source'
        New-Item -ItemType Directory -Path $unpack | Out-Null
        Expand-Archive -LiteralPath $archive -DestinationPath $unpack
        $source = Get-ChildItem $unpack -Directory | Select-Object -First 1
        if (-not $source) { throw 'PolyStrata source archive is empty.' }
        New-Item -ItemType Directory -Path $root -Force | Out-Null
        Copy-Item (Join-Path $source.FullName '*') $root -Recurse -Force
        Expand-Archive -LiteralPath $engine -DestinationPath (Join-Path $root 'engine-poly') -Force
        $setup = Join-Path $root 'START-HERE.bat'
        $args = @('--family', 'qwen36', '--model', 'UD-Q3_K_M', '--context', "$context", '--port', "$port",
            '--host', '127.0.0.1', '--data-dir', (Join-Path $root 'PolyStrata-data'), '--models-dir', $data,
            '--yes', '--no-browser', '--no-start', '--custom-gguf', $model)
        $proc = Start-Process -FilePath $env:ComSpec -ArgumentList (@('/d', '/c', "`"$setup`"") + $args) `
            -WorkingDirectory $root -Wait -PassThru -NoNewWindow
        if ($proc.ExitCode -ne 0) { throw "PolyStrata setup failed with exit code $($proc.ExitCode)." }
        $python = Join-Path $root '.venv/Scripts/python.exe'
        $cudaLibs = Join-Path $root '.venv/Lib/site-packages/nvidia/cu13/bin/x86_64'
        if (-not (Test-Path $cudaLibs)) {
            & $python -m pip install --disable-pip-version-check 'nvidia-cublas==13.0.2.14' 'nvidia-cuda-runtime==13.0.96'
            if ($LASTEXITCODE -ne 0) { throw 'Could not install the pinned NVIDIA CUDA 13 runtime libraries.' }
        }
        $config = Join-Path $root 'strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json'
        if (-not (Test-Path $config)) { throw 'PolyStrata did not produce the expected model configuration.' }
        Set-RuntimeSettings $config
        if (-not (Test-Installed)) {
            throw 'Generated PolyStrata configuration does not match the pinned endpoint contract.'
        }
    }
    finally { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
}

function Test-Health {
    try { (Invoke-WebRequest "http://127.0.0.1:$port/health" -TimeoutSec 2).StatusCode -eq 200 }
    catch { $false }
}

function Test-OwnedRuntime {
    if (-not (Test-Path $pidFile)) { return $false }
    $id = 0
    if (-not [int]::TryParse((Get-Content $pidFile -Raw), [ref]$id)) { return $false }
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $id" -ErrorAction SilentlyContinue
    return $proc -and (Test-Path (Join-Path $root '.venv/Scripts/python.exe')) -and
        [string]::Equals([IO.Path]::GetFullPath($proc.ExecutablePath),
            [IO.Path]::GetFullPath((Join-Path $root '.venv/Scripts/python.exe')), [StringComparison]::OrdinalIgnoreCase) -and
        $proc.CommandLine -like '*strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json*'
}

function Test-WslRelayOnPort {
    foreach ($listener in @(Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue)) {
        $owner = Get-CimInstance Win32_Process -Filter "ProcessId = $($listener.OwningProcess)" -ErrorAction SilentlyContinue
        if ($owner.Name -eq 'wslrelay.exe') { return $true }
    }
    return $false
}

function Test-MirroredConfigured {
    $path = Join-Path $env:USERPROFILE '.wslconfig'
    if (-not (Test-Path -LiteralPath $path)) { return $false }
    $insideWsl2 = $false
    foreach ($line in Get-Content -LiteralPath $path) {
        if ($line -match '^\s*\[([^]]+)\]') { $insideWsl2 = $Matches[1] -ieq 'wsl2'; continue }
        if ($insideWsl2 -and $line -match '^\s*networkingMode\s*=\s*mirrored\s*$') { return $true }
    }
    return $false
}

function Start-Runtime {
    if (-not (Test-Path $state)) { New-Item -ItemType Directory -Path $state -Force | Out-Null }
    if (Test-OwnedRuntime) {
        if (Test-Health) { Write-Output 'PolyStrata is healthy on 127.0.0.1:8089'; return }
        throw "PolyStrata is running but not healthy; see $errorLogFile"
    }
    if (Test-Health) { throw 'Port 8089 is already served by another runtime; stop it before starting native PolyStrata.' }
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw 'Port 8089 is already bound by another process; stop it before starting native PolyStrata.'
    }
    if (-not (Test-Installed)) { throw 'PolyStrata installation is incomplete; run qwen-38 install.' }
    if (-not (Test-ModelPresent)) { throw 'Qwen model missing or has the wrong size; run qwen-38 install.' }
    if (-not (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) { throw 'NVIDIA GPU runtime unavailable: nvidia-smi was not found.' }
    $configPath = Join-Path $root 'strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json'
    Set-RuntimeSettings $configPath
    $python = Join-Path $root '.venv/Scripts/python.exe'
    $server = Join-Path $root 'serve/server.py'
    if (-not (Test-Path $python) -or -not (Test-Path $server)) { throw 'PolyStrata runtime files are incomplete; run qwen-38 install.' }
    # PowerShell's redirected process pipes keep WSL interop open until the server exits.
    $proc = Start-Process -FilePath $python -ArgumentList @($server, '--engine', 'strata', '--config', $configPath,
        '--port', "$port", '--host', '127.0.0.1') -WorkingDirectory $root -PassThru -WindowStyle Hidden
    Set-Content -LiteralPath $pidFile -Value $proc.Id -NoNewline
    for ($i = 0; $i -lt 180; $i++) {
        if (Test-Health) { Write-Output "PolyStrata ready on 127.0.0.1:8089 (pid $($proc.Id))"; return }
        if ($proc.HasExited) { throw "PolyStrata exited with code $($proc.ExitCode); see $errorLogFile" }
        Start-Sleep -Seconds 1
    }
    throw "PolyStrata health check timed out; see $errorLogFile"
}

function Stop-Runtime {
    if (-not (Test-Path $pidFile)) { Write-Output 'PolyStrata is not running'; return }
    $id = [int](Get-Content $pidFile -Raw)
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $id" -ErrorAction SilentlyContinue
    if (-not $proc -or -not $proc.ExecutablePath -or
        -not [string]::Equals([IO.Path]::GetFullPath($proc.ExecutablePath),
            [IO.Path]::GetFullPath((Join-Path $root '.venv/Scripts/python.exe')), [StringComparison]::OrdinalIgnoreCase) -or
        $proc.CommandLine -notlike '*strata-qwen36-qwen3.6-35b-a3b-ud-q3_k_m.json*') {
        Remove-Item -LiteralPath $pidFile -Force
        Write-Output 'PolyStrata is not running'; return
    }
    & taskkill.exe /PID $id /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not stop PolyStrata process tree rooted at PID $id." }
    Remove-Item -LiteralPath $pidFile -Force
    Write-Output 'PolyStrata stopped'
}

try {
    switch ($Command) {
        { $_ -in 'install', 'install-server' } { Install-Runtime; Write-Output 'PolyStrata installed'; break }
        'pull' {
            $target = Join-Path $data $modelName
            if (-not (Test-Installed) -or -not (Test-Path -LiteralPath $target -PathType Leaf) -or
                (Get-Item -LiteralPath $target).Length -ne $release.model_size) {
                throw 'PolyStrata or its model is missing; run qwen-38 install.'
            }
            Write-Output 'PolyStrata installed'; break
        }
        'up' { Start-Runtime; break }
        'auto-up' {
            if (-not (Test-ModelPresent)) { break }
            if (-not (Test-MirroredConfigured)) {
                Write-Output 'Native PolyStrata is not configured; run bootstrap.ps1 -LocalLlm to set up mirrored networking.'
                break
            }
            if (Test-WslRelayOnPort) { Write-Output 'Native PolyStrata is pending mirrored networking activation; restart WSL to release port 8089.'; break }
            Start-Runtime; break
        }
        'fallback-check' {
            if (Test-OwnedRuntime) {
                if ($Mode -eq 'status') { Write-Output 'llama.cpp fallback unavailable; native PolyStrata owns port 8089.' }
                else { throw 'Native PolyStrata owns port 8089; run qwen-38 stop before starting qwen-38-llama.' }
                exit 1
            }
            break
        }
        'stop' { Stop-Runtime; break }
        'status' {
            if ((Test-OwnedRuntime) -and (Test-Health)) { 'PolyStrata up  http://127.0.0.1:8089/v1'; exit 0 }
            if (Test-WslRelayOnPort) {
                if (-not (Test-MirroredConfigured)) {
                    'PolyStrata needs-setup  run bootstrap.ps1 -LocalLlm to configure mirrored networking'; exit 0
                }
                'PolyStrata pending-activation  WSL owns port 8089; restart WSL for mirrored networking'; exit 0
            }
            'PolyStrata down'; exit 1
        }
        'check' { if (-not (Test-Installed)) { throw 'PolyStrata missing; run qwen-38 install.' }; if (-not (Test-ModelPresent)) { throw 'Qwen model missing or has the wrong size.' }; 'PolyStrata installed'; break }
        'has-model' { if (Test-ModelPresent) { exit 0 }; exit 1 }
        'plan' { 'runtime  PolyStrata native Windows'; 'model    Qwen3.8 UD-Q3_K_M'; 'context  131072'; break }
    }
    exit 0
}
catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
