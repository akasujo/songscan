# Instalación del clasificador de comprobantes. Lo llama instalar.bat (doble clic).
# Se puede correr las veces que haga falta: lo que ya está instalado se saltea.
$ErrorActionPreference = "Stop"
$raiz = $PSScriptRoot
Set-Location $raiz

function Paso($texto) { Write-Host ""; Write-Host "== $texto" -ForegroundColor Green }
function Falla($texto) { Write-Host ""; Write-Host "ERROR: $texto" -ForegroundColor Red; exit 1 }
function Hay-Winget { [bool](Get-Command winget -ErrorAction SilentlyContinue) }

# ---------------------------------------------------------------- 1. Python
Paso "Python"
function Buscar-Python {
    try { $v = & py -3 --version 2>$null; if ($LASTEXITCODE -eq 0 -and $v) { return "py" } } catch {}
    $c = Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe", "C:\Program Files\Python3*\python.exe" `
        -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
    if ($c) { return $c.FullName }
    return $null
}
$python = Buscar-Python
if (-not $python) {
    if (-not (Hay-Winget)) { Falla "No hay Python. Instalarlo desde https://www.python.org/downloads/ y volver a ejecutar." }
    Write-Host "Instalando Python 3.12 (solo para este usuario, no pide permisos de administrador)..."
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    $python = Buscar-Python
    if (-not $python) { Falla "No se pudo instalar Python. Instalarlo desde https://www.python.org/downloads/" }
}
if ($python -eq "py") { & py -3 --version } else { & $python --version }

# ---------------------------------------------------------------- 2. Tesseract (OCR)
Paso "Tesseract (lector de texto)"
$rutasTess = "C:\Program Files\Tesseract-OCR", "C:\Program Files (x86)\Tesseract-OCR", "$env:LOCALAPPDATA\Programs\Tesseract-OCR"
function Buscar-Tesseract { $rutasTess | Where-Object { Test-Path "$_\tesseract.exe" } | Select-Object -First 1 }
$tess = Buscar-Tesseract
if (-not $tess) {
    if (-not (Hay-Winget)) { Falla "No hay Tesseract. Instalarlo desde https://github.com/UB-Mannheim/tesseract/wiki" }
    Write-Host "Instalando Tesseract (Windows puede pedir permiso: aceptar)..."
    winget install -e --id UB-Mannheim.TesseractOCR --silent --accept-package-agreements --accept-source-agreements
    $tess = Buscar-Tesseract
    if (-not $tess) { Falla "No se pudo instalar Tesseract. Instalarlo desde https://github.com/UB-Mannheim/tesseract/wiki" }
}
Write-Host "Tesseract en $tess"

# Idiomas en la carpeta tessdata del programa: así se agrega el español sin permisos de administrador.
$tessdata = Join-Path $raiz "tessdata"
New-Item -ItemType Directory -Force $tessdata | Out-Null
foreach ($idioma in "eng", "osd", "spa") {
    $destino = Join-Path $tessdata "$idioma.traineddata"
    if (Test-Path $destino) { continue }
    $origen = Join-Path $tess "tessdata\$idioma.traineddata"
    if (Test-Path $origen) {
        Copy-Item $origen $destino
    } else {
        Write-Host "Bajando el idioma '$idioma' del sitio oficial de Tesseract..."
        $url = "https://github.com/tesseract-ocr/tessdata_fast/raw/main/$idioma.traineddata"
        try { Invoke-WebRequest -Uri $url -OutFile $destino -UseBasicParsing }
        catch { Remove-Item $destino -ErrorAction SilentlyContinue; Falla "No se pudo bajar el idioma '$idioma' ($url)." }
    }
}
Write-Host "Idiomas: $((Get-ChildItem $tessdata -Filter *.traineddata).BaseName -join ', ')"

# ---------------------------------------------------------------- 3. Programa
Paso "Librerias del programa (puede tardar unos minutos)"
$venvPy = Join-Path $raiz ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPy)) {
    if ($python -eq "py") { & py -3 -m venv .venv } else { & $python -m venv .venv }
    if (-not (Test-Path $venvPy)) { Falla "No se pudo crear el entorno de Python (.venv)." }
}
& $venvPy -m pip install --upgrade pip --quiet --disable-pip-version-check
& $venvPy -m pip install -r requirements.txt --quiet --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { Falla "Fallo la instalacion de librerias (revisar la conexion a internet)." }

# ---------------------------------------------------------------- 4. Verificar
Paso "Verificando"
& $venvPy -m clasificador verificar
if ($LASTEXITCODE -ne 0) { Falla "La verificacion encontro problemas (ver arriba)." }

# ---------------------------------------------------------------- 5. Acceso directo
Paso "Acceso directo en el escritorio"
$icono = Join-Path $raiz "icono.ico"
if (-not (Test-Path $icono)) { $icono = Join-Path $raiz "clasificador\icono.ico" }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut(
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "Clasificador de comprobantes.lnk"))
$s.TargetPath = Join-Path $raiz ".venv\Scripts\pythonw.exe"
$s.Arguments = "-m clasificador.app"
$s.WorkingDirectory = $raiz
$s.Description = "Clasificador de comprobantes escaneados"
$s.IconLocation = $icono
$s.Save()

Write-Host ""
Write-Host "Listo. Abrir 'Clasificador de comprobantes' desde el escritorio." -ForegroundColor Green
