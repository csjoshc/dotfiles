# Native frontend observations and startup only. All scenarios and receipt checks are shared.
function Get-UatState {
    if ($script:Frontend -eq 'Terminal') { return Get-TerminalUatState }
    $entries=@((& $script:wezterm --config-file $script:config cli --no-auto-start list --format json) |
        ConvertFrom-Json -AsHashtable)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot observe the private WezTerm mux' }
    $clients=@((& $script:wezterm --config-file $script:config cli --no-auto-start list-clients --format json) |
        ConvertFrom-Json -AsHashtable)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot observe the private WezTerm GUI client' }
    $client=@($clients | Where-Object pid -eq $script:owner.Id)
    if ($client.Count -ne 1) { throw 'Private GUI client is not unique' }
    $active=@($entries | Where-Object pane_id -eq $client[0].focused_pane_id)
    if ($active.Count -eq 0) { return $null } # CLI focus can lag a just-closed pane by one snapshot.
    if ($active.Count -ne 1) { throw 'Private GUI focus is not unique' }
    # Moving a pane creates a second window in the same mux. Observe the requested HWND,
    # not all mux tabs, and do not confuse the per-tab active flag with GUI focus.
    $focusedWindow=$active[0].window_id
    $ownWindows=@($entries | ForEach-Object window_id | Select-Object -Unique)
    if ($script:windowHandle -ne [BootstrapUatInput]::GetForegroundWindow() -and $ownWindows.Count -eq 2) {
        $focusedWindow=@($ownWindows | Where-Object { $_ -ne $focusedWindow })[0]
    }
    $entries=@($entries | Where-Object window_id -eq $focusedWindow)
    $tabs=@($entries | ForEach-Object tab_id | Select-Object -Unique)
    $current=@($entries | Where-Object tab_id -eq $active[0].tab_id)
    if ($current.Count -eq 0) { $current=@($entries | Where-Object tab_id -eq $tabs[0]) }
    $zoom=@($current | Where-Object is_zoomed)
    $panes=@($current | Where-Object { $zoom.Count -eq 0 -or $_.is_zoomed } | ForEach-Object {
        @{ x=$_.left_col; y=$_.top_row; w=$_.size.cols; h=$_.size.rows;
           focused=($_.pane_id -eq $active[0].pane_id); pane_id=$_.pane_id }
    })
    $bounds=[Windows.Automation.AutomationElement]::FromHandle($script:windowHandle).Current.BoundingRectangle
    @{ tabs=$tabs.Count; panes=$panes; tab_ids=$tabs; selected_tab=$active[0].tab_id;
       titles=@($entries | ForEach-Object title); tab_names=@(foreach($id in $tabs) {
        ($entries | Where-Object tab_id -eq $id | Select-Object -First 1).tab_title
    }); entries=$entries; window=@{x=$bounds.X;y=$bounds.Y;w=$bounds.Width;h=$bounds.Height} }
}

