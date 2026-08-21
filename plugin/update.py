import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import requests
from google.protobuf import descriptor_pb2, descriptor_pool
from loguru import logger
from ruamel.yaml import YAML


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_REPOSITORY = "JustSayHi2u/MajsoulData"
MAX_REPOSITORY = "Avenshy/MajsoulMax"
LIQI_FILES = {
    "max_data.yaml": ROOT / "config" / "max_data.yaml",
    "liqi.desc": ROOT / "proto" / "liqi.desc",
}
TITLE_CATALOG_FILE = ROOT / "config" / "title_catalog.json"
ITEM_CATALOG_FILE = ROOT / "config" / "item_catalog.json"
RESOURCE_CATALOG_SCHEMA = 3
DEFAULT_UPDATE_WAIT_SECONDS = 30 * 60
DEFAULT_UPDATE_POLL_SECONDS = 45
# 国服资源表使用固定 UTC+8 时间。使用固定偏移而不是系统 IANA 时区库，
# 避免精简版 Windows Python 缺少 tzdata 时在导入阶段失败。
CLIENT_TIMEZONE = timezone(timedelta(hours=8), name="Asia/Shanghai")
EXPIRED_NAME_MARKERS = (
    "已过期",
    "已過期",
    "expired",
    "期限切れ",
    "만료",
)


class StaleDataError(RuntimeError):
    """线上客户端与已安装的 MajsoulData 快照不一致。"""


def _data_repository() -> str:
    """允许自维护 Fork 接管数据 Release，不把运行时锁死在上游账号。"""
    repository = os.getenv("MAJSOULMAX_DATA_REPOSITORY", DEFAULT_DATA_REPOSITORY).strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise ValueError(f"无效的 MajsoulData 仓库名: {repository!r}")
    return repository


def _auth_headers(token: str) -> dict[str, str]:
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _latest_release(repository: str, token: str) -> requests.Response:
    response = requests.get(
        f"https://api.github.com/repos/{repository}/releases/latest",
        timeout=15,
        headers=_auth_headers(token),
    )
    if response.status_code == 403 and response.headers.get("X-RateLimit-Remaining") == "0":
        raise RuntimeError("GitHub API rate limit exhausted")
    response.raise_for_status()
    return response


def _get_json(url: str, token: str = "", timeout: int = 15) -> Any:
    response = requests.get(url, timeout=timeout, headers=_auth_headers(token))
    response.raise_for_status()
    return response.json()


def _normalized_asset_path(path: str) -> str:
    return path.replace("\\", "/").lstrip("/").lower()


def _ids_with_local_assets(records: list[dict], localized_images: dict) -> list[int]:
    """只保留当前 issuer 的客户端资源包中确实存在图标的记录。"""
    items = localized_images.get("items")
    if not isinstance(items, list):
        raise ValueError("localizedImg 缺少 items")
    asset_paths = {
        _normalized_asset_path(item["filepath"])
        for item in items
        if isinstance(item, dict) and isinstance(item.get("filepath"), str)
    }
    record_ids = []
    for record in records:
        if not isinstance(record, dict):
            continue
        record_id = record.get("id")
        icon = record.get("icon")
        if (
            isinstance(record_id, int)
            and not isinstance(record_id, bool)
            and isinstance(icon, str)
            and _normalized_asset_path(icon) in asset_paths
        ):
            record_ids.append(record_id)
    if not record_ids:
        raise ValueError("当前区服图片资源清单为空")
    return record_ids


def _title_ids_with_local_assets(titles: list[dict], localized_images: dict) -> list[int]:
    """只保留当前 issuer 的客户端资源包中确实存在图标的称号。"""
    return _ids_with_local_assets(titles, localized_images)


def _has_expired_name(record: dict) -> bool:
    """识别官方表中仍保留、但明确标记已过期的墓碑记录。"""
    names = record.get("name")
    if not isinstance(names, dict):
        return False
    return any(
        marker in str(value).lower()
        for value in names.values()
        for marker in EXPIRED_NAME_MARKERS
    )


def _parse_client_datetime(value: str) -> datetime:
    """官方表中无时区时间按国服时区解释。"""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CLIENT_TIMEZONE)
    return parsed.astimezone(CLIENT_TIMEZONE)


