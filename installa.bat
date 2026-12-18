@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Installazione - AC open world creator

echo ============================================================
echo   AC open world creator - installazione
echo ============================================================
echo.
echo Tutto viene installato dentro questa cartella (sottocartelle "tools" e ".venv").
echo Il resto del PC non viene modificato. Per disinstallare basta cancellare la cartella.
echo.

set "UV_VERSION=0.13.10"
set "UV_SHA256=297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683"
set "UV_DIR=%~dp0tools\uv"
set "UV_EXE=%UV_DIR%\uv.exe"
set "UV_CACHE_DIR=%~dp0tools\uv-cache"
set "UV_PYTHON_INSTALL_DIR=%~dp0tools\python"

if exist "%UV_EXE%" goto :have_uv
echo [1/4] Scarico uv %UV_VERSION% (gestore di Python di Astral, licenza MIT/Apache)...
if not exist "%UV_DIR%" mkdir "%UV_DIR%"
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; [Net.ServicePointManager]::SecurityProtocol='Tls12';" ^
  "$z='%UV_DIR%\uv.zip';" ^
  "Invoke-WebRequest 'https://github.com/astral-sh/uv/releases/download/%UV_VERSION%/uv-x86_64-pc-windows-msvc.zip' -OutFile $z;" ^
  "if ((Get-FileHash $z -Algorithm SHA256).Hash -ne '%UV_SHA256%') { Remove-Item $z; throw 'impronta SHA-256 di uv non corrispondente' };" ^
  "Expand-Archive -Force $z '%UV_DIR%'; Remove-Item $z"
if not exist "%UV_EXE%" (
  echo.
  echo ERRORE: non sono riuscito a scaricare o verificare uv. Controlla la connessione a Internet e riprova.
  pause
  exit /b 1
)
:have_uv
echo [1/4] uv pronto.

if exist ".venv\Scripts\python.exe" (
  echo [2/4] Python e' gia' installato.
  goto :have_venv
)
echo [2/4] Installo Python 3.12 e creo l'ambiente del programma...
"%UV_EXE%" venv --python 3.12 .venv
if errorlevel 1 (
  echo.
  echo ERRORE durante l'installazione di Python.
  pause
  exit /b 1
)
:have_venv

echo [3/4] Installo le librerie (versioni bloccate e verificate; la prima volta qualche minuto)...
"%UV_EXE%" pip sync --python .venv\Scripts\python.exe requirements.txt
if errorlevel 1 (
  echo.
  echo ERRORE durante l'installazione delle librerie.
  pause
  exit /b 1
)

if not exist config.ini copy /y config.example.ini config.ini >nul

echo [4/4] Collegamenti
choice /c SN /n /m "Vuoi un collegamento sul Desktop e nel menu Start? [S/N] "
if errorlevel 2 goto :fine
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\collegamenti.ps1"

:fine
echo.
echo ============================================================
echo   Installazione completata.
echo   Avvia il programma con  avvia.bat  (o con il collegamento).
echo ============================================================
echo.
pause
