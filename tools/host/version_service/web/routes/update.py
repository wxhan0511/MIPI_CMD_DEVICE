"""软件更新路由: /update/check /update/local /update/backups /update/rollback /update/online.

配套 helper (备份 / zip 安全解压 / 同步到根 / 延迟重启) 也放在本模块.
"""

from __future__ import annotations

import os
import shutil
import time
import zipfile
import tempfile
from werkzeug.exceptions import RequestEntityTooLarge
from web.extensions import get_dispatcher

from flask import jsonify, request, send_file, abort

from core import ota_service
from config import config
from core.logger import logger
from core.dispatchers._base import ROLES_USER
from web.auth import login_required, roles_allowed
from web.routes import api_bp
from web.routes._common import RESTART_DELAY


# ── helpers ──────────────────────────────────────────────────────────────

@api_bp.route('/update/local-identity', methods=['GET'])
@login_required
def local_program_identity():
    from core.firmware_identity import local_identity
    try:
        return jsonify(local_identity())
    except Exception as exc:
        return jsonify(error=str(exc)), 500


@api_bp.route('/update/firmware-identity', methods=['POST'])
@login_required
@roles_allowed(ROLES_USER)
def query_firmware_identity():
    from core.firmware_identity import query_firmware
    try:
        idle_required()
        from core.power_board_update import get_power_board_updater
        from app.GTB.middle_board import manager
        if get_power_board_updater().get_state()['running'] or any(manager.state(n)['running'] for n in (1, 2)):
            raise RuntimeError('Firmware update/query is running')
        return jsonify(query_firmware())
    except (ValueError, AttributeError) as exc:
        return jsonify(error=str(exc)), 400
    except RuntimeError as exc:
        return jsonify(error=str(exc)), 409
    except Exception as exc:
        logger.exception('Firmware identity query failed')
        return jsonify(error=str(exc)), 500

@api_bp.route('/update/package', methods=['POST'])
@login_required
@roles_allowed(ROLES_USER)
def generate_local_package():
    from core import package_export
    return jsonify(package_export.start()), 202


@api_bp.route('/update/package', methods=['GET'])
@login_required
@roles_allowed(ROLES_USER)
def local_package_status():
    from core import package_export
    return jsonify(package_export.status())


@api_bp.route('/update/package/<identifier>/download', methods=['GET'])
@login_required
@roles_allowed(ROLES_USER)
def download_local_package(identifier):
    from core import package_export
    path = package_export.download_path(identifier, request.args.get('checksum') == '1')
    if path is None:
        abort(404)
    return send_file(str(path), as_attachment=True, download_name=path.name)

def safe_extract(zip_ref, path: str) -> None:
    """兼容保留: 统一转调 ota_service."""
    ota_service.safe_extract(zip_ref, path)


def backup_project_version() -> str:
    return ota_service.backup_project_version()


def sync_files_to_root(src: str) -> None:
    ota_service.sync_files_to_root(src)


def trigger_restart() -> None:
    ota_service.trigger_restart(RESTART_DELAY)


def parse_version(version: str) -> tuple[int, ...]:
    return ota_service.parse_version(version)


def fetch_ota_manifest() -> dict:
    return ota_service.fetch_ota_manifest()


def download_ota_package(url: str, dst_path: str) -> str:
    return ota_service.download_ota_package(url, dst_path)


def idle_required():
    engine = get_dispatcher().lua_engine
    if engine and any(getattr(engine, name, False) for name in ('fg_running', 'bg_running', 'bg2_running')):
        raise RuntimeError('仍有 Lua 任务运行或暂停，请先结束任务再更新服务')


# ── routes ───────────────────────────────────────────────────────────────

@api_bp.route("/update/check", methods=["GET"])
@login_required
def check_update():
    """
    Check for updates
    ---
    tags:
      - Update
    responses:
      200:
        description: Update status
        schema:
          type: object
          properties:
            current_version:
              type: string
            remote_version:
              type: string
            has_update:
              type: boolean
            changelog:
              type: string
    """
    try:
        return jsonify(ota_service.check_update_status())
    except Exception as e:
        logger.exception("Check update failed")
        return jsonify({"error": f"检查更新失败: {str(e)}"}), 500


