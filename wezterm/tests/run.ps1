# Native runtime gate. A successful WezTerm process exit is not a test result:
# every Lua suite must write its assertion summary, or this gate fails.
[CmdletBinding()]
param([string] $WezTerm = $env:WEZTERM_TEST_BIN)
$ErrorActionPreference = 'Stop'
$root = (Split-Path -Parent $PSScriptRoot).Replace('\', '/')
if (!$WezTerm) {
    $found = Get-Command wezterm.exe -ErrorAction SilentlyContinue
    if ($found) { $WezTerm = $found.Source }
    else {
        $WezTerm = Get-ChildItem -Path "$env:LOCALAPPDATA/Programs/WezTerm-nightly-*/*/wezterm.exe" |
            Sort-Object FullName -Descending | Select-Object -First 1 -ExpandProperty FullName
    }
}
if (!$WezTerm -or !(Test-Path -LiteralPath $WezTerm)) { throw 'Native nightly WezTerm is required' }
$temporary = Join-Path ([IO.Path]::GetTempPath()) ('wezterm-runtime-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $temporary | Out-Null
$saved = @{}
foreach ($name in @('WEZ_PROD', 'WEZTERM_TEST_PWSH', 'WEZTERM_TEST_BIN', 'WEZTERM_AGENT_STATUS_DIR', 'WEZTERM_FRONTEND')) {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
function LuaString([string] $value) { return '"' + $value.Replace('\', '/').Replace('"', '\"') + '"' }
$failures = 0
$distro = if ($env:WEZTERM_WSL_DISTRO) { $env:WEZTERM_WSL_DISTRO } else { 'Ubuntu-24.04' }
try {
    # Native suites simulate macOS too; do not let its tmux default change their test subject.
    $env:WEZTERM_FRONTEND = 'native'
    $env:WEZ_PROD = "$root/wezterm.lua"
    $env:WEZTERM_TEST_PWSH = (Get-Command pwsh.exe -ErrorAction Stop).Source
    $env:WEZTERM_TEST_BIN = $WezTerm
    $env:WEZTERM_AGENT_STATUS_DIR = Join-Path $temporary 'status'
    New-Item -ItemType Directory -Path $env:WEZTERM_AGENT_STATUS_DIR | Out-Null
    # A hung suite is a failure, not a gate that never finishes. The slowest suite takes seconds.
    $suiteTimeoutMs = 180000
    foreach ($suite in @('logic', 'windows', 'workspace', 'palette', 'links', 'prune')) {
        $report = Join-Path $temporary "$suite.txt"
        $wrapper = Join-Path $temporary "$suite.lua"
        $source = @(
            'local wezterm = require("wezterm")',
            ('wezterm.config_dir = ' + (LuaString $root)),
            ('wezterm.config_file = ' + (LuaString "$root/tests/${suite}_test.lua")),
            ('io.stderr = assert(io.open(' + (LuaString $report) + ', "w"))'),
            'print = function(...) local s = {} for _, v in ipairs({...}) do s[#s+1] = tostring(v) end io.stderr:write(table.concat(s, " ") .. "\n") end',
            'local result = assert(loadfile(wezterm.config_file))()',
            'io.stderr:flush()',
            'return result'
        ) -join "`n"
        [IO.File]::WriteAllText($wrapper, $source, [Text.UTF8Encoding]::new($false))
        # A config that blocks its own evaluation never returns, so bound it; redirection to files
        # keeps a killed child from blocking the reader.
        $stdout = Join-Path $temporary "$suite.out"
        $stderr = Join-Path $temporary "$suite.err"
        # A .ps1 fixture (windows/tests/test_runner.py) is not a Win32 executable; PowerShell only
        # starts it through its own binary. Real WezTerm is always an .exe.
        $binary = $WezTerm
        $arguments = @('--config-file', $wrapper, 'show-keys')
        if ($WezTerm -notmatch '\.exe$') {
            $binary = (Get-Command pwsh.exe -ErrorAction Stop).Source
            $arguments = @('-NoProfile', '-File', $WezTerm) + $arguments
        }
        $run = Start-Process -FilePath $binary -ArgumentList $arguments `
            -NoNewWindow -PassThru -RedirectStandardOutput $stdout -RedirectStandardError $stderr
        $timedOut = -not $run.WaitForExit($suiteTimeoutMs)
        if ($timedOut) {
            # wezterm.exe only launches wezterm-gui.exe, which is what holds the config.
            & taskkill.exe /T /F /PID $run.Id 2>&1 | Out-Null
            $run.WaitForExit(5000) | Out-Null
        }
        $output = @()
        foreach ($file in @($stdout, $stderr)) {
            if (Test-Path -LiteralPath $file) { $output += @(Get-Content -LiteralPath $file -Raw) }
        }
        $exitCode = if ($timedOut) { 124 } else { $run.ExitCode }
        [string]$summary = if ($timedOut) { "timed out after $($suiteTimeoutMs / 1000)s" }
            elseif (Test-Path -LiteralPath $report) { Get-Content -LiteralPath $report -Raw }
            else { '' }
        $expectedSummary = '(?m)^' + $suite.ToUpperInvariant() + ' TEST: [1-9]\d* passed, 0 failed\r?$'
        $configError = ($output -join "`n") -match '\bERROR\b|Error converting|configuration error'
        if ($exitCode -ne 0 -or $configError -or $summary -notmatch $expectedSummary -or $summary -match '(?m)^\s*FAIL|TEST NOTE:.*skipped') {
            $failures++
            Write-Output "FAIL $suite`: $summary"
            $output | Where-Object { "$_" -match 'ERROR|error' } | Write-Output
        } else { Write-Output $summary.Trim() }
    }
    & python -X utf8 -B -I (Join-Path (Split-Path -Parent $root) 'tests/terminal_bindings_test.py')
    if ($LASTEXITCODE -ne 0) { $failures++ }
    # The native prerequisites are Python 3 and PowerShell, not uv; the root conftest runs on
    # the system pytest as well as the pinned dev version.
    & python -m pytest -q -p no:xdist `
        (Join-Path $PSScriptRoot 'herdr_frontend_test.py') (Join-Path $PSScriptRoot 'herdr_config_test.py')
    if ($LASTEXITCODE -ne 0) { $failures++ }
    & python (Join-Path $PSScriptRoot 'test_install.py')
    if ($LASTEXITCODE -ne 0) { $failures++ }
    & python (Join-Path $PSScriptRoot 'windows_wsl_test.py')
    if ($LASTEXITCODE -ne 0) { $failures++ }
    & python -B (Join-Path $PSScriptRoot 'windows_tmux_test.py')
    if ($LASTEXITCODE -ne 0) { $failures++ }
    $linuxTest = (& wsl.exe --distribution $distro --exec wslpath -u "$root/tests/wsl_bridge_test.py").Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve Linux test path' }
    & wsl.exe --distribution $distro --exec python3 $linuxTest
    if ($LASTEXITCODE -ne 0) { $failures++ }
    $linuxTmuxTest = (& wsl.exe --distribution $distro --exec wslpath -u "$(Split-Path -Parent $root)/tests/terminal/tmux_wsl_test.py").Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve WSL tmux test path' }
    & wsl.exe --distribution $distro --exec python3 -B $linuxTmuxTest
    if ($LASTEXITCODE -ne 0) { $failures++ }
    # Only the click guard: the rest of SessionTests assumes a Mac client and Mac-only Claude argv.
    $linuxClickTest = (& wsl.exe --distribution $distro --exec wslpath -u "$root/tests/tmux_frontend_test.py").Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Could not resolve Linux click test path' }
    & wsl.exe --distribution $distro --exec python3 -B $linuxClickTest SessionTests.test_a_click_in_a_pane_keeps_the_clipboard_and_a_drag_copies
    if ($LASTEXITCODE -ne 0) { $failures++ }
    Write-Output "WINDOWS RUNTIME GATE: $failures failing suites; evidence: $temporary"
} finally {
    foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
}
exit ([int]($failures -gt 0))
