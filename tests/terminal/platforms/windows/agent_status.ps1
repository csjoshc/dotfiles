function Write-UatAgentSignal([string]$State) {
    $path = Join-Path $script:run 'AGENT_STATUS'
    $temporary = $path + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
    try {
        # The WSL worker may hold the previous signal open; publish a complete replacement.
        [IO.File]::WriteAllText($temporary, $State + "`n", [Text.UTF8Encoding]::new($false))
        $deadline = [DateTime]::UtcNow.AddSeconds(2)
        while ($true) {
            try { [IO.File]::Move($temporary, $path, $true); break }
            catch [IO.IOException], [UnauthorizedAccessException] {
                if ([DateTime]::UtcNow -ge $deadline) { throw }
                Start-Sleep -Milliseconds 20
            }
        }
    } finally { [IO.File]::Delete($temporary) }
}

function Get-UatTabTitle($State, [string]$TabId) {
    for ($index=0; $index -lt $State.tab_ids.Count; $index++) {
        if ("$($State.tab_ids[$index])" -ceq $TabId) { return $State.tab_names[$index] }
    }
    throw "Native tab disappeared: $TabId"
}

function Invoke-UatProcessingStatus {
    $script:report.current_case='agent-processing'
    Write-UatAgentSignal 'processing'
    $receipt=Wait-Uat {
        $row=Get-UatReceipt 'moved'
        if ($row.ContainsKey('agent_status') -and $row.agent_status.state -eq 'processing') { $row }
    } 'production agent processing hook receipt'
    $observed=Wait-Uat {
        $state=Get-UatState
        if ($state -and @($state.titles | Where-Object { $_.StartsWith('[processing] UAT · ') }).Count -eq 1) { $state }
    } 'native processing title reflecting the production hook'
    Add-UatCase 'agent-processing' @{receipt=$receipt;titles=$observed.titles}
}

function Invoke-UatBackgroundWaitingStatus {
    $script:report.current_case='agent-waiting'
    $initial=Get-UatState
    $targetTab="$($initial.selected_tab)"
    if (-not $targetTab) { throw 'Cannot identify the active worker tab' }

    # Keep the worker tab visible but unfocused while its production hook publishes waiting.
    Send-UatChord @(0x12,0x54)
    $background=Wait-Uat {
        $state=Get-UatState
        if ($state -and $state.tabs -eq 2 -and "$($state.selected_tab)" -cne $targetTab) { $state }
    } 'second tab focused while the worker tab remains open'

    Write-UatAgentSignal 'waiting'
    $waiting=Wait-Uat {
        $row=Get-UatReceipt 'moved'
        if ($row.ContainsKey('agent_status') -and $row.agent_status.state -eq 'waiting') { $row }
    } 'production agent waiting hook receipt'
    $observation=Wait-Uat {
        $state=Get-UatState
        $title=Get-UatTabTitle $state $targetTab
        $visible=$false
        if ($script:Frontend -eq 'WezTerm') {
            $pending=Get-UatPrivateStatus
            $visible=$pending.ContainsKey([string]$waiting.pane_session) -and
                $pending[[string]$waiting.pane_session].StartsWith('waiting:')
        } else {
            $visible=$title.StartsWith('[waiting] UAT · ')
        }
        if ($visible -and "$($state.selected_tab)" -cne $targetTab) {
            @{state=$state;title=$title;visible=$visible}
        }
    } 'background status persisted through the native frontend route'

    # Give the native status event loop time to repaint its tab and badge after the hook receipt.
    Start-Sleep -Seconds 2
    $backgroundScreenshot=Save-UatDesktopScreenshot 'agent-waiting'
    $backgroundCapture=$script:lastDesktopCaptureBounds
    Send-UatChord @(0x12,0x31)
    $focused=Wait-Uat {
        $state=Get-UatState
        if ($state -and "$($state.selected_tab)" -ceq $targetTab) { $state }
    } 'worker tab focused to acknowledge waiting status'
    $clearedAfterFocus=$false
    if ($script:Frontend -eq 'WezTerm') {
        $null=Wait-Uat {
            $status=Get-UatPrivateStatus
            -not $status.ContainsKey([string]$waiting.pane_session)
        } 'WezTerm clears the background status after the pane is focused'
        $clearedAfterFocus=$true
    }
    $focusedScreenshot=Save-UatDesktopScreenshot 'agent-waiting-focused'
    $focusedCapture=$script:lastDesktopCaptureBounds

    Write-UatAgentSignal 'clear'
    $cleared=Wait-Uat {
        $row=Get-UatReceipt 'moved'
        if ($row.ContainsKey('agent_status') -and $row.agent_status.state -eq 'clear') { $row }
    } 'production clear hook receipt'
    $clearState=Wait-Uat {
        $state=Get-UatState
        if ($script:Frontend -eq 'WezTerm') { $state }
        elseif (-not (Get-UatTabTitle $state $targetTab).StartsWith('[waiting] UAT · ')) { $state }
    } 'native title or status cleared'
    if ($script:Frontend -eq 'Terminal') { $clearedAfterFocus=$false }
    Start-Sleep -Seconds 2
    $clearScreenshot=Save-UatDesktopScreenshot 'agent-waiting-cleared'
    $clearCapture=$script:lastDesktopCaptureBounds

    # Retire the extra background tab so the following restart case still owns a one-tab window.
    Send-UatChord @(0x12,0x32)
    $null=Wait-Uat { "$((Get-UatState).selected_tab)" -ceq "$($background.selected_tab)" } 'background tab selected for fixture cleanup'
    Send-UatChord $script:closeKeys
    $null=Wait-Uat {
        $state=Get-UatState
        $state.tabs -eq 1 -and "$($state.selected_tab)" -ceq $targetTab
    } 'status fixture tab retired'

    Add-UatCase 'agent-waiting' @{
        receipt=$waiting;clear_receipt=$cleared;target_tab=$targetTab
        foreground_tab="$($background.selected_tab)";focused_tab="$($focused.selected_tab)"
        target_title=$observation.title;clear_title=(Get-UatTabTitle $clearState $targetTab)
        status_visible=$observation.visible;cleared_after_focus=$clearedAfterFocus
        cleared_after_signal=$true
        background_window=$observation.state.window;focused_window=$focused.window;clear_window=$clearState.window
        background_capture=$backgroundCapture;focused_capture=$focusedCapture;clear_capture=$clearCapture
        screenshots=@($focusedScreenshot,$clearScreenshot)
    } $false
    $script:report.cases[-1].screenshot=$backgroundScreenshot
    Save-UatReport
}
