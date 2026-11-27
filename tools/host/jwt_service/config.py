import os
import secrets
import shutil
import warnings


def _resolve_path_from_base(path: str, base_dir: str) -> str:
    """将配置路径规范化为绝对路径；相对路径按项目根目录解析。"""
    if not path:
        return path
    if os.path.isabs(path):
        return path
    return os.path.abspath(os.path.join(base_dir, path))


def _load_dotenv_fallback(path: str) -> None:
    """不依赖 python-dotenv 的简易 .env 解析器。

    仅支持 KEY=VALUE 行，支持注释和首尾空白；已存在的环境变量不被覆盖
    （与 python-dotenv 默认行为一致）。
    """
    if not os.path.isfile(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as f:
            for raw in f:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, _, value = line.partition("=")
                key = key.strip()
                value = value.strip()
                # 去掉成对引号
                if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
                    value = value[1:-1]
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass


# 优先使用 python-dotenv（如果已安装），否则退回到内置解析器
_ENV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
try:
    from dotenv import load_dotenv
    load_dotenv(_ENV_PATH)
except ImportError:
    _load_dotenv_fallback(_ENV_PATH)

# 默认占位符，生产环境必须被环境变量覆盖
_DEFAULT_ADMIN_TOKEN = "gcv5_default_admin_token"
_DEFAULT_JWT_SECRET = "gcv5-secret-key-change-me"
# .env.example / 历史模板中出现过的不安全占位值
_INSECURE_PLACEHOLDERS = frozenset(
    {
        "",
        _DEFAULT_ADMIN_TOKEN,
        _DEFAULT_JWT_SECRET,
        "CHANGE_ME_IN_PRODUCTION",
        "CHANGE_ME",
    }
)
_SECRET_ENV_KEYS = ("GCV5_ADMIN_TOKEN", "GCV5_JWT_SECRET_KEY")


def _is_insecure_secret(value) -> bool:
    """判断密钥是否仍为占位符、空值或未设置。"""
    if value is None:
        return True
    text = str(value).strip().strip("'\"")
    if text in _INSECURE_PLACEHOLDERS:
        return True
    lowered = text.lower()
    return lowered.startswith("change_me") or lowered.startswith("changeme")


def _ensure_env_file_exists(path: str) -> None:
    """若没有 .env，则从 .env.example 复制；两者都没有则建一个空文件。"""
    if os.path.isfile(path):
        return
    example = os.path.join(os.path.dirname(path) or ".", ".env.example")
    if os.path.isfile(example):
        shutil.copyfile(example, path)
    else:
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("# GCV5 自动生成的环境配置\n")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _upsert_env_values(path: str, updates: dict) -> None:
    """替换或追加 .env 中的键，原子写入并收敛权限。"""
    lines = []
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()

    found = {key: False for key in updates}
    out = []
    for line in lines:
        raw = line.strip()
        if raw and not raw.startswith("#") and "=" in raw:
            key = raw.split("=", 1)[0].strip()
            if key in updates:
                out.append(f"{key}={updates[key]}\n")
                found[key] = True
                continue
        out.append(line)

    missing = [key for key, ok in found.items() if not ok]
    if missing:
        if out and not out[-1].endswith("\n"):
            out[-1] += "\n"
        if out and out[-1].strip():
            out.append("\n")
        out.append("# 以下密钥由设备首次启动/安装时自动生成\n")
        for key in missing:
            out.append(f"{key}={updates[key]}\n")

    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.writelines(out)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class Config:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
    HAL_DIR = os.path.join(BASE_DIR, "hal")
    LUA_SCRIPTS_DIR = os.path.join(BASE_DIR, "lua_scripts")
    # 全局 Lua 模块（如 gui_slideshow），可通过 file.save 存为 lua_scripts_global/xxx.lua
    LUA_GLOBAL_SCRIPTS_DIR = os.path.join(BASE_DIR, "lua_scripts_global")
    IMAGES_DIR = os.environ.get(
        "GCV5_IMAGES_DIR", os.path.join(LUA_SCRIPTS_DIR, "images")
    )
    # 服务启动时自动运行的 lua 脚本目录(及清单 manifest.json), 可通过环境变量覆盖
    AUTORUN_DIR = os.environ.get(
        "GCV5_AUTORUN_DIR", os.path.join(LUA_SCRIPTS_DIR, "autorun")
    )
    # 是否在启动时自动运行 autorun 脚本. 测试/调试场景可以关掉.
    AUTORUN_ENABLE = os.environ.get("GCV5_AUTORUN_ENABLE", "1") == "1"
    # 是否在每条 autorun 脚本开头自动注入 breakpoint("autorun:<文件名>"),
    # 注入后脚本会停在断点等待用户在 Web 上点「继续」; 关闭则直接执行.
    AUTORUN_BREAKPOINT = os.environ.get("GCV5_AUTORUN_BREAKPOINT", "1") == "1"
    # 是否在日志中输出 [boottiming] 分阶段耗时 (grep 即可对齐时间线)
    BOOT_TIMING = os.environ.get("GCV5_BOOT_TIMING", "1") == "1"
    # Lua delay()/delay_interruptible() 协作式切片（毫秒），每段睡眠后 coroutine.yield，便于多协程交替
    LUA_COOPERATIVE_DELAY_STEP_MS = float(os.environ.get("GCV5_LUA_DELAY_STEP_MS", "50"))
    
    # Project Information
    VERSION = "1.4.0"
    # OTA 清单地址 (返回 JSON: version/changelog/package_url/sha256)
    UPDATE_URL = os.environ.get("GCV5_UPDATE_URL", "")
    UPDATE_TIMEOUT_SEC = int(os.environ.get("GCV5_UPDATE_TIMEOUT_SEC", "20"))
    BACKUP_DIR = os.path.join(BASE_DIR, "backups")

    # HTTP Server Configuration
    HTTP_HOST = os.environ.get("GCV5_HTTP_HOST", "0.0.0.0")
    HTTP_PORT = int(os.environ.get("GCV5_HTTP_PORT", "5000"))
    DEBUG = os.environ.get("GCV5_HTTP_DEBUG", "0") == "1"
    
    # TCP Server Configuration
    TCP_ENABLE = os.environ.get("GCV5_TCP_ENABLE", "1") == "1"
    TCP_HOST = os.environ.get("GCV5_TCP_HOST", "0.0.0.0")
    TCP_PORT = int(os.environ.get("GCV5_TCP_PORT", "9001"))
    
    # USB CDC Configuration
    USB_CDC_ENABLE = os.environ.get("GCV5_USB_CDC_ENABLE", "1") == "1"
    USB_CDC_PORT = os.environ.get("GCV5_USB_CDC_PORT", "/dev/ttyGS0")
    USB_CDC_BAUDRATE = int(os.environ.get("GCV5_USB_CDC_BAUDRATE", "115200"))
    
    # Power Configuration
    POWER_NAMES = ["VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS", "LEDA", "LEDK"]

    # Lua Sandboxing Configuration
    LUA_MAX_EXECUTION_TIME = 300  # Max seconds for a script to run
    LUA_MAX_INSTRUCTIONS = 10000000  # Max Lua instructions per script
    LUA_INSTRUCTION_STEP = 2000  # Check for stop/timeout every N instructions

    # Persistence Configuration
    DB_PATH = _resolve_path_from_base(
        os.environ.get("GCV5_DB_PATH", "gcv5_jobs.db"),
        BASE_DIR,
    )
    # 作业日志单独持久化到文件系统, SQLite 只保存路径和 preview, 避免库体积膨胀
    JOBS_LOGS_DIR = _resolve_path_from_base(
        os.environ.get("GCV5_JOBS_LOGS_DIR", os.path.join("logs", "jobs")),
        BASE_DIR,
    )
    # 存入 DB 的作业日志 preview 字符数上限
    JOB_LOGS_PREVIEW_LENGTH = int(os.environ.get("GCV5_JOB_LOGS_PREVIEW_LENGTH", "500"))

    # ── DB 自动治理（避免 gcv5_jobs.db 无限膨胀）────────────────
    # 总开关; 关闭后后台线程不启动, 手工脚本仍可用
    DB_MAINT_ENABLE = os.environ.get("GCV5_DB_MAINT_ENABLE", "1") == "1"
    # 后台治理周期 (秒); 默认 1 小时
    DB_MAINT_INTERVAL_SEC = int(os.environ.get("GCV5_DB_MAINT_INTERVAL_SEC", "3600"))
    # cmd_stats 按时间窗 + 行数双约束清理
    DB_CMD_STATS_RETENTION_DAYS = int(os.environ.get("GCV5_DB_CMD_STATS_RETENTION_DAYS", "7"))
    DB_CMD_STATS_MAX_ROWS = int(os.environ.get("GCV5_DB_CMD_STATS_MAX_ROWS", "200000"))
    # jobs 同上; 保留时间更长, 但最近一条 interrupted bg job 必定保留以便 recovery
    DB_JOBS_RETENTION_DAYS = int(os.environ.get("GCV5_DB_JOBS_RETENTION_DAYS", "30"))
    DB_JOBS_MAX_ROWS = int(os.environ.get("GCV5_DB_JOBS_MAX_ROWS", "5000"))
    # SQLite WAL 自动 checkpoint 阈值 (页数); 0 表示关闭 autocheckpoint 仅靠手工 TRUNCATE
    DB_WAL_AUTOCHECKPOINT_PAGES = int(os.environ.get("GCV5_DB_WAL_AUTOCHECKPOINT_PAGES", "1000"))

    # Hardware Mocking
    MOCK_HARDWARE = os.environ.get("GCV5_MOCK_HARDWARE", "0") == "1"
    EXECUTION_BACKEND = os.environ.get('GCV5_EXECUTION_BACKEND', 'legacy')
    if EXECUTION_BACKEND not in ('legacy', 'process'):
        raise ValueError('GCV5_EXECUTION_BACKEND must be legacy or process')

    # 安全配置
    ADMIN_TOKEN = os.environ.get("GCV5_ADMIN_TOKEN", _DEFAULT_ADMIN_TOKEN)
    JWT_SECRET_KEY = os.environ.get("GCV5_JWT_SECRET_KEY", _DEFAULT_JWT_SECRET)
    JWT_ACCESS_TOKEN_EXPIRES = None  # No JWT expiration for newly issued tokens

    # CORS 白名单 (逗号分隔). 默认 "*" 保持现有行为向后兼容; 生产建议配置为具体 origin,
    # 例如: "http://192.168.1.10,http://gcv5.local:5000". 设为空字符串等同于不放行跨域.
    ALLOWED_ORIGINS = [
        o.strip()
        for o in os.environ.get("GCV5_ALLOWED_ORIGINS", "*").split(",")
        if o.strip()
    ]
    # 是否允许请求携带 Cookie / Authorization 跨域. 设为 1 时浏览器要求 Origin 不能是 "*",
    # 必须是具体白名单. 我们会在响应里仅对命中白名单的 origin 返回 Allow-Credentials.
    ALLOW_CREDENTIALS = os.environ.get("GCV5_ALLOW_CREDENTIALS", "0") == "1"

    @classmethod
    def validate(cls):
        """启动时校验关键配置。占位密钥会尝试写入 .env；无法落盘时生产模式报错。"""
        insecure = []
        if _is_insecure_secret(cls.ADMIN_TOKEN):
            insecure.append("GCV5_ADMIN_TOKEN")
        if _is_insecure_secret(cls.JWT_SECRET_KEY):
            insecure.append("GCV5_JWT_SECRET_KEY")
        if not insecure:
            return

        try:
            changed = bootstrap_insecure_secrets()
        except OSError as exc:
            msg = (
                f"检测到以下密钥仍为默认值: {', '.join(insecure)}。"
                f"请通过环境变量或 .env 文件设置安全值 "
                f"(可用 `python -c 'import secrets; print(secrets.token_hex(32))'` 生成)。"
                f" 无法自动写入 .env: {exc}"
            )
            if not cls.DEBUG:
                raise RuntimeError(f"[安全] {msg}") from exc
            warnings.warn(f"[安全] {msg}", stacklevel=2)
            return

        if changed:
            warnings.warn(
                f"[安全] 已为新设备生成密钥并写入 .env: {', '.join(changed)}",
                stacklevel=2,
            )
        if _is_insecure_secret(cls.ADMIN_TOKEN) or _is_insecure_secret(cls.JWT_SECRET_KEY):
            msg = (
                f"检测到以下密钥仍为默认值: {', '.join(insecure)}。"
                f"请通过环境变量或 .env 文件设置安全值 "
                f"(可用 `python -c 'import secrets; print(secrets.token_hex(32))'` 生成)。"
            )
            if not cls.DEBUG:
                raise RuntimeError(f"[安全] {msg}")
            warnings.warn(f"[安全] {msg}", stacklevel=2)


def bootstrap_insecure_secrets():
    """若 Admin Token / JWT 仍为占位值，则生成随机密钥并写入 .env。

    返回被替换的环境变量名列表。无法写入 .env 时抛出 OSError。
    """
    current = {
        "GCV5_ADMIN_TOKEN": Config.ADMIN_TOKEN,
        "GCV5_JWT_SECRET_KEY": Config.JWT_SECRET_KEY,
    }
    insecure = [name for name in _SECRET_ENV_KEYS if _is_insecure_secret(current[name])]
    if not insecure:
        return []

    _ensure_env_file_exists(_ENV_PATH)
    updates = {name: secrets.token_hex(32) for name in insecure}
    _upsert_env_values(_ENV_PATH, updates)

    for name, value in updates.items():
        os.environ[name] = value
        if name == "GCV5_ADMIN_TOKEN":
            Config.ADMIN_TOKEN = value
        elif name == "GCV5_JWT_SECRET_KEY":
            Config.JWT_SECRET_KEY = value
    return insecure


config = Config()
