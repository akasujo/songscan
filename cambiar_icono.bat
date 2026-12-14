@echo off
chcp 65001 >nul
title Cambiar el icono del clasificador
cd /d "%~dp0"
if "%~1"=="" (
  echo Para cambiar el icono, arrastra una imagen PNG, JPG o ICO encima de este archivo.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m clasificador.icono "%~1"
pause
