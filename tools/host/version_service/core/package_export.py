"""Background source-only OTA export; no hardware or service restart."""
import shutil
import tempfile
import threading
import uuid
import zipfile
from datetime import datetime
from pathlib import Path

from config import config
from core import ota_storage

_lock = threading.Lock()
_state = {'running': False, 'stage': 'idle', 'percent': 0}
_files = {}


def status():
    with _lock:
        return dict(_state)


def _set(**values):
    with _lock:
        _state.update(values)


def start():
    with _lock:
        if _state['running']:
            return dict(_state)
        _state.clear()
        _state.update(running=True, stage='正在准备', percent=0)
    try:
        threading.Thread(target=_build, daemon=True, name='package-export').start()
    except Exception:
        _set(running=False, stage='失败', error='无法启动打包任务')
        raise
    return status()


def download_path(identifier, checksum=False):
    with _lock:
        path = _files.get(identifier)
    if path is None:
        return None
    path = Path(str(path) + '.sha256') if checksum else path
    return path if path.is_file() else None


def _build():
    partial = None
    try:
        root = Path(config.BASE_DIR)
        output = root / 'dist' / 'web_exports'
        output.mkdir(parents=True, exist_ok=True)
        identifier = uuid.uuid4().hex
        name = f'gcv5_service_v{config.VERSION}_release_{datetime.now():%Y%m%d_%H%M%S}_{identifier[:8]}.zip'
        target = output / name
        partial = output / (name + '.partial')
        # Serialize against OTA replacement/rollback while taking a snapshot.
        with tempfile.TemporaryDirectory(prefix='gcv5-export-') as temp:
            folder = Path(temp)
            with ota_storage.update_lock(config):
                files = ota_storage.source_files(root)
                ota_storage.require_gtb(files)
                for index, (relative, source) in enumerate(files.items()):
                    dest = folder / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, dest)
                    _set(stage='复制程序文件', percent=int(45 * (index + 1) / max(len(files), 1)))
                ota_storage.write_manifest(folder, config.VERSION)
            _set(stage='校验文件清单与语法', percent=50)
            ota_storage.validate(folder, 'release')
            paths = [p for p in folder.rglob('*') if p.is_file()]
            _set(stage='生成ZIP', percent=55)
            with zipfile.ZipFile(partial, 'w', zipfile.ZIP_DEFLATED) as archive:
                for index, path in enumerate(paths):
                    archive.write(path, path.relative_to(folder).as_posix())
                    _set(percent=55 + int(40 * (index + 1) / len(paths)))
        if partial.stat().st_size > ota_storage.MAX_ZIP:
            raise ValueError('生成包超过本地更新允许的512 MiB')
        digest = ota_storage.digest(partial)
        partial.replace(target)
        Path(str(target) + '.sha256').write_text(digest + '  ' + name + '\n', encoding='utf-8')
        with _lock:
            _files[identifier] = target
        _set(running=False, stage='完成', percent=100, id=identifier,
             filename=name, size=target.stat().st_size, sha256=digest)
    except Exception as exc:
        if partial and partial.exists():
            partial.unlink()
        _set(running=False, stage='失败', error=str(exc))
