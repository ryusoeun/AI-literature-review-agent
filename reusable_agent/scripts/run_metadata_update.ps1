param(
  [int]$SinceYear = 2010,
  [int]$UntilYear = (Get-Date).Year,
  [string]$Python = "python"
)

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  & $Python ".\src\literature_agent.py" update --since-year $SinceYear --until-year $UntilYear
}
finally {
  Pop-Location
}

