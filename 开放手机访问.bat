@echo off
chcp 65001 >nul
net session >nul 2>&1
if errorlevel 1 (
  echo 需要管理员权限，正在弹窗申请...
  powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)
netsh advfirewall firewall delete rule name="Interview Copilot" >nul 2>&1
netsh advfirewall firewall add rule name="Interview Copilot" dir=in action=allow protocol=TCP localport=8777 profile=any
echo.
echo   完成：已允许手机访问 8777 端口（专用/公用网络都放行）
echo   手机热点、家里 WiFi、公司网络都能连，不用每次重设。
echo.
pause
