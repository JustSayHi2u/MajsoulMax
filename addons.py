import asyncio
import ipaddress
import os
from pathlib import Path
from sys import stdout

from loguru import logger
from mitmproxy import ctx, http
from mitmproxy.options import Options
from mitmproxy.tools.dump import DumpMaster
from ruamel.yaml import YAML

from plugin import update


ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)

UPSTREAM_VERSION = "v2026.07.07"
VERSION = "v2026.08.23-modern.19"
DEFAULT_LIQI_VERSION = "0.16.257-4.0.45"

logger.remove()
logger.add(
    stdout,
    colorize=True,
    format="<cyan>[{time:HH:mm:ss.SSS}]</cyan> <level>{message}</level>",
)
logger.warning(
    "\n雀魂MAX modern 分支 版本：{}\n"
    "仅修改本机显示，但仍存在违反游戏规则和封号风险。\n"
    "上游项目：https://github.com/Avenshy/MajsoulMax\n",
    VERSION,
)


def _deep_merge(target: dict, source: dict | None) -> dict:
    for key, value in (source or {}).items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            _deep_merge(target[key], value)
        else:
            target[key] = value
    return target


yaml = YAML()
SETTINGS = yaml.load(
    f"""\
# 插件配置，true为开启，false为关闭
plugin_enable:
  mod: true
  helper: false
  replace: false
# liqi用于解析雀魂消息
liqi:
  auto_update: true
  strict_freshness: true
  update_wait_seconds: 1800 # 官方热更新后等待自动数据流水线，默认 30 分钟
  update_poll_seconds: 45 # 等待期间检查新 Release 的间隔
  trigger_data_workflow: true # 有 GitHub CLI/Token 时主动触发自维护流水线
  github_token: ''
  liqi_version: '{DEFAULT_LIQI_VERSION}'
"""
)
settings_path = ROOT / "config" / "settings.yaml"
try:
    with settings_path.open("r", encoding="utf-8") as file:
        _deep_merge(SETTINGS, yaml.load(file))
except FileNotFoundError:
    logger.warning("首次运行：已生成默认配置 config/settings.yaml")
except Exception as error:
    logger.error(f"读取配置失败，将使用安全默认值：{error}")

if SETTINGS["liqi"]["auto_update"] and os.getenv("MAJSOULMAX_OFFLINE") != "1":
    logger.info("正在检查协议与资源数据更新……")
    token = SETTINGS["liqi"]["github_token"]
    SETTINGS["liqi"]["liqi_version"] = update.update(
        max_version=UPSTREAM_VERSION,
        liqi_version=SETTINGS["liqi"]["liqi_version"],
        token=token,
    )
    if SETTINGS["plugin_enable"]["mod"]:
        if SETTINGS["liqi"]["strict_freshness"]:
            try:
                update.verify_live_freshness(
                    SETTINGS["liqi"]["liqi_version"],
                    token,
                )
            except update.StaleDataError as error:
                logger.warning("{}", error)
                logger.warning("启动器将自动等待新数据，不需要手动修改配置或关闭安全校验")
                try:
                    SETTINGS["liqi"]["liqi_version"] = update.wait_for_fresh_release(
                        SETTINGS["liqi"]["liqi_version"],
                        token,
                        wait_seconds=int(SETTINGS["liqi"]["update_wait_seconds"]),
                        poll_seconds=int(SETTINGS["liqi"]["update_poll_seconds"]),
                        trigger_workflow=bool(
                            SETTINGS["liqi"]["trigger_data_workflow"]
                        ),
                    )
                    update.verify_live_freshness(
                        SETTINGS["liqi"]["liqi_version"],
                        token,
                    )
                except Exception as recovery_error:
                    logger.critical(
                        "安全停止：自动数据更新未能在限定时间内完成：{}",
                        recovery_error,
                    )
                    raise SystemExit(2) from recovery_error
            except Exception as error:
                logger.critical(
                    "安全停止：无法确认本地解锁数据与官方最新资源一致：{}",
                    error,
                )
                raise SystemExit(2) from error
        try:
            update.ensure_title_catalog(
                SETTINGS["liqi"]["liqi_version"],
                token,
            )
            update.ensure_item_catalog(
                SETTINGS["liqi"]["liqi_version"],
                token,
            )
        except Exception as error:
            logger.critical(
                "安全停止：无法确认当前区服可用的称号/装扮图片资源：{}",
                error,
            )
            raise SystemExit(2) from error
