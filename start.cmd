@echo off
setlocal
cd /d "%~dp0"
set "AGRI_PYTHON=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not exist "%AGRI_PYTHON%" (
  echo Python 3.12 was not found at "%AGRI_PYTHON%".
  echo Update AGRI_PYTHON in start.cmd to a Python installation with FastAPI.
  pause
  exit /b 1
)
"%AGRI_PYTHON%" -c "import fastapi, uvicorn" 2>nul
if errorlevel 1 (
  echo Installing application requirements for Python 3.12...
  "%AGRI_PYTHON%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
  )
)
echo Open http://127.0.0.1:8000 in your browser.
"%AGRI_PYTHON%" app.py
pause
