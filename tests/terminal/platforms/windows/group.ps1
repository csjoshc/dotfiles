# Offline-safe definitions for bounded sequential desktop dispatch and evidence export.
# Ubuntu has no `python`; the container and a synced checkout keep these scripts' deps in the project venv.
$venvPython = if ($env:UV_PROJECT_ENVIRONMENT) { Join-Path $env:UV_PROJECT_ENVIRONMENT 'bin/python' } else { Join-Path $PSScriptRoot '../../../../.venv/bin/python' }
$python = if ($IsWindows) { 'python' } elseif (Test-Path $venvPython) { $venvPython } else { 'python3' }
function Get-UatContainedPath([string]$Path, [string]$Root) {
    $rootPath=[IO.Path]::GetFullPath($Root).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $full=[IO.Path]::GetFullPath($Path)
    $comparison=if($IsWindows){[StringComparison]::OrdinalIgnoreCase}else{[StringComparison]::Ordinal}
    if(-not $full.Equals($rootPath,$comparison) -and -not $full.StartsWith($rootPath+[IO.Path]::DirectorySeparatorChar,$comparison)) {
        throw "Evidence path escapes its owner: $Path"
    }
    $ancestor=$full
    while($ancestor.Length -ge $rootPath.Length) {
        if(Test-Path -LiteralPath $ancestor) {
            if((Get-Item -Force -LiteralPath $ancestor).Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw "Linked evidence path is not owned: $ancestor"
            }
        }
        if($ancestor.Equals($rootPath,$comparison)){break}
        $ancestor=[IO.Path]::GetDirectoryName($ancestor)
    }
    return $full
}

function Invoke-UatChild($Driver, $Distro, $Frontend, $Suite) {
    # Native failures are evidence; they must not stop the remaining independent suites.
    $PSNativeCommandUseErrorActionPreference=$false
    $lines=@(& (Get-Process -Id $PID).Path -NoProfile -STA -File $Driver -Distro $Distro -Frontend $Frontend -Suite $Suite *>&1 |
        ForEach-Object { $line=$_.ToString(); $line | Out-Host; $line })
    return @{exit_code=$LASTEXITCODE;lines=$lines}
}

function Invoke-UatGroupReview([string[]]$Reports) {
    $PSNativeCommandUseErrorActionPreference=$false
    $lines=@(& $python (Join-Path $PSScriptRoot '../../coverage.py') --selected-runs --reports $Reports *>&1 |
        ForEach-Object { $line=$_.ToString(); $line | Out-Host; $line })
    return @{exit_code=$LASTEXITCODE;lines=$lines}
}

