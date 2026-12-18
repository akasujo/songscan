@echo off
chcp 65001 >nul
title Instalar songscan
cd /d "%~dp0"
echo.
echo === Instalando songscan ===
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0instalar.ps1"
echo.
pause
