from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
import zipfile
from urllib.parse import urlparse

import requests

from config import config
from core import ota_storage
import tempfile


def parse_version(version: str) -> tuple[int, ...]:
    numbers: list[int] = []
    current = ""
    for ch in (version or ""):
        if ch.isdigit():
            current += ch
        elif current:
            numbers.append(int(current))
            current = ""
    if current:
        numbers.append(int(current))
    return tuple(numbers) if numbers else (0,)


def safe_extract(zip_ref, path):
    ota_storage.safe_extract(zip_ref, path)


def backup_project_version():
    return ota_storage.backup(config)


def sync_files_to_root(src):
    ota_storage.sync(src, config.BASE_DIR)


def rollback_package(filename):
    return _runtime_update(ota_storage.rollback, config, filename)


def _runtime_update(operation, *args):
    # A worker/CLI never imports the Web application. A running Web gateway
    # closes admission atomically with the executor before changing source.
    import sys
    from core.runtime_gateway import RuntimeGateway
    extensions = sys.modules.get('web.extensions')
    gateway = getattr(extensions, 'DISPATCHER', None)
    if isinstance(gateway, RuntimeGateway):
        return gateway.update_operation(operation, *args)
    return operation(*args)


def trigger_restart(delay_sec: int = 2) -> None:
    def delayed_restart():
        time.sleep(delay_sec)
        os._exit(0)

    threading.Thread(target=delayed_restart, daemon=True).start()


def fetch_ota_manifest() -> dict:
    if not config.UPDATE_URL:
        raise ValueError("未配置 OTA 清单地址 (GCV5_UPDATE_URL)")

    resp = requests.get(config.UPDATE_URL, timeout=config.UPDATE_TIMEOUT_SEC)
    resp.raise_for_status()
    data = resp.json()

    remote_version = str(data.get("version", "")).strip()
    package_url = str(data.get("package_url") or data.get("url") or "").strip()
    if not remote_version:
        raise ValueError("OTA 清单缺少 version 字段")
    if not package_url:
        raise ValueError("OTA 清单缺少 package_url/url 字段")

    parsed = urlparse(package_url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("OTA package_url 必须是 http/https 地址")

    return {
        "version": remote_version,
        "package_url": package_url,
        "changelog": str(data.get("changelog", "")),
        "sha256": str(data.get("sha256", "")).strip().lower(),
    }


def download_ota_package(url: str, dst_path: str) -> str:
    sha256 = hashlib.sha256()
    total = 0
    with requests.get(url, stream=True, timeout=config.UPDATE_TIMEOUT_SEC) as resp:
        resp.raise_for_status()
        with open(dst_path, "wb") as f:
            for chunk in resp.iter_content(chunk_size=1024 * 64):
                if not chunk:
                    continue
                total += len(chunk)
                if total > ota_storage.MAX_ZIP:
                    raise ValueError("ZIP 超过 512 MiB 限制")
                f.write(chunk)
                sha256.update(chunk)
    return sha256.hexdigest()


def _resolve_content_root(extract_root: str) -> str:
    content_root = extract_root
    subdirs = [d for d in os.listdir(extract_root) if os.path.isdir(os.path.join(extract_root, d))]
    if len(subdirs) == 1:
        potential_root = os.path.join(extract_root, subdirs[0])
        if os.path.exists(os.path.join(potential_root, "config.py")):
            content_root = potential_root
    return content_root


def apply_local_package(zip_path):
    return _runtime_update(ota_storage.apply, config, zip_path)


def check_update_status() -> dict:
    manifest = fetch_ota_manifest()
    remote_version = manifest["version"]
    has_update = parse_version(remote_version) > parse_version(config.VERSION)
    return {
        "current_version": config.VERSION,
        "remote_version": remote_version,
        "has_update": has_update,
        "changelog": manifest["changelog"],
        "package_url": manifest["package_url"],
    }


def perform_online_update() -> dict:
    manifest = fetch_ota_manifest()
    remote_version = manifest["version"]
    if parse_version(remote_version) <= parse_version(config.VERSION):
        return {
            "success": True,
            "message": f"当前已是最新版本 ({config.VERSION})",
            "updated": False,
        }

    update_dir = tempfile.mkdtemp(prefix="gcv5-online-")
    try:
        zip_path = os.path.join(update_dir, "update.zip")
        calculated_hash = download_ota_package(manifest["package_url"], zip_path)
        expected_hash = manifest["sha256"]
        if expected_hash and calculated_hash.lower() != expected_hash:
            raise ValueError("OTA 包 SHA256 校验失败")

        result = apply_local_package(zip_path)
    finally:
        shutil.rmtree(update_dir, ignore_errors=True)

    return {
        "success": True,
        "message": f"在线更新到 {remote_version} 成功，服务正在重启...",
        "updated": True,
        "remote_version": remote_version,
        "backup": result["backup"],
    }
