#Requires -Version 7.0
<# Desktop probe. Execute only on explicit operator request, never from a test suite.
   Launches one disposable frontend window; only observed results count as evidence.
   Run: pwsh -NoProfile -STA -File tests/terminal/platforms/windows/run.ps1
#>
param([string]$Distro = 'Ubuntu-24.04',
      [ValidateSet('Terminal','WezTerm','Both')][string]$Frontend = 'Terminal',
      [ValidateSet('Native','Macros','Appearance','All')][string]$Suite = 'Native')
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

function Wait-Uat([scriptblock]$Condition, [string]$Description) {
    $elapsed=[Diagnostics.Stopwatch]::StartNew()
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    do {
        $value = & $Condition
        if ($value) {
            if (Get-Variable report -Scope Script -ErrorAction SilentlyContinue) {
                $script:report.timings += @{case=$script:report.current_case;observation=$Description;ms=$elapsed.Elapsed.TotalMilliseconds}
            }
            return $value
        }
        Start-Sleep -Milliseconds 100
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Timed out: $Description"
}

function Get-TerminalUatState {
    $root = [Windows.Automation.AutomationElement]::FromHandle($script:windowHandle)
    $items = $root.FindAll([Windows.Automation.TreeScope]::Descendants,
        [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::ClassNameProperty, 'TermControl'))
    $panes = @(foreach ($item in $items) {
        if (-not $item.Current.IsOffscreen) {
            $rect = $item.Current.BoundingRectangle
            @{ x=$rect.X; y=$rect.Y; w=$rect.Width; h=$rect.Height; focused=$item.Current.HasKeyboardFocus }
        }
    })
    $bounds=$root.Current.BoundingRectangle
    $window=@{x=$bounds.X;y=$bounds.Y;w=$bounds.Width;h=$bounds.Height}
    $tabs = $root.FindAll([Windows.Automation.TreeScope]::Descendants,
        [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::ControlTypeProperty,
            [Windows.Automation.ControlType]::TabItem))
    $selected=@(foreach ($tab in $tabs) {
        $item=$tab.GetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern)
        if ($item.Current.IsSelected) { $tab.GetRuntimeId() -join ':' }
    })
    if ($selected.Count -gt 1 -or ($tabs.Count -gt 0 -and $selected.Count -ne 1)) {
        throw 'Cannot identify the selected Windows Terminal tab'
    }
    $selectedTab=if ($selected.Count -eq 1) { $selected[0] } else { $null }
    @{ tabs=$tabs.Count; panes=$panes; tab_ids=@($tabs | ForEach-Object { $_.GetRuntimeId() -join ":" });
       tab_names=@($tabs | ForEach-Object { $_.Current.Name }); titles=@($tabs | ForEach-Object { $_.Current.Name });
       selected_tab=$selectedTab; window=$window }
}

function Save-UatReport {
    $script:report | ConvertTo-Json -Depth 15 | Set-Content -LiteralPath $script:reportPath -Encoding utf8
}

function Wait-UatLayout([int]$Tabs, [int]$Panes) {
    $stable = @{ last=''; count=0 }
    Wait-Uat {
        $state = Get-UatState
        if ($null -eq $state) { $stable.count=0; return }
        $key = $state | ConvertTo-Json -Depth 5 -Compress
        $ready = $state.tabs -eq $Tabs -and $state.panes.Count -eq $Panes -and
            @($state.panes | Where-Object focused).Count -eq 1
        if ($ready -and $key -ceq $stable.last) { $stable.count++ } else { $stable.count=0 }
        $stable.last=$key
        if ($stable.count -ge 3) { $state }
    } "$Tabs tabs / $Panes panes with stable geometry and focus"
}

