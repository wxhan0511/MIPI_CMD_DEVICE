"""Validated source-only releases and reversible file updates (Linux)."""
from __future__ import annotations

import ast
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import tempfile
import time
import uuid
import zipfile

SOURCE_ITEMS = ('core', 'web', 'hal', 'app', 'client', 'protocol', '.github', 'main.py', 'config.py',
                '.env.example', 'requirements.txt', 'run_server.sh', 'readme.md',
                'API_PROTOCOL.md', 'TCP_PROTOCOL.md', 'lua_scripts', 'lua_scripts_global', 'scripts', 'tests')
MANIFEST = '_gcv5_manifest.json'
MAX_ZIP = 512 * 1024 * 1024
MAX_EXPANDED = 1024 * 1024 * 1024


def source_path(name):
    parts = PurePosixPath(name).parts
    if not parts or parts[0] not in SOURCE_ITEMS:
        return False
    if any(p in ('venv', '.venv', '.git', '__pycache__', 'dist', 'backups', 'logs', '.env')
           or p.startswith('tmp_') for p in parts):
        return False
    if name.startswith(('lua_scripts/images/', 'lua_scripts/save/', 'client/boot/')):
        return False
    if parts[:2] == ('app', 'GTB') and any(part in ('uploads', 'packages') for part in parts[2:]):
        return False
    if name in ('lua_scripts/images', 'lua_scripts/save', 'lua_scripts/gui_state.json', 'client/boot'):
        return False
    return not ('.db-' in parts[-1] or parts[-1].endswith(
        ('.pyc', '.db', '.sqlite', '.sqlite3', '.log', '.csv', '.zip', '.tar.gz', '.sha256')))


def source_files(root):
    root = Path(root)
    result = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if source_path((Path(folder) / d).relative_to(root).as_posix())]
        for name in sorted(files):
            path = Path(folder) / name
            rel = path.relative_to(root).as_posix()
            if source_path(rel):
                if path.is_symlink():
                    raise ValueError('源码中不支持符号链接: ' + rel)
                result[rel] = path
    return result


def require_gtb(files):
    """Both export entry points must include the relocated GTB module."""
    for required in ('app/GTB/__init__.py', 'app/GTB/routes.py', 'app/GTB/middle_routes.py',
                     'app/GTB/web_host.py', 'app/GTB/web_ui.html'):
        if required not in files:
            raise ValueError('打包清单缺少必需文件: ' + required)


