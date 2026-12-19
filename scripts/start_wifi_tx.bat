@echo off
cd /d "%~dp0"
python udp_transmitter.py %*
pause
