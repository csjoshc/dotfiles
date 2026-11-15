# Per-user installation avoids the Nerd Fonts MSI's machine-wide elevation.
function Expand-BootstrapFontArchive {
    param([string]$ArchivePath, [string]$Sha256, [string]$Destination)
    if ($Sha256 -notmatch '^[a-fA-F0-9]{64}$' -or (Get-FileHash -LiteralPath $ArchivePath -Algorithm SHA256).Hash -ine $Sha256) {
        throw 'Nerd Font archive checksum verification failed'
    }
    $wanted = @('Regular', 'Medium', 'Bold', 'Italic', 'BoldItalic') | ForEach-Object { "JetBrainsMonoNerdFont-$_.ttf" }
    $archive = [IO.Compression.ZipFile]::OpenRead($ArchivePath)
    try {
        foreach ($entry in $archive.Entries) {
            $name = $entry.FullName.Replace('\', '/')
            if ($name.StartsWith('/') -or $name.Contains(':') -or '..' -in $name.Split('/') -or (($entry.ExternalAttributes -shr 16) -band 0xF000) -eq 0xA000) {
                throw "Unsafe path in Nerd Font archive: $name"
            }
        }
        $selected = foreach ($name in $wanted) {
            $matches = @($archive.Entries | Where-Object { $_.FullName -ceq $name })
            if ($matches.Count -ne 1 -or $matches[0].Length -le 0) { throw "Required font missing or duplicated in archive: $name" }
            $matches[0]
        }
        if ((Test-Path -LiteralPath $Destination) -and (Get-Item -LiteralPath $Destination).LinkType) { throw "Refusing linked font directory: $Destination" }
        foreach ($entry in $selected) {
            $target = Join-Path $Destination $entry.Name
            if ((Test-Path -LiteralPath $target) -and (Get-Item -LiteralPath $target).LinkType) { throw "Refusing linked font file: $target" }
        }
        New-Item -ItemType Directory -Force -Path $Destination | Out-Null
        foreach ($entry in $selected) {
            $target = Join-Path $Destination $entry.Name
            $inputStream = $entry.Open()
            try {
                $memory = [IO.MemoryStream]::new()
                try {
                    $inputStream.CopyTo($memory)
                    $bytes = $memory.ToArray()
                    $digest = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
                    if (-not (Test-Path -LiteralPath $target) -or (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -cne $digest) {
                        [IO.File]::WriteAllBytes($target, $bytes)
                    }
                } finally { $memory.Dispose() }
            } finally { $inputStream.Dispose() }
            $target
        }
    } finally { $archive.Dispose() }
}

function Install-BootstrapUserFont {
    param([switch]$DryRun, [switch]$Status)
    $version = 'v3.5.1'
    $directory = Join-Path $env:LOCALAPPDATA "Microsoft/Windows/Fonts/bootstrap-nerd-fonts-$version"
    $receiptPath = Join-Path $directory 'bootstrap-fonts.json'
    $registryPath = 'HKCU:\Software\Microsoft\Windows NT\CurrentVersion\Fonts'
    if ($DryRun) { Write-Host "DRY RUN install JetBrainsMono Nerd Font $version for current user (no administrator required)"; return }
    foreach ($ownedPath in @($directory, $receiptPath)) {
        if ((Test-Path -LiteralPath $ownedPath) -and (Get-Item -LiteralPath $ownedPath).LinkType) { throw "Refusing linked font configuration: $ownedPath" }
    }
    $receipt = if (Test-Path -LiteralPath $receiptPath) { Get-Content -Raw -LiteralPath $receiptPath | ConvertFrom-Json } else { $null }
    # Registry reads tolerate a missing font key: PowerShell 7 does not honor
    # -ErrorAction SilentlyContinue on Get-ItemPropertyValue, which would abort
    # -Status with a raw provider error when registration was interrupted.
    $registryValues = @{}
    if (Test-Path -LiteralPath $registryPath) {
        $fontsKey = Get-Item -LiteralPath $registryPath
        foreach ($name in $fontsKey.GetValueNames()) { $registryValues[$name] = [string]$fontsKey.GetValue($name) }
    }
    $valid = $receipt -and $receipt.version -ceq $version -and @($receipt.files).Count -eq 5
    if ($valid) {
        foreach ($font in $receipt.files) {
            $path = Join-Path $directory $font.name
            $value = $registryValues[$font.registryName]
            if ($font.name -notmatch '^JetBrainsMonoNerdFont-(Regular|Medium|Bold|Italic|BoldItalic)\.ttf$' -or
                -not (Test-Path -LiteralPath $path -PathType Leaf) -or (Get-Item -LiteralPath $path).LinkType -or
                (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ine $font.sha256 -or $value -cne $path) { $valid = $false; break }
        }
    }
    if ($valid) { Write-Host "OK per-user JetBrainsMono Nerd Font $version"; return }
    if ($Status) { throw 'Per-user JetBrainsMono Nerd Font is missing or has drifted; run bootstrap to install it' }
    if (-not $IsWindows) { throw 'Per-user Windows font installation requires Windows' }
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/ryanoasis/nerd-fonts/releases/tags/$version" -Headers @{ 'User-Agent' = 'bootstrap-font-installer' }
    $asset = @($release.assets | Where-Object { $_.name -ceq 'JetBrainsMono.zip' })
    if ($asset.Count -ne 1 -or $asset[0].digest -notmatch '^sha256:([a-fA-F0-9]{64})$') { throw 'Official Nerd Fonts release does not provide a SHA256 digest' }
    $digest = $Matches[1]
    $url = $asset[0].browser_download_url
    if ($url -cne "https://github.com/ryanoasis/nerd-fonts/releases/download/$version/JetBrainsMono.zip") { throw 'Unexpected Nerd Font release download URL' }
    $archivePath = Join-Path ([IO.Path]::GetTempPath()) "bootstrap-font-$([Guid]::NewGuid()).zip"
    try {
        Invoke-WebRequest -Uri $url -OutFile $archivePath
        $files = @(Expand-BootstrapFontArchive -ArchivePath $archivePath -Sha256 $digest -Destination $directory)
        if (-not ('BootstrapUserFonts' -as [type])) {
            Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class BootstrapUserFonts {
    [DllImport("gdi32.dll", CharSet=CharSet.Unicode)]
    public static extern int AddFontResourceExW(string file, uint flags, IntPtr reserved);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    public static extern IntPtr SendMessageTimeoutW(IntPtr window, uint message, UIntPtr wParam, IntPtr lParam, uint flags, uint timeout, out UIntPtr result);
}
'@
        }
        if (-not (Test-Path -LiteralPath $registryPath)) { New-Item -Path $registryPath | Out-Null }
        $records = foreach ($file in $files) {
            # Registry value names are descriptive; the font's internal family name
            # remains JetBrainsMono Nerd Font, the family wezterm/lib/look.lua requests.
            $name = [IO.Path]::GetFileNameWithoutExtension($file) + ' (TrueType)'
            New-ItemProperty -LiteralPath $registryPath -Name $name -Value $file -PropertyType String -Force | Out-Null
            # flags=0 makes the font enumerable and available to other processes.
            if ([BootstrapUserFonts]::AddFontResourceExW($file, 0, [IntPtr]::Zero) -eq 0) { throw "Windows failed to load font: $file" }
            [ordered]@{ name = [IO.Path]::GetFileName($file); registryName = $name; sha256 = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash }
        }
        $broadcastResult = [UIntPtr]::Zero
        [BootstrapUserFonts]::SendMessageTimeoutW([IntPtr]0xFFFF, 0x001D, [UIntPtr]::Zero, [IntPtr]::Zero, 2, 1000, [ref]$broadcastResult) | Out-Null
        [IO.File]::WriteAllText($receiptPath, (([ordered]@{ version = $version; files = @($records) } | ConvertTo-Json -Depth 10) + "`n"), [Text.UTF8Encoding]::new($false))
    } finally { if (Test-Path -LiteralPath $archivePath) { Remove-Item -LiteralPath $archivePath -Force } }
    Install-BootstrapUserFont -Status
}
