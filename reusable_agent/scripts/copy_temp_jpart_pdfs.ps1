param(
  [string]$Pattern = "10_1093_jopart*.pdf"
)

$Root = Split-Path -Parent $PSScriptRoot
$Destination = Join-Path $Root "data\pdfs"
New-Item -ItemType Directory -Force $Destination | Out-Null

$Files = Get-ChildItem $env:TEMP -Filter $Pattern
if (-not $Files) {
  Write-Output "No matching PDF files found in $env:TEMP"
  exit 0
}

Copy-Item -LiteralPath $Files.FullName -Destination $Destination -Force
Write-Output "Copied $($Files.Count) PDF files to $Destination"

