#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_DIR=${SCRIPT_DIR:h}
PID_FILE="$PROJECT_DIR/.runtime/proxy.pid"

if [[ ! -f "$PID_FILE" ]]; then
  print -- "代理未运行。"
  exit 0
fi

proxy_pid=$(<"$PID_FILE")
if [[ "$proxy_pid" != <-> ]]; then
  print -u2 -- "PID 文件无效：$PID_FILE"
  exit 1
fi

if kill -0 "$proxy_pid" 2>/dev/null; then
  kill "$proxy_pid"
  for _ in {1..40}; do
    kill -0 "$proxy_pid" 2>/dev/null || break
    sleep 0.1
  done
fi
rm -f "$PID_FILE"
print -- "雀魂MAX代理已停止。"
