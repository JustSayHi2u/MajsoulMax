#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_DIR=${SCRIPT_DIR:h}
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
RUNTIME_DIR="$PROJECT_DIR/.runtime"
LOG_DIR="$PROJECT_DIR/logs"
PID_FILE="$RUNTIME_DIR/proxy.pid"
PROXY_LOG="$LOG_DIR/proxy.log"
PROXY_HOST=${MAJSOULMAX_HOST:-0.0.0.0}
PROXY_PORT=${MAJSOULMAX_PORT:-23410}
STARTUP_TIMEOUT=${MAJSOULMAX_STARTUP_TIMEOUT:-2100}
BACKGROUND=false

if [[ "${1:-}" == "--background" || "${1:-}" == "-d" ]]; then
  BACKGROUND=true
fi

if [[ $(uname -s) != Darwin ]]; then
  print -u2 -- "此启动器仅用于 macOS。"
  exit 1
fi
if [[ ! -x "$PYTHON_BIN" ]]; then
  "$SCRIPT_DIR/setup_macos.sh"
fi

mkdir -p "$RUNTIME_DIR" "$LOG_DIR"

proxy_is_running=false
started_proxy=false
if [[ -f "$PID_FILE" ]]; then
  proxy_pid=$(<"$PID_FILE")
  if [[ "$proxy_pid" == <-> ]] && kill -0 "$proxy_pid" 2>/dev/null; then
    proxy_is_running=true
  fi
fi

if [[ "$proxy_is_running" != true ]]; then
  nohup env PYTHONUNBUFFERED=1 MAJSOULMAX_HOST="$PROXY_HOST" MAJSOULMAX_PORT="$PROXY_PORT" \
    MAJSOULMAX_OFFLINE="${MAJSOULMAX_OFFLINE:-0}" \
    "$PYTHON_BIN" "$PROJECT_DIR/addons.py" >>"$PROXY_LOG" 2>&1 </dev/null &
  proxy_pid=$!
  started_proxy=true
  print -r -- "$proxy_pid" >"$PID_FILE"
fi

cleanup() {
  if [[ "$BACKGROUND" != true && "$started_proxy" == true ]] && kill -0 "$proxy_pid" 2>/dev/null; then
    kill "$proxy_pid" 2>/dev/null || true
    if [[ -f "$PID_FILE" ]] && [[ $(<"$PID_FILE") == "$proxy_pid" ]]; then
      rm -f "$PID_FILE"
    fi
  fi
}
trap cleanup EXIT INT TERM

ready=false
startup_deadline=$((SECONDS + STARTUP_TIMEOUT))
while (( SECONDS < startup_deadline )); do
  if ! kill -0 "$proxy_pid" 2>/dev/null; then
    print -u2 -- "代理启动失败，日志如下："
    tail -n 60 "$PROXY_LOG" >&2
    exit 1
  fi
  if nc -z 127.0.0.1 "$PROXY_PORT" >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  print -u2 -- "代理在 ${STARTUP_TIMEOUT} 秒内未就绪，请检查 $PROXY_LOG"
  exit 1
fi

LOCAL_HOST=$(scutil --get LocalHostName 2>/dev/null || hostname -s)
print -- "雀魂内网纯代理已就绪（PID: $proxy_pid，监听: $PROXY_HOST:$PROXY_PORT）"
print -- "在家 Wi-Fi PAC 地址：http://${LOCAL_HOST}.local:${PROXY_PORT}/majsoulmax.pac"
print -- "WireGuard 内网代理：10.8.0.2:${PROXY_PORT}（PAC: http://home.pararealm.cn:${PROXY_PORT}/majsoulmax.pac）"
print -- "代理日志：$PROXY_LOG"
print -- "停止命令：$SCRIPT_DIR/stop_macos.sh"

if [[ "$BACKGROUND" == true ]]; then
  exit 0
fi

while kill -0 "$proxy_pid" 2>/dev/null; do
  sleep 1
done
