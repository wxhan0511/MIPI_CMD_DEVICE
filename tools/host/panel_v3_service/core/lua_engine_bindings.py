"""Lua 运行时全局注入与 debug hook (从 LuaEngine 拆出, 保持行为不变)."""

from __future__ import annotations

import os
import time
from typing import TYPE_CHECKING, Callable

from lupa.lua54 import LuaRuntime

from config import config
from core.hal_proxy import LockedHalProxy
from core.logger import logger
from core.lua_engine_pause import EDITOR_CHUNK_SOURCE
from core.ssd_send import parse_int, resolve_mipi_dtype

if TYPE_CHECKING:
    from core.lua_engine import LuaEngine

try:
    from hal.hal_mipi_dsi_config import DisplayTiming
except ImportError:
    DisplayTiming = None

MS_TO_SEC = 1000.0
SLEEP_STEP = 0.1
_LOCALS_LIMIT = 50
_LOCALS_VALUE_MAX = 200


def _lua_locals_to_dict(loc) -> dict:
    """把 Lua 表转成 {name: str}，避免 lupa 对象进入 JSON."""
    out = {}
    if loc is None:
        return out
    try:
        items = loc.items() if hasattr(loc, "items") else None
        if items is not None:
            for k, v in items:
                key = str(k)
                if key.startswith("("):
                    continue
                val = str(v)
                if len(val) > _LOCALS_VALUE_MAX:
                    val = val[:_LOCALS_VALUE_MAX] + "..."
                out[key] = val
                if len(out) >= _LOCALS_LIMIT:
                    break
            return out
    except Exception:
        pass
    if isinstance(loc, dict):
        for k, v in loc.items():
            out[str(k)] = str(v)[:_LOCALS_VALUE_MAX]
            if len(out) >= _LOCALS_LIMIT:
                break
    return out


