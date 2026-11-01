function Invoke-UatDesktopSuite {
    $run=$script:run; $nonce=$script:nonce; $profile=$script:profile
    $report=$script:report; $reportPath=$script:reportPath; $repo=$script:repo
    $Frontend=$script:Frontend; $Suite=$script:Suite; $owner=$script:owner
    $windowHandle=$script:windowHandle; $linuxRun=$script:linuxRun; $linuxWorker=$script:linuxWorker
    @{ nonce=$nonce; profile=$profile; frontend=$Frontend } | ConvertTo-Json |
        Set-Content -LiteralPath (Join-Path $run 'request.json') -Encoding utf8
    Write-Host "Evidence: $run"
    $null = Wait-UatLayout 1 1
    if ($Suite -eq 'Appearance') {
        Invoke-UatFontFallback
    } else {
    # Give the real login shell its first prompt; its startup is part of this probe.
    Start-Sleep -Seconds 2
    $report.current_case='source-ready'
    # Use a non-home cwd, then let the actual shell's precmd publish it to WT.
    # Changing cwd inside Python would bypass the inheritance path under test.
    $quotedRun = "'" + $linuxRun.Replace("'", "'\''") + "'"
    [BootstrapUatInput]::Text("cd -- $quotedRun")
    Send-UatChord @(0x0D)
    Start-Sleep -Seconds 2
    if ($Suite -eq 'Macros') {
        $report.scope='Native keyboard input into a private real tmux/Git/Treehouse fixture; not native WezTerm clone shortcuts or authenticated agent acceptance'
        $report.untested=@('physical keyboard/mouse','authenticated agent composers/lifecycle',
            'native WezTerm clone/fanout callbacks','file/URL destination applications',
            'visual theme/focus judgement','native notifications')
        Invoke-UatMacros
    } else {
    $source = Start-UatWorker 'source'
    Add-UatCase 'source-ready' $source
    foreach ($split in @(@{label='right'; keys=@(0x12,0x44)}, @{label='down'; keys=@(0x12,0x10,0x44)})) {
        $report.current_case="split-$($split.label)"
        Send-UatChord $split.keys
        $null = Wait-UatLayout 1 2
        Start-Sleep -Seconds 2
        $child = Start-UatWorker $split.label
        $state = Get-UatState
        $state.source=$source; $state.child=$child
        Add-UatCase "split-$($split.label)" $state
        if ($split.label -eq 'right') {
            $beforeSource=(Get-UatReceipt 'source').data_hex
            $beforeRight=(Get-UatReceipt 'right').data_hex
            Send-UatChord @(0x12,0x42)
            Send-UatChord @(0x10,0x42)
            $null=Wait-Uat { (Get-UatReceipt 'source').data_hex.Length -gt $beforeSource.Length -and
                (Get-UatReceipt 'right').data_hex.Length -gt $beforeRight.Length } 'broadcast reaches both PTYs'
            Start-Sleep -Milliseconds 250
            Add-UatCase 'broadcast-on' @{source=(Get-UatReceipt 'source').data_hex.Substring($beforeSource.Length);
                child=(Get-UatReceipt 'right').data_hex.Substring($beforeRight.Length)}
            $beforeSource=(Get-UatReceipt 'source').data_hex
            $beforeRight=(Get-UatReceipt 'right').data_hex
            Send-UatChord @(0x12,0x42)
            Send-UatChord @(0x10,0x53)
            $null=Wait-Uat { (Get-UatReceipt 'right').data_hex.Length -gt $beforeRight.Length } 'broadcast off reaches focused PTY'
            Start-Sleep -Milliseconds 250
            Add-UatCase 'broadcast-off' @{source=(Get-UatReceipt 'source').data_hex.Substring($beforeSource.Length);
                child=(Get-UatReceipt 'right').data_hex.Substring($beforeRight.Length)}

            Send-UatChord @(0x12,0xDB)
            Capture-UatInput 'previous-pane' 'source' { [BootstrapUatInput]::Text('P') }
            Send-UatChord @(0x12,0xDD)
            Capture-UatInput 'next-pane' 'right' { [BootstrapUatInput]::Text('N') }
            $report.current_case='zoom-pane'
            Send-UatChord @(0x12,0x10,0x0D)
            $null=Wait-UatLayout 1 1
            Add-UatCase 'zoom-pane' (Get-UatState)
            $report.current_case='unzoom-pane'
            Send-UatChord @(0x12,0x10,0x0D)
            $null=Wait-UatLayout 1 2
            Add-UatCase 'unzoom-pane' (Get-UatState)
        }
        $report.current_case="close-$($split.label)"
        Send-UatChord $closeKeys
        $null = Wait-UatLayout 1 1
        Add-UatCase "close-$($split.label)" (Get-UatState)
    }
    $report.current_case='new-tab'
    Send-UatChord @(0x12,0x54)
    $null = Wait-UatLayout 2 1
    Start-Sleep -Seconds 2
    $child = Start-UatWorker 'tab'
    $state=Get-UatState; $state.source=$source; $state.child=$child
    Add-UatCase 'new-tab' $state
    $report.current_case='rename-tab'
    try {
        Send-UatChord @(0x12,0x10,0x4C)
        if ($Frontend -eq 'Terminal') { $null=Wait-Uat {
            $root=[Windows.Automation.AutomationElement]::FromHandle($windowHandle)
            @($root.FindAll([Windows.Automation.TreeScope]::Descendants,
                [Windows.Automation.PropertyCondition]::new(
                    [Windows.Automation.AutomationElement]::ControlTypeProperty,
                    [Windows.Automation.ControlType]::Edit)) | Where-Object { $_.Current.HasKeyboardFocus }).Count -eq 1
        } 'tab renamer focus' } else { Start-Sleep -Milliseconds 500 }
        Send-UatChord @(0x11,0x41)
        [BootstrapUatInput]::Text("UAT_TAB_$nonce")
        Send-UatChord @(0x0D)
        $null=Wait-UatLayout 2 1
        $null=Wait-Uat { (Get-UatState).tab_names -contains "UAT_TAB_$nonce" } 'actual renamed tab title'
        Add-UatCase 'rename-tab' (Get-UatState)
    } catch {
        if (-not @($report.cases | Where-Object id -eq $report.current_case).Count) {
            Add-UatCase $report.current_case @{error=$_.Exception.Message;state=(Get-UatState)}
        }
        # A global rename hotkey collision must not suppress tab reordering tests.
        if (-not @((Get-UatState).panes | Where-Object focused).Count) {
            Send-UatChord @(0x1B)
            $null=Wait-UatLayout 2 1
        }
    }
    foreach ($move in @(@{id='move-tab-left';key=0x25},@{id='move-tab-right';key=0x27})) {
        $report.current_case=$move.id
        $before=(Get-UatState).tab_ids
        Send-UatChord @(0x12,0x10,$move.key)
        $state=Wait-UatLayout 2 1
        $state.before_ids=$before
        Add-UatCase $move.id $state
    }
    Send-UatChord @(0x12,0x31)
    Capture-UatInput 'tab-one' 'source' { [BootstrapUatInput]::Text('1') }
    Send-UatChord @(0x12,0x32)
    Capture-UatInput 'tab-two' 'tab' { [BootstrapUatInput]::Text('2') }
    $report.current_case='previous-tab'
    Send-UatChord @(0x12,0x25)
    Capture-UatInput 'previous-tab' 'source' { [BootstrapUatInput]::Text('L') }
    $report.current_case='next-tab'
    Send-UatChord @(0x12,0x27)
    Capture-UatInput 'next-tab' 'tab' { [BootstrapUatInput]::Text('R') }
    $report.current_case='close-tab'
    Send-UatChord $closeKeys
    $null = Wait-UatLayout 1 1
    Add-UatCase 'close-tab' (Get-UatState)
    Capture-UatInput 'source-alive' 'source' { [BootstrapUatInput]::Text('Z') }
    Measure-UatRoundtrip
    $default=Get-UatReceipt 'source'
    foreach ($font in @(@{id='font-larger';key=0xBB},@{id='font-smaller';key=0xBD})) {
        $report.current_case=$font.id
        $before=Get-UatReceipt 'source'
        Send-UatChord @(0x12,$font.key)
        $null=Wait-Uat { (Get-UatReceipt 'source').columns -ne $before.columns } 'font viewport change'
        $null=Wait-UatLayout 1 1
        Add-UatCase $font.id @{before=$before;after=(Get-UatReceipt 'source')}
    }
    $report.current_case='font-reset'
    Send-UatChord @(0x12,0xBB)
    $null=Wait-Uat { (Get-UatReceipt 'source').columns -lt $default.columns } 'larger font before reset'
    $before=Get-UatReceipt 'source'
    Send-UatChord @(0x12,0x30)
    $null=Wait-Uat { (Get-UatReceipt 'source').columns -eq $default.columns } 'default font restored'
    Add-UatCase 'font-reset' @{before=$before;after=(Get-UatReceipt 'source');default=@($default.columns,$default.rows)}
    $normal=Get-UatState
    $report.current_case='fullscreen'
    Send-UatChord @(0x12,0x0D)
    $null=Wait-UatLayout $fullscreenTabs 1 # WT hides the tab strip; WezTerm's mux retains tabs.
    Add-UatCase 'fullscreen' @{before=$normal;after=(Get-UatState)}
    $report.current_case='restore-fullscreen'
    Send-UatChord @(0x12,0x0D)
    $null=Wait-UatLayout 1 1
    Add-UatCase 'restore-fullscreen' @{before=$normal;after=(Get-UatState)}
    Capture-UatInput 'unicode' 'source' { [BootstrapUatInput]::Text('αβ') }
    foreach ($case in @(
        @{id='shift-enter'; keys=@(0x10,0x0D)}, @{id='ctrl-c'; keys=@(0x11,0x43)},
        @{id='ctrl-v'; keys=@(0x11,0x56)}, @{id='word-left'; keys=@(0x11,0x25)},
        @{id='word-right'; keys=@(0x11,0x27)}, @{id='delete-word'; keys=@(0x11,0x08)},
        @{id='delete-line'; keys=@(0x12,0x08)})) {
        Capture-UatInput $case.id 'source' { Send-UatChord $case.keys }
    }
    $report.current_case='copy'
    [BootstrapUatInput]::Guard()
    [Windows.Forms.Clipboard]::SetText("sentinel-$nonce")
    $script:clipboardOwned=$true; $script:clipboardSequence=[BootstrapUatInput]::GetClipboardSequenceNumber()
    Send-UatChord @(0x11,0x10,0x58) # Actual mark-mode binding, not UIA Select().
    Start-Sleep -Milliseconds 200
    if ($Frontend -eq 'WezTerm') { [BootstrapUatInput]::Text('v'); Send-UatChord @(0x24) }
    else { Send-UatChord @(0x10,0x24) }
    Start-Sleep -Milliseconds 200
    Send-UatChord @(0x12,0x43)
    $null = Wait-Uat { (Read-UatClipboard) -cne "sentinel-$nonce" } 'keyboard selection + Alt+C'
    $script:clipboardSequence=[BootstrapUatInput]::GetClipboardSequenceNumber()
    Add-UatCase 'copy' @{ text=(Read-UatClipboard) }
    # The normal copy action already dismisses selection. An extra Escape can
    # arrive asynchronously in WSL and contaminate the following paste receipt.
    if ($Frontend -eq 'WezTerm') { Send-UatChord @(0x1B); Start-Sleep -Milliseconds 250 }
    $report.current_case='paste'
    [BootstrapUatInput]::Guard()
    [Windows.Forms.Clipboard]::SetText("one two α β`nγ literal `$value;[x]")
    $script:clipboardSequence=[BootstrapUatInput]::GetClipboardSequenceNumber()
    Capture-UatInput 'paste' 'source' { Send-UatChord @(0x12,0x56) }
    $report.current_case='move-pane-window'
    Send-UatChord @(0x12,0x44)
    $null=Wait-UatLayout 1 2
    Start-Sleep -Seconds 2
    $moved=Start-UatWorker 'moved'
    $oldHandle=$windowHandle
    $existing=@([Windows.Automation.AutomationElement]::RootElement.FindAll(
        [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
        ForEach-Object { $_.Current.NativeWindowHandle })
    Send-UatChord @(0x12,0x10,0x4E)
    $newWindow=Wait-Uat {
        $foreground=[BootstrapUatInput]::GetForegroundWindow()
        if ($foreground -ne $oldHandle -and [int]$foreground -notin $existing) {
            $candidate=[Windows.Automation.AutomationElement]::FromHandle($foreground)
            if ($candidate.Current.ProcessId -eq $owner.Id) { $candidate }
        }
    } 'new Terminal window from active-pane move'
    $oldState=Get-UatState
    $windowHandle=[IntPtr]$newWindow.Current.NativeWindowHandle
    $script:windowHandle=$windowHandle
    [BootstrapUatInput]::Target=$windowHandle
    $newState=Wait-UatLayout 1 1
    $before=(Get-UatReceipt 'moved').data_hex
    [BootstrapUatInput]::Text('M')
    $null=Wait-Uat { (Get-UatReceipt 'moved').data_hex.Length -gt $before.Length } 'same worker after pane move'
    Start-Sleep -Milliseconds 250
    Add-UatCase 'move-pane-window' @{before=$moved;after=(Get-UatReceipt 'moved');
        hex=(Get-UatReceipt 'moved').data_hex.Substring($before.Length);
        old=$oldState;new=$newState;old_handle=[long]$oldHandle;new_handle=[long]$windowHandle}
    $report.current_case='image-transport'
    Set-Content -LiteralPath (Join-Path $run 'RENDER_IMAGE') -Value $nonce -Encoding utf8
    $image=Wait-Uat {
        $receipt=Get-UatReceipt 'moved'
        if ($receipt.ContainsKey('image')) { $receipt }
    } 'production inline image renderer in the moved PTY'
    Start-Sleep -Milliseconds 500
    Add-UatCase 'image-transport' @{before=$moved;after=$image}
    Invoke-UatProcessingStatus
    Invoke-UatBackgroundWaitingStatus
    Invoke-UatRestart @($oldHandle,$windowHandle)
    }
    }

}