def _is_past_item_expiry(item: dict, now: datetime | None = None) -> bool:
    value = item.get("item_expire")
    if not isinstance(value, str) or not value.strip():
        return False
    reference = now or datetime.now(CLIENT_TIMEZONE)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=CLIENT_TIMEZONE)
    return _parse_client_datetime(value) <= reference.astimezone(CLIENT_TIMEZONE)


def _usable_decoration_records(
    items: list[dict],
    localized_images: dict,
    *,
    now: datetime | None = None,
) -> tuple[list[dict], dict[str, list[int]]]:
    """返回当前区服真正可展示的装扮及可审计的排除原因。"""
    localized = localized_images.get("items")
    if not isinstance(localized, list):
        raise ValueError("localizedImg 缺少 items")
    asset_paths = {
        _normalized_asset_path(item["filepath"])
        for item in localized
        if isinstance(item, dict) and isinstance(item.get("filepath"), str)
    }
    excluded: dict[str, list[int]] = {
        "expired_placeholder": [],
        "expired_time": [],
        "missing_current_issuer_icon": [],
        "duplicate_portrait_frame": [],
    }
    candidates = []
    for item in items:
        if not isinstance(item, dict) or item.get("category") != 5:
            continue
        item_id = item.get("id")
        if not isinstance(item_id, int) or isinstance(item_id, bool):
            continue
        if _has_expired_name(item):
            excluded["expired_placeholder"].append(item_id)
            continue
        if _is_past_item_expiry(item, now):
            excluded["expired_time"].append(item_id)
            continue
        icon = item.get("icon")
        if not isinstance(icon, str) or _normalized_asset_path(icon) not in asset_paths:
            excluded["missing_current_issuer_icon"].append(item_id)
            continue
        candidates.append(item)

    deduplicated = _deduplicate_head_frames(candidates)
    kept_ids = {item["id"] for item in deduplicated}
    excluded["duplicate_portrait_frame"] = [
        item["id"] for item in candidates if item["id"] not in kept_ids
    ]
    return deduplicated, excluded


def _deduplicate_head_frames(items: list[dict]) -> list[dict]:
    """同一头像框图片只保留一个稳定版本，避免赛事批次重复刷屏。"""
    preferred: dict[str, dict] = {}
    for item in items:
        if item.get("type") != 5 or not isinstance(item.get("icon"), str):
            continue
        icon = _normalized_asset_path(item["icon"])
        current = preferred.get(icon)
        rank = (
            item.get("item_expire") is None,
            item.get("item_expire") or "",
            item["id"],
        )
        if current is None:
            preferred[icon] = item
            continue
        current_rank = (
            current.get("item_expire") is None,
            current.get("item_expire") or "",
            current["id"],
        )
        if rank > current_rank:
            preferred[icon] = item

    preferred_ids = {item["id"] for item in preferred.values()}
    return [
        item
        for item in items
        if item.get("type") != 5 or item.get("id") in preferred_ids
    ]


def _item_ids_with_local_assets(
    items: list[dict],
    localized_images: dict,
    *,
    now: datetime | None = None,
) -> list[int]:
    """移除不可用资源并合并视觉完全相同的赛事头像框批次。"""
    decorations, _ = _usable_decoration_records(
        items,
        localized_images,
        now=now,
    )
    return [item["id"] for item in decorations]


