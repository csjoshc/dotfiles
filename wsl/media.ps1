# Open media through registered Windows associations. windows_interop.py beside this file dot-sources it
# in Windows PowerShell 5.1 from WSL, for open-image.py and open-url.py; windows/tests/test_media.py holds its contract.
function Start-BootstrapUrlProcess {
    param([Parameter(Mandatory)][Diagnostics.ProcessStartInfo]$StartInfo)
    [Diagnostics.Process]::Start($StartInfo) | Out-Null
}

function Open-BootstrapUrl {
    param([Parameter(Mandatory)][string]$Url)
    $parsed = $null
    if ($Url -match '[\x00-\x20\x7f]' -or
        -not [Uri]::TryCreate($Url, [UriKind]::Absolute, [ref]$parsed) -or
        $parsed.Scheme -notin @('http', 'https') -or -not $parsed.Host) {
        throw 'url: expected an absolute HTTP or HTTPS URL without whitespace'
    }
    $startInfo = [Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $Url
    $startInfo.UseShellExecute = $true
    $startInfo.Verb = 'open'
    Start-BootstrapUrlProcess -StartInfo $startInfo
}

function Start-BootstrapImageProcess {
    param([Parameter(Mandatory)][Diagnostics.ProcessStartInfo]$StartInfo)
    [Diagnostics.Process]::Start($StartInfo) | Out-Null
}

function Open-BootstrapImage {
    param([Parameter(Mandatory)][string]$LiteralPath)
    $item = Get-Item -LiteralPath $LiteralPath -ErrorAction Stop
    $extensions = @('.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.tif', '.tiff', '.ico')
    if ($item.PSIsContainer -or $item.Extension.ToLowerInvariant() -notin $extensions) {
        throw 'image: expected an existing raster image file'
    }
    $startInfo = [Diagnostics.ProcessStartInfo]::new()
    $startInfo.FileName = $item.FullName
    $startInfo.UseShellExecute = $true
    $startInfo.Verb = 'open'
    Start-BootstrapImageProcess -StartInfo $startInfo
}
