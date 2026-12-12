@echo off
chcp 65001 >nul
title Clasificador de comprobantes
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Primero hay que ejecutar instalar.bat
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m clasificador procesar %*
echo.
echo Terminado. Revisar la carpeta de salida (y la carpeta Otros de cada lote).
pause
