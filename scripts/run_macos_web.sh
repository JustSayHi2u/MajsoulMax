#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_DIR=${SCRIPT_DIR:h}
PYTHON_BIN="$PROJECT_DIR/.venv/bin/python"
RUNTIME_DIR="$PROJECT_DIR/.runtime"
LOG_DIR="$PROJECT_DIR/logs"
PID_FILE="$RUNTIME_DIR/proxy.pid"
PROXY_LOG="$LOG_DIR/proxy.log"
CHROME_LOG="$LOG_DIR/chrome.log"
CHROME_PROFILE="$RUNTIME_DIR/chrome-profile"
PROXY_HOST=${MAJSOULMAX_HOST:-127.0.0.1}
PROXY_PORT=${MAJSOULMAX_PORT:-23410}
STARTUP_TIMEOUT=${MAJSOULMAX_STARTUP_TIMEOUT:-2100}
GAME_URL=${MAJSOULMAX_GAME_URL:-https://game.maj-soul.com/1/}
CHROME_APP=${MAJSOULMAX_CHROME_APP:-/Applications/Google Chrome.app}
CHROME_BIN="$CHROME_APP/Contents/MacOS/Google Chrome"

if [[ $(uname -s) != Darwin ]]; then
  print -u2 -- "此启动器仅用于 macOS。"
  exit 1
fi
if [[ "$STARTUP_TIMEOUT" != <-> ]] || (( STARTUP_TIMEOUT <= 0 )); then
  print -u2 -- "MAJSOULMAX_STARTUP_TIMEOUT 必须是大于 0 的整数秒数。"
  exit 1
fi
if [[ ! -x "$PYTHON_BIN" ]]; then
  "$SCRIPT_DIR/setup_macos.sh"
fi
if [[ ! -x "$CHROME_BIN" ]]; then
  print -u2 -- "未找到 Google Chrome：$CHROME_APP"
  print -u2 -- "可用 MAJSOULMAX_CHROME_APP 指定应用路径。"
  exit 1
fi

mkdir -p "$RUNTIME_DIR" "$LOG_DIR" "$CHROME_PROFILE"
PAC_URL="http://$PROXY_HOST:$PROXY_PORT/majsoulmax.pac"

proxy_is_running=false
started_proxy=false
if [[ -f "$PID_FILE" ]]; then
  proxy_pid=$(<"$PID_FILE")
  if [[ "$proxy_pid" == <-> ]] && kill -0 "$proxy_pid" 2>/dev/null; then
    proxy_is_running=true
  fi
fi

if [[ "$proxy_is_running" != true ]]; then
  env MAJSOULMAX_HOST="$PROXY_HOST" MAJSOULMAX_PORT="$PROXY_PORT" \
    MAJSOULMAX_OFFLINE="${MAJSOULMAX_OFFLINE:-0}" \
    "$PYTHON_BIN" "$PROJECT_DIR/addons.py" >>"$PROXY_LOG" 2>&1 &
  proxy_pid=$!
  started_proxy=true
  print -r -- "$proxy_pid" >"$PID_FILE"
fi

cleanup() {
  if [[ "$started_proxy" == true ]] && kill -0 "$proxy_pid" 2>/dev/null; then
    kill "$proxy_pid" 2>/dev/null || true
  fi
  if [[ -f "$PID_FILE" ]] && [[ $(<"$PID_FILE") == "$proxy_pid" ]]; then
    rm -f "$PID_FILE"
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
  if nc -z "$PROXY_HOST" "$PROXY_PORT" >/dev/null 2>&1; then
    ready=true
    break
  fi
  sleep 1
done
if [[ "$ready" != true ]]; then
  print -u2 -- "代理在 ${STARTUP_TIMEOUT} 秒内未就绪，请检查 $PROXY_LOG"
  exit 1
fi

CA_CERT="$HOME/.mitmproxy/mitmproxy-ca-cert.pem"
if [[ ! -f "$CA_CERT" ]]; then
  print -u2 -- "未找到 mitmproxy CA 证书：$CA_CERT"
  exit 1
fi
SPKI_HASH=$(
  openssl x509 -in "$CA_CERT" -pubkey -noout \
    | openssl pkey -pubin -outform DER 2>/dev/null \
    | openssl dgst -sha256 -binary \
    | base64
)

open -na "$CHROME_APP" --args \
  --user-data-dir="$CHROME_PROFILE" \
  --proxy-pac-url="$PAC_URL" \
  --ignore-certificate-errors-spki-list="$SPKI_HASH" \
  --disable-quic \
  --no-first-run \
  --no-default-browser-check \
  "$GAME_URL" >>"$CHROME_LOG" 2>&1

print -- "已启动雀魂专用 Chrome。"
print -- "代理日志：$PROXY_LOG"
print -- "请保持这个终端窗口运行；按 Ctrl+C 或执行 $SCRIPT_DIR/stop_macos.sh 关闭代理。"

while kill -0 "$proxy_pid" 2>/dev/null; do
  sleep 1
done
