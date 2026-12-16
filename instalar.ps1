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
$pythonUrl = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe"

function Version-Ok($exe, $pre) {
    # Devuelve $true si ese Python anda de verdad y es 3.10 o más nuevo (el de la Tienda de Windows
    # sin instalar es un atajo que no anda: abre la Tienda).
    try {
        $v = & $exe @pre -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $v) { return $false }
        $p = "$v".Trim().Split(".")
        return ([int]$p[0] -eq 3 -and [int]$p[1] -ge 10)
    } catch { return $false }
}

function Refrescar-Path {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

function Buscar-Python {
    Refrescar-Path
    if (Version-Ok "py" @("-3")) { return @{ exe = "py"; pre = @("-3") } }
    $candidatos = @()
    foreach ($nombre in "python", "python3") {
        Get-Command $nombre -All -ErrorAction SilentlyContinue | ForEach-Object { $candidatos += $_.Source }
    }
    # Instalaciones en el registro (python.org, de usuario o de toda la PC)
    foreach ($clave in "HKCU:\Software\Python\PythonCore", "HKLM:\Software\Python\PythonCore",
                       "HKLM:\Software\WOW6432Node\Python\PythonCore") {
        Get-ChildItem $clave -ErrorAction SilentlyContinue | ForEach-Object {
            $dir = (Get-ItemProperty "$($_.PSPath)\InstallPath" -ErrorAction SilentlyContinue).'(default)'
            if ($dir) { $candidatos += (Join-Path $dir "python.exe") }
        }
    }
    $candidatos += Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
                                 "C:\Program Files\Python3*\python.exe", "C:\Python3*\python.exe" `
                                 -ErrorAction SilentlyContinue | Sort-Object FullName -Descending |
                                 ForEach-Object { $_.FullName }
    foreach ($c in ($candidatos | Select-Object -Unique)) {
        if ($c -and (Test-Path $c) -and (Version-Ok $c @())) { return @{ exe = $c; pre = @() } }
    }
    return $null
}

$python = Buscar-Python
if (-not $python -and (Hay-Winget)) {
    Write-Host "Instalando Python 3.12 con winget (solo para este usuario, sin permisos de administrador)..."
    winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
    $python = Buscar-Python
}
if (-not $python) {
    # Sin winget (o si falló): el instalador oficial de python.org, solo para este usuario.
    Write-Host "Bajando Python 3.12 de python.org (unos 25 MB)..."
    $inst = Join-Path $env:TEMP "python-3.12-instalador.exe"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $pythonUrl -OutFile $inst -UseBasicParsing
    } catch { Falla "No se pudo bajar Python ($pythonUrl). Revisar la conexión a internet, o instalarlo a mano desde https://www.python.org/downloads/ (tildar 'Add python.exe to PATH') y volver a ejecutar." }
    Write-Host "Instalando Python (tarda uno o dos minutos)..."
    Start-Process $inst -Wait -ArgumentList "/quiet", "InstallAllUsers=0", "PrependPath=1", "Include_launcher=1", "Include_test=0"
    Remove-Item $inst -ErrorAction SilentlyContinue
    $python = Buscar-Python
    if (-not $python) { Falla "No se pudo instalar Python. Instalarlo a mano desde https://www.python.org/downloads/ (tildar 'Add python.exe to PATH') y volver a ejecutar instalar.bat." }
}
& $python.exe @($python.pre) --version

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
if ((Test-Path $venvPy) -and -not (Version-Ok $venvPy @())) {
    Write-Host "El entorno .venv anterior no anda (¿se desinstaló o movió Python?): se arma de nuevo."
    Remove-Item (Join-Path $raiz ".venv") -Recurse -Force
}
if (-not (Test-Path $venvPy)) {
    & $python.exe @($python.pre) -m venv .venv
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
