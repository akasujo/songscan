@echo off
chcp 65001 >nul
title Instalar el clasificador de comprobantes
rem Se puede bajar este archivo solo y hacerle doble clic: baja el programa a C:\songscan,
rem instala todo lo que falta y crea el acceso directo. Sirve tambien para actualizar.
echo.
echo === Instalando el clasificador de comprobantes (necesita internet) ===
powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol='Tls12'; $f=Join-Path $env:TEMP 'songscan_instalar.ps1'; try { Invoke-WebRequest 'https://raw.githubusercontent.com/akasujo/songscan/main/bajar_e_instalar.ps1' -OutFile $f -UseBasicParsing } catch { Write-Host 'ERROR: no se pudo bajar el instalador. Revisar la conexion a internet.' -ForegroundColor Red; exit 1 }; & $f -Destino 'C:\songscan'; exit $LASTEXITCODE"
echo.
pause
