# Desktop notifications own a Start Menu identity, independent of other apps.
function Initialize-BootstrapToastTypes {
    if (-not ('Bootstrap.ToastShortcut' -as [type])) {
        Add-Type -Path (Join-Path $PSScriptRoot 'toast-shortcut.cs')
    }
}

function Set-BootstrapNotificationIdentity {
    param([switch]$DryRun, [switch]$Status)
    $path=Join-Path $env:APPDATA 'Microsoft/Windows/Start Menu/Programs/Bootstrap Terminal Notifications.lnk'
    $target=Join-Path $env:WINDIR 'System32/WindowsPowerShell/v1.0/powershell.exe'
    $arguments='-NoProfile -NonInteractive -WindowStyle Hidden -Command exit'
    $appId='Bootstrap.Terminal.Notifications'
    if (Test-Path -LiteralPath $path) {
        if ((Get-Item -LiteralPath $path).PSIsContainer) { throw "Notification shortcut path is a directory; preserved: $path" }
        Initialize-BootstrapToastTypes
        $shell=New-Object -ComObject WScript.Shell
        try {
            $link=$shell.CreateShortcut($path)
            if ([Bootstrap.ToastShortcut]::GetAppId($path) -cne $appId -or
                $link.TargetPath -ine $target -or $link.Arguments -cne $arguments) {
                throw "Notification shortcut conflicts with personal content; preserved: $path"
            }
        } finally {
            if ($null -ne $link) { [Runtime.InteropServices.Marshal]::FinalReleaseComObject($link) | Out-Null }
            [Runtime.InteropServices.Marshal]::FinalReleaseComObject($shell) | Out-Null
        }
        Write-Host 'OK Bootstrap notification identity'
        return
    }
    if ($Status) { throw "Bootstrap notification identity missing: $path" }
    if ($DryRun) { Write-Host "DRY RUN create notification identity: $path"; return }
    Initialize-BootstrapToastTypes
    $parent=Split-Path -Parent $path
    [IO.Directory]::CreateDirectory($parent) | Out-Null
    $temporary=Join-Path $parent ('.bootstrap-notify-'+[Guid]::NewGuid().ToString('N')+'.lnk')
    try {
        [Bootstrap.ToastShortcut]::Create($temporary,$target,$arguments,$appId)
        if ([Bootstrap.ToastShortcut]::GetAppId($temporary) -cne $appId) { throw 'Cannot verify notification shortcut identity' }
        # Two-argument Move refuses replacement if another writer wins the race.
        [IO.File]::Move($temporary,$path)
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
    Write-Host 'CREATED Bootstrap notification identity'
}

# WinRT's .NET projection is available in Windows PowerShell 5.1. WSL calls
# that runtime explicitly; PowerShell 7 still owns bootstrap/setup.
function Initialize-BootstrapToastRuntime {
    if ($PSVersionTable.PSEdition -ne 'Desktop') { throw 'Toast delivery requires Windows PowerShell 5.1' }
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $null=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
    $null=[Windows.UI.Notifications.ToastNotification,Windows.UI.Notifications,ContentType=WindowsRuntime]
    $null=[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]
}

function Get-BootstrapToastNotifier {
    Initialize-BootstrapToastRuntime
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('Bootstrap.Terminal.Notifications')
}

function Publish-BootstrapToast {
    param([Parameter(Mandatory)]$Notification)
    $notifier=Get-BootstrapToastNotifier
    try { $setting=$notifier.get_Setting().ToString() }
    catch {
        # A newly registered desktop identity has no settings channel until
        # its first Show. Show itself still honors Windows notification policy.
        if ($_.Exception.GetBaseException().HResult -ne -2147023728) { throw }
        $setting='Uninitialized'
    }
    if ($setting -notin @('Enabled','Uninitialized')) {
        throw "Bootstrap notifications unavailable: $setting"
    }
    $notifier.Show($Notification)
}

function Send-BootstrapTerminalToast {
    param(
        [Parameter(Mandatory)][ValidateLength(1,256)][string]$Title,
        [Parameter(Mandatory)][ValidateLength(1,1024)][string]$Message,
        [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{16}$')][string]$Tag
    )
    [Xml.XmlConvert]::VerifyXmlChars($Title) | Out-Null
    [Xml.XmlConvert]::VerifyXmlChars($Message) | Out-Null
    Set-BootstrapNotificationIdentity -Status 6>$null
    Initialize-BootstrapToastRuntime
    $document=[xml]'<toast><visual><binding template="ToastGeneric"><text></text><text></text></binding></visual><audio silent="true"/></toast>'
    $text=$document.SelectNodes('//text')
    $text[0].InnerText=$Title
    $text[1].InnerText=$Message
    $xml=[Windows.Data.Xml.Dom.XmlDocument]::new()
    $xml.LoadXml($document.OuterXml)
    $notification=[Windows.UI.Notifications.ToastNotification]::new($xml)
    $notification.Tag=$Tag
    $notification.Group='bootstrap-agent'
    $notification.ExpirationTime=[DateTimeOffset]::Now.AddMinutes(10)
    Publish-BootstrapToast -Notification $notification
}
