@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul || (
  echo [ERRO] Python nao encontrado. Instale em https://www.python.org/downloads/ marcando "Add to PATH".
  pause & exit /b 1
)

if not exist .venv (
  echo Criando ambiente virtual...
  %PY% -m venv .venv || (pause & exit /b 1)
)
call .venv\Scripts\activate.bat

if not exist .venv\.deps_ok (
  echo Instalando dependencias - uma vez so, cerca de 60 MB...
  python -m pip install --upgrade pip -q
  python -m pip install -r requirements.txt -q || (pause & exit /b 1)
  echo ok> .venv\.deps_ok
)

if /i "%1"=="mock" (
  python run.py ui --mock
) else (
  python run.py ui
)
pause