elif os.getenv("MAJSOULMAX_OFFLINE") == "1":
    logger.warning(
        "离线模式：跳过协议、资源数据更新和官方新鲜度检查；"
        "此模式不保证是最新资源"
    )

settings_path.parent.mkdir(parents=True, exist_ok=True)
with settings_path.open("w", encoding="utf-8") as file:
    yaml.dump(SETTINGS, file)

# The protocol must be imported only after the updater has installed liqi.desc.
import liqi_new  # noqa: E402
from plugin import helper, mod, replace  # noqa: E402


MOD_ENABLE = SETTINGS["plugin_enable"]["mod"]
HELPER_ENABLE = SETTINGS["plugin_enable"]["helper"]
REPLACE_ENABLE = SETTINGS["plugin_enable"]["replace"]
VERBOSE_PROTOCOL_LOG = os.getenv("MAJSOULMAX_VERBOSE_PROTOCOL") == "1"

logger.success(
    "已载入配置：mod={} helper={} replace={} 协议={}",
    MOD_ENABLE,
    HELPER_ENABLE,
    REPLACE_ENABLE,
    SETTINGS["liqi"]["liqi_version"],
)

mod_plugin = mod.mod(VERSION) if MOD_ENABLE else None
helper_plugin = helper.helper() if HELPER_ENABLE else None
replace_plugin = replace.replace() if REPLACE_ENABLE else None

if not (MOD_ENABLE or HELPER_ENABLE or REPLACE_ENABLE):
    logger.warning("当前没有开启任何功能，请修改 config/settings.yaml 后重新启动")


