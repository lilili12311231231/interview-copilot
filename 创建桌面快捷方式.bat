@echo off
chcp 65001 >nul
cd /d "%~dp0"
for /f "delims=" %%i in ('where pythonw 2^>nul') do set "PYW=%%i" & goto :found
echo 未找到 pythonw.exe，请先安装 Python 3.10+。
pause
exit /b 1
:found
powershell -NoProfile -Command "$ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\副屏面试助手.lnk'); $lnk.TargetPath = '%PYW%'; $lnk.Arguments = '-m app.desktop'; $lnk.WorkingDirectory = '%cd%'; $lnk.IconLocation = '%cd%\assets\app.ico,0'; $lnk.Description = '副屏面试助手（无需 VPN）'; $lnk.Save()"
echo 已在桌面创建「副屏面试助手」快捷方式，直接双击即可启动！
pause
