# Shared real tmux journey. CLI calls prepare/observe fixtures; tested actions use native keys.
function Get-MacroState {
    $json=& wsl.exe -d $script:Distro --exec python3 $script:linuxMacro observe $script:linuxRun $script:nonce
    if ($LASTEXITCODE -ne 0) { throw 'Private tmux observation failed' }
    $json | ConvertFrom-Json -AsHashtable
}
function Wait-MacroPanes([int]$Count) {
    Wait-Uat { $s=Get-MacroState; if($s.panes.Count -eq $Count -and $s.workers.Count -ge $Count){$s} } "$Count real macro PTYs"
}
function Send-MacroPrefix([string]$Key) {
    Send-UatChord @(0x11,0x42)
    [BootstrapUatInput]::Text($Key)
}
function Get-MacroWorker($State,[string]$Pane) {
    $workers=@($State.workers | Where-Object pane -eq $Pane)
    if($workers.Count -ne 1){throw 'Macro pane has no unique live recorder'}
    $workers[0]
}
function Select-MacroPane([string]$Pane) {
    $s=Get-MacroState
    if($s.active -eq $Pane){return}
    $index=[array]::IndexOf(@($s.panes | ForEach-Object id),$Pane)
    if($index -lt 0){throw 'Macro pane is not in the visible window'}
    Send-MacroPrefix 'j'
    Start-Sleep -Milliseconds 300
    [BootstrapUatInput]::Text('abcdefghijklmnoprstuvwxyz'.Substring($index,1))
    $null=Wait-Uat {(Get-MacroState).active -eq $Pane} 'selected macro pane'
}
function Close-MacroChild([string]$Pane) {
    Select-MacroPane $Pane
    Send-MacroPrefix 'x'
    Start-Sleep -Milliseconds 150
    [BootstrapUatInput]::Text('y')
    $null=Wait-MacroPanes 1
}
function Request-MacroAction($Worker,[string]$Action) {
    Set-Content -LiteralPath (Join-Path $script:run "macro-worker-$($Worker.pid).request") -Value $Action -Encoding utf8
    Wait-Uat {
        $s=Get-MacroState; $w=Get-MacroWorker $s $Worker.pane
        if($w.ContainsKey('action') -and $w.action -eq $Action){$w}
    } "macro recorder $Action"
}
function Set-MacroClipboard([string]$Value) {
    [BootstrapUatInput]::Guard()
    [Windows.Forms.Clipboard]::SetText($Value)
    $script:clipboardOwned=$true
    $script:clipboardSequence=[BootstrapUatInput]::GetClipboardSequenceNumber()
}
function Invoke-UatMacros {
    $script:linuxMacro=(& wsl.exe -d $script:Distro --exec wslpath -u (Join-Path $PSScriptRoot 'tmux_fixture.py')).Trim()
    $json=& wsl.exe -d $script:Distro --exec python3 $script:linuxMacro setup $script:linuxRun $script:nonce
    if($LASTEXITCODE -ne 0){throw 'Private macro fixture setup failed'}
    $script:macroFixture=$json | ConvertFrom-Json -AsHashtable
    foreach($edit in @('word-left','word-right','delete-word','delete-line')) {
        $script:report.current_case="shell-$edit"
        $output="$script:linuxRun/shell-$edit"
        [BootstrapUatInput]::Text("fixture='one two'; vared fixture; printf '%s' `"`$fixture`" > '$output'")
        Send-UatChord @(0x0D); Start-Sleep -Seconds 2
        if($edit -eq 'word-right'){Send-UatChord @(0x11,0x41)}
        switch($edit){
            'word-left' {Send-UatChord @(0x11,0x25);[BootstrapUatInput]::Text('X')}
            'word-right' {Send-UatChord @(0x11,0x27);[BootstrapUatInput]::Text('X')}
            'delete-word' {Send-UatChord @(0x11,0x08)}
            'delete-line' {Send-UatChord @(0x12,0x08)}
        }
        Start-Sleep -Milliseconds 300
        Send-UatChord @(0x0D)
        $file=Join-Path $script:run "shell-$edit"
        $null=Wait-Uat {Test-Path -LiteralPath $file} 'actual zsh edit result'
        Add-UatCase "shell-$edit" @{actual=[IO.File]::ReadAllText($file)}
        Start-Sleep -Seconds 2
    }
    $script:report.current_case='macro-source'
    [BootstrapUatInput]::Text("python3 '$script:linuxMacro' start '$script:linuxRun' $script:nonce")
    Send-UatChord @(0x0D)
    $s=Wait-MacroPanes 1; $origin=$s.active
    $source=Get-MacroWorker $s $origin
    Add-UatCase 'macro-source' @{source=$source;fixture=$script:macroFixture}
    foreach($palette in @(@{id='macro-command-palette';keys=@(0x11,0x10,0x50);label='Increase font size'},
                          @{id='macro-shortcut-help';keys=@(0x12,0xBF);label=$(if($script:Frontend -eq 'WezTerm'){'Font size bigger'}else{'Increase font size'})})) {
        $script:report.current_case=$palette.id
        $before=(Get-MacroState).panes[0].w
        Send-UatChord $palette.keys; Start-Sleep -Seconds 1
        [BootstrapUatInput]::Text($palette.label); Start-Sleep -Seconds 1
        if($script:Frontend -eq 'WezTerm' -and $palette.id -eq 'macro-shortcut-help') {
            # This frontend's help list documents chords; selecting a row only closes it.
            Add-UatCase $palette.id @{help_filter=$palette.label}
            Send-UatChord @(0x0D);Start-Sleep -Seconds 1
            $prior=(Get-MacroWorker (Get-MacroState) $origin).data_hex
            [BootstrapUatInput]::Text('H')
            $state=Wait-Uat {$s=Get-MacroState;if((Get-MacroWorker $s $origin).data_hex.Length -gt $prior.Length){$s}} 'shortcut help returns input to the same PTY'
            $row=@($script:report.cases | Where-Object id -eq $palette.id)[0]
            $row.evidence=@{help_filter=$palette.label;received=(Get-MacroWorker $state $origin).data_hex.Substring($prior.Length);
                same_source=((Get-MacroWorker $state $origin).pid -eq $source.pid)}
            Save-UatReport
            continue
        }
        Send-UatChord @(0x0D)
        $after=Wait-Uat { $s=Get-MacroState; if($s.panes.Count -eq 1 -and $s.panes[0].w -lt $before){$s} } 'palette action changes actual tmux viewport'
        Add-UatCase $palette.id @{before_width=$before;after_width=$after.panes[0].w;
            same_source=((Get-MacroWorker $after $origin).pid -eq $source.pid)}
        Send-UatChord @(0x12,0x30); Start-Sleep -Milliseconds 300
    }
    foreach($clone in @(@{id='macro-clone-right';key='e'},@{id='macro-clone-down';key='E'},@{id='macro-menu-clone';key='P'})) {
        $script:report.current_case=$clone.id
        Send-MacroPrefix $clone.key
        if($clone.key -eq 'P'){Start-Sleep -Milliseconds 300;[BootstrapUatInput]::Text('e')}
        $s=Wait-MacroPanes 2
        $childPane=@($s.panes | Where-Object id -ne $origin)[0].id
        $child=Get-MacroWorker $s $childPane
        Add-UatCase $clone.id @{source=$source;child=$child;fixture=$script:macroFixture;panes=$s.panes}
        if($clone.id -ne 'macro-menu-clone'){Close-MacroChild $childPane}
    }
    $script:report.current_case='macro-broadcast'
    Select-MacroPane $origin
    $s=Get-MacroState; $beforeA=(Get-MacroWorker $s $origin).data_hex; $beforeB=(Get-MacroWorker $s $childPane).data_hex
    Send-MacroPrefix 'B';[BootstrapUatInput]::Text('B')
    $s=Wait-Uat {$s=Get-MacroState;if((Get-MacroWorker $s $origin).data_hex.Length -gt $beforeA.Length -and
        (Get-MacroWorker $s $childPane).data_hex.Length -gt $beforeB.Length){$s}} 'tmux broadcast reaches both real PTYs'
    $onA=(Get-MacroWorker $s $origin).data_hex.Substring($beforeA.Length)
    $onB=(Get-MacroWorker $s $childPane).data_hex.Substring($beforeB.Length)
    Send-MacroPrefix 'B'; Select-MacroPane $childPane
    $s=Get-MacroState; $beforeA=(Get-MacroWorker $s $origin).data_hex; $beforeB=(Get-MacroWorker $s $childPane).data_hex
    [BootstrapUatInput]::Text('S');Start-Sleep -Milliseconds 300
    $s=Get-MacroState
    Add-UatCase 'macro-broadcast' @{on_source=$onA;on_child=$onB;
        off_source=(Get-MacroWorker $s $origin).data_hex.Substring($beforeA.Length);
        off_child=(Get-MacroWorker $s $childPane).data_hex.Substring($beforeB.Length)}
    $script:report.current_case='macro-select-pane'
    Select-MacroPane $origin;Select-MacroPane $childPane
    $selected=(Get-MacroState).active
    Send-MacroPrefix 'j';Start-Sleep -Seconds 1;Send-UatChord @(0x1B)
    Start-Sleep -Seconds 1
    Add-UatCase 'macro-select-pane' @{origin=$origin;target=$childPane;selected=$selected;cancelled=(Get-MacroState).active}
    $script:report.current_case='macro-swap-pane'
    $s=Get-MacroState; $before=@($s.panes | Where-Object id -eq $childPane)[0]
    $other=@($s.panes | Where-Object id -eq $origin)[0]
    Send-MacroPrefix 'J';Start-Sleep -Seconds 1;[BootstrapUatInput]::Text('a')
    $s=Wait-Uat {$s=Get-MacroState;$p=@($s.panes | Where-Object id -eq $childPane)[0];if($p.x -ne $before.x -or $p.y -ne $before.y){$s}} 'same pane process swaps position'
    $after=@($s.panes | Where-Object id -eq $childPane)[0]
    Add-UatCase 'macro-swap-pane' @{before=@($before.x,$before.y);after=@($after.x,$after.y);other_before=@($other.x,$other.y)}
    $script:report.current_case='macro-agent-waiting'
    Select-MacroPane $origin
    $null=Request-MacroAction $child 'waiting'
    Start-Sleep -Seconds 2
    $s=Get-MacroState; $p=@($s.panes | Where-Object id -eq $childPane)[0]
    Add-UatCase 'macro-agent-waiting' @{state=$p.agent;active=$s.active;target=$childPane}
    $script:report.current_case='macro-agent-jump'
    Send-MacroPrefix 'N'
    $s=Wait-Uat {$s=Get-MacroState;if($s.active -eq $childPane){$s}} 'next-agent shortcut focuses the waiting process'
    Add-UatCase 'macro-agent-jump' @{active=$s.active;target=$childPane;state=@($s.panes | Where-Object id -eq $childPane)[0].agent}
    $script:report.current_case='macro-agent-clear'
    $null=Request-MacroAction $child 'clear'
    Add-UatCase 'macro-agent-clear' @{state=@((Get-MacroState).panes | Where-Object id -eq $childPane)[0].agent}
    Select-MacroPane $origin
    $script:report.current_case='macro-quick-select'
    $null=Request-MacroAction $source 'tokens'
    Set-MacroClipboard "sentinel-$script:nonce"
    Send-MacroPrefix 'Q';Start-Sleep -Milliseconds 500
    [BootstrapUatInput]::Text("UI_TOKEN_$script:nonce");Send-UatChord @(0x0D)
    $null=Wait-Uat {(Read-UatClipboard) -ceq "UI_TOKEN_$script:nonce.txt"} 'fzf token copied to the actual Windows clipboard'
    $script:clipboardSequence=[BootstrapUatInput]::GetClipboardSequenceNumber()
    Add-UatCase 'macro-quick-select' @{clipboard=(Read-UatClipboard)}
    $script:report.current_case='macro-scrollback'
    $null=Request-MacroAction $source 'transcript'
    Set-MacroClipboard "sentinel-$script:nonce"
    Send-MacroPrefix 'S'
    $s=Wait-Uat {$s=Get-MacroState;if($s.exports.Count){$s}} 'scrollback hotkey creates a real transcript'
    $export=$s.exports[-1]
    $null=Wait-Uat {(Read-UatClipboard) -ceq $export.path} 'scrollback path reaches actual Windows clipboard'
    $script:clipboardSequence=[BootstrapUatInput]::GetClipboardSequenceNumber()
    Add-UatCase 'macro-scrollback' @{repo=$source.cwd;path=$export.path;text=$export.text;clipboard=(Read-UatClipboard)}
    $script:report.current_case='macro-help'
    Send-MacroPrefix '?';Start-Sleep -Milliseconds 300
    $opened=@((Get-MacroState).panes | Where-Object id -eq $origin)[0].mode
    [BootstrapUatInput]::Text('q');Start-Sleep -Milliseconds 300
    $s=Get-MacroState;$prior=(Get-MacroWorker $s $origin).data_hex
    [BootstrapUatInput]::Text('H');Start-Sleep -Milliseconds 200;$s=Get-MacroState
    Add-UatCase 'macro-help' @{opened_mode=$opened;closed_mode=@($s.panes | Where-Object id -eq $origin)[0].mode;
        received=(Get-MacroWorker $s $origin).data_hex.Substring($prior.Length)}
    $script:report.current_case='macro-image-redraw'
    $image=Request-MacroAction $source 'image'
    Start-Sleep -Milliseconds 500
    $null=Save-UatScreenshot 'macro-image-before'
    Send-MacroPrefix 'z';Start-Sleep -Milliseconds 500
    $null=Save-UatScreenshot 'macro-image-zoomed'
    Send-MacroPrefix 'z';Start-Sleep -Milliseconds 500
    $null=Save-UatScreenshot 'macro-image-redraw'
    [BootstrapUatInput]::Text('q')
    $image=Wait-Uat {$w=Get-MacroWorker (Get-MacroState) $origin;if($w.image.ContainsKey('returncode')){$w}} 'image viewer exits and restores the same recorder'
    Add-UatCase 'macro-image-redraw' @{image=$image.image;same_worker=($image.pid -eq $source.pid)} -Capture:$false
    Close-MacroChild $childPane
    $script:report.current_case='macro-fanout'
    for($step=0;$step -lt 10;$step++){
        $s=Get-MacroState
        if($s.panes[0].w -ge 160 -and $s.panes[0].h -ge 46){break}
        Send-UatChord @(0x12,0xBD);Start-Sleep -Milliseconds 150
    }
    $s=Get-MacroState;$width=$s.panes[0].w;$height=$s.panes[0].h
    $rows=[Math]::Max(1,[Math]::Min(2,[Math]::Floor($height/22)))
    $cols=[Math]::Max(1,[Math]::Min([Math]::Floor(8/$rows),[Math]::Floor($width/75)))
    $expected=[int]($rows*$cols)
    if($expected -lt 2){throw 'Fixture viewport cannot exercise fan-out'}
    Send-MacroPrefix 'G'
    $s=Wait-MacroPanes $expected
    $children=@($s.panes | Where-Object id -ne $origin | ForEach-Object {Get-MacroWorker $s $_.id})
    Add-UatCase 'macro-fanout' @{source=$source;children=$children;fixture=$script:macroFixture;
        expected=$expected;panes=$s.panes;active=$s.active}
    Send-UatChord @(0x12,0x30)
    $script:report.current_case='macro-workspace'
    $original=$s.session
    $created=$null
    foreach($visit in @(1,2)) {
        Send-MacroPrefix 'W';Start-Sleep -Seconds 1
        [BootstrapUatInput]::Text($script:macroFixture.project);Start-Sleep -Milliseconds 300
        Send-UatChord @(0x0D)
        $s=Wait-Uat {$s=Get-MacroState;if($s.session -ne $original){$s}} 'project picker switches the actual attached client'
        if($visit -eq 1){
            $created=$s.session
            $projectCwd=$s.panes[0].cwd
        } else {$reused=$s.session;$sessionCount=$s.sessions.Count}
        Send-MacroPrefix 'W';Start-Sleep -Seconds 1
        [BootstrapUatInput]::Text('Workspace: parity');Start-Sleep -Milliseconds 300;Send-UatChord @(0x0D)
        $s=Wait-Uat {$s=Get-MacroState;if($s.session -eq $original){$s}} 'workspace picker restores the original session'
    }
    Send-MacroPrefix 'W';Start-Sleep -Seconds 1;Send-UatChord @(0x1B);Start-Sleep -Seconds 1
    Add-UatCase 'macro-workspace' @{project=$script:macroFixture.project;
        cwd=$projectCwd;
        original=$original;created=$created;reused=$reused;session_count=$sessionCount;
        restored=$s.session;cancelled=(Get-MacroState).session}
}
function Complete-UatMacros {
    if(!(Test-Path -LiteralPath (Join-Path $script:run 'macro-fixture.json'))){return}
    $script:report.current_case='macro-cleanup'
    try {
        $json=& wsl.exe -d $script:Distro --exec python3 $script:linuxMacro cleanup $script:linuxRun $script:nonce
        if($LASTEXITCODE -ne 0){throw 'Owned macro resource cleanup requires review'}
        Add-UatCase 'macro-cleanup' ($json | ConvertFrom-Json -AsHashtable)
    } catch {Add-UatCase 'macro-cleanup' @{error=$_.Exception.Message}}
}
