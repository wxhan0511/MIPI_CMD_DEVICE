import time

from core.autorun import AutorunManager
from core.boot_timing import boot_anchor, boot_mark, boot_span_ms
from core.dispatcher import CommandDispatcher
from core.lua_engine import LuaEngine
from config import config
from flask_socketio import SocketIO
from flasgger import Swagger
from core.logger import logger
import sys
import os

# Initialize SocketIO
# 沿用 config.ALLOWED_ORIGINS 的白名单策略; 当用户配置为具体 origin 列表时, socketio
# 握手阶段就会拒绝不在列表中的跨域请求, 与 HTTP 端一致.
_socketio_cors = "*" if (not config.ALLOWED_ORIGINS or "*" in config.ALLOWED_ORIGINS) else config.ALLOWED_ORIGINS
socketio = SocketIO(cors_allowed_origins=_socketio_cors)

# Initialize Swagger
swagger_config = {
    "headers": [],
    "specs": [
        {
            "endpoint": 'apispec',
            "route": '/apispec.json',
            "rule_filter": lambda rule: True,  # all in
            "model_filter": lambda tag: True,  # all in
        }
    ],
    "static_url_path": "/flasgger_static",
    "swagger_ui": True,
    "specs_route": "/apidocs/"
}

template = {
    "swagger": "2.0",
    "info": {
        "title": "GCV5 Service API",
        "description": "API for controlling hardware modules and executing Lua scripts",
        "contact": {
            "responsibleOrganization": "GCV5 Team",
            "email": "support@gcv5.com",
            "url": "http://www.gcv5.com",
        },
        "version": "1.0.0"
    },
    "basePath": "/",  # base bash for blueprint is /api
    "schemes": [
        "http",
        "https"
    ]
}

swagger = Swagger(config=swagger_config, template=template)

# Initialize HAL
# We need to ensure sys.path includes the base directory for imports to work
sys.path.append(config.BASE_DIR)
sys.path.append(config.HAL_DIR)

HAL_OBJS = {}
HAL_MODE = "real"
MONITOR = None
_HAL_OWNER = None

def init_hal():
    global HAL_OBJS, HAL_MODE, _HAL_OWNER
    if _HAL_OWNER is None:
        from core.resource_lock import get_lock
        import atexit
        _HAL_OWNER = get_lock('runtime-owner', timeout=0)
        _HAL_OWNER.__enter__()
        atexit.register(lambda: _HAL_OWNER.__exit__(None, None, None))
    try:
        from hal.hal_init import hal_init
        res = hal_init()
        HAL_MODE = res.pop("mode", "real")
        HAL_OBJS = res
        if HAL_MODE == "real" and HAL_OBJS.get("meter") is not None:
            from core.wifi_manager import start_wifi_panel_manager
            start_wifi_panel_manager(HAL_OBJS["meter"])

    except Exception as e:
        logger.error(f"HAL initialization failed: {e}")
        HAL_OBJS = {}
        HAL_MODE = "error"
    return HAL_OBJS

DISPATCHER = None

def get_dispatcher():
    global DISPATCHER
    if DISPATCHER:
        return DISPATCHER
    if getattr(config, 'EXECUTION_BACKEND', 'legacy') == 'process':
        from core.runtime_gateway import RuntimeGateway
        DISPATCHER = RuntimeGateway(socketio)
        from core.device_discovery import DiscoveryServer
        DiscoveryServer().start()
        return DISPATCHER

    anchor = boot_anchor()
    boot_mark(anchor, "get_dispatcher: enter")

    if not HAL_OBJS:
        init_hal()
        boot_mark(anchor, "get_dispatcher: after init_hal")

    t_d = time.perf_counter()
    dispatcher = CommandDispatcher(HAL_OBJS)
    dispatcher.set_context({"hal_mode": HAL_MODE})  # Allow dispatcher to know mode
    boot_mark(
        anchor,
        "get_dispatcher: after CommandDispatcher",
        extra=f"span_ms={boot_span_ms(t_d):.1f}",
    )

    t_l = time.perf_counter()
    lua_engine = LuaEngine(config.LUA_SCRIPTS_DIR, HAL_OBJS, socketio=socketio)
    boot_mark(
        anchor,
        "get_dispatcher: after LuaEngine()",
        extra=f"span_ms={boot_span_ms(t_l):.1f}",
    )

    t_r = time.perf_counter()
    lua_engine.try_recover_last_job()
    boot_mark(
        anchor,
        "get_dispatcher: after try_recover_last_job",
        extra=f"span_ms={boot_span_ms(t_r):.1f}",
    )

    dispatcher.set_lua_engine(lua_engine)
    dispatcher.set_file_root(config.LUA_SCRIPTS_DIR)
    dispatcher.set_image_root(config.IMAGES_DIR)
    dispatcher.set_project_root(config.BASE_DIR)

    t_a = time.perf_counter()
    autorun = AutorunManager(autorun_dir=config.AUTORUN_DIR, lua_engine=lua_engine)
    dispatcher.set_autorun_manager(autorun)
    lua_engine.dispatcher = dispatcher
    boot_mark(
        anchor,
        "get_dispatcher: after AutorunManager+wiring",
        extra=f"span_ms={boot_span_ms(t_a):.1f}",
    )

    from core.device_discovery import DiscoveryServer
    DiscoveryServer().start()
    DISPATCHER = dispatcher
    boot_mark(anchor, "get_dispatcher: complete")
    return dispatcher
