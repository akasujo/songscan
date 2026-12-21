@echo off
chcp 65001 >nul
title Actualizando songscan
rem Lo abre el programa con el boton Actualizar, desde una copia en TEMP (asi se puede reemplazar este
rem archivo mientras corre). Recibe el numero de proceso de la ventana y la carpeta del programa.
rem Espera que se cierre la ventana, baja lo nuevo (igual que Instalar songscan.bat: no toca
rem config.yaml ni los escaneos), instala lo que falte y vuelve a abrir el programa.
echo.
echo === Actualizando songscan (necesita internet) ===
echo Esperando que se cierre la ventana del programa...
set /a vueltas=0
:esperar
if "%~1"=="" goto bajar
tasklist /FI "PID eq %~1" 2>nul | find "%~1" >nul || goto bajar
set /a vueltas+=1
if %vueltas% geq 30 goto bajar
timeout /t 1 /nobreak >nul
goto esperar
:bajar
if "%~2"=="" (echo Falta la carpeta del programa. & pause & exit /b 1)
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; $f=Join-Path $env:TEMP 'songscan_instalar.ps1'; try { Invoke-WebRequest 'https://raw.githubusercontent.com/akasujo/songscan/main/bajar_e_instalar.ps1' -OutFile $f -UseBasicParsing } catch { Write-Host 'ERROR: no se pudo bajar la actualizacion. Revisar la conexion a internet.' -ForegroundColor Red; exit 1 }; & $f -Destino '%~2'; exit $LASTEXITCODE"
if errorlevel 1 (
  echo.
  echo No se pudo actualizar. El programa sigue con la version anterior.
  pause
)