class MajsoulMaxAddon:
    def __init__(self):
        self.liqi_parsers: dict[str, liqi_new.LiqiProto] = {}

    def _parser(self, flow: http.HTTPFlow) -> liqi_new.LiqiProto:
        return self.liqi_parsers.setdefault(flow.id, liqi_new.LiqiProto())

    def websocket_message(self, flow: http.HTTPFlow):
        assert flow.websocket is not None
        message = flow.websocket.messages[-1]

        if flow.request.path == "/ob":
            logger.debug("跳过 /ob WebSocket 消息（{} bytes）", len(message.content))
            return

        # 本地预览响应已经由 mitmproxy 直接发给客户端，不参与真实
        # 请求/响应的 parser 队列，否则会污染后续 RPC 消息 ID 映射。
        if message.injected:
            logger.debug("已向客户端注入本地预览响应（{} bytes）", len(message.content))
            return

        parser = self._parser(flow)
        modify = False
        drop = False
        try:
            protected_request = (
                mod_plugin.protected_request_identity(message)
                if mod_plugin is not None
                else None
            )
        except Exception:
            if message.from_client and mod_plugin is not None and mod_plugin.preview_only:
                message.drop()
                logger.exception(
                    "安全失败关闭：无法分类出站 RPC，已直接丢弃"
                )
                return
            logger.exception("无法分类 WebSocket RPC，将保留原始消息")
            protected_request = None

        if mod_plugin is not None and not message.injected:
            try:
                modify, drop, msg, inject, inject_msg = mod_plugin.main(message, parser)
            except Exception:
                if protected_request is not None:
                    message.drop()
                    message_id, method_name = protected_request
                    local_response = mod_plugin.local_response(
                        method_name, message_id, parser
                    )
                    ctx.master.commands.call(
                        "inject.websocket", flow, True, local_response, False
                    )
                    logger.critical(
                        "安全失败关闭：{} 处理异常，仍未发送服务器",
                        method_name,
                    )
                    return
                logger.exception("mod 处理消息失败，已保留原始消息")
            else:
                if protected_request is not None and not drop:
                    message_id, method_name = protected_request
                    drop = True
                    modify = False
                    inject = True
                    inject_msg = [
                        mod_plugin.local_response(method_name, message_id, parser)
                    ]
                    logger.critical(
                        "安全兜底拦截：{} 未被 mod 处理，已阻止出站",
                        method_name,
                    )
                if message.from_client and modify and mod_plugin.preview_only:
                    identity = mod_plugin.request_identity(message)
                    if identity is not None:
                        message_id, method_name = identity
                        drop = True
                        modify = False
                        inject = True
                        inject_msg = [
                            mod_plugin.local_response(method_name, message_id, parser)
                        ]
                        logger.critical(
                            "安全兜底拦截：预览模式禁止任何出站改写 {}",
                            method_name,
                        )
                if drop:
                    message.drop()
                if inject:
                    local_messages = (
                        inject_msg
                        if isinstance(inject_msg, (list, tuple))
                        else [inject_msg]
                    )
                    for local_message in local_messages:
                        ctx.master.commands.call(
                            "inject.websocket", flow, True, local_message, False
                        )
                if modify:
                    message.content = msg

        if drop:
            logger.success("已丢弃 WebSocket 消息")
            return

        try:
            result = parser.parse(message)
        except Exception as error:
            direction = "接收" if not message.from_client else "发送"
            logger.warning(
                "{}消息解析失败（{} bytes）：{}",
                direction,
                len(message.content),
                error,
            )
            return

        direction = "接收" if not message.from_client else "发送"
        state = "injected" if message.injected else "modify" if modify else "pass"
        if VERBOSE_PROTOCOL_LOG:
            logger.info("{}({})：{}", direction, state, result)
        else:
            logger.info(
                "{}({}) id={} method={}",
                direction,
                state,
                result["id"],
                result["method"],
            )
        if not message.from_client and helper_plugin is not None:
            helper_plugin.main(result)

    def websocket_end(self, flow: http.HTTPFlow):
        self.liqi_parsers.pop(flow.id, None)

    @staticmethod
    def _is_allowed_pac_host(host: str) -> bool:
        normalized = host.strip().lower().rstrip(".")
        if not normalized:
            return False
        if normalized in {"127.0.0.1", "localhost", "::1"}:
            return True
        if normalized.endswith(".local"):
            return True
        extra_hosts = {
            item.strip().lower().rstrip(".")
            for item in os.getenv("MAJSOULMAX_PAC_HOSTS", "home.pararealm.cn").split(",")
            if item.strip()
        }
        if normalized in extra_hosts:
            return True
        try:
            addr = ipaddress.ip_address(normalized)
            return addr.is_private or addr.is_loopback or addr.is_link_local
        except ValueError:
            return False

    def request(self, flow: http.HTTPFlow):
        if (
            flow.request.path == "/majsoulmax.pac"
            and self._is_allowed_pac_host(flow.request.host)
        ):
            pac = (ROOT / "config" / "majsoul-proxy.pac").read_text(encoding="utf-8")
            default_host = os.getenv("MAJSOULMAX_HOST", "127.0.0.1")
            pac_host = flow.request.host or (
                "127.0.0.1" if default_host in {"0.0.0.0", "::"} else default_host
            )
            pac = pac.replace("__PROXY_HOST__", pac_host)
            pac = pac.replace("__PROXY_PORT__", os.getenv("MAJSOULMAX_PORT", "23410"))
            pac = pac.replace("__PROXY_ASSETS__", "true" if REPLACE_ENABLE else "false")
            flow.response = http.Response.make(
                200,
                pac.encode("utf-8"),
                {
                    "Content-Type": "application/x-ns-proxy-autoconfig; charset=utf-8",
                    "Cache-Control": "no-store",
                },
            )
            return
        if replace_plugin is None:
            return
        path = replace_plugin.main(flow.request)
        if not path:
            return
        replacement_root = (ROOT / "replace").resolve()
        replacement = (replacement_root / path.lstrip("/")).resolve()
        if not replacement.is_relative_to(replacement_root):
            logger.error("拒绝 replace 目录之外的替换路径：{}", path)
            return
        try:
            body = replacement.read_bytes()
        except OSError as error:
            logger.error("替换文件读取失败 {}：{}", replacement, error)
            return
        if not body:
            logger.error("替换文件为空：{}", replacement)
            return
        flow.response = http.Response.make(200, body)
        logger.success("已替换：{}", flow.request.path)


ADDON = MajsoulMaxAddon()
addons = [ADDON]


async def start_mitm():
    listen_host = os.getenv("MAJSOULMAX_HOST", "127.0.0.1")
    listen_port = int(os.getenv("MAJSOULMAX_PORT", "23410"))
    options = Options(
        listen_host=listen_host,
        listen_port=listen_port,
        ssl_insecure=True,
    )
    master = DumpMaster(options)
    master.addons.add(ADDON)
    logger.success("本地 HTTP(S) 代理已准备监听 {}:{}", listen_host, listen_port)
    try:
        await master.run()
    finally:
        master.shutdown()


if __name__ == "__main__":
    try:
        asyncio.run(start_mitm())
    except KeyboardInterrupt:
        pass
