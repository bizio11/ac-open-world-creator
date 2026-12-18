@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title AC open world creator

if not exist ".venv\Scripts\python.exe" (
  echo Il programma non e' ancora installato. Fai prima doppio clic su installa.bat
  pause
  exit /b 1
)
if not exist config.ini copy /y config.example.ini config.ini >nul

echo Avvio di AC open world creator...
echo Il browser si aprira' da solo. Per chiudere il programma chiudi questa finestra.
echo.
".venv\Scripts\python.exe" -m app
if errorlevel 1 pause
