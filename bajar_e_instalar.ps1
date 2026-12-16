# Instalación en un solo paso: baja (o actualiza) el programa en C:\songscan y corre instalar.ps1.
# Lo llama "Instalar songscan.bat", que se puede bajar suelto y ejecutar desde cualquier carpeta.
# No toca los escaneos ni la carpeta de salida. Si un archivo del programa que el usuario cambió
# (config.yaml, documentos enseñados del catálogo) tiene una versión nueva, se guarda una copia antes.
param([string]$Destino = "C:\songscan")
$ErrorActionPreference = "Stop"
function Falla($texto) { Write-Host ""; Write-Host "ERROR: $texto" -ForegroundColor Red; exit 1 }
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

Write-Host ""
Write-Host "== Bajando el programa a $Destino" -ForegroundColor Green
$git = Get-Command git -ErrorAction SilentlyContinue
if ((Test-Path (Join-Path $Destino ".git")) -and $git) {
    git -C $Destino pull
    if ($LASTEXITCODE -ne 0) { Falla "No se pudo actualizar con git. Revisar la conexión a internet." }
} else {
    $zip = Join-Path $env:TEMP "songscan.zip"
    $tmp = Join-Path $env:TEMP "songscan_nuevo"
    try {
        Invoke-WebRequest -Uri "https://codeload.github.com/akasujo/songscan/zip/refs/heads/main" -OutFile $zip -UseBasicParsing
    } catch { Falla "No se pudo bajar el programa de GitHub. Revisar la conexión a internet." }
    if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
    Expand-Archive $zip $tmp -Force
    $origen = (Get-ChildItem $tmp -Directory | Select-Object -First 1).FullName
    New-Item -ItemType Directory -Force $Destino | Out-Null
    $respaldo = Join-Path $Destino ("respaldo " + (Get-Date -Format "yyyy-MM-dd HH.mm"))
    $respaldados = 0
    Get-ChildItem $origen -Recurse -File | ForEach-Object {
        $rel = $_.FullName.Substring($origen.Length + 1)
        $dest = Join-Path $Destino $rel
        if (Test-Path $dest) {
            if ($rel -eq "config.yaml") { return }   # la configuración del usuario no se pisa nunca
            if ((Get-FileHash $dest).Hash -eq (Get-FileHash $_.FullName).Hash) { return }
            if ($_.Extension -in ".yaml", ".yml", ".csv", ".txt") {
                $copia = Join-Path $respaldo $rel
                New-Item -ItemType Directory -Force (Split-Path $copia) | Out-Null
                Copy-Item $dest $copia
                $respaldados++
            }
        }
        New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
        Copy-Item $_.FullName $dest -Force
    }
    Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    if ($respaldados) { Write-Host "Se guardó una copia de $respaldados archivo(s) cambiados en: $respaldo" }
}

& (Join-Path $Destino "instalar.ps1")
exit $LASTEXITCODE
