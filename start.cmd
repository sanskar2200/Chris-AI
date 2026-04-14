@echo off
setlocal

set "PYTHON_EXE="

if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined PYTHON_EXE if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" set "PYTHON_EXE=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not defined PYTHON_EXE if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE set "PYTHON_EXE=python"

"%PYTHON_EXE%" -m uvicorn main:app --host 127.0.0.1 --port 8000
set "EXIT_CODE=%ERRORLEVEL%"

if %EXIT_CODE% EQU 9009 (
  echo Python was not found. Install Python 3.12+ or update start.cmd with your interpreter path.
)

exit /b %EXIT_CODE%
