param(
  [string]$Journal = "JPART",
  [int]$Year,
  [string]$Python = "C:\Users\owner\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
)

if (-not $Year) {
  throw "Year is required. Example: .\scripts\run_fulltext_pipeline.ps1 -Journal JPART -Year 2022"
}

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  & $Python ".\src\literature_agent.py" extract-pdfs --journal $Journal --year $Year --only-research --overwrite
  & $Python ".\src\literature_agent.py" summarize-fulltext --journal $Journal --year $Year --only-research --only-missing
}
finally {
  Pop-Location
}

