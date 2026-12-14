@echo off
chcp 65001 >nul
cd /d "%~dp0"
where python >nul 2>nul
if errorlevel 1 (
  echo Python nao encontrado. Instalando...
  winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
  echo Feche esta janela e abra o Vaga-Lumes.bat de novo.
  pause
  exit /b
)
python -c "import webview" >nul 2>nul || python -m pip install -q -r requirements.txt
start "" pythonw main.py
