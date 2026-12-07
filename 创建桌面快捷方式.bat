@echo off
chcp 65001 >nul
cd /d "%~dp0"
for /f "delims=" %%i in ('where pythonw 2^>nul') do set "PYW=%%i" & goto :found
echo 未找到 pythonw.exe，请先安装 Python 3.10+。
pause
exit /b 1
:found
set "ICON_DIR=%LOCALAPPDATA%\InterviewCopilot"
if not exist "%ICON_DIR%" mkdir "%ICON_DIR%"
copy /y "%cd%\assets\app.ico" "%ICON_DIR%\app.ico" >nul
powershell -NoProfile -Command "$desk = [Environment]::GetFolderPath('Desktop'); $lnkPath = Join-Path $desk '副屏面试助手.lnk'; if (Test-Path $lnkPath) { Remove-Item $lnkPath -Force }; $ws = New-Object -ComObject WScript.Shell; $lnk = $ws.CreateShortcut($lnkPath); $lnk.TargetPath = '%PYW%'; $lnk.Arguments = '-m app.desktop'; $lnk.WorkingDirectory = '%cd%'; $lnk.IconLocation = '%ICON_DIR%\app.ico,0'; $lnk.Description = '副屏面试助手（无需 VPN）'; $lnk.Save(); Add-Type -Namespace Win32 -Name Shell -MemberDefinition '[DllImport(\"shell32.dll\")] public static extern void SHChangeNotify(int wEventId, uint uFlags, IntPtr dwItem1, IntPtr dwItem2);'; [Win32.Shell]::SHChangeNotify(0x08000000, 0x0000, [IntPtr]::Zero, [IntPtr]::Zero)"
echo 已在桌面创建「副屏面试助手」快捷方式，直接双击即可启动！
pause
