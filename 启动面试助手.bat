@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 面试助手 - 运行中（关掉本窗口即停止）
echo.
echo   ================================================
echo    面试助手启动中
echo    首次加载语音模型约 20-30 秒，请等右上角三个灯变绿
echo    浏览器地址：http://127.0.0.1:8777
echo    关掉这个黑窗口 = 停止服务
echo   ================================================
echo.
python -c "import fastapi" >nul 2>nul
if errorlevel 1 (
  echo   缺少依赖，先运行： python -m pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)
start "" cmd /c "timeout /t 8 >nul & start http://127.0.0.1:8777"
python -m app %*
echo.
echo   服务已退出，按任意键关闭窗口
pause >nul
