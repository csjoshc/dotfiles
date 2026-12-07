#Requires -Version 7.3
[CmdletBinding()]
param([Parameter(Position = 0)][ValidateSet('install', 'up', 'stop', 'status', 'check', 'plan')][string]$Command = 'status',
    [string]$SourceDir)

$ErrorActionPreference = 'Stop'
$pin = Get-Content (Join-Path $PSScriptRoot 'qwen40.json') -Raw | ConvertFrom-Json
$release = $pin.engine
$model = $pin.model
$root = Join-Path $env:LOCALAPPDATA "local-llm/qwen40/polystrata/$($release.tag)"
$runtime = Join-Path $root 'terminal'
$data = Join-Path $env:LOCALAPPDATA 'local-llm/qwen40/models'
$state = Join-Path $env:LOCALAPPDATA 'local-llm/qwen40/state'
$pidFile = Join-Path $state 'server.pid'
$configName = 'strata-qwen40.json'
$config = Join-Path $root $configName
$logFile = Join-Path $root 'strata-qwen40.log'
$port = $pin.port
$context = $pin.context
$alias = $pin.alias
$modelDir = Join-Path $data "$($model.repo -replace '/', '--')@$($model.revision.Substring(0, 12))"

function Get-ShardPaths {
    return @($model.shards | ForEach-Object {
        [pscustomobject]@{ Name = $_.name; Path = (Join-Path $modelDir $_.name); Size = $_.size; Sha = $_.sha256 }
    })
}

function Test-Shards {
    foreach ($shard in Get-ShardPaths) {
        if (-not (Test-Path -LiteralPath $shard.Path -PathType Leaf)) { return $false }
        if ((Get-Item -LiteralPath $shard.Path).Length -ne $shard.Size) { return $false }
        if ((Get-FileHash -LiteralPath $shard.Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $shard.Sha) { return $false }
    }
    return $true
}

function Test-SourceShards {
    foreach ($shard in Get-ShardPaths) {
        $source = if ($SourceDir) { Join-Path $SourceDir $shard.Name } else { $shard.Path }
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { return $false }
    }
    return $true
}

function Assert-Shards {
    # The WSL controller already verified the source hashes. Copy once, then verify the NTFS copy;
    # hashing 27 GB across the WSL UNC mount is far slower than hashing the local file.
    foreach ($shard in Get-ShardPaths) {
        $source = if ($SourceDir) { Join-Path $SourceDir $shard.Name } else { $shard.Path }
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "qwen-40 shard missing: $source" }
        if ((Get-Item -LiteralPath $source).Length -ne $shard.Size) { throw "qwen-40 shard size mismatch: $($shard.Name)" }
        if (Test-Path -LiteralPath $shard.Path -PathType Leaf) {
            if ((Get-FileHash -LiteralPath $shard.Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $shard.Sha) {
                throw "qwen-40 shard SHA-256 mismatch: $($shard.Name); run qwen-40 pull"
            }
            continue
        }
        New-Item -ItemType Directory -Path $modelDir -Force | Out-Null
        try { New-Item -ItemType HardLink -Path $shard.Path -Target $source | Out-Null }
        catch {
            $partial = "$($shard.Path).$([guid]::NewGuid().ToString('N')).partial"
            try {
                Copy-Item -LiteralPath $source -Destination $partial
                if ((Get-Item -LiteralPath $partial).Length -ne $shard.Size) {
                    throw "Copied qwen-40 shard size mismatch: $($shard.Name)"
                }
                Move-Item -LiteralPath $partial -Destination $shard.Path
            }
            finally { Remove-Item -LiteralPath $partial -Force -ErrorAction SilentlyContinue }
        }
        if ((Get-FileHash -LiteralPath $shard.Path -Algorithm SHA256).Hash.ToLowerInvariant() -ne $shard.Sha) {
            throw "qwen-40 shard SHA-256 mismatch: $($shard.Name); run qwen-40 pull"
        }
    }
}

function Invoke-VerifiedDownload([string]$url, [string]$expected, [string]$destination) {
    Invoke-WebRequest -Uri $url -OutFile $destination
    if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected) {
        throw "Download SHA-256 mismatch: $url"
    }
}

function Get-Python {
    $pinned = Join-Path $runtime '.venv/Scripts/python.exe'
    if (Test-Path -LiteralPath $pinned) { return $pinned }
    return Join-Path $root '.venv/Scripts/python.exe'
}

function Get-CudaLibs {
    $pinned = Join-Path $runtime '.venv/Lib/site-packages/nvidia/cu13/bin/x86_64'
    if (Test-Path -LiteralPath $pinned) { return $pinned }
    return Join-Path $root '.venv/Lib/site-packages/nvidia/cu13/bin/x86_64'
}

