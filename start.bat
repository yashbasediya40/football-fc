@echo off
title Football FC server
cd /d "%~dp0"
echo.
echo  Football FC is running at:  http://localhost:8080
echo  On your phone (same Wi-Fi):  http://YOUR-PC-IP:8080   (run "ipconfig" to see your IPv4 address)
echo  Keep this window open. Press Ctrl+C to stop.
echo.
start "" http://localhost:8080
python serve.py --port 8080 --lan