function Save-UatScreenshot([string]$Id) {
    [BootstrapUatInput]::Guard()
    $bounds = [Windows.Automation.AutomationElement]::FromHandle($script:windowHandle).Current.BoundingRectangle
    $bitmap = [Drawing.Bitmap]::new([int]$bounds.Width, [int]$bounds.Height)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.CopyFromScreen([int]$bounds.X, [int]$bounds.Y, 0, 0, $bitmap.Size)
        $bitmap.Save((Join-Path $script:run "$Id.png"), [Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
    "$Id.png"
}

function Save-UatDesktopScreenshot([string]$Id) {
    [BootstrapUatInput]::Guard()
    $bounds = [Windows.Forms.Screen]::FromHandle($script:windowHandle).Bounds
    $script:lastDesktopCaptureBounds=@{x=$bounds.X;y=$bounds.Y;w=$bounds.Width;h=$bounds.Height}
    $bitmap = [Drawing.Bitmap]::new([int]$bounds.Width, [int]$bounds.Height)
    $graphics = [Drawing.Graphics]::FromImage($bitmap)
    try {
        $graphics.CopyFromScreen([int]$bounds.X, [int]$bounds.Y, 0, 0, $bitmap.Size)
        $bitmap.Save((Join-Path $script:run "$Id.png"), [Drawing.Imaging.ImageFormat]::Png)
    } finally { $graphics.Dispose(); $bitmap.Dispose() }
    "$Id.png"
}

function Add-UatCase([string]$Id, $Evidence, [bool]$Capture=$true) {
    $row = @{ id=$Id; evidence=$Evidence; observed_at=[DateTime]::UtcNow.ToString('o') }
    if ($script:windowHandle -ne [IntPtr]::Zero) {
        try { $row.screenshot=if($Capture){Save-UatScreenshot $Id}else{"$Id.png"} }
        catch { $row.screenshot_error = $_.Exception.Message }
    }
    $script:report.cases += $row
    Save-UatReport
    Write-Host "Observed: $Id (offline reviewer decides pass/fail)"
}

function Get-UatReceipt([string]$Label) {
    $path = Join-Path $script:run "$Label.json"
    if (Test-Path -LiteralPath $path) { Get-Content -Raw -LiteralPath $path | ConvertFrom-Json -AsHashtable }
}

function Send-UatChord([int[]]$Keys) { [BootstrapUatInput]::Chord($Keys) }

function Read-UatClipboard {
    $value = Wait-Uat {
        try { @{ text=[Windows.Forms.Clipboard]::GetText() } }
        catch { if ($_.Exception.GetBaseException() -isnot [Runtime.InteropServices.ExternalException]) { throw } }
    } 'clipboard becoming readable'
    $value.text
}

function Start-UatWorker([string]$Label) {
    # Shell quote only paths/identifiers generated by this driver; no clipboard command paste.
    $quote = { param($s) "'" + $s.Replace("'", "'\''") + "'" }
    $command = 'python3 ' + (& $quote $script:linuxWorker) + ' --worker ' +
        (& $quote $script:linuxRun) + " --label $Label --nonce $script:nonce"
    [BootstrapUatInput]::Text($command)
    Send-UatChord @(0x0D)
    $receipt = Wait-Uat { Get-UatReceipt $Label } "WSL worker $Label"
    if ($receipt.nonce -cne $script:nonce -or $receipt.profile -ine $script:profile) {
        throw 'Worker nonce/profile mismatch'
    }
    return $receipt
}

function Capture-UatInput([string]$Id, [string]$Label, [scriptblock]$Action) {
    $script:report.current_case = $Id
    $before = (Get-UatReceipt $Label).data_hex
    & $Action
    try {
        $null = Wait-Uat { (Get-UatReceipt $Label).data_hex.Length -gt $before.Length } "$Id downstream bytes"
    } catch {
        Add-UatCase $Id @{ hex=''; error=$_.Exception.Message }
        return # A failed byte check must not hide the remaining independent input cases.
    }
    Start-Sleep -Milliseconds 250
    $after = (Get-UatReceipt $Label).data_hex
    if (-not $after.StartsWith($before)) { throw 'Receipt input was rewritten' }
    Add-UatCase $Id @{ hex=$after.Substring($before.Length) }
}

function Measure-UatRoundtrip {
    $samples=@()
    for ($sample=0; $sample -lt 5; $sample++) {
        $before=(Get-UatReceipt 'source').data_hex
        $elapsed=[Diagnostics.Stopwatch]::StartNew()
        Send-UatChord @(0x11,0x43)
        do {
            $after=(Get-UatReceipt 'source').data_hex
            if ($after.Length -gt $before.Length) { break }
            Start-Sleep -Milliseconds 5
        } while ($elapsed.Elapsed.TotalMilliseconds -lt 1000)
        if (-not $after.StartsWith($before) -or $after.Substring($before.Length) -cne '03') {
            throw 'Roundtrip did not receive exactly Ctrl+C in its source PTY within 1s'
        }
        $samples+=$elapsed.Elapsed.TotalMilliseconds
    }
    $script:report.performance=@{operation='ctrl-c';samples_ms=$samples}
    Save-UatReport
}

. (Join-Path $PSScriptRoot 'frontend.ps1')
. (Join-Path $PSScriptRoot 'macros.ps1')
. (Join-Path $PSScriptRoot 'group.ps1')
. (Join-Path $PSScriptRoot 'agent_status.ps1')
. (Join-Path $PSScriptRoot 'appearance.ps1')
. (Join-Path $PSScriptRoot 'desktop_suite.ps1')

# Defining functions is safe for static/offline tests. Desktop APIs initialize only here.
if ($MyInvocation.InvocationName -eq '.') { return }
if (-not $IsWindows -or [Threading.Thread]::CurrentThread.ApartmentState -ne 'STA') {
    throw 'Run natively on Windows with pwsh -NoProfile -STA -File tests/terminal/platforms/windows/run.ps1'
}
if ($Distro -notmatch '^[A-Za-z0-9_.-]+$') { throw 'Distro must be a WSL distribution name without spaces' }
$repo = (Resolve-Path (Join-Path $PSScriptRoot '../../../..')).Path
$null=& python (Join-Path $PSScriptRoot '../../catalog.py') --matrix --frontend $Frontend --suite $Suite
if ($LASTEXITCODE -ne 0) { throw "Unsupported frontend/suite selection: $Frontend/$Suite" }
if ($Frontend -eq 'Both' -or $Suite -eq 'All') {
    $group = Invoke-UatGroup -Repo $repo -Driver $PSCommandPath -Distro $Distro -Frontend $Frontend -Suite $Suite
    Write-Host "Group evidence: $($group.directory)"
    if ($group.archive) { Write-Host "Evidence ZIP: $($group.archive)" }
    exit $group.exit_code
}
$nonce = [Guid]::NewGuid().ToString('N')
$run = Join-Path $repo ".plan/live/terminal-uat-$nonce"
$null = New-Item -ItemType Directory -Path $run
$reportPath = Join-Path $run 'report.json'
$digest = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes("bootstrap:$Distro"))
$profile = [Guid]::new([byte[]]$digest[0..15]).ToString('B')
$report = @{ schema=3; nonce=$nonce; profile=$profile; distro=$Distro; frontend=$Frontend; suite=$Suite; timings=@(); cases=@();
    started_at=[DateTime]::UtcNow.ToString('o'); driver_error=$null; current_case=$null;
    scope='Synthetic native desktop input into direct WSL; not hardware, tmux or agent acceptance';
    untested=@('physical keyboard/mouse', 'agent composers/lifecycle', 'tmux macros',
               'image pixels', 'visual theme/focus judgement', 'native notifications');
    source_hashes=@{} }
$sourceFiles = @(& python (Join-Path $PSScriptRoot '../../catalog.py') --sources --frontend $Frontend --suite $Suite)
if ($LASTEXITCODE -ne 0 -or -not $sourceFiles.Count) { throw 'Cannot load required source manifest' }
foreach ($file in $sourceFiles) {
    $report.source_hashes[$file] = (Get-FileHash -LiteralPath (Join-Path $repo $file)).Hash
}
$report.commit = (& git -C $repo rev-parse HEAD)
if ($LASTEXITCODE -ne 0 -or $report.commit -notmatch '^[0-9a-f]{40}$') {
    throw 'Cannot identify the tested Git commit; use a Windows-created worktree for native UAT'
}
$report.host_version = [Environment]::OSVersion.VersionString
$settingsPaths = if ($Frontend -eq 'WezTerm') { @{ 'wezterm-config'=(Join-Path $repo 'wezterm/wezterm.lua'); 'wezterm-local'=(Join-Path $repo 'wezterm/local.lua') } } else { @{
    'terminal-stable'=(Join-Path $env:LOCALAPPDATA 'Packages/Microsoft.WindowsTerminal_8wekyb3d8bbwe/LocalState/settings.json')
    'terminal-unpackaged'=(Join-Path $env:LOCALAPPDATA 'Microsoft/Windows Terminal/settings.json')
} }
$report.settings_hashes = @{}
foreach ($name in $settingsPaths.Keys) {
    if (Test-Path -LiteralPath $settingsPaths[$name]) {
        $report.settings_hashes[$name] = (Get-FileHash -LiteralPath $settingsPaths[$name]).Hash
    } elseif ($name -eq 'wezterm-local') { $report.settings_hashes[$name] = 'absent' }
}
Save-UatReport
$windowHandle = [IntPtr]::Zero
$savedClipboard = $null
$clipboardOwned = $false
$clipboardSequence = 0
$savedSocket=$env:WEZTERM_UNIX_SOCKET
$savedStatus=$env:WEZTERM_AGENT_STATUS_DIR
$savedFrontend=$env:WEZTERM_FRONTEND
try {
    # These desktop scenarios inspect native pane and tab IDs from wezterm cli.
    if ($Frontend -eq 'WezTerm') { $env:WEZTERM_FRONTEND='native' }
    Get-Command wsl.exe, python -ErrorAction Stop | Out-Null
    $terminal = Join-Path $env:LOCALAPPDATA 'Microsoft/WindowsApps/wt.exe'
    if ($Frontend -eq 'Terminal' -and -not (Test-Path -LiteralPath $terminal)) {
        throw 'Windows Terminal stable execution alias is missing'
    }
    Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
    Add-Type -Path (Join-Path $PSScriptRoot 'input.cs')
    # CLI receipts and pane titles are UTF-8; the ambient OEM codepage would
    # patch-decode them (a middle dot becomes Cp437 box characters).
    [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
    $null = [BootstrapUatInput]::SetThreadDpiAwarenessContext([IntPtr](-4))
    # Materialize existing clipboard formats before changing them; never save their contents in reports.
    $savedClipboard = [Windows.Forms.DataObject]::new()
    $original = [Windows.Forms.Clipboard]::GetDataObject()
    if ($null -ne $original) {
        foreach ($format in $original.GetFormats($false)) {
            $savedClipboard.SetData($format, $false, $original.GetData($format, $false))
        }
    }
    $linuxRun = (& wsl.exe --distribution $Distro --exec wslpath -u $run).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $linuxRun.StartsWith('/')) { throw 'Cannot translate UAT receipt path' }
    $linuxWorker = (& wsl.exe --distribution $Distro --exec wslpath -u (Join-Path $PSScriptRoot 'worker.py')).Trim()
    if ($LASTEXITCODE -ne 0 -or -not $linuxWorker.StartsWith('/')) { throw 'Cannot translate worker path' }
    Start-UatFrontend
    Invoke-UatDesktopSuite
} catch {
    $report.driver_error = $_.Exception.Message
    $report.driver_stack = $_.ScriptStackTrace
    if ($report.current_case -and -not @($report.cases | Where-Object id -eq $report.current_case).Count) {
        $failure = @{ error=$report.driver_error }
        if ($windowHandle -ne [IntPtr]::Zero) {
            try { $failure.state=Get-UatState } catch { $failure.observation_error=$_.Exception.Message }
        }
        Add-UatCase $report.current_case $failure
    }
    Write-Warning $report.driver_error
} finally {
    Set-Content -LiteralPath (Join-Path $run 'STOP') -Value 'stop' -Encoding utf8
    if ($Suite -eq 'Macros') { Complete-UatMacros }
    $report.source_hashes_end = @{}
    foreach ($file in $sourceFiles) {
        try {
            $hash = (Get-FileHash -LiteralPath (Join-Path $repo $file)).Hash
            $report.source_hashes_end[$file] = $hash
            if ($hash -cne $report.source_hashes[$file]) { throw "Source changed: $file" }
        } catch { $report.driver_error = $_.Exception.Message }
    }
    $report.settings_hashes_end = @{}
    foreach ($name in $settingsPaths.Keys) {
        try {
            if (Test-Path -LiteralPath $settingsPaths[$name]) {
                $report.settings_hashes_end[$name] = (Get-FileHash -LiteralPath $settingsPaths[$name]).Hash
            } elseif ($name -eq 'wezterm-local') { $report.settings_hashes_end[$name] = 'absent' }
        } catch { $report.settings_restore_error = $_.Exception.Message }
    }
    if ($report.settings_hashes.Count -ne $report.settings_hashes_end.Count) {
        $report.settings_restore_error = 'Settings files changed during execution'
    }
    foreach ($name in $report.settings_hashes.Keys) {
        if ($report.settings_hashes[$name] -cne $report.settings_hashes_end[$name]) {
            $report.settings_restore_error = "Settings changed during execution: $name"
        }
    }
    if ($clipboardOwned) {
        try {
            if ([BootstrapUatInput]::GetClipboardSequenceNumber() -eq $clipboardSequence) {
                [Windows.Forms.Clipboard]::SetDataObject($savedClipboard, $true)
                $report.clipboard_restored=$true
            } else { $report.clipboard_restored=$false } # Preserve an intervening external clipboard change.
        } catch { $report.clipboard_restore_error=$_.Exception.Message }
    }
    $env:WEZTERM_UNIX_SOCKET=$savedSocket
    $env:WEZTERM_AGENT_STATUS_DIR=$savedStatus
    $env:WEZTERM_FRONTEND=$savedFrontend
    $report.completed_at=[DateTime]::UtcNow.ToString('o')
    Save-UatReport
}
Write-Host "Probe evidence: $reportPath"
Write-Host 'The disposable window is left open for inspection. Workers stop without closing other windows.'
& python (Join-Path $PSScriptRoot '../../assertions/review.py') --review $reportPath
exit $LASTEXITCODE