function Test-Installed {
    if (-not ((Test-Path -LiteralPath (Join-Path $root 'START-HERE.bat')) -and
              (Test-Path -LiteralPath (Join-Path $runtime 'engine-poly/strata-poly.exe')) -and
              (Test-Path -LiteralPath (Get-Python)) -and
              (Test-Path -LiteralPath (Join-Path $runtime 'serve/server.py')) -and
              (Test-Path -LiteralPath (Get-CudaLibs)) -and
              (Test-Path -LiteralPath $config))) { return $false }
    try {
        $settings = Get-Content $config -Raw | ConvertFrom-Json
        return $settings.host -eq '127.0.0.1' -and $settings.port -eq $port -and $settings.context -eq $context -and
            @($settings.lib_dirs).Count -gt 0 -and (Test-Path -LiteralPath $settings.lib_dirs[0])
    }
    catch { return $false }
}

function Set-RuntimeSettings {
    $settings = Get-Content $config -Raw | ConvertFrom-Json -AsHashtable
    $settings.host = '127.0.0.1'
    $settings.port = $port
    $settings.context = $context
    $settings.aliases = @($alias)
    $settings.idle_unload_s = $pin.idle_seconds
    if (-not $settings.ContainsKey('env')) { $settings.env = @{} }
    $settings.lib_dirs = @((Get-CudaLibs))
    $settings | ConvertTo-Json -Depth 20 | Set-Content -LiteralPath $config -Encoding utf8NoBOM
}

function Test-OwnedRuntime {
    if (-not (Test-Path $pidFile)) { return $false }
    $id = 0
    if (-not [int]::TryParse((Get-Content $pidFile -Raw), [ref]$id)) { return $false }
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $id" -ErrorAction SilentlyContinue
    return $proc -and (Test-Path -LiteralPath (Get-Python)) -and
        [string]::Equals([IO.Path]::GetFullPath($proc.ExecutablePath),
            [IO.Path]::GetFullPath((Get-Python)), [StringComparison]::OrdinalIgnoreCase) -and
        $proc.CommandLine -like "*$configName*"
}

