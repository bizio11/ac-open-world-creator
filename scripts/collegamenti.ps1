# Crea i collegamenti ad «AC open world creator» sul Desktop e nel menu Start (solo per l'utente corrente).
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$icona = Join-Path $root 'app\web\logo.ico'
$ws = New-Object -ComObject WScript.Shell
$dest = @(
  [Environment]::GetFolderPath('Desktop'),
  (Join-Path ([Environment]::GetFolderPath('Programs')) 'AC open world creator')
)
foreach ($d in $dest) {
  if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
  $l = $ws.CreateShortcut((Join-Path $d 'AC open world creator.lnk'))
  $l.TargetPath = Join-Path $root 'avvia.bat'
  $l.WorkingDirectory = $root
  $l.Description = 'Crea piste per Assetto Corsa dalle strade reali italiane'
  if (Test-Path $icona) { $l.IconLocation = $icona }
  $l.Save()
}
Write-Host 'Collegamenti creati sul Desktop e nel menu Start.'
