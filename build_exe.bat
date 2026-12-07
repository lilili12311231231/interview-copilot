@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在打包 副屏面试助手（目录版，免解压临时目录，秒启动）...
python -m PyInstaller --noconfirm --clean --onedir --noconsole --name "副屏面试助手" --icon "assets\app.ico" --distpath "desktop_app" app\desktop.py
if errorlevel 1 (
    echo 打包失败，请确认已安装 PyInstaller：pip install pyinstaller
    pause
    exit /b 1
)
rmdir /s /q build 2>nul
del /q "副屏面试助手.spec" 2>nul
echo 打包完成：%cd%\desktop_app\副屏面试助手\副屏面试助手.exe