function Install-Runtime {
    if (-not (Test-Shards)) {
        if (-not (Test-SourceShards)) { throw 'Qwen4 shards missing; run qwen-40 pull.' }
        if (Test-OwnedRuntime) { throw 'Stop qwen-40 before repairing its installation.' }
        Assert-Shards
    }
    if (Test-Installed) { return }
    if (Test-OwnedRuntime) { throw 'Stop qwen-40 before repairing its installation.' }
    Assert-Shards
    $stage = Join-Path $env:TEMP "qwen40-$([guid]::NewGuid().ToString('N'))"
    New-Item -ItemType Directory -Path $stage -Force | Out-Null
    try {
        $sourceZip = Join-Path $stage 'source.zip'
        $engineZip = Join-Path $stage 'engine.zip'
        Invoke-VerifiedDownload $release.source_url $release.source_sha256 $sourceZip
        $assetUrl = "https://github.com/simplexai-labs/PolyStrata/releases/download/$($release.tag)/$($release.asset)"
        Invoke-VerifiedDownload $assetUrl $release.sha256 $engineZip
        $unpack = Join-Path $stage 'source'
        New-Item -ItemType Directory -Path $unpack | Out-Null
        Expand-Archive -LiteralPath $sourceZip -DestinationPath $unpack
        $source = Get-ChildItem $unpack -Directory | Select-Object -First 1
        if (-not $source) { throw 'PolyStrata source archive is empty.' }
        New-Item -ItemType Directory -Path $root -Force | Out-Null
        Copy-Item (Join-Path $source.FullName '*') $root -Recurse -Force
        Expand-Archive -LiteralPath $engineZip -DestinationPath (Join-Path $root 'engine-poly') -Force
        $setup = Join-Path $root 'START-HERE.bat'
        # The engine rejects a GGUF it cannot run; inspect before any config is generated.
        $inspect = Start-Process -FilePath $env:ComSpec -ArgumentList (@('/d', '/c', "`"$setup`"", '--inspect', $modelDir)) `
            -WorkingDirectory $root -Wait -PassThru -NoNewWindow
        if ($inspect.ExitCode -ne 0) { throw 'PolyStrata rejects the qwen-40 GGUF shards; see the inspect output.' }
        $arguments = @('--custom-gguf', $modelDir, '--port', "$port", '--context', "$context",
            '--host', '127.0.0.1', '--data-dir', (Join-Path $root 'PolyStrata-data'),
            '--yes', '--no-browser', '--no-start')
        $proc = Start-Process -FilePath $env:ComSpec -ArgumentList (@('/d', '/c', "`"$setup`"") + $arguments) `
            -WorkingDirectory $root -Wait -PassThru -NoNewWindow
        if ($proc.ExitCode -ne 0) { throw "PolyStrata setup failed with exit code $($proc.ExitCode)." }
        $python = Get-Python
        $cudaLibs = Get-CudaLibs
        if (-not (Test-Path $cudaLibs)) {
            & $python -m pip install --disable-pip-version-check 'nvidia-cublas==13.0.2.14' 'nvidia-cuda-runtime==13.0.96'
            if ($LASTEXITCODE -ne 0) { throw 'Could not install the pinned NVIDIA CUDA 13 runtime libraries.' }
        }
        $generated = @(Get-ChildItem -LiteralPath $root -Filter 'strata-*.json' -File) +
            @(Get-ChildItem -LiteralPath $runtime -Filter 'strata-*.json' -File -ErrorAction SilentlyContinue) |
            Where-Object { $_.Name -ne $configName } | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if (-not $generated) { throw 'PolyStrata setup did not produce a run config.' }
        Copy-Item -LiteralPath $generated.FullName -Destination $config -Force
        Set-RuntimeSettings
        if (-not (Test-Installed)) { throw 'Generated qwen-40 config does not match the pinned endpoint.' }
    }
    finally { Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue }
}

function Test-Health {
    try { (Invoke-WebRequest "http://127.0.0.1:$port/health" -TimeoutSec 2).StatusCode -eq 200 }
    catch { $false }
}

function Start-Runtime {
    if (-not (Test-Path $state)) { New-Item -ItemType Directory -Path $state -Force | Out-Null }
    if (Test-OwnedRuntime) {
        if (Test-Health) { Write-Output "qwen-40 up  http://127.0.0.1:$port/v1"; return }
        throw "qwen-40 is running but unhealthy; see $logFile"
    }
    if (Test-Health) { throw "Port $port is served by another process; stop it before starting qwen-40." }
    if (Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        throw "Port $port is already bound; stop its owner before starting qwen-40."
    }
    if (-not (Test-Installed)) { throw 'qwen-40 installation is incomplete; run qwen-40 install.' }
    if (-not (Test-Shards)) { throw 'Qwen4 shards missing; run qwen-40 pull.' }
    $python = Get-Python
    $server = Join-Path $runtime 'serve/server.py'
    # PowerShell's redirected process pipes keep WSL interop open until the server exits; the engine writes $logFile.
    $proc = Start-Process -FilePath $python -ArgumentList @($server, '--engine', 'strata', '--config', $config,
        '--port', "$port", '--host', '127.0.0.1') -WorkingDirectory $root -PassThru -WindowStyle Hidden
    Set-Content -LiteralPath $pidFile -Value $proc.Id -NoNewline
    for ($i = 0; $i -lt 180; $i++) {
        if (Test-Health) { Write-Output "qwen-40 ready on http://127.0.0.1:$port/v1 (pid $($proc.Id))"; return }
        if ($proc.HasExited) { throw "qwen-40 exited with code $($proc.ExitCode); see $logFile" }
        Start-Sleep -Seconds 1
    }
    throw "qwen-40 health check timed out; see $logFile"
}

function Stop-Runtime {
    if (-not (Test-Path $pidFile)) { Write-Output 'qwen-40 is not running'; return }
    $id = [int](Get-Content $pidFile -Raw)
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $id" -ErrorAction SilentlyContinue
    if (-not $proc -or -not $proc.ExecutablePath -or
        -not [string]::Equals([IO.Path]::GetFullPath($proc.ExecutablePath),
            [IO.Path]::GetFullPath((Get-Python)), [StringComparison]::OrdinalIgnoreCase) -or
        $proc.CommandLine -notlike "*$configName*") {
        Remove-Item -LiteralPath $pidFile -Force
        Write-Output 'qwen-40 is not running'; return
    }
    & taskkill.exe /PID $id /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not stop qwen-40 process tree rooted at PID $id." }
    Remove-Item -LiteralPath $pidFile -Force
    Write-Output 'qwen-40 stopped'
}

try {
    switch ($Command) {
        'install' { Install-Runtime; Write-Output 'qwen-40 installed'; break }
        'up' { Start-Runtime; break }
        'stop' { Stop-Runtime; break }
        'status' {
            if ((Test-OwnedRuntime) -and (Test-Health)) { "qwen-40 up  http://127.0.0.1:$port/v1"; exit 0 }
            'qwen-40 down'; exit 1
        }
        'check' {
            if (-not (Test-Installed)) { throw 'qwen-40 installation missing; run qwen-40 install.' }
            if (-not (Test-Shards)) { throw 'Qwen4 shards missing; run qwen-40 pull.' }
            'qwen-40 installed'; break
        }
        'plan' {
            "model    $($model.repo)@$($model.revision)"
            "shards   $((Get-ShardPaths | ForEach-Object { $_.Name }) -join ', ')"
            "engine   PolyStrata $($release.tag)"
            "endpoint http://127.0.0.1:$port/v1  model=$alias  context=$context"
            break
        }
    }
    exit 0
}
catch { [Console]::Error.WriteLine($_.Exception.Message); exit 1 }
