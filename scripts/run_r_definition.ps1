#requires -Version 7.0
param(
  [Parameter(Mandatory = $true)]
  [string]$WorkDir,

  [Parameter(Mandatory = $true)]
  [string]$Script,

  [Parameter(Mandatory = $true)]
  [string]$LogPrefix,

  [string]$Rscript = "",

  [string]$Python = "",

  [string]$Air = "",

  [string]$Config = "",

  [string]$Database = "",

  [string]$ProcessDir = "",

  [string]$SourceChecker = "",

  [string]$ArchiveDir = "",

  [switch]$NoArchiveOldLogs,

  [switch]$PreflightOnly,

  [ValidateRange(1, 1440)]
  [int]$TimeoutMinutes = 30
)

$ErrorActionPreference = "Stop"

$skillRoot = Split-Path -Parent $PSScriptRoot
if ([string]::IsNullOrWhiteSpace($Config)) {
  $Config = $env:DBCODEBOOK_DEFINITION_CONFIG
  if ([string]::IsNullOrWhiteSpace($Config)) {
    $candidate = Join-Path $skillRoot "config.local.json"
    if (Test-Path -LiteralPath $candidate) { $Config = $candidate }
  }
}
if (-not [string]::IsNullOrWhiteSpace($Config)) {
  $configPath = (Resolve-Path -LiteralPath $Config -ErrorAction Stop).Path
  $settings = Get-Content -LiteralPath $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
  if ($settings.schema_version -ne 1) { throw "Configuration schema_version must be 1." }
  foreach ($name in @("rscript", "python", "air")) {
    $configured = [string]$settings.executables.$name
    if ([string]::IsNullOrWhiteSpace((Get-Variable -Name $name -ValueOnly)) -and $configured) {
      $configured = [Environment]::ExpandEnvironmentVariables($configured)
      if (-not [System.IO.Path]::IsPathRooted($configured)) {
        $configured = Join-Path (Split-Path -Parent $configPath) $configured
      }
      Set-Variable -Name $name -Value $configured
    }
  }
}

. (Join-Path $PSScriptRoot 'r_environment.ps1')
$rEnvironment = Start-DefinitionREnvironment -Config $Config -Python $Python
try {

# Codex may expose the Linux locale name C.UTF-8. Windows R cannot use that
# locale and may rewrite Chinese punctuation as <U+....>. Let R select the
# machine's native UTF-8 locale instead.
Remove-Item Env:LC_ALL -ErrorAction SilentlyContinue
Remove-Item Env:LANG -ErrorAction SilentlyContinue
Remove-Item Env:LC_CTYPE -ErrorAction SilentlyContinue

$overallWatch = [System.Diagnostics.Stopwatch]::StartNew()
$phaseSeconds = [ordered]@{}

function Format-Duration {
  param([Parameter(Mandatory = $true)][double]$Seconds)
  return ("{0:N2} s" -f $Seconds)
}

function Resolve-RequiredPath {
  param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$Kind
  )

  if (-not (Test-Path -LiteralPath $Path)) {
    throw "$Kind does not exist: $Path"
  }
  return (Resolve-Path -LiteralPath $Path).Path
}

function Resolve-Executable {
  param(
    [string]$Configured,
    [Parameter(Mandatory = $true)][string[]]$Candidates,
    [Parameter(Mandatory = $true)][string]$Kind
  )

  if (-not [string]::IsNullOrWhiteSpace($Configured)) {
    return Resolve-RequiredPath -Path $Configured -Kind $Kind
  }
  foreach ($candidate in $Candidates) {
    $command = Get-Command $candidate -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($null -ne $command) {
      return $command.Source
    }
  }
  throw "$Kind was not found on PATH and no explicit path was supplied."
}