def digest(path):
    value = hashlib.sha256()
    with open(path, 'rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def inventory(root):
    return {name: {'sha256': digest(path), 'size': path.stat().st_size,
                   'mode': stat.S_IMODE(path.stat().st_mode) & 0o777}
            for name, path in source_files(root).items()}


def write_manifest(root, version, kind='release', introduced=()):
    data = {'format': 1, 'kind': kind, 'version': version,
            'files': inventory(root), 'introduced': sorted(introduced)}
    (Path(root) / MANIFEST).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    return data


def safe_name(name):
    parts = name.split('/')
    if not name or name.startswith('/') or '\\' in name or ':' in name or any(p in ('..', '.', '') for p in parts):
        raise ValueError('ZIP 路径无效: ' + name)
    return name


def safe_extract(archive, destination):
    infos = archive.infolist()
    if len(infos) > 20000 or sum(i.file_size for i in infos) > MAX_EXPANDED:
        raise ValueError('更新包解压体积或文件数量超限')
    seen = set()
    for info in infos:
        name = safe_name(info.filename.rstrip('/'))
        if name in seen:
            raise ValueError('ZIP 中包含重复路径: ' + name)
        seen.add(name)
        mode = info.external_attr >> 16
        if stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ValueError('ZIP 中不允许符号链接或特殊文件: ' + name)
        target = Path(destination) / name
        _check_target(destination, name)
        if info.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as src, target.open('wb') as dst:
                shutil.copyfileobj(src, dst)
            target.chmod((mode & 0o777) or 0o644)


def _check_target(root, name):
    safe_name(name)
    target = Path(root)
    for component in name.split('/'):
        target = target / component
        if target.is_symlink():
            raise ValueError('目标路径包含符号链接: ' + name)
    return target


def validate(root, kind):
    root = Path(root)
    try:
        data = json.loads((root / MANIFEST).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise ValueError('缺少有效的包清单，请使用新版 scripts/package.py 重新打包') from error
    if data.get('format') != 1 or data.get('kind') != kind:
        raise ValueError('包清单类型不匹配')
    actual = inventory(root)
    if actual != data.get('files'):
        raise ValueError('包文件 SHA-256、权限或文件清单不匹配')
    for path in root.rglob('*'):
        if path.is_file() and path.relative_to(root).as_posix() != MANIFEST and path.relative_to(root).as_posix() not in actual:
            raise ValueError('更新包包含运行数据或不支持的文件: ' + path.relative_to(root).as_posix())
    for required in ('main.py', 'config.py', 'requirements.txt', 'run_server.sh', 'core/ota_service.py', 'web/app.py'):
        if required not in actual:
            raise ValueError('更新包缺少文件: ' + required)
    for name in actual:
        if name.endswith('.py'):
            try:
                compile((root / name).read_bytes(), name, 'exec')
            except SyntaxError as error:
                raise ValueError('Python 语法检查失败: ' + name) from error
    # Read the version without importing uploaded code.
    versions = [n.value.value for n in ast.walk(ast.parse((root / 'config.py').read_bytes()))
                if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
                and any(isinstance(t, ast.Name) and t.id == 'VERSION' for t in n.targets)]
    if data.get('version') not in versions:
        raise ValueError('清单版本与 config.py 不一致')
    for name in data.get('introduced', []):
        safe_name(name)
        if not source_path(name):
            raise ValueError('备份包含无效的新增文件记录')
    return data


@contextmanager
def update_lock(config):
    Path(config.BACKUP_DIR).mkdir(parents=True, exist_ok=True)
    with open(Path(config.BACKUP_DIR) / '.update.lock', 'a+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError('已有更新或回滚正在进行')
        # A successful apply keeps the current process from accepting another
        # transaction during the delayed restart window.
        lock.seek(0)
        if lock.read().strip() == str(os.getpid()):
            raise RuntimeError('更新已完成，正在等待服务重启')
        try:
            yield lock
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def backup(config, introduced=()):
    Path(config.BACKUP_DIR).mkdir(parents=True, exist_ok=True)
    target = Path(config.BACKUP_DIR) / ('backup_' + time.strftime('%Y%m%d_%H%M%S') + '_' + uuid.uuid4().hex[:8] + '.zip')
    files = source_files(config.BASE_DIR)
    data = {'format': 1, 'kind': 'backup', 'version': config.VERSION,
            'files': inventory(config.BASE_DIR), 'introduced': sorted(introduced)}
    temp = target.with_suffix('.pending')
    try:
        with zipfile.ZipFile(temp, 'w', zipfile.ZIP_DEFLATED) as archive:
            for name, path in files.items():
                archive.write(path, name)
            archive.writestr(MANIFEST, json.dumps(data, ensure_ascii=False))
        temp.chmod(0o600)
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)
    return str(target)


def atomic_copy(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.ota-', dir=dst.parent)
    try:
        with os.fdopen(fd, 'wb') as stream, open(src, 'rb') as source:
            shutil.copyfileobj(source, stream)
            stream.flush()
            os.fchmod(stream.fileno(), stat.S_IMODE(os.stat(src).st_mode) & 0o777)
            os.fsync(stream.fileno())
        os.replace(name, dst)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def sync(root, destination, remove=()):
    files = source_files(root)
    for name in set(files) | set(remove):
        _check_target(destination, name)
    for name, path in files.items():
        atomic_copy(path, Path(destination) / name)
    for name in remove:
        if name not in files:
            (Path(destination) / name).unlink(missing_ok=True)


def _extract(path, destination, kind):
    if os.path.getsize(path) > MAX_ZIP:
        raise ValueError('ZIP 超过 512 MiB 限制')
    with zipfile.ZipFile(path) as archive:
        safe_extract(archive, destination)
    root = Path(destination)
    if not (root / MANIFEST).exists():
        entries = list(root.iterdir())
        if len(entries) == 1 and entries[0].is_dir():
            root = entries[0]
    return root, validate(root, kind)


def apply(config, path, rollback=False):
    with update_lock(config) as lock, tempfile.TemporaryDirectory(prefix='gcv5-ota-') as staging:
        root, data = _extract(path, staging, 'backup' if rollback else 'release')
        if (root / 'requirements.txt').read_bytes() != (Path(config.BASE_DIR) / 'requirements.txt').read_bytes():
            raise ValueError('依赖发生变化；源码 ZIP 不更新 venv，请使用完整安装包部署依赖')
        incoming = set(data['files'])
        current = set(source_files(config.BASE_DIR))
        removed = set(data.get('introduced', [])) if rollback else set()
        for name in incoming | removed:
            _check_target(config.BASE_DIR, name)
        backup_path = backup(config, introduced=incoming - current)
        try:
            sync(root, config.BASE_DIR, removed)
            os.sync()
        except Exception:
            with tempfile.TemporaryDirectory(prefix='gcv5-recover-') as recovery:
                saved_root, saved = _extract(backup_path, recovery, 'backup')
                sync(saved_root, config.BASE_DIR, saved['introduced'])
                os.sync()
            raise
        lock.seek(0)
        lock.truncate()
        lock.write(str(os.getpid()))
        lock.flush()
        return {'success': True, 'backup': os.path.basename(backup_path), 'version': data['version'], 'sha256': digest(path)}


def rollback(config, filename):
    if not isinstance(filename, str) or not filename.endswith('.zip') or '/' in filename or '\\' in filename or ':' in filename:
        raise ValueError('备份文件名无效')
    path = _check_target(config.BACKUP_DIR, filename)
    if not path.is_file():
        raise FileNotFoundError('备份文件不存在')
    return apply(config, path, rollback=True)
