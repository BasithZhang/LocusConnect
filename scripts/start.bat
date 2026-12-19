@echo off
cd /d "%~dp0\.."
if not defined LOCUSCONNECT_PORT set LOCUSCONNECT_PORT=8000
echo Starting LocusConnect on http://127.0.0.1:%LOCUSCONNECT_PORT% ...
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m uvicorn backend.app:app --host 127.0.0.1 --port %LOCUSCONNECT_PORT% --workers 1
) else (
    python -m uvicorn backend.app:app --host 127.0.0.1 --port %LOCUSCONNECT_PORT% --workers 1
)
pause
