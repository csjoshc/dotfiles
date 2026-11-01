function New-UatAppearanceConfig {
    $family="JetBrains Mono"
    $main=(Join-Path $script:repo 'wezterm/wezterm.lua').Replace('\','/')
    $library=(Join-Path $script:repo 'wezterm/lib/?.lua').Replace('\','/')
    $quotedMain=ConvertTo-Json -InputObject $main -Compress
    $quotedLibrary=ConvertTo-Json -InputObject $library -Compress
    $quotedFamily=ConvertTo-Json -InputObject $family -Compress
    $path=Join-Path $script:run 'wezterm-appearance.lua'
    $content=@"
local wezterm = require("wezterm")
package.path = $quotedLibrary .. ";" .. package.path
local config = dofile($quotedMain)
config.font = wezterm.font_with_fallback({
    "JetBrains Mono",
    "Symbols Nerd Font Mono",
    "Noto Color Emoji",
})
return config
"@
    [IO.File]::WriteAllText($path,$content,[Text.UTF8Encoding]::new($false))
    return $path
}

function Get-UatResolvedGlyphs([string]$Text) {
    $raw=@(& $script:wezterm --config-file $script:config ls-fonts --text $Text 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "WezTerm could not resolve the fallback glyph sample: $($raw -join ' ')" }
    $output=$raw -join "`n"
    $resolved=@()
    foreach ($char in $Text.ToCharArray()) {
        $codepoint=('{0:x}' -f [int]$char)
        $line=$output -split "`n" | Where-Object { $_ -match "^\s*\d+\s+$([regex]::Escape([string]$char))\s+\\u\{$codepoint\}" } |
            Select-Object -First 1
        if (-not $line -or $line -notmatch 'glyph=.*?,(?<glyph>\d+)\s+wezterm\.font\("(?<family>[^"]+)"') {
            throw "No resolved font plan for U+$codepoint"
        }
        $resolved += @{char=[string]$char;glyph=[int]$Matches.glyph;family=$Matches.family}
    }
    $resolved
}

function Invoke-UatFontFallback {
    $script:report.current_case='font-fallback'
    Start-Sleep -Seconds 2
    $text=('Ag' + [char]0x03b1 + [char]0x2713 + [char]0x26a0 + [char]0xf0fc)
    $family="JetBrains Mono"
    $resolved=Get-UatResolvedGlyphs $text
    [BootstrapUatInput]::Text("printf '\n$text\n'")
    Send-UatChord @(0x0D)
    Start-Sleep -Milliseconds 750
    Add-UatCase 'font-fallback' @{requested_family=$family;text=$text;resolved=$resolved;
        config_hash=$script:report.generated_config_hash;rendered_text=$text}
}
