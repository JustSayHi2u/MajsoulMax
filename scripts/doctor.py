#!/usr/bin/env python3
import json
import os
import platform
import socket
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def chrome_candidates(system: str) -> list[Path]:
    explicit = os.getenv("MAJSOULMAX_CHROME_BIN")
    candidates = [Path(explicit).expanduser()] if explicit else []
    if system == "Darwin":
        chrome_app = os.getenv(
            "MAJSOULMAX_CHROME_APP", "/Applications/Google Chrome.app"
        )
        candidates.append(Path(chrome_app) / "Contents/MacOS/Google Chrome")
    elif system == "Windows":
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            if root := os.getenv(variable):
                candidates.append(
                    Path(root) / "Google/Chrome/Application/chrome.exe"
                )
    return candidates


def find_chrome(system: str) -> Path | None:
    return next((candidate for candidate in chrome_candidates(system) if candidate.is_file()), None)


def check(condition: bool, ok: str, error: str) -> bool:
    print(("[OK] " + ok) if condition else ("[FAIL] " + error))
    return condition


def main() -> int:
    passed = True
    system = platform.system()
    passed &= check(
        sys.version_info >= (3, 12),
        f"Python {platform.python_version()}",
        f"Python {platform.python_version()} 太旧，需要 3.12+",
    )
    passed &= check(
        system in {"Darwin", "Windows"},
        "macOS" if system == "Darwin" else "Windows",
        f"当前系统 {system} 尚无受支持的启动器",
    )
    chrome = find_chrome(system)
    passed &= check(
        chrome is not None,
        f"找到 Google Chrome：{chrome}",
        "未找到 Google Chrome；可用 MAJSOULMAX_CHROME_BIN 指定 chrome.exe",
    )

    try:
        from proto import basic_pb2, liqi_pb2

        required = ("ResLogin", "ResFetchInfo", "ResAuthGame", "ActionNewRound")
        missing = [name for name in required if not hasattr(liqi_pb2, name)]
        passed &= check(not missing, "Liqi 协议类可加载", f"缺少协议类：{missing}")
        passed &= check(
            basic_pb2.BaseMessage.DESCRIPTOR.full_name == "base.BaseMessage",
            "消息封装协议可加载",
            "BaseMessage 协议异常",
        )
    except Exception as error:
        passed &= check(False, "", f"protobuf 加载失败：{error}")

    try:
        rpc_map = json.loads((ROOT / "proto" / "liqi.json").read_text(encoding="utf-8"))
        passed &= check(len(rpc_map) >= 400, f"RPC 映射 {len(rpc_map)} 项", "RPC 映射不完整")
    except Exception as error:
        passed &= check(False, "", f"RPC 映射读取失败：{error}")

    with socket.socket() as probe:
        probe.settimeout(0.2)
        in_use = probe.connect_ex(("127.0.0.1", 23410)) == 0
    print("[INFO] 127.0.0.1:23410 " + ("已有代理监听" if in_use else "当前空闲"))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