function Invoke-RCode {
  param(
    [Parameter(Mandatory = $true)][string]$RscriptPath,
    [Parameter(Mandatory = $true)][string]$Code,
    [Parameter(Mandatory = $true)][string]$FailureMessage
  )

  $tempScript = Join-Path (
    $rEnvironment.TempRoot
  ) ("definition_preflight_" + [guid]::NewGuid().ToString("N") + ".R")
  try {
    [System.IO.File]::WriteAllText(
      $tempScript,
      $Code,
      [System.Text.UTF8Encoding]::new($false)
    )
    & $RscriptPath --vanilla --encoding=UTF-8 $tempScript
    if ($LASTEXITCODE -ne 0) {
      throw $FailureMessage
    }
  }
  finally {
    Remove-Item -LiteralPath $tempScript -Force -ErrorAction SilentlyContinue
  }
}

$resolvedWorkDir = Resolve-RequiredPath -Path $WorkDir -Kind "WorkDir"
$scriptPath = if ([System.IO.Path]::IsPathRooted($Script)) {
  $Script
} else {
  Join-Path $resolvedWorkDir $Script
}
$resolvedScript = Resolve-RequiredPath -Path $scriptPath -Kind "R script"
$scriptRelative = [System.IO.Path]::GetRelativePath($resolvedWorkDir, $resolvedScript)
if ($scriptRelative -eq ".." -or $scriptRelative.StartsWith(".." + [System.IO.Path]::DirectorySeparatorChar) -or [System.IO.Path]::IsPathRooted($scriptRelative)) {
  throw "R script must be inside WorkDir; run the current formal source, not a scratch copy."
}
$resolvedRscript = Resolve-Executable -Configured $Rscript -Candidates @("Rscript") -Kind "Rscript"
$env:DBCODEBOOK_DEFINITION_SKILL_ROOT = Split-Path -Parent $PSScriptRoot
$resolvedAir = Resolve-Executable -Configured $Air -Candidates @("air") -Kind "Air (see https://posit-dev.github.io/air/installation.html)"
if ($PreflightOnly) {
  & $resolvedAir format --no-configuration $resolvedScript
  if ($LASTEXITCODE -ne 0) { throw "Air could not format the R script." }
} else {
  & $resolvedAir format --check --no-configuration $resolvedScript
  if ($LASTEXITCODE -ne 0) { throw "Air format check failed; format and review the R script before formal execution." }
}

$staticWatch = [System.Diagnostics.Stopwatch]::StartNew()
$scriptText = [System.IO.File]::ReadAllText($resolvedScript, [System.Text.Encoding]::UTF8)
$publicBoundary = [regex]::Match($scriptText, '(?m)^# \u8F93\u51FA\s*$')
if (-not $publicBoundary.Success) {
  throw "Public R boundary is missing."
}
$publicSource = $scriptText.Substring(0, $publicBoundary.Index)
$publicIssues = [System.Collections.Generic.List[string]]::new()
$databaseRoot = if ([string]::IsNullOrWhiteSpace($Database)) {
  Split-Path -Leaf (Split-Path -Parent $resolvedWorkDir)
} else {
  $Database
}
$isCharls = $databaseRoot -eq "CHARLS"

if ($publicSource -match '(?m)^names\(dt\)\[1\]\s*<-\s*["'']ID["'']\s*$') {
  $publicIssues.Add('Remove redundant names(dt)[1] <- "ID".')
}
if ($publicSource -match '(?m)^names\(name_z\)\[1\]\s*<-\s*["'']Easy\.label["'']\s*$') {
  $publicIssues.Add('Remove redundant names(name_z)[1] <- "Easy.label".')
}
if ($publicSource -match '\[\[\s*["'']Easy label["'']\s*\]\]') {
  $publicIssues.Add('read.csv normalizes "Easy label" to "Easy.label". Use the normalized column name.')
}

$usesCheckNamesFalse = $publicSource -match '(?is)read\.csv\([^)]*check\.names\s*=\s*FALSE'
if ($usesCheckNamesFalse) {
  $publicIssues.Add('read.csv(check.names = FALSE) is forbidden. Assign unique aliases in dbCodeBook before download.')
}

