param(
  [int]$SinceYear = ((Get-Date).Year - 10),
  [int]$UntilYear = (Get-Date).Year,
  [string]$Python = "python",
  [switch]$UseOpenAI
)

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root
try {
  & $Python ".\src\literature_agent.py" update --since-year $SinceYear --until-year $UntilYear
  & $Python ".\src\literature_agent.py" download-pdfs --journal "Organization Science" --since-year $SinceYear --until-year $UntilYear --only-research
  for ($year = $SinceYear; $year -le $UntilYear; $year++) {
    & $Python ".\src\literature_agent.py" extract-pdfs --journal "Organization Science" --year $year --only-research --overwrite
    if ($UseOpenAI) {
      & $Python ".\src\literature_agent.py" summarize-fulltext --journal "Organization Science" --year $year --only-research --only-missing --use-openai
    }
    else {
      & $Python ".\src\literature_agent.py" summarize-fulltext --journal "Organization Science" --year $year --only-research --only-missing
    }
  }
  & $Python ".\src\literature_agent.py" build-deep-report --journal "Organization Science" --since-year $SinceYear --until-year $UntilYear
}
finally {
  Pop-Location
}
