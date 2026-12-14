@echo off
title Sumar un documento de un cliente
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Primero hay que ejecutar instalar.bat
  pause
  exit /b 1
)
set "CARPETA=%~1"
if "%CARPETA%"=="" (
  echo Carpeta con 3 a 10 facturas escaneadas, cada una seguida de su documento del cliente.
  echo Arrastra la carpeta sobre este archivo, o escribi su ruta y Enter:
  set /p "CARPETA=> "
)
if "%CARPETA%"=="" exit /b 1
".venv\Scripts\python.exe" -m clasificador nuevo-documento "%CARPETA%"
echo.
pause