if ($isCharls) {
  $rawDataName = 'raw_data.csv'
  if (-not [string]::IsNullOrWhiteSpace($ProcessDir)) {
    $rawRecordPath = Join-Path $ProcessDir 'definition_search_record.json'
    if (Test-Path -LiteralPath $rawRecordPath) {
      $rawRecord = Get-Content -LiteralPath $rawRecordPath -Raw | ConvertFrom-Json -AsHashtable
      if ($rawRecord.analysis_unit -eq 'household_period') {
        if ($rawRecord.database -ine 'CHARLS' -or
            ($rawRecord.identity_keys -join ',') -cne 'householdid,year') {
          throw 'Invalid CHARLS household identity contract.'
        }
        $rawDataName = 'raw_data_household.csv'
      }
    }
  }
  $rawDataPath = Join-Path $resolvedWorkDir $rawDataName
  if (Test-Path -LiteralPath $rawDataPath) {
    $rawHeader = [System.IO.File]::ReadLines($rawDataPath, [System.Text.Encoding]::UTF8) |
      Select-Object -First 1
    $rawHeaderCounts = [System.Collections.Generic.Dictionary[string, int]]::new(
      [System.StringComparer]::Ordinal
    )
    foreach ($columnName in $rawHeader.Split(',')) {
      if ($rawHeaderCounts.ContainsKey($columnName)) {
        $rawHeaderCounts[$columnName]++
      } else {
        $rawHeaderCounts[$columnName] = 1
      }
    }
    $duplicateRawHeader = @(
      $rawHeaderCounts.GetEnumerator() |
        Where-Object { $_.Value -gt 1 } |
        ForEach-Object { $_.Key }
    )
    if ($duplicateRawHeader) {
      $publicIssues.Add(
        "$rawDataName contains duplicate columns. Assign unique aliases in dbCodeBook before download: $($duplicateRawHeader -join ', ')"
      )
    }
  }
  # The R preflight below checks parsed read.csv calls, not spacing or line breaks.
  if ($publicSource -match '(?m)^names\((?:data|dt)\)\s*\[[^\]]+\]\s*<-') {
    $publicIssues.Add(
      'CHARLS public R must not rename raw columns by position. Assign unique aliases in dbCodeBook before download.'
    )
  }
  if ($publicSource -match 'read\.csv\(\s*["'']raw_(?:data|codebook)\.csv["''][^)]*(?:(?<!file)encoding|col\.names)\s*=') {
    $publicIssues.Add('CHARLS public raw reads must not add encoding or column-name options.')
  }
  if ($publicSource -match '(?is)read\.csv\(\s*["'']raw_(?:data|codebook)\.csv["''][^)]*?(?:fileEncoding|na\.strings)\s*=') {
    $publicIssues.Add(
      'CHARLS public raw reads must not add fileEncoding or na.strings; use the shared empty-string step after reading.'
    )
  }
}

if ($publicSource -match '(?m)^raw_row_count\s*<-\s*nrow\(data\)\s*$') {
  $publicIssues.Add('Background raw_row_count leaked into public R.')
}
if ($publicSource -match '(?m)^raw_vars\s*<-\s*name_z\$newname\s*$') {
  $publicIssues.Add('raw_vars detours through raw_codebook in public R.')
}
if ($publicSource -match '(?m)^if\s*\(\s*!"id"\s*%in%\s*names\((?:data|dt)\)\s*\)\s*\{') {
  $publicIssues.Add('Defensive id fallback leaked into public R.')
}
if ($publicSource -match '(?ms)^data\s*<-\s*data\s*%>%\s*\n?\s*filter\(year\s*%in%') {
  $publicIssues.Add('Global target-wave filter belongs at the formal output boundary, not the read block.')
}

$requiredPublicHeader = @(
  'library("openxlsx")',
  'library("dplyr")',
  'library("dbCodeBookr")'
)
foreach ($token in $requiredPublicHeader) {
  if (-not $publicSource.Contains($token)) {
    $publicIssues.Add("Missing fixed public R header token: $token")
  }
}

if ($publicSource -match '(?is)for\s*\(\s*pkg\s+in\s+c\([^)]*["'']dbCodeBookr["'']') {
  $publicIssues.Add('Do not place dbCodeBookr in the generic package loop.')
}

if ($publicSource -match '(?mi)^#\s*raw_data\.csv.*dbcodebook\.cn.*Go to.*$') {
  $publicIssues.Add('Remove the reader-facing raw_data.csv guide from formal definition R.')
}

