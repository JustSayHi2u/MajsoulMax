#!/bin/zsh
set -euo pipefail

SCRIPT_DIR=${0:A:h}
PROJECT_DIR=${SCRIPT_DIR:h}
VENV_DIR="$PROJECT_DIR/.venv"

python_is_supported() {
  "$1" -c 'import sys; raise SystemExit(sys.version_info < (3, 12))' >/dev/null 2>&1
}

find_python() {
  local candidate
  for candidate in python3.14 python3.13 python3.12 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && python_is_supported "$(command -v "$candidate")"; then
      command -v "$candidate"
      return 0
    fi
  done

  candidate="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3"
  if [[ -x "$candidate" ]] && python_is_supported "$candidate"; then
    print -r -- "$candidate"
    return 0
  fi
  return 1
}

if ! PYTHON_BIN=$(find_python); then
  print -u2 -- "需要 Python 3.12 或更高版本。"
  print -u2 -- "可先安装 Homebrew Python：brew install python@3.12"
  print -u2 -- "或从 https://www.python.org/downloads/macos/ 安装。"
  exit 1
fi

print -- "使用 $($PYTHON_BIN --version) ($PYTHON_BIN)"
if [[ ! -x "$VENV_DIR/bin/python" ]] || ! python_is_supported "$VENV_DIR/bin/python"; then
  "$PYTHON_BIN" -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install -r "$PROJECT_DIR/requirements.txt"
MAJSOULMAX_OFFLINE=1 "$VENV_DIR/bin/python" "$PROJECT_DIR/scripts/doctor.py"

print -- "安装完成。运行：$PROJECT_DIR/scripts/run_macos_web.sh"
