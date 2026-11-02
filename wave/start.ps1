# Manual launcher: setting this in WSL cannot suppress the Windows server's diagnostics ping.
#Requires -Version 7.0
$ErrorActionPreference = 'Stop'
$candidates = @(
    (Join-Path $env:LOCALAPPDATA 'Programs/waveterm/Wave.exe'),
    (Join-Path $env:ProgramFiles 'waveterm/Wave.exe'),
    (Join-Path $env:ProgramFiles 'Wave/Wave.exe')
)
$executable = $candidates | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $executable) { throw 'Wave is missing. Run the narrow wave/install.ps1 adapter first.' }
$env:WAVETERM_NOPING = '1'
Start-Process -FilePath $executable
