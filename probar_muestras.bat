@echo off
title Probar las muestras
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Primero hay que ejecutar instalar.bat
  pause
  exit /b 1
)
echo Procesando todas las muestras guardadas para ver si siguen dando lo mismo...
".venv\Scripts\python.exe" -m clasificador probar-muestras
echo.
pause