$publicLines = $publicSource -split "`r?`n"
for ($lineIndex = 0; $lineIndex -lt $publicLines.Count; $lineIndex++) {
  if ($publicLines[$lineIndex] -notmatch '^\s*#\s*recode\.(?:chr|num)\(') { continue }
  $matchesOnLine = [regex]::Matches($publicLines[$lineIndex], 'recode\.(chr|num)\(([^)]+)\)')
  foreach ($marker in $matchesOnLine) {
    $kind = $marker.Groups[1].Value
    $target = $marker.Groups[2].Value.Trim()
    if ($matchesOnLine.Count -gt 1) {
      $publicIssues.Add("Multiple recode markers cannot each immediately precede their own assignment: $target")
      continue
    }
    if ($publicLines[$lineIndex] -notmatch '^\s*#\s*recode\.(?:chr|num)\([^)]+\)\s*$') {
      $publicIssues.Add("recode.$kind marker must occupy its own line: $target"); continue
    }
    $nextIndex = $lineIndex + 1
    while ($nextIndex -lt $publicLines.Count -and [string]::IsNullOrWhiteSpace($publicLines[$nextIndex])) { $nextIndex++ }
    if ($nextIndex -ge $publicLines.Count) { $publicIssues.Add("Orphan recode.$kind marker for $target."); continue }
    $assignmentPattern = '^\s*[A-Za-z.][A-Za-z0-9._]*(?:\$[A-Za-z.][A-Za-z0-9._]*)?\s*<-'
    if ($publicLines[$nextIndex] -notmatch $assignmentPattern) {
      $publicIssues.Add("recode.$kind marker must immediately precede an assignment: $target"); continue
    }
    $rhs = $publicLines[$nextIndex] -replace $assignmentPattern, ''
    $block = ''; $depth = 0; $hasExpression = $false
    for ($i = $nextIndex; $i -lt $publicLines.Count; $i++) {
      $line = if ($i -eq $nextIndex) { $rhs } else { $publicLines[$i] }
      if ($i -gt $nextIndex -and $line -match '^\s*[A-Za-z.][A-Za-z0-9._]*(?:\$[A-Za-z.][A-Za-z0-9._]*)?\s*<-') { break }
      $masked = [regex]::Replace($line, '(?m)"(?:\\.|[^"\\])*"|''(?:\\.|[^''\\])*''|#.*$', '')
      $block += "`n" + $masked
      if (-not [string]::IsNullOrWhiteSpace($masked)) { $hasExpression = $true }
      $depth += [regex]::Matches($masked, '[({\[]').Count - [regex]::Matches($masked, '[)}\]]').Count
      if ($hasExpression -and $depth -le 0) { break }
    }
    $targetPattern = '(?<![A-Za-z0-9._$])' + [regex]::Escape($target) + '(?![A-Za-z0-9._])'
    if ($block -notmatch $targetPattern) { $publicIssues.Add("recode.$kind marker does not recode its own target: $target") }
  }
}

