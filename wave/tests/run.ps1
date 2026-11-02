#Requires -Version 7.0
$ErrorActionPreference = 'Stop'
$errors = $null
foreach ($script in @(Get-ChildItem (Join-Path $PSScriptRoot '..') -Recurse -Filter '*.ps1')) {
    [System.Management.Automation.Language.Parser]::ParseFile($script.FullName, [ref]$null, [ref]$errors) | Out-Null
    if ($errors.Count) { throw "Wave PowerShell syntax error: $($script.FullName): $($errors[0].Message)" }
}
python -X utf8 -m unittest discover -s $PSScriptRoot -p 'test_*.py' -v
exit $LASTEXITCODE
