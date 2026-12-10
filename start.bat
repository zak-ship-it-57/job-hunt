@echo off
rem Starts Job Hunt with an icon in the notification area (bottom right). Close it from the icon's menu.
cd /d "%~dp0"
start "" powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0tray.ps1"