if ($publicIssues.Count -gt 0) {
  throw "Public R preflight failed:`n- $($publicIssues -join "`n- ")"
}
$staticWatch.Stop()
$phaseSeconds["Static checks"] = $staticWatch.Elapsed.TotalSeconds

$readerCopyWatch = [System.Diagnostics.Stopwatch]::StartNew()
$readerCopyPath = Join-Path $resolvedWorkDir "文案.md"
$resolvedReaderCopy = Resolve-RequiredPath -Path $readerCopyPath -Kind "Plain reader copy 文案.md"
$readerCopyText = [System.IO.File]::ReadAllText(
  $resolvedReaderCopy,
  [System.Text.Encoding]::UTF8
)
$requiredReaderCopyHeadings = @(
  "## 摘要导读",
  "## 小book提示"
)
foreach ($heading in $requiredReaderCopyHeadings) {
  if (-not $readerCopyText.Contains($heading)) {
    throw "文案.md is missing required heading: $heading"
  }
}
if ($readerCopyText -match '(?is)<(?:div|span|section|style)\b|(?:class|style)\s*=') {
  throw "文案.md must contain plain reader text only. Remove HTML, class, color, and style markup before formal R execution."
}
$readerCopyWatch.Stop()
$phaseSeconds["Reader copy check"] = $readerCopyWatch.Elapsed.TotalSeconds

$packageWatch = [System.Diagnostics.Stopwatch]::StartNew()
$libraryMatches = [regex]::Matches(
  $publicSource,
  '(?m)^\s*library\(\s*["'']([^"'']+)["'']\s*\)'
)
$requiredRPackages = @(
  $libraryMatches |
    ForEach-Object { $_.Groups[1].Value } |
    Sort-Object -Unique
)
if ($requiredRPackages.Count -gt 0) {
  $quotedPackages = @(
    $requiredRPackages |
      ForEach-Object { "'" + $_.Replace("'", "\\'") + "'" }
  ) -join ','
  $packageCheckExpression = @"
packages <- c($quotedPackages)
missing <- packages[!vapply(packages, requireNamespace, logical(1), quietly = TRUE)]
if (length(missing)) {
  stop(paste0(
    "Missing installed R packages: ", paste(missing, collapse = ", "),
    ". Run setup_definition_environment.ps1 before the formal definition."
  ))
}
"@
  if ($Database -ieq "CHARLS" -or $Database -ieq "SHARE" -or $Database -ieq "KNHANES" -or $Database -ieq "KLOSA" -or $Database -ieq "CHNS" -or $Database -ieq "NHANESIII" -or $Database -ieq "NHIS") {
    $rawReadHelper = ConvertTo-Json -InputObject (Join-Path $PSScriptRoot "check_public_raw_reads.R") -Compress
    $rawReadScript = ConvertTo-Json -InputObject $resolvedScript -Compress
    $rawReadDatabase = ConvertTo-Json -InputObject $Database.ToUpperInvariant() -Compress
    $rawReadDirectory = ConvertTo-Json -InputObject $resolvedWorkDir -Compress
    $rawReadRecord = if (-not [string]::IsNullOrWhiteSpace($ProcessDir)) { Join-Path $ProcessDir "definition_search_record.json" } else { "" }
    $rawReadRecordLiteral = ConvertTo-Json -InputObject $rawReadRecord -Compress
    $packageCheckExpression += "`nsource($rawReadHelper, encoding='UTF-8')`ncheck_public_raw_reads(readLines($rawReadScript, encoding='UTF-8', warn=FALSE), database=$rawReadDatabase, source_dir=$rawReadDirectory, source_record_path=$rawReadRecordLiteral)`n"
  }
  Invoke-RCode `
    -RscriptPath $resolvedRscript `
    -Code $packageCheckExpression `
    -FailureMessage "R package preflight failed. Formal definitions never install packages while running."
}
$packageWatch.Stop()
$phaseSeconds["Package check"] = $packageWatch.Elapsed.TotalSeconds

$topicLeaf = Split-Path -Leaf $resolvedWorkDir
$numberedTopic = $topicLeaf -match '^(\d{3})_'
$definitionTask = $numberedTopic -or -not [string]::IsNullOrWhiteSpace($ProcessDir)
$topicId = if ($numberedTopic) { $Matches[1] } else { "" }
$defaultSourceChecker = Join-Path $PSScriptRoot "check_definition_source_record.py"
$sourceCheckerPath = if ([string]::IsNullOrWhiteSpace($SourceChecker)) {
  $defaultSourceChecker
} else {
  $SourceChecker
}

$sourceWatch = [System.Diagnostics.Stopwatch]::StartNew()
if ($definitionTask) {
  $resolvedPython = Resolve-Executable -Configured $Python -Candidates @("py", "python", "python3") -Kind "Python"
  $pythonArguments = @()
  if ((Split-Path -Leaf $resolvedPython) -ieq "py.exe") {
    $pythonArguments = @("-3")
  }
  if ([string]::IsNullOrWhiteSpace($ProcessDir)) {
    throw "ProcessDir is required for a numbered definition topic."
  }
  $sourceRecord = Join-Path $ProcessDir "definition_search_record.json"
  $rawCodebook = Join-Path $resolvedWorkDir "raw_codebook.csv"

  $resolvedSourceRecord = Resolve-RequiredPath -Path $sourceRecord -Kind "Definition source-search record"
  $sourceRecordData = Get-Content -LiteralPath $resolvedSourceRecord -Raw | ConvertFrom-Json -AsHashtable
  if ($sourceRecordData.food_export) {
    if ($sourceRecordData.database -ne "NHANES") { throw "Food export requires NHANES." }
    $foodArchive = [System.IO.Compression.ZipFile]::OpenRead((Join-Path $resolvedWorkDir $sourceRecordData.food_export.archive))
    try {
      $foodBookName = if ($foodArchive.Entries.FullName -contains "raw_food_codebook.csv") { "raw_food_codebook.csv" } elseif ($foodArchive.Entries.FullName -contains "food_definitions.txt") { "food_definitions.txt" } else { "food_definitions.json" }
    } finally { $foodArchive.Dispose() }
    $rawCodebook = Join-Path $resolvedWorkDir $foodBookName
  }
  if (-not $numberedTopic) {
    $topicId = [string]((Get-Content -LiteralPath $resolvedSourceRecord -Raw | ConvertFrom-Json -AsHashtable).topic_id)
    if ([string]::IsNullOrWhiteSpace($topicId)) { throw "Source record topic_id is required." }
    $topicId = $topicId.PadLeft(3, '0')
  }
  $resolvedSourceChecker = Resolve-RequiredPath -Path $sourceCheckerPath -Kind "Definition source-record checker"
  $resolvedRawCodebook = Resolve-RequiredPath -Path $rawCodebook -Kind "raw_codebook.csv"

  & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot "check_reader_copy.py") `
    --copy $resolvedReaderCopy --record $resolvedSourceRecord --require-result-identity
  if ($LASTEXITCODE -ne 0) {
    throw "Reader copy content check failed; formal R was not executed."
  }
  & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot "check_definition_readability.py") `
    check-impact --formal-dir $resolvedWorkDir --process-dir $ProcessDir --topic-id $topicId
  if ($LASTEXITCODE -ne 0) {
    throw "Definition change impact check failed; formal R was not executed."
  }
  $env:DBCODEBOOK_DEFINITION_PYTHON = $resolvedPython
  if ($Config) { $env:DBCODEBOOK_DEFINITION_CONFIG = $configPath }

  & $resolvedPython @pythonArguments -X utf8 $resolvedSourceChecker `
    --record $resolvedSourceRecord `
    --r-script $resolvedScript `
    --raw-codebook $resolvedRawCodebook `
    --formal-dir $resolvedWorkDir `
    --topic-id $topicId
  if ($LASTEXITCODE -ne 0) {
    throw "Definition source/download gate failed. The final source list, raw codebook, extracted CSV files, and original download zip must agree before formal R execution."
  }

}
$sourceWatch.Stop()
$phaseSeconds["Source check"] = $sourceWatch.Elapsed.TotalSeconds

