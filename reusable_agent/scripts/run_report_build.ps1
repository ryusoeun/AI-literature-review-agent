param(
  [string]$Python = "C:\Users\owner\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
)

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  & $Python ".\src\literature_agent.py" build-report
  & $Python ".\src\build_summary_report.py"
}
finally {
  Pop-Location
}

