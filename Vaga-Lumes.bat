@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
py -3 --version >nul 2>nul && set "PY=py -3"
if not defined PY python --version >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python nao encontrado. Instalando...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  echo Feche esta janela e abra o Vaga-Lumes.bat de novo.
  pause
  exit /b
)
%PY% -c "import webview" >nul 2>nul || %PY% -m pip install -q -r requirements.txt
for /f "delims=" %%i in ('%PY% -c "import sys,os;print(os.path.join(os.path.dirname(sys.executable),'pythonw.exe'))"') do set "PYW=%%i"
if exist "%PYW%" (
  start "" "%PYW%" main.py
) else (
  %PY% main.py
)
