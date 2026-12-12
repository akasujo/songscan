@echo off
rem Para el Programador de tareas de Windows: igual que procesar.bat pero sin pausa,
rem y guardando lo que muestra en historial.txt
cd /d "%~dp0"
".venv\Scripts\python.exe" -m clasificador procesar >> historial.txt 2>&1