if ($definitionTask) {
  & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot 'check_definition_output.py') `
    --public-r-script $resolvedScript
  if ($LASTEXITCODE -ne 0) {
    throw "Public R dictionary/outline preflight failed; R was not executed."
  }
}

$scriptBytes = [System.IO.File]::ReadAllBytes($resolvedScript)
if ($scriptBytes.Length -ge 3 -and $scriptBytes[0] -eq 0xEF -and $scriptBytes[1] -eq 0xBB -and $scriptBytes[2] -eq 0xBF) {
  throw "R script has a UTF-8 BOM. Rewrite it as UTF-8 without BOM before running: $resolvedScript"
}

if ($PreflightOnly) {
  if ($definitionTask) {
    & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot "execution_report.py") `
      review-check --process-dir $ProcessDir --role "公开 R 复核" --read-only `
      --input $resolvedScript --input $resolvedSourceRecord --input $resolvedRawCodebook
    if ($LASTEXITCODE -ne 0) {
      Write-Warning "R_REVIEW_NOT_READY: preflight syntax/data checks may pass, but formal generation still requires a current independent review."
    }
  }
  $overallWatch.Stop()
  Write-Output "Definition preflight completed successfully."
  foreach ($phase in $phaseSeconds.GetEnumerator()) {
    Write-Output ("{0}: {1}" -f $phase.Key, (Format-Duration $phase.Value))
  }
  Write-Output ("Total: {0}" -f (Format-Duration $overallWatch.Elapsed.TotalSeconds))
  exit 0
}

if ($definitionTask) {
  & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot "execution_report.py") `
    review-check --process-dir $ProcessDir --role "文案内容审核" --read-only `
    --input $resolvedReaderCopy --input $resolvedSourceRecord
  if ($LASTEXITCODE -ne 0) {
    throw "Current reader copy content review is missing or stale; formal R was not executed."
  }
  & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot "execution_report.py") `
    exploration-check --process-dir $ProcessDir --record $resolvedSourceRecord
  if ($LASTEXITCODE -ne 0) {
    throw "Current exploration merge is missing, stale or bound to a different source plan."
  }
  & $resolvedPython @pythonArguments -X utf8 (Join-Path $PSScriptRoot "execution_report.py") `
    review-check --process-dir $ProcessDir --role "公开 R 复核" `
    --input $resolvedScript --input $resolvedSourceRecord --input $resolvedRawCodebook
  if ($LASTEXITCODE -ne 0) {
    throw "Current public R review is missing or stale; formal R was not executed."
  }
}

