@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 副屏面试助手 - 运行中（关掉本窗口即停止）
echo.
echo   ================================================
echo    副屏面试助手启动中
echo    首次加载语音模型约 10-30 秒，请等右上角状态灯变绿
echo    浏览器地址：http://127.0.0.1:8777
echo    首次使用会自动弹出设置框，填入 API Key 即可使用
echo    关掉这个黑窗口 = 停止服务
echo   ================================================
echo.
if not exist "config.yaml" (
  if exist "config.example.yaml" (
    copy /y "config.example.yaml" "config.yaml" >nul
    echo   [初始化] 已从模板生成 config.yaml
  )
)
if not exist "profile.md" (
  if exist "profile.example.md" (
    copy /y "profile.example.md" "profile.md" >nul
    echo   [初始化] 已从模板生成 profile.md
  )
)
python -c "import fastapi, uvicorn, httpx, yaml, numpy" >nul 2>nul
if errorlevel 1 (
  echo   检测到首次运行缺少 Python 依赖，正在自动安装 requirements.txt ...
  python -m pip install -r requirements.txt
  if errorlevel 1 (
    echo.
    echo   安装失败，请检查 Python 环境或网络后重试。
    pause
    exit /b 1
  )
)
start "" cmd /c "timeout /t 5 >nul & start http://127.0.0.1:8777"
python -m app %*
echo.
echo   服务已退出，按任意键关闭窗口
pause >nul
