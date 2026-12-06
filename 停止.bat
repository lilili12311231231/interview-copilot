@echo off
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8777" ^| findstr "LISTENING"') do taskkill /f /pid %%a >nul 2>&1
echo stopped
timeout /t 2 >nul