function Start-UatFrontend {
    $script:report.status_prepared=Get-UatPrivateStatus
    Save-UatReport
    if ($script:Frontend -eq 'Terminal') {
        $script:closeKeys=@(0x11,0x10,0x57)
        $script:fullscreenTabs=0
        $existing=@([Windows.Automation.AutomationElement]::RootElement.FindAll(
            [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
            ForEach-Object { [long]$_.Current.NativeWindowHandle })
        # CLI launches only this initial window; all tested actions use native keys.
        & $script:terminal --maximized -w new new-tab -p $script:profile --title "Bootstrap-UAT-$script:nonce"
        if ($LASTEXITCODE -ne 0) { throw 'Initial wt.exe launch failed' }
        $window=Wait-Uat {
            $candidates=@([Windows.Automation.AutomationElement]::RootElement.FindAll(
                [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
                Where-Object {
                    [long]$_.Current.NativeWindowHandle -notin $existing -and
                    (Get-Process -Id $_.Current.ProcessId -ErrorAction SilentlyContinue).ProcessName -eq 'WindowsTerminal'
                })
            if ($candidates.Count -eq 1) { $candidates[0] }
        } 'unique new Windows Terminal window'
        $expected='WindowsTerminal'
    } else {
        $script:closeKeys=@(0x12,0x57)
        $script:fullscreenTabs=1
        $script:wezterm=(Get-ChildItem "$env:LOCALAPPDATA/Programs/WezTerm-nightly-*/*/wezterm.exe" |
            Sort-Object FullName -Descending | Select-Object -First 1).FullName
        $script:config=if ($script:Suite -eq 'Appearance') {
            New-UatAppearanceConfig
        } else { Join-Path $script:repo 'wezterm/wezterm.lua' }
        $script:profile=(& wsl.exe -d $script:Distro --exec wslpath -u (Join-Path $script:repo 'wezterm/wsl_bridge.py')).Trim()
        $script:report.profile=$script:profile
        $script:report.binary_version=(& $script:wezterm --version)
        if ($script:Suite -eq 'Appearance') {
            $script:report.generated_config_path=[IO.Path]::GetRelativePath($script:repo,$script:config).Replace('\','/')
            $script:report.generated_config_hash=(Get-FileHash -LiteralPath $script:config).Hash
        }
        $env:WEZTERM_AGENT_STATUS_DIR=Join-Path $script:run 'status'
        if (-not (Test-Path -LiteralPath $env:WEZTERM_AGENT_STATUS_DIR)) {
            $null=New-Item -ItemType Directory $env:WEZTERM_AGENT_STATUS_DIR
        }
        # Preserve seeded files: only the production gui-startup hook may clear them.
        $script:report.status_prepared=Get-UatPrivateStatus
        Save-UatReport
        $gui=Join-Path (Split-Path $script:wezterm) 'wezterm-gui.exe'
        $owned=Start-Process -FilePath $gui -ArgumentList @('--config-file',('"'+$script:config+'"'),
            'start','--always-new-process','--class',"Bootstrap-UAT-$script:nonce") -PassThru
        $window=Wait-Uat {
            @([Windows.Automation.AutomationElement]::RootElement.FindAll(
                [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
                Where-Object { $_.Current.ProcessId -eq $owned.Id }) | Select-Object -First 1
        } 'unique disposable WezTerm process window'
        $env:WEZTERM_UNIX_SOCKET=Join-Path $env:USERPROFILE ('.local/share/wezterm/gui-sock-'+$owned.Id)
        $expected='wezterm-gui'
    }
    $script:owner=Get-Process -Id $window.Current.ProcessId
    if ($script:owner.ProcessName -ne $expected) { throw 'Disposable window process identity mismatch' }
    $script:report.terminal_process=@{id=$script:owner.Id;path=$script:owner.Path}
    $script:windowHandle=[IntPtr]$window.Current.NativeWindowHandle
    [BootstrapUatInput]::Target=$script:windowHandle
    [BootstrapUatInput]::Owner=$script:owner.Id
    $null=[BootstrapUatInput]::ShowWindow($script:windowHandle,3)
    $window.SetFocus()
    $activator=New-Object -ComObject WScript.Shell
    $null=$activator.AppActivate($script:owner.Id)
    $null=[BootstrapUatInput]::SetForegroundWindow($script:windowHandle)
    $null=Wait-Uat { [BootstrapUatInput]::GetForegroundWindow() -eq $script:windowHandle } 'initial owned focus'
}

function Get-UatPrivateStatus {
    $values=@{}
    $directory=Join-Path $script:run 'status'
    if (Test-Path -LiteralPath $directory) {
        foreach ($file in Get-ChildItem -LiteralPath $directory -File) {
            $values[$file.Name]=[IO.File]::ReadAllText($file.FullName)
        }
    }
    return $values
}

function Get-UatRestartSnapshot {
    $snapshot=@{sources=@{};settings=@{}}
    foreach ($file in $script:sourceFiles) {
        $snapshot.sources[$file]=(Get-FileHash -LiteralPath (Join-Path $script:repo $file)).Hash
    }
    foreach ($name in $script:settingsPaths.Keys) {
        $path=$script:settingsPaths[$name]
        $snapshot.settings[$name]=if(Test-Path -LiteralPath $path){(Get-FileHash -LiteralPath $path).Hash}else{'absent'}
    }
    return $snapshot
}

function Test-UatWorkerAlive($Receipt) {
    # A zombie has exited but can briefly retain its /proc entry after window close.
    $code='import pathlib,sys; p=pathlib.Path("/proc")/sys.argv[1]; print(int(p.exists() and (p/"stat").read_text().split(") ",1)[1][0]!="Z"))'
    $value=& wsl.exe -d $script:Distro --exec python3 -c $code ([string]$Receipt.pid)
    if ($LASTEXITCODE -ne 0 -or "$value".Trim() -notin @('0','1')) { throw 'Cannot verify old worker exit' }
    return "$value".Trim() -eq '1'
}

function Get-UatShellSnapshot($Receipt) {
    # Read the worker's actual parent and /proc identity, independently of the status cache.
    $code=@'
import json, os, pathlib, sys
sys.path.insert(0, sys.argv[2])
from terminal_target import shell_identity
worker = int(sys.argv[1])
identity = shell_identity(worker)
raw = (pathlib.Path('/proc') / str(worker) / 'stat').read_text()
fields = raw[raw.rindex(')') + 2:].split()
parent = int(fields[1])
start, tty = shell_identity(parent)
value = dict(pid=parent, start=start, tty=tty, cwd=os.readlink(f'/proc/{parent}/cwd'),
             worker_pid=worker, busy=int(fields[2]) == int(fields[5]))
if shell_identity(worker) != identity or shell_identity(parent) != (start, tty):
    raise ValueError('Process identity changed during independent observation')
print(json.dumps(value))
'@
    $wslSources=(& wsl.exe -d $script:Distro --exec wslpath -u (Join-Path $script:repo 'wsl')).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot translate process observer import path' }
    $raw=& wsl.exe -d $script:Distro --exec python3 -c $code ([string]$Receipt.pid) $wslSources
    if ($LASTEXITCODE -ne 0) { throw 'Cannot independently observe worker shell identity' }
    return $raw | ConvertFrom-Json -AsHashtable
}

function Invoke-UatRestart([IntPtr[]]$Handles) {
    $script:report.current_case='restart-close'
    $before=Get-UatReceipt 'source'
    $oldShell=Get-UatShellSnapshot $before
    $workers=@('source','moved' | ForEach-Object { @{receipt=(Get-UatReceipt $_);alive=$true} })
    if (@($workers | Where-Object { -not $_.receipt -or -not (Test-UatWorkerAlive $_.receipt) }).Count) {
        throw 'Restart requires both original live workers'
    }
    $oldOwner=$script:owner
    $oldStart=$oldOwner.StartTime
    $snapshot=Get-UatRestartSnapshot
    $null=Save-UatScreenshot 'restart-close'
    # Exact handles captured at pane move, never a process-wide close (Terminal can share a PID).
    foreach ($handle in $Handles) {
        $window=[Windows.Automation.AutomationElement]::FromHandle($handle)
        if ($window.Current.ProcessId -ne $oldOwner.Id) { throw 'Restart window ownership changed' }
        $script:windowHandle=$handle
        [BootstrapUatInput]::Target=$handle
        $null=[BootstrapUatInput]::ShowWindow($handle,3)
        $window.SetFocus()
        $null=[BootstrapUatInput]::SetForegroundWindow($handle)
        $null=Wait-Uat { [BootstrapUatInput]::GetForegroundWindow() -eq $handle } 'owned close focus'
        $state=Get-UatState
        if ($state.tabs -ne 1 -or $state.panes.Count -ne 1) { throw 'Unexpected adopted panes; refusing close' }
        Send-UatChord $script:closeKeys
        $null=Wait-Uat {
            $open=@([Windows.Automation.AutomationElement]::RootElement.FindAll(
                [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
                Where-Object { $_.Current.NativeWindowHandle -eq [long]$handle })
            $open.Count -eq 0
        } 'owned last-pane window retired'
    }
    $script:windowHandle=[IntPtr]::Zero
    foreach ($row in $workers) {
        $null=Wait-Uat { -not (Test-UatWorkerAlive $row.receipt) } 'closed worker exited'
        $row.alive=Test-UatWorkerAlive $row.receipt
    }
    if ($script:Frontend -eq 'WezTerm' -and (Get-Process -Id $oldOwner.Id -ErrorAction SilentlyContinue)) {
        $windows=@([Windows.Automation.AutomationElement]::RootElement.FindAll(
            [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
            Where-Object { $_.Current.ProcessId -eq $oldOwner.Id })
        $raw=& $script:wezterm --config-file $script:config cli --no-auto-start list --format json
        $exitCode=$LASTEXITCODE
        $raw | Set-Content -LiteralPath (Join-Path $script:run 'closed-mux.json') -Encoding utf8
        if ($exitCode -ne 0 -or $windows.Count -or @($raw | ConvertFrom-Json).Count) {
            throw 'Cannot prove exclusive WezTerm GUI is idle; refusing termination'
        }
        if ((Get-Process -Id $oldOwner.Id).StartTime -ne $oldStart) { throw 'GUI PID was reused' }
        Stop-Process -Id $oldOwner.Id
        if (-not $oldOwner.WaitForExit(15000)) { throw 'Owned idle GUI did not exit' }
    }
    $history=Join-Path $script:run 'before-restart'
    $null=New-Item -ItemType Directory $history
    foreach ($label in @('source','moved')) {
        Move-Item -LiteralPath (Join-Path $script:run "$label.json") -Destination $history
    }
    $directory=Join-Path $script:run 'status'
    if (-not (Test-Path -LiteralPath $directory)) { $null=New-Item -ItemType Directory $directory }
    [IO.File]::WriteAllText((Join-Path $directory '0'),'waiting:1')
    [IO.File]::WriteAllText((Join-Path $directory '2147483647'),'done:1')
    $oldMetadata=@{pid=$oldShell.pid;start=$oldShell.start;tty=$oldShell.tty;cwd=$oldShell.cwd;busy=$oldShell.busy}
    [IO.File]::WriteAllText((Join-Path $directory "pane-$($before.pane_session).json"),($oldMetadata | ConvertTo-Json -Compress))
    $seed=Get-UatPrivateStatus
    $script:report.restart_attempt=@{before=$before;workers=$workers;before_snapshot=$snapshot;
        old_process=$oldOwner.Id;old_handles=@($Handles | ForEach-Object {[long]$_});stale_before=$seed;
        close_method='configured close chord on each recorded last pane';archive='before-restart';old_shell=$oldShell}
    Save-UatReport
    $script:report.current_case='restart-reopen'
    Start-UatFrontend
    $initial=Wait-UatLayout 1 1
    $initialTitles=$initial.titles
    Start-Sleep -Seconds 2
    $quotedRun="'" + $script:linuxRun.Replace("'", "'\''") + "'"
    [BootstrapUatInput]::Text("cd -- $quotedRun")
    Send-UatChord @(0x0D)
    Start-Sleep -Seconds 2
    $after=Start-UatWorker 'source'
    $newShell=Get-UatShellSnapshot $after
    $remaining=@([Windows.Automation.AutomationElement]::RootElement.FindAll(
        [Windows.Automation.TreeScope]::Children,[Windows.Automation.Condition]::TrueCondition) |
        Where-Object { $_.Current.NativeWindowHandle -in @($Handles | ForEach-Object {[long]$_}) } |
        ForEach-Object { $_.Current.NativeWindowHandle })
    $evidence=@{before=$before;after=$after;workers=$workers;old_handles=@($Handles | ForEach-Object {[long]$_});
        remaining_handles=$remaining;old_process=$oldOwner.Id;new_process=$script:owner.Id;
        new_handle=[long]$script:windowHandle;initial_titles=$initialTitles;
        close_method='configured close chord on each recorded last pane';
        old_shell=$oldShell;new_shell=$newShell;
        before_snapshot=$snapshot;after_snapshot=(Get-UatRestartSnapshot);
        stale_before=$seed;stale_prepared=$script:report.status_prepared;stale_after=(Get-UatPrivateStatus)}
    Add-UatCase 'restart-close' $evidence $false # The close frame is captured before retirement.
    Add-UatCase 'restart-reopen' $evidence
    Add-UatCase 'restart-clean-state' $evidence
    $script:report.current_case='restart-input'
    $prefix=$after.data_hex
    $marker="REOPEN_$script:nonce"
    [BootstrapUatInput]::Text($marker)
    $expectedLength=$prefix.Length + 2 * [Text.Encoding]::UTF8.GetByteCount($marker)
    $null=Wait-Uat { (Get-UatReceipt 'source').data_hex.Length -ge $expectedLength } 'reopened PTY marker'
    Start-Sleep -Milliseconds 250
    $evidence.hex=(Get-UatReceipt 'source').data_hex.Substring($prefix.Length)
    Add-UatCase 'restart-input' $evidence
}
