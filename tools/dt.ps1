# PowerShell entry point for the checkout containing dt.py.
$python = Get-Command python -CommandType Application -ErrorAction Stop | Select-Object -First 1
& $python.Source -B (Join-Path $PSScriptRoot 'dt.py') @args
exit $LASTEXITCODE
