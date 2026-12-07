@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包 副屏面试助手.exe ...
python -m PyInstaller --noconfirm --clean --onefile --noconsole --name "副屏面试助手" --icon "assets\app.ico" --distpath "." app\desktop.py
if errorlevel 1 (
    echo 打包失败，请确认已安装 PyInstaller：pip install pyinstaller
    pause
    exit /b 1
)
rmdir /s /q build 2>nul
del /q "副屏面试助手.spec" 2>nul
echo 打包完成：%cd%\副屏面试助手.exe