def _download_title_catalog(version: str, token: str = "") -> dict:
    metadata = _release_metadata(version, token)
    issuer = metadata["issuer"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", issuer):
        raise ValueError(f"无效的客户端 issuer: {issuer!r}")
    repository = _data_repository()
    base_url = f"https://raw.githubusercontent.com/{repository}/{version}/data"
    titles = _get_json(
        f"{base_url}/tables/item_definition/title.json", token=token, timeout=30
    )
    localized_images = _get_json(
        f"{base_url}/client/docs/localizedImg_{issuer}.json",
        token=token,
        timeout=30,
    )
    if not isinstance(titles, list):
        raise ValueError("title.json 格式无效")
    return {
        "version": version,
        "issuer": issuer,
        "title": _title_ids_with_local_assets(titles, localized_images),
    }


def ensure_title_catalog(version: str, token: str = "") -> dict:
    """缓存与数据版本绑定的区服称号白名单，防止跨区空资源进入客户端。"""
    try:
        cached = json.loads(TITLE_CATALOG_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        cached = None
    if (
        isinstance(cached, dict)
        and cached.get("version") == version
        and isinstance(cached.get("title"), list)
        and cached["title"]
    ):
        logger.success(
            "已载入区服称号资源清单：issuer={} 可用称号={} 个",
            cached.get("issuer", "unknown"),
            len(cached["title"]),
        )
        return cached

    catalog = _download_title_catalog(version, token)
    installed = YAML(typ="safe").load(LIQI_FILES["max_data.yaml"].read_text(encoding="utf-8"))
    installed_titles = set((installed or {}).get("title") or [])
    catalog["title"] = [
        title_id for title_id in catalog["title"] if title_id in installed_titles
    ]
    if not catalog["title"]:
        raise ValueError("区服称号清单与已安装 max_data.yaml 不匹配")
    _atomic_write(
        TITLE_CATALOG_FILE,
        (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    logger.success(
        "区服称号资源校验通过：issuer={} 可用称号={} 个",
        catalog["issuer"],
        len(catalog["title"]),
    )
    return catalog


def _download_item_catalog(version: str, token: str = "") -> dict:
    metadata = _release_metadata(version, token)
    issuer = metadata["issuer"]
    if not re.fullmatch(r"[A-Za-z0-9_-]+", issuer):
        raise ValueError(f"无效的客户端 issuer: {issuer!r}")
    repository = _data_repository()
    base_url = f"https://raw.githubusercontent.com/{repository}/{version}/data"
    items = _get_json(
        f"{base_url}/tables/item_definition/item.json", token=token, timeout=30
    )
    localized_images = _get_json(
        f"{base_url}/client/docs/localizedImg_{issuer}.json",
        token=token,
        timeout=30,
    )
    if not isinstance(items, list):
        raise ValueError("item.json 格式无效")
    now = datetime.now(CLIENT_TIMEZONE)
    decorations, excluded = _usable_decoration_records(
        items,
        localized_images,
        now=now,
    )
    future_expiries = sorted(
        _parse_client_datetime(item["item_expire"])
        for item in decorations
        if isinstance(item.get("item_expire"), str)
        and not _is_past_item_expiry(item, now)
    )
    return {
        "schema": RESOURCE_CATALOG_SCHEMA,
        "version": version,
        "issuer": issuer,
        "item": [item["id"] for item in decorations],
        "item_type": {str(item["id"]): item.get("type") for item in decorations},
        "excluded": excluded,
        "generated_at": now.isoformat(),
        "next_expiry": future_expiries[0].isoformat() if future_expiries else None,
        "source_count": sum(
            isinstance(item, dict) and item.get("category") == 5 for item in items
        ),
    }


def ensure_item_catalog(version: str, token: str = "") -> dict:
    """缓存与数据版本绑定的区服装扮白名单，移除过期墓碑与跨区资源。"""
    try:
        cached = json.loads(ITEM_CATALOG_FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        cached = None
    next_expiry = None
    if isinstance(cached, dict) and isinstance(cached.get("next_expiry"), str):
        try:
            next_expiry = _parse_client_datetime(cached["next_expiry"])
        except ValueError:
            next_expiry = None
    cache_is_current = next_expiry is None or next_expiry > datetime.now(CLIENT_TIMEZONE)
    if (
        isinstance(cached, dict)
        and cached.get("schema") == RESOURCE_CATALOG_SCHEMA
        and cached.get("version") == version
        and isinstance(cached.get("item"), list)
        and cached["item"]
        and cache_is_current
    ):
        logger.success(
            "已载入区服装扮资源清单：issuer={} 可用装扮={} 个",
            cached.get("issuer", "unknown"),
            len(cached["item"]),
        )
        return cached

    catalog = _download_item_catalog(version, token)
    installed = YAML(typ="safe").load(LIQI_FILES["max_data.yaml"].read_text(encoding="utf-8"))
    installed_items = set((installed or {}).get("item") or [])
    catalog["item"] = [
        item_id for item_id in catalog["item"] if item_id in installed_items
    ]
    if not catalog["item"]:
        raise ValueError("区服装扮清单与已安装 max_data.yaml 不匹配")
    _atomic_write(
        ITEM_CATALOG_FILE,
        (json.dumps(catalog, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
    )
    logger.success(
        "区服装扮资源校验通过：issuer={} 可用装扮={} 个",
        catalog["issuer"],
        len(catalog["item"]),
    )
    return catalog


def _choose_url(entries: list[dict]) -> str:
    if not entries:
        raise ValueError("URL 列表为空")
    ordered = sorted(
        entries,
        key=lambda item: (item.get("Priority", 0), item.get("weight", 0)),
        reverse=True,
    )
    url = ordered[0].get("url")
    if not url:
        raise ValueError("URL 配置缺少 url")
    return url


def _release_metadata(version: str, token: str) -> dict:
    repository = _data_repository()
    metadata = _get_json(
        f"https://raw.githubusercontent.com/{repository}/{version}/data/meta.json",
        token,
    )
    required = {
        "client_url",
        "issuer",
        "product_version",
        "bundle_profile",
        "bundle_hash",
    }
    missing = required - set(metadata)
    if missing:
        raise ValueError(f"MajsoulData meta.json 缺少字段: {sorted(missing)}")
    legacy_suffix = f"-{metadata['product_version']}"
    bundle_suffix = f"{legacy_suffix}-{metadata['bundle_hash']}"
    if not (version.endswith(legacy_suffix) or version.endswith(bundle_suffix)):
        raise ValueError(
            f"MajsoulData 标签 {version} 与 product_version/bundle_hash "
            f"{metadata['product_version']}/{metadata['bundle_hash']} 不一致"
        )
    return metadata


def _live_client_metadata(metadata: dict, timeout: int = 15) -> dict[str, str]:
    client_url = metadata["client_url"]
    response = requests.get(client_url, timeout=timeout)
    response.raise_for_status()
    product_match = re.search(
        r"productVersion\s*:\s*['\"]([^'\"]+)['\"]",
        response.text,
    )
    if product_match is None:
        raise ValueError("无法从雀魂页面读取 productVersion")

    origin = f"{urlsplit(client_url).scheme}://{urlsplit(client_url).netloc}"
    issuer = metadata["issuer"]
    client_settings = _get_json(
        f"{origin}/assetbundles/clientBundleSettings/{issuer}-release.json",
        timeout=timeout,
    )
    warehouses = client_settings.get("warehouses") or []
    if not warehouses:
        raise ValueError("clientBundleSettings 缺少 warehouses")
    warehouse = warehouses[0]
    warehouse_url = urljoin(
        _choose_url(warehouse.get("urls") or []).rstrip("/") + "/",
        str(warehouse["warehouseSettingPath"]).lstrip("/"),
    )
    warehouse_settings = _get_json(warehouse_url, timeout=timeout)
    bundle_root = urljoin(
        _choose_url(warehouse_settings.get("urls") or []).rstrip("/") + "/",
        str(warehouse_settings["bundlePath"]).lstrip("/"),
    ).rstrip("/")
    bundle_hash_url = (
        f"{bundle_root}/{metadata['bundle_profile']}/bundle_hash.txt"
    )
    bundle_hash_response = requests.get(bundle_hash_url, timeout=timeout)
    bundle_hash_response.raise_for_status()

    return {
        "product_version": product_match.group(1),
        "bundle_hash": bundle_hash_response.text.strip(),
    }


def _assert_matching_client(metadata: dict, live: dict) -> None:
    mismatches = []
    for key in ("product_version", "bundle_hash"):
        if metadata.get(key) != live.get(key):
            mismatches.append(
                f"{key}: data={metadata.get(key)!r}, live={live.get(key)!r}"
            )
    if mismatches:
        raise StaleDataError("雀魂线上资源已更新；" + "; ".join(mismatches))


def verify_live_freshness(version: str, token: str = "") -> dict:
    """核对 Release 快照与雀魂官方 Unity/AssetBundle 版本。"""
    metadata = _release_metadata(version, token)
    live = _live_client_metadata(metadata)
    _assert_matching_client(metadata, live)
    logger.success(
        "官方资源新鲜度校验通过：Unity={} Bundle={}",
        live["product_version"],
        live["bundle_hash"],
    )
    return live


def _trigger_data_update(repository: str, token: str = "") -> bool:
    """尽力触发自维护数据流水线；无权限时由定时任务兜底。"""
    if token:
        response = requests.post(
            f"https://api.github.com/repos/{repository}/actions/workflows/"
            "update.yml/dispatches",
            timeout=15,
            headers=_auth_headers(token),
            json={"ref": "main"},
        )
        if response.status_code == 204:
            logger.success("已触发 MajsoulData 更新流水线")
            return True
        logger.warning(
            "无法通过 GitHub API 触发数据流水线：HTTP {}",
            response.status_code,
        )
        return False

    gh = shutil.which("gh")
    if gh is None:
        logger.warning("未找到 GitHub CLI，将等待 MajsoulData 定时流水线")
        return False
    try:
        result = subprocess.run(
            [
                gh,
                "workflow",
                "run",
                "Data Update",
                "-R",
                repository,
                "--ref",
                "main",
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning("触发 MajsoulData 更新流水线失败：{}", error)
        return False
    if result.returncode == 0:
        logger.success("已通过 GitHub CLI 触发 MajsoulData 更新流水线")
        return True
    detail = (result.stderr or result.stdout).strip()
    logger.warning("GitHub CLI 无法触发数据流水线：{}", detail or result.returncode)
    return False


def wait_for_fresh_release(
    liqi_version: str,
    token: str = "",
    *,
    wait_seconds: int = DEFAULT_UPDATE_WAIT_SECONDS,
    poll_seconds: int = DEFAULT_UPDATE_POLL_SECONDS,
    trigger_workflow: bool = True,
) -> str:
    """等待与官方当前 Bundle 一致的 Release，匹配后才原子安装。"""
    if wait_seconds <= 0 or poll_seconds <= 0:
        raise ValueError("自动更新等待与轮询秒数必须大于 0")
    repository = _data_repository()
    if trigger_workflow:
        _trigger_data_update(repository, token)

    deadline = time.monotonic() + wait_seconds
    last_error: Exception | None = None
    last_version = ""
    while True:
        candidate = ""
        try:
            release = _latest_release(repository, token).json()
            candidate = release["tag_name"]
            metadata = _release_metadata(candidate, token)
            live = _live_client_metadata(metadata)
            _assert_matching_client(metadata, live)
            if candidate != liqi_version or not _installed_assets_match_release(release):
                _install_assets(_download_assets(release, token))
            logger.success(
                "自动更新已跟上官方资源：{} Bundle={}",
                candidate,
                live["bundle_hash"],
            )
            return candidate
        except Exception as error:
            last_error = error

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise StaleDataError(
                f"等待 MajsoulData 新 Release 超时（{wait_seconds} 秒）：{last_error}"
            ) from last_error
        if candidate:
            if candidate != last_version:
                logger.warning("最新数据 Release {} 尚未匹配官方资源", candidate)
                last_version = candidate
        logger.warning(
            "官方刚更新，正在等待自动流水线生成安全数据……剩余约 {} 秒",
            max(1, int(remaining)),
        )
        time.sleep(min(float(poll_seconds), remaining))


def _download_assets(release: dict, token: str) -> dict[str, bytes]:
    assets = {
        item["name"]: item
        for item in release.get("assets", [])
        if item["name"] in LIQI_FILES
    }
    missing = set(LIQI_FILES) - set(assets)
    if missing:
        raise FileNotFoundError(f"发布页缺少文件: {sorted(missing)}")

    blobs = {}
    for name, item in assets.items():
        logger.warning(f"下载 {name} 中……")
        response = requests.get(
            item["browser_download_url"],
            timeout=30,
            headers=_auth_headers(token),
        )
        response.raise_for_status()
        blob = response.content
        digest = item.get("digest", "")
        if digest.startswith("sha256:"):
            actual = hashlib.sha256(blob).hexdigest()
            expected = digest.removeprefix("sha256:")
            if actual != expected:
                raise ValueError(f"{name} SHA-256 校验失败")
        blobs[name] = blob
        logger.success(f"下载 {name} 成功")
    return blobs


def _installed_assets_match_release(release: dict) -> bool:
    assets = {
        item["name"]: item
        for item in release.get("assets", [])
        if item["name"] in LIQI_FILES
    }
    if set(assets) != set(LIQI_FILES):
        return False
    for name, path in LIQI_FILES.items():
        if not path.is_file():
            return False
        digest = assets[name].get("digest", "")
        if digest.startswith("sha256:"):
            actual = hashlib.sha256(path.read_bytes()).hexdigest()
            if actual != digest.removeprefix("sha256:"):
                return False
    try:
        _validate_max_data(LIQI_FILES["max_data.yaml"].read_bytes())
        _rpc_map_from_descriptor(LIQI_FILES["liqi.desc"].read_bytes())
    except Exception:
        return False
    return True


def _validate_max_data(blob: bytes) -> None:
    data = YAML(typ="safe").load(blob.decode("utf-8"))
    required = {"character", "skin", "title", "item", "loading_image", "emoji", "endings"}
    missing = required - set(data or {})
    if missing:
        raise ValueError(f"max_data.yaml 缺少字段: {sorted(missing)}")


def _rpc_map_from_descriptor(blob: bytes) -> dict[str, dict[str, str]]:
    fds = descriptor_pb2.FileDescriptorSet()
    fds.ParseFromString(blob)
    if not fds.file:
        raise ValueError("liqi.desc 为空")

    pool = descriptor_pool.DescriptorPool()
    pending = list(fds.file)
    while pending:
        deferred = []
        for file in pending:
            try:
                pool.Add(file)
            except TypeError:
                deferred.append(file)
        if len(deferred) == len(pending):
            names = ", ".join(file.name for file in deferred)
            raise ValueError(f"liqi.desc 依赖不完整: {names}")
        pending = deferred

    rpc_map = {}
    for file in fds.file:
        for service in file.service:
            for method in service.method:
                rpc_map[f".{file.package}.{service.name}.{method.name}"] = {
                    "req": method.input_type,
                    "resp": method.output_type,
                }
    if not rpc_map:
        raise ValueError("liqi.desc 未包含 RPC 服务")
    return rpc_map


def _atomic_write(path: Path, blob: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as file:
            file.write(blob)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary_name, path)
    finally:
        if os.path.exists(temporary_name):
            os.unlink(temporary_name)


def _install_assets(blobs: dict[str, bytes]) -> None:
    _validate_max_data(blobs["max_data.yaml"])
    rpc_map = _rpc_map_from_descriptor(blobs["liqi.desc"])
    rpc_blob = json.dumps(rpc_map, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    _atomic_write(LIQI_FILES["max_data.yaml"], blobs["max_data.yaml"])
    _atomic_write(LIQI_FILES["liqi.desc"], blobs["liqi.desc"])
    _atomic_write(ROOT / "proto" / "liqi.json", rpc_blob)


def update(max_version: str, liqi_version: str, token: str) -> str:
    data_repository = _data_repository()
    try:
        release_response = _latest_release(data_repository, token)
        release = release_response.json()
        new_version = release["tag_name"]

        if liqi_version == new_version and _installed_assets_match_release(release):
            logger.success(f"协议与资源数据无需更新，当前版本：{new_version}")
        else:
            if liqi_version == new_version:
                logger.warning("本地数据校验失败，正在从官方 Release 重新安装")
            _install_assets(_download_assets(release, token))
            logger.success(f"协议与资源数据更新成功：{new_version}")
    except Exception as error:
        logger.error(
            "自动更新协议数据失败：{}。可从 https://github.com/{}/releases/latest "
            "手动下载 liqi.desc 与 max_data.yaml。",
            error,
            data_repository,
        )
        new_version = liqi_version

    try:
        max_release = _latest_release(MAX_REPOSITORY, token).json()
        new_max_version = max_release["tag_name"]
        if max_version == new_max_version:
            logger.success(f"雀魂MAX无需更新，当前版本：{new_max_version}")
        else:
            logger.warning(
                "上游雀魂MAX有新版本：{}，发布页：{}",
                new_max_version,
                max_release["html_url"],
            )
    except Exception as error:
        logger.debug(f"检查雀魂MAX版本失败：{error}")

    return new_version
