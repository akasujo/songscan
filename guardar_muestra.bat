@echo off
title Guardar una muestra
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Primero hay que ejecutar instalar.bat
  pause
  exit /b 1
)
set "CARPETA=%~1"
if "%CARPETA%"=="" (
  echo Carpeta de escaneos reales para guardar como muestra (se copia, no se mueve).
  echo Arrastra la carpeta sobre este archivo, o escribi su ruta y Enter:
  set /p "CARPETA=> "
)
if "%CARPETA%"=="" exit /b 1
".venv\Scripts\python.exe" -m clasificador guardar-muestra "%CARPETA%"
echo.
pause
