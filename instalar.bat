@echo off
chcp 65001 >nul
title Instalar clasificador de comprobantes
cd /d "%~dp0"
echo.
echo === Instalando el clasificador de comprobantes ===
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
echo.
pause