@api_bp.route("/update/local", methods=["POST"])
@login_required
@roles_allowed(ROLES_USER)
def local_update():
    """
    Upload and apply local update zip
    ---
    tags:
      - Update
    consumes:
      - multipart/form-data
    parameters:
      - name: file
        in: formData
        type: file
        required: true
        description: The update zip file
    responses:
      200:
        description: Update successful
      400:
        description: Invalid file
      500:
        description: Update failed
    """
    try:
        request.max_content_length = ota_service.ota_storage.MAX_ZIP + 1024 * 1024
        if "file" not in request.files:
            return jsonify({"error": "No file part"}), 400
        file = request.files["file"]
        if file.filename == "" or not file.filename.endswith(".zip"):
            return jsonify({"error": "请上传有效的 .zip 更新包"}), 400

        idle_required()
        with tempfile.TemporaryDirectory(prefix="gcv5-http-update-") as update_dir:
            zip_path = os.path.join(update_dir, "update.zip")
            file.save(zip_path)
            result = ota_service.apply_local_package(zip_path)
        trigger_restart()

        return jsonify({
            **result,
            "message": "系统已成功更新。当前版本已备份，正在重启服务以加载新版本...",
        })
    except (ValueError, zipfile.BadZipFile) as e:
        return jsonify(error=str(e)), 400
    except RequestEntityTooLarge:
        return jsonify(error="ZIP 超过 512 MiB 限制"), 413
    except RuntimeError as e:
        return jsonify(error=str(e)), 409
    except Exception as e:
        logger.exception("Local update failed")
        return jsonify({"error": f"应用更新失败: {str(e)}"}), 500


@api_bp.route("/update/backups", methods=["GET"])
@login_required
def list_backups():
    """
    List historical backups
    ---
    tags:
      - Update
    responses:
      200:
        description: List of backups
        schema:
          type: object
          properties:
            backups:
              type: array
              items:
                type: object
                properties:
                  filename:
                    type: string
                  size:
                    type: integer
                  time:
                    type: string
    """
    try:
        if not os.path.exists(config.BACKUP_DIR):
            return jsonify({"backups": []})

        backups = []
        for f in os.listdir(config.BACKUP_DIR):
            if f.endswith(".zip"):
                path = os.path.join(config.BACKUP_DIR, f)
                stats = os.stat(path)
                backups.append({
                    "filename": f,
                    "size": stats.st_size,
                    "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stats.st_mtime)),
                })

        backups.sort(key=lambda x: x["time"], reverse=True)
        return jsonify({"backups": backups})
    except Exception as e:
        logger.exception("List backups failed")
        return jsonify({"error": str(e)}), 500


@api_bp.route("/update/rollback", methods=["POST"])
@login_required
@roles_allowed(ROLES_USER)
def rollback_version():
    """
    Rollback to a specific backup
    ---
    tags:
      - Update
    parameters:
      - name: body
        in: body
        required: true
        schema:
          type: object
          properties:
            filename:
              type: string
    responses:
      200:
        description: Rollback initiated
    """
    try:
        idle_required()
        body = request.get_json(silent=True) or {}
        if not isinstance(body, dict):
            raise ValueError("请求体必须为对象")
        filename = body.get("filename")
        result = ota_service.rollback_package(filename)
        trigger_restart()

        return jsonify({**result, "message": f"正在回滚到版本 {filename}，系统即将重启..."})
    except (ValueError, zipfile.BadZipFile) as e:
        return jsonify(error=str(e)), 400
    except FileNotFoundError as e:
        return jsonify(error=str(e)), 404
    except RuntimeError as e:
        return jsonify(error=str(e)), 409
    except Exception as e:
        logger.exception("Rollback failed")
        return jsonify({"error": str(e)}), 500


@api_bp.route("/update/online", methods=["POST"])
@login_required
@roles_allowed(ROLES_USER)
def online_update():
    """
    Pull update from online source
    ---
    tags:
      - Update
    responses:
      200:
        description: Update initiated
    """
    try:
        idle_required()
        result = ota_service.perform_online_update()
        if result.get("updated"):
            trigger_restart()
        return jsonify(result)
    except RuntimeError as e:
        return jsonify(error=str(e)), 409
    except (ValueError, zipfile.BadZipFile) as e:
        return jsonify(error=str(e)), 400
    except Exception as e:
        logger.exception("Online update failed")
        return jsonify({"error": f"在线更新失败: {str(e)}"}), 500