class LuaRuntimeFactory:
    """为单槽构建 LuaRuntime: 对应原 LuaEngine._setup_lua* / _setup_stop_hook."""

    __slots__ = ("_eng",)

    def __init__(self, engine: "LuaEngine"):
        self._eng = engine

    def create_runtime(
        self,
        lua_print_func: Callable[..., None],
        stop_flag_name: str,
        activity_time_name: str,
        use_proxies: bool = False,
    ) -> LuaRuntime:
        lua = LuaRuntime(unpack_returned_tuples=True)
        g = lua.globals()
        g.print = lua_print_func

        if stop_flag_name.startswith("fg_"):
            mode = "fg"
        elif stop_flag_name.startswith("bg2_"):
            mode = "bg2"
        else:
            mode = "bg"

        self._setup_package_path(lua)

        if DisplayTiming:
            g.DisplayTiming = DisplayTiming

        def py_check_stop():
            if getattr(self._eng, stop_flag_name):
                self._eng.job_control.cancel_observed(mode)
                raise Exception("Script stopped by user")
        g.check_stop = py_check_stop
        from core.instrument_rpc import install as install_rpc
        install_rpc(lua, g, py_check_stop, bool(getattr(self._eng, 'native_execution', False)))

        self._setup_hal_bindings(g, mode, use_proxies, py_check_stop)

        if self._eng.dispatcher:
            self._setup_dsi_command_bindings(g, py_check_stop, activity_time_name)
            self._setup_power_command_bindings(g, py_check_stop, activity_time_name)
            self._setup_gui_bindings(lua, g, mode, py_check_stop, activity_time_name)
            self._setup_file_bindings(lua, g, py_check_stop, activity_time_name)

        self._setup_delay_bindings(lua, g, py_check_stop, activity_time_name)
        self._setup_slideshow_bindings(lua, g, mode, py_check_stop, activity_time_name)
        self._setup_peer_binding(g, mode, py_check_stop, activity_time_name)
        self._setup_pause_bindings(lua, g, mode, py_check_stop, activity_time_name)
        from core.studio_support import install_runtime
        install_runtime(self, g, mode, py_check_stop, activity_time_name)
        self._setup_sandbox(lua)

        return lua

    def run_editor_chunk(self, lua: LuaRuntime, code: str) -> None:
        """以 @editor 为 chunk 名加载用户代码，便于和 require 文件区分."""
        g = lua.globals()
        g._gcv5_user_code = code
        try:
            lua.execute(
                """
                local src = _gcv5_user_code
                local chunk, err
                if loadstring then
                    chunk, err = loadstring(src, "@editor")
                else
                    chunk, err = load(src, "@editor", "t")
                end
                if not chunk then error(err or "load failed") end
                chunk()
                """
            )
        finally:
            g._gcv5_user_code = None

    def install_stop_hook(
        self,
        lua: LuaRuntime,
        stop_flag_name: str,
        start_time_name: str,
        activity_time_name: str,
        ins_count_name: str,
    ) -> None:
        g = lua.globals()
        if stop_flag_name.startswith("fg_"):
            mode = "fg"
        elif stop_flag_name.startswith("bg2_"):
            mode = "bg2"
        else:
            mode = "bg"

        def hook(event, line):
            if self._eng.socketio:
                if not getattr(self._eng, 'native_execution', False):
                    self._eng.socketio.sleep(0)

            if getattr(self._eng, stop_flag_name):
                self._eng.job_control.cancel_observed(mode)
                raise Exception("Script stopped by user")

            now = time.time()
            last_active = getattr(self._eng, activity_time_name)
            inactivity_duration = now - last_active

            if inactivity_duration > config.LUA_MAX_EXECUTION_TIME:
                raise Exception(
                    f"Script timeout: no activity for {config.LUA_MAX_EXECUTION_TIME}s. "
                    "Use print() or hardware calls to keep it alive."
                )

        def debug_line_hook(line, src, depth):
            if getattr(self._eng, stop_flag_name):
                raise Exception("Script stopped by user")
            dbg = self._eng._debug_state.get(mode) or {}
            if not dbg.get("enabled"):
                return "ok"
            src = str(src or "")
            if src != EDITOR_CHUNK_SOURCE:
                return "ok"
            try:
                line = int(line)
            except (TypeError, ValueError):
                return "ok"
            try:
                depth = int(depth)
            except (TypeError, ValueError):
                depth = 0
            skip = dbg.get("skip_line")
            # 从同一行 resume 后 hook 可能再报该行一次，忽略直到行号变化
            if skip is not None:
                if line == skip:
                    return "ok"
                dbg["skip_line"] = None
            hit = False
            if dbg.get('pause_requested'):
                dbg['pause_requested'] = False
                hit = True
            elif dbg.get("step_over"):
                if depth <= int(dbg.get("step_depth") or 0):
                    hit = True
            elif dbg.get("break_first") and not dbg.get("started"):
                hit = True
            elif line in (dbg.get("breakpoints") or set()):
                hit = True
            if not hit:
                return "ok"
            dbg["started"] = True
            dbg["step_over"] = False
            dbg["skip_line"] = line
            return "pause"

        def debug_do_pause(src, line, loc, depth):
            locals_py = _lua_locals_to_dict(loc)
            try:
                line_i = int(line)
            except (TypeError, ValueError):
                line_i = 0
            try:
                depth_i = int(depth)
            except (TypeError, ValueError):
                depth_i = 0
            self._eng._pause_wait_continue(
                mode,
                f"L{line_i}",
                0.0,
                debug_meta={
                    "line": line_i,
                    "source": str(src or ""),
                    "locals": locals_py,
                    "depth": depth_i,
                },
            )

        g.stop_check_hook = hook
        debug_enabled = bool((self._eng._debug_state.get(mode) or {}).get("enabled"))
        if debug_enabled:
            g.debug_line_hook = debug_line_hook
            g.debug_do_pause = debug_do_pause
            lua.execute(
                """
            function hook_wrapper(event, line)
                if event == "line" then
                    local info = debug.getinfo(2, "S")
                    local src = info and info.source or ""
                    local depth = 0
                    while debug.getinfo(2 + depth, "n") do
                        depth = depth + 1
                    end
                    local action = debug_line_hook(line, src, depth)
                    if action == "pause" then
                        local loc = {}
                        local i = 1
                        while i <= 50 do
                            local name, val = debug.getlocal(2, i)
                            if not name then break end
                            if string.sub(name, 1, 1) ~= "(" then
                                local ok, s = pcall(tostring, val)
                                if ok then
                                    if #s > 200 then s = string.sub(s, 1, 200) .. "..." end
                                    loc[name] = s
                                else
                                    loc[name] = type(val)
                                end
                            end
                            i = i + 1
                        end
                        debug_do_pause(src, line, loc, depth)
                    end
                end
                local status, err = pcall(stop_check_hook, event, line)
                if not status then
                    error(err)
                end
            end
            """
            )
            lua.execute(f'debug.sethook(hook_wrapper, "l", {config.LUA_INSTRUCTION_STEP})')
        else:
            lua.execute(
                """
            function hook_wrapper(event, line)
                local status, err = pcall(stop_check_hook, event, line)
                if not status then
                    error(err)
                end
            end
            """
            )
            lua.execute(f'debug.sethook(hook_wrapper, "", {config.LUA_INSTRUCTION_STEP})')

    # ── package.path ─────────────────────────────────────────────────────

    def _setup_package_path(self, lua: LuaRuntime) -> None:
        scripts_dir_lua = self._eng.scripts_dir.replace("\\", "/")
        autorun_dir_lua = getattr(
            config, "AUTORUN_DIR", os.path.join(self._eng.scripts_dir, "autorun")
        ).replace("\\", "/")
        global_dir_lua = getattr(
            config,
            "LUA_GLOBAL_SCRIPTS_DIR",
            os.path.join(config.BASE_DIR, "lua_scripts_global"),
        ).replace("\\", "/")
        lua.execute(
            "package.path = "
            f'"{global_dir_lua}/?.lua;'
            f"{scripts_dir_lua}/?.lua;"
            f"{scripts_dir_lua}/init_code/?.lua;"
            f"{autorun_dir_lua}/?.lua;"
            f'{scripts_dir_lua}/?/init.lua;" '
            ".. package.path"
        )

    # ── HAL ────────────────────────────────────────────────────────────

    def _setup_hal_bindings(self, g, mode: str, use_proxies: bool, py_check_stop) -> None:
        def _wrap(obj, module_name):
            if not use_proxies:
                return obj
            return LockedHalProxy(
                obj,
                module_name=module_name,
                check_stop_func=py_check_stop,
                engine=self._eng,
                mode=mode,
            )

        dsi_obj = self._eng.hal_objs.get("dsi")
        if dsi_obj:
            g.dsi = _wrap(dsi_obj, "dsi")
            g.HalMipiDsiControl = (lambda: _wrap(dsi_obj, "dsi")) if getattr(self._eng, "native_execution", False) else dsi_obj.__class__

        power_obj = self._eng.hal_objs.get("power")
        if power_obj:
            g.power = _wrap(power_obj, "power")
            g.HalPowerControl = (lambda: _wrap(power_obj, "power")) if getattr(self._eng, "native_execution", False) else power_obj.__class__
            from hal.hal_gtb import GtbBoard
            g.gtb_board = _wrap(GtbBoard(power_obj), "power")

        drm_obj = self._eng.hal_objs.get("drm")
        if drm_obj:
            g.drm = _wrap(drm_obj, "drm")
            g.HalDrmControl = (lambda: _wrap(drm_obj, "drm")) if getattr(self._eng, "native_execution", False) else drm_obj.__class__

        meter_obj = self._eng.hal_objs.get("meter")
        if meter_obj:
            class MeterWithDiagnostics:
                def __init__(self, target):
                    self.target = target

                def __getattr__(self, name):
                    return getattr(self.target, name)

                def get_freq(self, ref_vol, te):
                    result = self.target.get_freq(ref_vol, te)
                    if len(result) >= 5 and result[4]:
                        g.print(result[4])
                    return result

            g.meter = MeterWithDiagnostics(_wrap(meter_obj, "meter"))
            g.HalMeterControl = (lambda: _wrap(meter_obj, "meter")) if getattr(self._eng, "native_execution", False) else meter_obj.__class__

    def _setup_power_command_bindings(self, g, py_check_stop, activity_time_name: str) -> None:
        def lua_power_read_version():
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.read_version",
                {},
            )
        g.power_read_version = lua_power_read_version
        def lua_power_set_en(num, en):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_en",
                {"num": num, "en": en},
            )
        g.power_set_en = lua_power_set_en
        def lua_power_set_voltage(num, value):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_voltage",
                {"num": num, "value": value},
            )
        g.power_set_voltage = lua_power_set_voltage
        def lua_power_set_current_limit(num, value):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_current_limit",
                {"num": num, "value": value},
            )
        g.power_set_current_limit = lua_power_set_current_limit
        def lua_power_set_power(num, en=None, voltage=None, current_limit=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_power",
                {"num": num, "en": en, "voltage": voltage, "current_limit": current_limit},
            )
        g.power_set_power = lua_power_set_power
        def lua_power_set_en_all(e1, e2, e3, e4, e5, e6, e7, e8):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            # Lua 侧接收 8 个独立参数，打包成 list 发给 dispatcher
            return self._eng.dispatcher.dispatch(
                "power.set_en_all",
                {"en_list": [e1, e2, e3, e4, e5, e6, e7, e8]},
            )
        g.power_set_en_all = lua_power_set_en_all
        def lua_power_set_all_voltage(v1, v2, v3, v4, v5, v6, v7, v8):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_all_voltage",
                {"v_list": [v1, v2, v3, v4, v5, v6, v7, v8]},
            )
        g.power_set_all_voltage = lua_power_set_all_voltage
        def lua_power_set_all_current_limit(c1, c2, c3, c4, c5, c6, c7, c8):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_all_current_limit",
                {"c_list": [c1, c2, c3, c4, c5, c6, c7, c8]},
            )
        g.power_set_all_current_limit = lua_power_set_all_current_limit
        def lua_power_get_en(num):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.get_en",
                {"num": num},
            )
        g.power_get_en = lua_power_get_en
        def lua_power_get_voltage(num):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.get_voltage",
                {"num": num},
            )
        g.power_get_voltage = lua_power_get_voltage
        def lua_power_get_current(num):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.get_current",
                {"num": num},
            )
        g.power_get_current = lua_power_get_current
        def lua_power_get_current_limit(num):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.get_current_limit",
                {"num": num},
            )
        g.power_get_current_limit = lua_power_get_current_limit
        def lua_power_select_lim_gear(idx, gear):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.select_lim_gear",
                {"idx": idx, "gear": gear},
            )
        g.power_select_lim_gear = lua_power_select_lim_gear
        def lua_power_set_levelshift_voltage(value):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.set_levelshift_voltage",
                {"value": value},
            )
        g.power_set_levelshift_voltage = lua_power_set_levelshift_voltage
        def lua_power_read_ad_data(idx, data_type, gear):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.read_ad_data",
                {"idx": idx, "data_type": data_type, "gear": gear},
            )
        g.power_read_ad_data = lua_power_read_ad_data
        def lua_power_read_da_data(idx):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "power.read_da_data",
                {"idx": idx},
            )
        g.power_read_da_data = lua_power_read_da_data
        def lua_power_write_cali_data(*args):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())

            if len(args) != 80:
                raise ValueError("power_write_cali_data requires 80 arguments")

            return self._eng.dispatcher.dispatch(
                "power.write_cali_data",
                {"values": list(args)},
            )
        g.power_write_cali_data = lua_power_write_cali_data
        def lua_power_enable_lim(en):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            if en is None:
                raise ValueError("power_enable_lim requires 1 argument: en (0 or 1)")
            return self._eng.dispatcher.dispatch(
                "power.enable_lim",
                {"en": en},
            )
        g.power_enable_lim = lua_power_enable_lim

    # ── GUI ────────────────────────────────────────────────────────────

    def _setup_dsi_command_bindings(self, g, py_check_stop, activity_time_name: str) -> None:
        def lua_dsi_set_x11_framebuffer_size(width, height):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "dsi.set_x11_framebuffer_size",
                {"width": int(width), "height": int(height)},
            )

        g.dsi_set_x11_framebuffer_size = lua_dsi_set_x11_framebuffer_size

        def lua_ssd_send(ssd_type, *payload):
            """SSD_SEND(ssd_type, b0, b1, ...) — 按 core/ssd_send.py 规则映射到
            dsi.write_command; 映射规则与 tools/ssd_send_to_dsi.py 一致."""
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            ssd = parse_int(ssd_type)
            data = [parse_int(b) for b in payload]
            dtype, warn = resolve_mipi_dtype(ssd, len(data))
            if warn:
                logger.warning("[SSD_SEND] %s", warn)
            return self._eng.dispatcher.dispatch(
                "dsi.write_command",
                {"data_type": dtype, "payload": data},
            )

        g.SSD_SEND = lua_ssd_send

    def _setup_gui_bindings(
        self, lua: LuaRuntime, g, mode: str, py_check_stop, activity_time_name: str,
    ) -> None:
        gui_table = lua.table()

        def lua_gui_pattern(options):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            def convert(value):
                if hasattr(value, 'items'):
                    items = list(value.items())
                    if items and set(k for k, _ in items) == set(range(1, len(items) + 1)):
                        return [convert(value[i]) for i in range(1, len(items) + 1)]
                    return {k: convert(v) for k, v in items}
                return value
            params = convert(options)
            if not isinstance(params, dict):
                raise ValueError('pattern参数必须为表')
            params['save'] = False
            params['show'] = True
            return self._eng.dispatcher.dispatch('image.generate_pattern', params)
        gui_table.pattern = lua_gui_pattern

        def lua_gui_set_image(path, display_mode=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {"image_path": path}
            if display_mode:
                params["display_mode"] = display_mode
            return self._eng.dispatcher.dispatch("gui.set_image", params)
        gui_table.set_image = lua_gui_set_image

        def lua_gui_set_image_framebuffer(path, display_mode=None, fb_path=None, pixel_format=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {"image_path": path}
            if display_mode:
                params["display_mode"] = display_mode
            if fb_path:
                params["fb_path"] = fb_path
            if pixel_format:
                params["pixel_format"] = pixel_format
            return self._eng.dispatcher.dispatch("gui.set_image_framebuffer", params)
        gui_table.set_image_framebuffer = lua_gui_set_image_framebuffer

        def lua_gui_display_bin(path, width=None, height=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {"image_path": path}
            if width is not None:
                params["width"] = int(width)
            if height is not None:
                params["height"] = int(height)
            return self._eng.dispatcher.dispatch("gui.display_bin", params)
        gui_table.display_bin = lua_gui_display_bin

        def lua_gui_display_dsc(path, width=None, height=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {"image_path": path}
            if width is not None:
                params["width"] = int(width)
            if height is not None:
                params["height"] = int(height)
            return self._eng.dispatcher.dispatch("gui.display_dsc", params)
        gui_table.display_dsc = lua_gui_display_dsc


        def lua_gui_set_color(r, g, b):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {"r": int(r), "g": int(g), "b": int(b)}
            return self._eng.dispatcher.dispatch("gui.set_color", params)
        gui_table.set_color = lua_gui_set_color

        def lua_gui_list_images(folder=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            try:
                params = {}
                if folder is not None:
                    params["dir"] = str(folder)
                res = self._eng.dispatcher.dispatch("image.list", params)
                items = (res or {}).get("images", []) if isinstance(res, dict) else []
                names = [
                    it.get("path") or it.get("name")
                    for it in items if isinstance(it, dict) and (it.get("path") or it.get("name"))
                ]
            except Exception:
                names = []
            return lua.table_from(names)
        gui_table.list_images = lua_gui_list_images

        # ── 纯 framebuffer 轮播 (不依赖 image_show / Qt) ──

        def lua_gui_start_loop(interval_ms=None, folder=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {}
            if interval_ms is not None:
                params["interval_ms"] = int(interval_ms)
            if folder is not None:
                params["dir"] = str(folder)
            return self._eng.dispatcher.dispatch("gui.start_loop", params)
        gui_table.start_loop = lua_gui_start_loop

        def lua_gui_stop_loop():
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch("gui.stop_loop", {})
        gui_table.stop_loop = lua_gui_stop_loop

        def lua_gui_loop_status():
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch("gui.loop_status", {})
        gui_table.loop_status = lua_gui_loop_status

        def lua_gui_set_bin_size(width, height):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.dispatcher.dispatch(
                "gui.set_bin_size", {"width": int(width), "height": int(height)},
            )
        gui_table.set_bin_size = lua_gui_set_bin_size

        def lua_gui_next_image(folder=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {}
            if folder is not None:
                params["dir"] = str(folder)
            return self._eng.dispatcher.dispatch("gui.next_image", params)
        gui_table.next_image = lua_gui_next_image

        def lua_gui_last_image(folder=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            params = {}
            if folder is not None:
                params["dir"] = str(folder)
            return self._eng.dispatcher.dispatch("gui.last_image", params)
        gui_table.last_image = lua_gui_last_image

        g.gui = gui_table

    # ── file.* ─────────────────────────────────────────────────────────

    def _setup_file_bindings(
        self, lua: LuaRuntime, g, py_check_stop, activity_time_name: str,
    ) -> None:
        file_table = lua.table()

        def lua_file_save(filename, content, encoding="text"):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            res = self._eng.dispatcher.dispatch("file.save", {
                "filename": filename,
                "content": content,
                "encoding": encoding,
            })
            return res.get("success", False)

        def lua_file_get(filename, encoding="text"):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            res = self._eng.dispatcher.dispatch("file.get", {
                "filename": filename,
                "encoding": encoding,
            })
            return res.get("content")

        def lua_file_append(filename, content, encoding="text"):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            res = self._eng.dispatcher.dispatch("file.append", {
                "filename": filename,
                "content": content,
                "encoding": encoding,
            })
            return res.get("success", False)

        file_table["save"] = lua_file_save
        file_table["get"] = lua_file_get
        file_table["append"] = lua_file_append
        g["file"] = file_table

    # ── delay ────────────────────────────────────────────────────────

    def _setup_delay_bindings(
        self, lua: LuaRuntime, g, py_check_stop, activity_time_name: str,
    ) -> None:
        if getattr(self._eng, 'native_execution', False):
            from core.native_wait import delay_ms
            slot = activity_time_name.split('_', 1)[0]
            def native_delay(ms):
                delay_ms(ms, py_check_stop, self._eng._timing_profiles[slot],
                         lambda: setattr(self._eng, activity_time_name, time.time()))
            g.delay = native_delay
            g.delay_blocking = native_delay
            return
        coop_step = max(1.0, float(getattr(config, "LUA_COOPERATIVE_DELAY_STEP_MS", 50.0)))

        def py_delay_chunk(ms_wall_clock):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            t = float(ms_wall_clock) / MS_TO_SEC
            if t <= 0:
                return
            while t > 0:
                chunk = min(t, SLEEP_STEP)
                time.sleep(chunk)
                py_check_stop()
                setattr(self._eng, activity_time_name, time.time())
                t -= chunk

        def py_delay_blocking(ms):
            py_delay_chunk(ms)

        def py_get_time_ms():
            return time.monotonic() * 1000.0

        g._py_delay_chunk = py_delay_chunk
        g._py_get_time_ms = py_get_time_ms
        lua.execute(
            "do\n"
            "  local _f   = _py_delay_chunk\n"
            "  local _now  = _py_get_time_ms\n"
            f"  local _step = {coop_step:.1f}\n"
            "  function delay(ms)\n"
            "    ms = tonumber(ms) or 0\n"
            "    if ms <= 0 then return end\n"
            "    local deadline = _now() + ms\n"
            "    while true do\n"
            "      local remaining = deadline - _now()\n"
            "      if remaining <= 0 then break end\n"
            "      _f(math.min(_step, remaining))\n"
            "      pcall(coroutine.yield, true)\n"
            "    end\n"
            "  end\n"
            "end\n"
        )
        g._py_delay_chunk = None
        g._py_get_time_ms = None

        g.delay_blocking = py_delay_blocking

    # ── slideshow / delay_interruptible ───────────────────────────────

    def _setup_slideshow_bindings(
        self, lua: LuaRuntime, g, mode: str, py_check_stop, activity_time_name: str,
    ) -> None:
        coop_step = max(1.0, float(getattr(config, "LUA_COOPERATIVE_DELAY_STEP_MS", 50.0)))

        def lua_clear_slideshow_break():
            py_check_stop()
            self._eng._slideshow_break[mode] = False

        def lua_slideshow_session_begin():
            py_check_stop()
            self._eng._gui_slideshow_active[mode] = True

        def lua_slideshow_session_end():
            self._eng._gui_slideshow_active[mode] = False

        def lua_slideshow_break_requested():
            return bool(self._eng._slideshow_break.get(mode))

        def py_delay_interruptible_chunk(ms_wall_clock):
            if getattr(self._eng, 'native_execution', False):
                from core.native_wait import delay_ms
                class SlideshowInterrupted(Exception):
                    pass
                def check():
                    py_check_stop()
                    if self._eng._slideshow_break.get(mode):
                        raise SlideshowInterrupted()
                try:
                    delay_ms(ms_wall_clock, check, self._eng._timing_profiles[mode],
                             lambda: setattr(self._eng, activity_time_name, time.time()))
                    return True
                except SlideshowInterrupted:
                    return False
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            t = float(ms_wall_clock) / MS_TO_SEC
            if t <= 0:
                return True
            while t > 0:
                if self._eng._slideshow_break.get(mode):
                    return False
                chunk = min(t, SLEEP_STEP)
                time.sleep(chunk)
                py_check_stop()
                setattr(self._eng, activity_time_name, time.time())
                t -= chunk
            return True

        def py_get_time_ms():
            return time.monotonic() * 1000.0

        g._py_delay_ic = py_delay_interruptible_chunk
        g._py_get_time_ms2 = py_get_time_ms
        lua.execute(
            "do\n"
            "  local _f   = _py_delay_ic\n"
            "  local _now  = _py_get_time_ms2\n"
            f"  local _step = {coop_step:.1f}\n"
            "  function delay_interruptible(ms)\n"
            "    ms = tonumber(ms) or 0\n"
            "    if ms <= 0 then return true end\n"
            "    local deadline = _now() + ms\n"
            "    while true do\n"
            "      local remaining = deadline - _now()\n"
            "      if remaining <= 0 then break end\n"
            "      if not _f(math.min(_step, remaining)) then return false end\n"
            "      pcall(coroutine.yield, true)\n"
            "    end\n"
            "    return true\n"
            "  end\n"
            "end\n"
        )
        g._py_delay_ic = None
        g._py_get_time_ms2 = None

        g.clear_slideshow_break = lua_clear_slideshow_break
        g.slideshow_session_begin = lua_slideshow_session_begin
        g.slideshow_session_end = lua_slideshow_session_end
        g.slideshow_break_requested = lua_slideshow_break_requested

    # ── stop_peer ──────────────────────────────────────────────────────

    def _setup_peer_binding(self, g, mode: str, py_check_stop, activity_time_name: str) -> None:
        def lua_stop_peer():
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng.stop_peer_for(mode)

        g.stop_peer = lua_stop_peer

    # ── pause.* ───────────────────────────────────────────────────────

    def _setup_pause_bindings(
        self, lua: LuaRuntime, g, mode: str, py_check_stop, activity_time_name: str,
    ) -> None:
        pause_t = lua.table()

        def lua_pause_wait_continue(label=None, timeout_ms=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            ms = 0.0 if timeout_ms is None else float(timeout_ms)
            return self._eng._pause_wait_continue(mode, label, ms)

        def lua_pause_wait_gpio(chip, line, edge=None, timeout_ms=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            ed = "rising" if edge is None else str(edge)
            ms = 0.0 if timeout_ms is None else float(timeout_ms)
            return self._eng._pause_wait_gpio(mode, chip, line, ed, ms)

        def lua_breakpoint(label=None):
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            return self._eng._pause_wait_continue(mode, label, 0.0)

        def lua_continue(target=None):
            """唤醒停在 breakpoint()/pause.wait_continue() 的脚本槽.

            不传 target 时唤醒除当前槽外所有停在断点的槽; 否则唤醒指定槽
            ("fg"/"bg"/"bg2"). 仅对 reason==continue 的暂停点有效.
            """
            py_check_stop()
            setattr(self._eng, activity_time_name, time.time())
            if target is not None:
                return self._eng.resume_from_pause(str(target))
            results = {}
            for s in self._eng.LUA_SLOTS:
                if s == mode:
                    continue
                results[s] = self._eng.resume_from_pause(s).get("success", False)
            return lua.table_from(results)

        pause_t.wait_continue = lua_pause_wait_continue
        pause_t.wait_gpio = lua_pause_wait_gpio
        pause_t.breakpoint = lua_breakpoint
        pause_t["continue"] = lua_continue
        g.pause = pause_t
        g.breakpoint = lua_breakpoint
        g["continue"] = lua_continue

    # ── sandbox ────────────────────────────────────────────────────────

    def _setup_sandbox(self, lua: LuaRuntime) -> None:
        lua.execute(
            "os.execute = nil; os.exit = nil; os.remove = nil; "
            "os.rename = nil; os.setlocale = nil; os.tmpname = nil"
        )
        lua.execute(
            "io = nil; package.loadlib = nil; "
            "package.searchers[3] = nil; package.searchers[4] = nil"
        )
