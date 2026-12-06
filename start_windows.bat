@echo off
rem LocusConnect dashboard on Windows: http://127.0.0.1:8000  (first run creates .venv and installs packages)
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || goto :fail
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :fail
)
start "" http://127.0.0.1:8000/
.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8000 --workers 1
exit /b 0
:fail
echo Setup failed - see the messages above.
exit /b 1
