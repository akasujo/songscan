# Instalación de songscan (clasificador de comprobantes). Lo llama instalar.bat (doble clic).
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
$tessUrl = "https://github.com/UB-Mannheim/tesseract/releases/download/v5.4.0.20240606/tesseract-ocr-w64-setup-5.4.0.20240606.exe"
$tessUsuario = "$env:LOCALAPPDATA\Programs\Tesseract-OCR"
function Buscar-Tesseract {
    $rutas = @("C:\Program Files\Tesseract-OCR", "C:\Program Files (x86)\Tesseract-OCR", $tessUsuario,
               "$env:LOCALAPPDATA\Tesseract-OCR")
    foreach ($clave in "HKLM:\SOFTWARE\Tesseract-OCR", "HKCU:\SOFTWARE\Tesseract-OCR",
                       "HKLM:\SOFTWARE\WOW6432Node\Tesseract-OCR") {
        $dir = (Get-ItemProperty $clave -ErrorAction SilentlyContinue).InstallDir
        if ($dir) { $rutas += $dir }
    }
    Refrescar-Path
    $cmd = Get-Command tesseract -ErrorAction SilentlyContinue
    if ($cmd) { $rutas += (Split-Path $cmd.Source) }
    $rutas | Where-Object { $_ -and (Test-Path ([IO.Path]::Combine($_, "tesseract.exe"))) } | Select-Object -First 1
}
$tess = Buscar-Tesseract
if (-not $tess -and (Hay-Winget)) {
    Write-Host "Instalando Tesseract con winget (Windows puede pedir permiso: aceptar)..."
    winget install -e --id UB-Mannheim.TesseractOCR --silent --accept-package-agreements --accept-source-agreements
    $tess = Buscar-Tesseract
}
if (-not $tess) {
    # Sin winget (o si falló): el instalador de UB Mannheim, el que recomienda Tesseract para Windows.
    Write-Host "Bajando Tesseract (unos 50 MB)..."
    $inst = Join-Path $env:TEMP "tesseract-instalador.exe"
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $tessUrl -OutFile $inst -UseBasicParsing
    } catch { Falla "No se pudo bajar Tesseract. Instalarlo a mano desde https://github.com/UB-Mannheim/tesseract/wiki (el instalador de 64 bits, todo 'Siguiente') y volver a ejecutar instalar.bat." }
    Write-Host "Instalando Tesseract (si Windows pide permiso, aceptar)..."
    try { Start-Process $inst -Wait -ArgumentList "/S", "/D=$tessUsuario" } catch {}
    Remove-Item $inst -ErrorAction SilentlyContinue
    $tess = Buscar-Tesseract
    if (-not $tess) { Falla "No se pudo instalar Tesseract. Instalarlo a mano desde https://github.com/UB-Mannheim/tesseract/wiki (el instalador de 64 bits, todo 'Siguiente') y volver a ejecutar instalar.bat." }
}
Write-Host "Tesseract en $tess"
# Si quedó en una carpeta poco común, se anota en config.yaml para que el programa lo encuentre siempre.
$exeTess = Join-Path $tess "tesseract.exe"
$config = Join-Path $raiz "config.yaml"
if ((Test-Path $config) -and ($tess -notlike "*Program Files*") -and ($tess -ne $tessUsuario)) {
    $texto = Get-Content $config -Raw -Encoding UTF8
    $linea = "tesseract_cmd: '" + $exeTess + "'"
    if ($texto -match "(?m)^tesseract_cmd:.*$") { $texto = $texto -replace "(?m)^tesseract_cmd:.*$", $linea }
    else { $texto = $texto.TrimEnd() + "`r`n" + $linea + "`r`n" }
    [IO.File]::WriteAllText($config, $texto, (New-Object Text.UTF8Encoding $false))
    Write-Host "Anotado en config.yaml: $linea"
}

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

# ---------------------------------------------------------------- 4b. Carpetas
Paso "Carpetas de escaneos y de resultados"
# Si la carpeta de config.yaml no existe, se pregunta con una ventana; si se cancela, se crea la de siempre.
Add-Type -AssemblyName System.Windows.Forms
$config = Join-Path $raiz "config.yaml"
$texto = Get-Content $config -Raw -Encoding UTF8
$cambio = $false
foreach ($c in @(@{ clave = "carpeta_madre"; pregunta = "Elegir la carpeta donde el escáner guarda los PDF" },
                 @{ clave = "carpeta_salida"; pregunta = "Elegir la carpeta donde el programa deja los resultados (facturas ordenadas, índice, Otros)" })) {
    $m = [regex]::Match($texto, "(?m)^" + $c.clave + ":[ \t]*([^\r\n#]*[^\s#])?")
    $actual = if ($m.Success) { $m.Groups[1].Value.Trim("'`"") } else { "" }
    if ($actual -and (Test-Path $actual)) { Write-Host "$($c.clave): $actual"; continue }
    $dlg = New-Object System.Windows.Forms.FolderBrowserDialog
    $dlg.Description = $c.pregunta
    $dlg.ShowNewFolderButton = $true
    if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { $nueva = $dlg.SelectedPath }
    else { $nueva = $actual; if (-not $nueva) { $nueva = "C:\" + $(if ($c.clave -eq "carpeta_madre") { "Escaneos" } else { "Escaneos_Salida" }) } }
    New-Item -ItemType Directory -Force $nueva | Out-Null
    $linea = $c.clave + ": " + ($nueva -replace "\\", "/")
    if ($m.Success) { $texto = $texto.Remove($m.Index, $m.Length).Insert($m.Index, $linea) }
    else { $texto = $texto.TrimEnd() + "`r`n" + $linea + "`r`n" }
    $cambio = $true
    Write-Host "$linea"
}
if ($cambio) { [IO.File]::WriteAllText($config, $texto, (New-Object Text.UTF8Encoding $false)) }

# ---------------------------------------------------------------- 5. Acceso directo
Paso "Acceso directo en el escritorio"
$icono = Join-Path $raiz "icono.ico"
if (-not (Test-Path $icono)) { $icono = Join-Path $raiz "clasificador\icono.ico" }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut(
    (Join-Path ([Environment]::GetFolderPath("Desktop")) "songscan.lnk"))
$s.TargetPath = Join-Path $raiz ".venv\Scripts\pythonw.exe"
$s.Arguments = "-m clasificador.abrir"
$s.WorkingDirectory = $raiz
$s.Description = "songscan: clasificador de comprobantes escaneados"
$s.IconLocation = $icono
$s.Save()

Write-Host ""
# El acceso directo con el nombre viejo se borra, para que no queden dos.
Remove-Item (Join-Path ([Environment]::GetFolderPath("Desktop")) "Clasificador de comprobantes.lnk") -ErrorAction SilentlyContinue
Write-Host "Listo. Abrir 'songscan' desde el escritorio." -ForegroundColor Green
# Se abre el programa para empezar a usarlo.
Start-Process (Join-Path $raiz ".venv\Scripts\pythonw.exe") -ArgumentList "-m", "clasificador.abrir" -WorkingDirectory $raiz
