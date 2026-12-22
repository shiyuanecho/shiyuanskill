#!/bin/bash
# 双击启动 AI 学习个人助理（端口 8888）
cd "$(dirname "$0")" || exit 1

PORT=8888
PIDS=$(lsof -t -nP -iTCP:$PORT -sTCP:LISTEN 2>/dev/null)

if [ -n "$PIDS" ]; then
  # 检查当前 8888 端口的服务是不是最新且属于当前目录的 server.py
  if curl -sf --max-time 1 "http://127.0.0.1:$PORT/api/study/skills" >/dev/null 2>&1; then
    echo "端口 $PORT 已在运行新版服务，直接打开页面。"
    open "http://127.0.0.1:$PORT/"
    exit 0
  fi
  echo "检测到端口 $PORT 上运行的是旧版服务（PID: $PIDS），正在自动重启为新版…"
  kill $PIDS 2>/dev/null
  sleep 0.6
  # 如仍未退出则强制结束
  REMAIN=$(lsof -t -nP -iTCP:$PORT -sTCP:LISTEN 2>/dev/null)
  if [ -n "$REMAIN" ]; then
    kill -9 $REMAIN 2>/dev/null
    sleep 0.3
  fi
fi

echo "正在启动 AI 学习个人助理（http://127.0.0.1:$PORT）"
python3 server.py