$logName = "${LogPrefix}_run_current.log"
$existingLogs = @(Get-ChildItem -LiteralPath $resolvedWorkDir -Filter "${LogPrefix}_run_*.log" -File)
if ($existingLogs.Count -eq 1 -and [string]::IsNullOrWhiteSpace($ArchiveDir)) {
  $logName = $existingLogs[0].Name
}
$logPath = Join-Path $resolvedWorkDir $logName

if (-not [string]::IsNullOrWhiteSpace($ArchiveDir) -and -not $NoArchiveOldLogs) {
  $logName = "${LogPrefix}_run_$(Get-Date -Format 'yyyyMMdd_HHmmssfff').log"
  $logPath = Join-Path $resolvedWorkDir $logName
  $resolvedArchiveDir = $ArchiveDir
  if (-not [System.IO.Path]::IsPathRooted($resolvedArchiveDir)) {
    $resolvedArchiveDir = Join-Path $resolvedWorkDir $resolvedArchiveDir
  }
  New-Item -ItemType Directory -Force -Path $resolvedArchiveDir | Out-Null

  Get-ChildItem -LiteralPath $resolvedWorkDir -Filter "${LogPrefix}_run_*.log" -File |
    Where-Object { $_.FullName -ne $logPath } |
    ForEach-Object {
      $target = Join-Path $resolvedArchiveDir $_.Name
      if (Test-Path -LiteralPath $target) {
        $target = Join-Path $resolvedArchiveDir ("{0}.archived_{1}.log" -f $_.BaseName, (Get-Date -Format "yyyyMMdd_HHmmssfff"))
      }
      Move-Item -LiteralPath $_.FullName -Destination $target
    }
}