function Export-UatGroupEvidence($Repo, $Directory, $Manifest) {
    $directory=Get-UatContainedPath $Directory $Repo
    $entries=@{ 'group.json'=(Join-Path $directory 'group.json'); 'review.log'=(Join-Path $directory 'review.log') }
    foreach($row in $Manifest.runs) {
        if(-not $row.report){throw 'Cannot export a child without its declared report'}
        $reportPath=Get-UatContainedPath (Join-Path $Repo $row.report) $Repo
        $expected=Join-Path $Repo ".plan/live/terminal-uat-$($row.nonce)/report.json"
        if($row.nonce -cnotmatch '^[a-f0-9]{32}$' -or $reportPath -ne [IO.Path]::GetFullPath($expected)) {
            throw 'Report is outside its explicitly owned child run'
        }
        $run=Split-Path $reportPath
        $report=Get-Content -Raw -LiteralPath $reportPath | ConvertFrom-Json -AsHashtable
        if($report.nonce -cne $row.nonce -or $report.frontend -cne $row.frontend -or $report.suite -cne $row.suite) {
            throw 'Child report identity changed before export'
        }
        foreach($name in @('report.json','review.json')) {
            if(-not (Test-Path -LiteralPath (Join-Path $run $name) -PathType Leaf)){throw "Missing child artifact: $name"}
        }
        foreach($case in $report.cases) {
            if(-not $case.screenshot){throw "Missing screenshot declaration: $($case.id)"}
            $image=Get-UatContainedPath (Join-Path $run $case.screenshot) $run
            if(-not (Test-Path -LiteralPath $image -PathType Leaf)){throw "Missing screenshot: $image"}
            if($case.id -eq 'macro-image-redraw') {
                foreach($frame in @('macro-image-before.png','macro-image-zoomed.png','macro-image-redraw.png')) {
                    if(-not (Test-Path -LiteralPath (Join-Path $run $frame) -PathType Leaf)){throw "Missing image frame: $frame"}
                }
            }
        }
        $label="$($row.frontend)-$($row.suite)"
        $entries["logs/$label.log"]=Get-UatContainedPath (Join-Path $directory $row.log) $directory
        foreach($item in Get-ChildItem -LiteralPath $run -Recurse -Force) {
            $safe=Get-UatContainedPath $item.FullName $run
            if(-not $item.PSIsContainer) {
                $relative=[IO.Path]::GetRelativePath($run,$safe).Replace('\','/')
                $entries["runs/$label/$relative"]=$safe
            }
        }
    }
    $archive="$directory.zip"
    $temporary="$archive.tmp"
    $zip=$null
    try {
        $zip=[IO.Compression.ZipFile]::Open($temporary,[IO.Compression.ZipArchiveMode]::Create)
        foreach($name in ($entries.Keys | Sort-Object)) {
            $path=Get-UatContainedPath $entries[$name] $Repo
            $null=[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip,$path,$name)
        }
        $zip.Dispose(); $zip=$null
        Move-Item -LiteralPath $temporary -Destination $archive -ErrorAction Stop
    } catch {
        if($null -ne $zip){$zip.Dispose()}
        if(Test-Path -LiteralPath $temporary){Remove-Item -LiteralPath $temporary}
        throw
    }
    return $archive
}

function Invoke-UatGroup($Repo, $Driver, $Distro, $Frontend, $Suite) {
    $matrixJson=& $python (Join-Path $PSScriptRoot '../../catalog.py') --matrix --frontend $Frontend --suite $Suite
    if($LASTEXITCODE -ne 0){throw 'Cannot read registered desktop suite matrix'}
    $matrix=@($matrixJson | ConvertFrom-Json -AsHashtable)
    $directory=Join-Path $Repo ('.plan/live/terminal-uat-group-'+[Guid]::NewGuid().ToString('N'))
    $directory=Get-UatContainedPath $directory $Repo
    $null=New-Item -ItemType Directory -Path (Join-Path $directory 'logs')
    $manifest=@{schema=1;started_at=[DateTime]::UtcNow.ToString('o');runs=@();complete=$false;archive_error=$null;
        scope='All selected currently registered desktop suites; not full parity or physical acceptance';
        review_exit_code=$null;review_error=$null}
    foreach($pair in $matrix) {
        $existing=@(Get-ChildItem -Directory -LiteralPath (Join-Path $Repo '.plan/live') | ForEach-Object FullName)
        $label="$($pair.frontend)-$($pair.suite)"
        $row=@{frontend=$pair.frontend;suite=$pair.suite;exit_code=$null;nonce=$null;report=$null;log="logs/$label.log";error=$null}
        try {
            $child=Invoke-UatChild -Driver $Driver -Distro $Distro -Frontend $pair.frontend -Suite $pair.suite
            $row.exit_code=$child.exit_code
            $child.lines | Set-Content -LiteralPath (Join-Path $directory $row.log) -Encoding utf8
            $declared=@($child.lines | Where-Object {$_ -cmatch '^Evidence: (.+)$'} | ForEach-Object {$_.Substring(10)})
            if($declared.Count -ne 1){throw 'Child must declare exactly one Evidence: run directory'}
            $run=Get-UatContainedPath $declared[0] $Repo
            $nonce=[IO.Path]::GetFileName($run) -creplace '^terminal-uat-', ''
            $expected=Join-Path $Repo ".plan/live/terminal-uat-$nonce"
            if($nonce -cnotmatch '^[a-f0-9]{32}$' -or $run -ne [IO.Path]::GetFullPath($expected) -or $run -in $existing) {
                throw 'Child evidence is not a fresh owned run directory'
            }
            $reportPath=Get-UatContainedPath (Join-Path $run 'report.json') $run
            $report=Get-Content -Raw -LiteralPath $reportPath | ConvertFrom-Json -AsHashtable
            if($report.nonce -cne $nonce -or $report.frontend -cne $pair.frontend -or $report.suite -cne $pair.suite) {
                throw 'Child report nonce/frontend/suite does not match dispatch'
            }
            $row.nonce=$nonce
            $row.report=[IO.Path]::GetRelativePath($Repo,$reportPath).Replace('\','/')
        } catch {
            $row.error=$_.Exception.Message
            Add-Content -LiteralPath (Join-Path $directory $row.log) -Value $row.error -Encoding utf8
        }
        $manifest.runs+=,$row
        $manifest | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $directory 'group.json') -Encoding utf8
    }
    # Re-evaluate all selected receipts, PNGs and provenance against the checkout
    # after the last child, so a source change between children cannot pass.
    try {
        $reports=@($manifest.runs | Where-Object report | ForEach-Object {
            Split-Path (Get-UatContainedPath (Join-Path $Repo $_.report) $Repo)
        })
        $review=Invoke-UatGroupReview -Reports $reports
        $manifest.review_exit_code=$review.exit_code
        $review.lines | Set-Content -LiteralPath (Join-Path $directory 'review.log') -Encoding utf8
    } catch {
        $manifest.review_error=$_.Exception.Message
        $manifest.review_error | Set-Content -LiteralPath (Join-Path $directory 'review.log') -Encoding utf8
    }
    $manifest.complete=(@($manifest.runs | Where-Object { $_.exit_code -ne 0 -or $_.error }).Count -eq 0) -and
        $manifest.review_exit_code -eq 0 -and -not $manifest.review_error
    $manifest.completed_at=[DateTime]::UtcNow.ToString('o')
    $manifest | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $directory 'group.json') -Encoding utf8
    $archive=$null
    try {$archive=Export-UatGroupEvidence -Repo $Repo -Directory $directory -Manifest $manifest}
    catch {
        $manifest.complete=$false
        $manifest.archive_error=$_.Exception.Message
        $manifest | ConvertTo-Json -Depth 10 | Set-Content -LiteralPath (Join-Path $directory 'group.json') -Encoding utf8
    }
    return @{directory=$directory;archive=$archive;exit_code=$(if($manifest.complete){0}else{1})}
}
