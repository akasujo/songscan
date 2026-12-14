@echo off
chcp 65001 >nul
title Instalar clasificador de comprobantes
cd /d "%~dp0"
echo.
echo === Instalando el clasificador de comprobantes ===
echo.
py -3 --version >nul 2>nul
if errorlevel 1 (
  echo No se encontro Python. Instalarlo desde https://www.python.org/downloads/
  echo marcando la opcion "Add python.exe to PATH", y volver a ejecutar este archivo.
  pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Creando el entorno de Python...
  py -3 -m venv .venv
  if errorlevel 1 ( echo No se pudo crear el entorno. & pause & exit /b 1 )
)
echo Instalando librerias (puede tardar unos minutos)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt --quiet
if errorlevel 1 ( echo Fallo la instalacion de librerias. & pause & exit /b 1 )
echo.
echo === Verificando ===
".venv\Scripts\python.exe" -m clasificador verificar
echo.
echo Creando el acceso directo "Clasificador de comprobantes" en el escritorio...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Clasificador de comprobantes.lnk'); $s.TargetPath='%~dp0.venv\Scripts\pythonw.exe'; $s.Arguments='-m clasificador.app'; $s.WorkingDirectory='%~dp0'; $s.Description='Clasificador de comprobantes escaneados'; $i='%~dp0icono.ico'; if (-not (Test-Path $i)) { $i='%~dp0clasificador\icono.ico' }; $s.IconLocation=$i; $s.Save()"
echo.
pause