$psi = [System.Diagnostics.ProcessStartInfo]::new()
$psi.FileName = $resolvedRscript
$psi.WorkingDirectory = $resolvedWorkDir
$psi.UseShellExecute = $false
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
$psi.StandardOutputEncoding = [System.Text.UTF8Encoding]::new($false)
$psi.StandardErrorEncoding = [System.Text.UTF8Encoding]::new($false)
$scriptForR = $resolvedScript.Replace('\', '/').Replace("'", "\\'")
$runtimeScriptPath = Join-Path (
  $rEnvironment.TempRoot
) ("definition_runtime_" + [guid]::NewGuid().ToString("N") + ".R")
$runtimeSource = @"
script_lines <- readLines('$scriptForR', encoding = "UTF-8", warn = FALSE)
setup_line <- startsWith(
  trimws(script_lines),
  'install_github("ZhidoHuang/dbCodeBookr")'
)
script_lines <- script_lines[!setup_line]
eval(parse(text = paste(script_lines, collapse = "\n")), envir = .GlobalEnv)
"@
[System.IO.File]::WriteAllText(
  $runtimeScriptPath,
  $runtimeSource,
  [System.Text.UTF8Encoding]::new($false)
)
if ($null -ne $psi.ArgumentList) {
  $psi.ArgumentList.Add("--encoding=UTF-8")
  $psi.ArgumentList.Add($runtimeScriptPath)
} else {
  $psi.Arguments = "--encoding=UTF-8 `"$runtimeScriptPath`""
}

# Bind rendering to the same real source record already validated above.
if ($resolvedSourceRecord) {
  $psi.EnvironmentVariables["DBCODEBOOK_DEFINITION_SOURCE_RECORD"] = $resolvedSourceRecord
} else {
  $psi.EnvironmentVariables.Remove("DBCODEBOOK_DEFINITION_SOURCE_RECORD")
}
$process = [System.Diagnostics.Process]::new()
$process.StartInfo = $psi

$runWatch = [System.Diagnostics.Stopwatch]::StartNew()
$started = $process.Start()
if (-not $started) {
  throw "Failed to start Rscript."
}

$stdoutTask = $process.StandardOutput.ReadToEndAsync()
$stderrTask = $process.StandardError.ReadToEndAsync()
$finishedInTime = $process.WaitForExit($TimeoutMinutes * 60 * 1000)
if (-not $finishedInTime) {
  try {
    $process.Kill()
    $process.WaitForExit()
  }
  catch {
    Write-Warning "Rscript exceeded the time limit and the stop request returned: $($_.Exception.Message)"
  }
}
$stdout = $stdoutTask.Result
$stderr = $stderrTask.Result
$exitCode = if ($finishedInTime) { $process.ExitCode } else { 124 }
if (-not $finishedInTime) {
  $timeoutMessage = "Rscript exceeded the $TimeoutMinutes minute limit and was stopped. It was not retried automatically."
  $stderr = @($stderr.TrimEnd(), $timeoutMessage) -join [Environment]::NewLine
}
$runWatch.Stop()
$phaseSeconds["R execution"] = $runWatch.Elapsed.TotalSeconds
Remove-Item -LiteralPath $runtimeScriptPath -Force -ErrorAction SilentlyContinue
$overallWatch.Stop()

$lines = [System.Collections.Generic.List[string]]::new()
$lines.Add("===== Rscript invocation =====")
$lines.Add("Timestamp: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')")
$lines.Add("WorkDir: $resolvedWorkDir")
$lines.Add("Script: $resolvedScript")
$lines.Add("Rscript: $resolvedRscript")
$lines.Add("Timeout: $TimeoutMinutes minute(s)")
$lines.Add("Automatic retry: no")
$lines.Add("")
$lines.Add("===== timing =====")
foreach ($phase in $phaseSeconds.GetEnumerator()) {
  $lines.Add(("{0}: {1}" -f $phase.Key, (Format-Duration $phase.Value)))
}
$lines.Add(("Total: {0}" -f (Format-Duration $overallWatch.Elapsed.TotalSeconds)))
$lines.Add("")
$lines.Add("===== stdout =====")
$lines.Add($stdout.TrimEnd())
$lines.Add("")
$lines.Add("===== stderr =====")
$lines.Add($stderr.TrimEnd())
$lines.Add("")
$lines.Add("===== Rscript status =====")
$lines.Add("Rscript exit code: $exitCode")
[System.IO.File]::WriteAllText($logPath, ($lines -join [Environment]::NewLine), [System.Text.UTF8Encoding]::new($false))

if ($exitCode -ne 0) {
  Write-Error "Rscript failed with exit code $exitCode. Log: $logPath"
  exit $exitCode
}

Write-Output "Rscript completed successfully."
Write-Output "Log: $logPath"
Write-Output ("Duration: {0}" -f (Format-Duration $overallWatch.Elapsed.TotalSeconds))
exit 0

} finally { Stop-DefinitionREnvironment -State $rEnvironment }
