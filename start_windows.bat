@echo off
rem LocusConnect dashboard on Windows: http://127.0.0.1:8000  (first run creates .venv and installs packages)
cd /d "%~dp0"

rem Phones on the same Wi-Fi can connect (the attendee and security staff pages; their QR codes need it). The
rem Organizer view still needs this computer or its private link. To let only this computer in, set
rem LOCUSCONNECT_HOST=127.0.0.1 before starting. Use it only on a Wi-Fi you trust.
if not defined LOCUSCONNECT_HOST set LOCUSCONNECT_HOST=0.0.0.0
if not defined LOCUSCONNECT_PORT set LOCUSCONNECT_PORT=8000
rem The server's log (and a crash's stack) also goes to logs\server.log: send it along when something went wrong.
if not defined LOCUSCONNECT_LOG set LOCUSCONNECT_LOG=logs\server.log

if not exist .venv\Scripts\python.exe (
  python -m venv .venv || goto :fail
  .venv\Scripts\python.exe -m pip install -r requirements.txt || goto :fail
)
rem Optional: JuPedSim for the Live demo's live crowd simulator. The dashboard works without it.
.venv\Scripts\python.exe -c "import jupedsim" 2>nul || (
  .venv\Scripts\python.exe -m pip install -r requirements-sim.txt || echo Note: requirements-sim.txt did not install, so the Live demo has no simulated crowd. Everything else works.
)
start "" http://127.0.0.1:%LOCUSCONNECT_PORT%/
rem --loop asyncio:SelectorEventLoop: Windows' default (Proactor) loop closes the listening socket for good after one
rem "Accept failed on a socket" error (WinError 64, a browser dropping a connection), and the dashboard stops answering.
.venv\Scripts\python.exe -m uvicorn backend.app:app --host %LOCUSCONNECT_HOST% --port %LOCUSCONNECT_PORT% --workers 1 --loop asyncio:SelectorEventLoop
exit /b 0
:fail
echo Setup failed - see the messages above.
exit /b 1
