@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在启动 AI 学习个人助理（http://127.0.0.1:8888）
where python >nul 2>nul
if %errorlevel%==0 (
  python server.py
) else (
  python3 server.py
)
pause
