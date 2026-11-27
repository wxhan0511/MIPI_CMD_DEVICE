"""电源通道相关命令: set_en/set_voltage/set_current_limit/get_*/read/read_all/set."""
from __future__ import annotations
from typing import Any, Dict
from config import config
from core.dispatchers._base import CommandError, ROLES_USER
from core.registry import command
from core.schemas import (
    PowerReadNameSchema,
    PowerReadSchema,
    PowerSetCurrentLimitSchema,
    PowerSetEnSchema,
    PowerSetSchema,
    PowerSetVoltageSchema,
)
from hal.hal_power import StatusCode
def _require_power(hal):
    power = hal.get("power")
    if not power:
        raise CommandError("Power HAL unavailable", status=500)
    return power
class PowerCommandsMixin:
    """电源通道控制命令 (硬件串行化见 HalBase._hw_lock)."""
    @command('power.set_backlight_pwm', roles=ROLES_USER, lock=None,
             description='两路背光PWM频率及引脚高电平占空比')
    def _power_set_backlight_pwm(self, params, context):
        try:
            return _require_power(self.hal).set_backlight_pwm(
                params.get('channel'), params.get('frequency_hz'), params.get('duty_percent'))
        except (ValueError, TypeError, OverflowError) as exc:
            raise CommandError(str(exc), status=400) from exc

    @command('power.get_mcu_id', roles=ROLES_USER, lock=None,
             description='读取MCU 96位唯一ID及芯片型号/修订寄存器')
    def _power_get_mcu_id(self, params, context):
        return _require_power(self.hal).get_mcu_id()

    @command('power.write_cali_channel', roles=ROLES_USER, lock=None,
             description='单路校准写入，其余通道保持')
    def _power_write_cali_channel(self, params, context):
        try:
            status = _require_power(self.hal).write_cali_channel(params.get('group'), params.get('channel'), params.get('values'))
        except (ValueError, TypeError, OverflowError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status)}

    @command('power.zero_current', roles=ROLES_USER, lock=None,
             description='八路当前挡位临时校零，重启恢复')
    def _power_zero_current(self, params, context):
        status = _require_power(self.hal).zero_current()
        return {'success': status == StatusCode.OK, 'status': int(status)}


    @command("power.write_cali_group", roles=ROLES_USER, lock=None,
             description="Write voltage/ma/ua calibration independently")
    def _power_write_cali_group(self, params, context):
        group = params.get('group')
        values = params.get('values')
        if group not in ('voltage', 'ma', 'ua', 'ma2', 'ma3') or not isinstance(values, list):
            raise CommandError('group and coefficient values required', status=400)
        try:
            status = _require_power(self.hal).write_cali_group(group, values)
        except (ValueError, TypeError, OverflowError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status), 'group': group}

    @command("power.set_en_sequence", roles=ROLES_USER, lock=None,
             description="MCU-timed 8-rail EN sequence, minimum interval 50 us")
    def _power_set_en_sequence(self, params, context):
        power = _require_power(self.hal)
        try:
            with power._hw_lock:
                status = power.set_en_sequence(params.get("events"))
                report = power.last_en_sequence
        except (ValueError, TypeError) as exc:
            raise CommandError(str(exc), status=400)
        return {"success": status == StatusCode.OK, "status": int(status),
                "sequence": report}

    @command("power.backlight_on", roles=ROLES_USER, lock=None,
             description="背光开关：status=1打开，0关闭，采用原默认刻度")
    def _power_backlight_on(self, params, context):
        try:
            status = _require_power(self.hal).backlight_on(params.get('channel'), params.get('status'))
        except (TypeError, ValueError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status)}


    @command("power.set_disable_sequence", roles=ROLES_USER, lock=None,
             description="MCU关断时序：绝对微秒时刻，1开启/0关闭")
    def _power_set_disable_sequence(self, params, context):
        power = _require_power(self.hal)
        try:
            with power._hw_lock:
                status = power.set_disable_sequence(params.get('events'))
                report = power.last_en_sequence
        except (ValueError, TypeError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status), 'sequence': report}

    @command("power.select_all_lim_gear", roles=ROLES_USER, lock=None,
             description="设置八路限流挡位")
    def _power_select_all_lim_gear(self, params, context):
        try:
            status = _require_power(self.hal).select_all_lim_gear(*params['values'])
        except (KeyError, TypeError, ValueError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status)}

    @command("power.enable_all_lim", roles=ROLES_USER, lock=None,
             description="设置八路限流开关；当前板卡仅支持全部相同")
    def _power_enable_all_lim(self, params, context):
        try:
            status = _require_power(self.hal).enable_all_lim(*params['values'])
        except (KeyError, TypeError, ValueError) as exc:
            raise CommandError(str(exc), status=400) from exc
        return {'success': status == StatusCode.OK, 'status': int(status)}

    @command("power.set_en", schema=PowerSetEnSchema, roles=ROLES_USER, lock=None,
                description="设置指定通道的电源开关（硬件串行化见 HalBase._hw_lock）")
    def _power_set_en(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """设置指定通道的电源开关."""
        power = _require_power(self.hal)
        name = params.get("name")
        en = params.get("enabled")
        if name is None or en is None:
            raise CommandError("name and enabled required", status=400)
        status = power.set_en(name, en)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.set_voltage", schema=PowerSetVoltageSchema, roles=ROLES_USER, lock=None,
                description="设置指定通道的输出电压 (mV)（硬件串行化见 HalBase._hw_lock）")
    def _power_set_voltage(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """设置指定通道的输出电压."""
        power = _require_power(self.hal)
        name = params.get("name")
        voltage = params.get("voltage")
        if name is None or voltage is None:
            raise CommandError("name and voltage required", status=400)
        status = power.set_voltage(name, voltage)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.set_current_limit", schema=PowerSetCurrentLimitSchema, roles=ROLES_USER, lock=None,
                description="设置指定通道的限流值 (mA)（硬件串行化见 HalBase._hw_lock）")
    def _power_set_current_limit(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """设置指定通道的限流值 (mA)."""
        power = _require_power(self.hal)
        name = params.get("name")
        limit = params.get("limit")
        if name is None or limit is None:
            raise CommandError("name and limit required", status=400)
        status = power.set_current_limit(name, limit)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.get_en", schema=PowerReadNameSchema, roles=ROLES_USER, lock=None,
                description="获取指定通道的开关状态（硬件串行化见 HalBase._hw_lock）")
    def _power_get_en(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """获取指定通道的开关状态."""
        power = _require_power(self.hal)
        name = params.get("name")
        if name is None:
            raise CommandError("name required", status=400)
        status, value = power.get_en(name)
        return {"value": value, "status": int(status)}
    @command("power.get_voltage", schema=PowerReadNameSchema, roles=ROLES_USER, lock=None,
                description="读取指定通道的当前电压（硬件串行化见 HalBase._hw_lock）")
    def _power_get_voltage(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """读取指定通道的当前电压."""
        power = _require_power(self.hal)
        name = params.get("name")
        if name is None:
            raise CommandError("name required", status=400)
        status, value = power.get_voltage(name)
        return {"value": value, "status": int(status)}
    @command("power.get_current", schema=PowerReadNameSchema, roles=ROLES_USER, lock=None,
                description="读取指定通道的当前电流（硬件串行化见 HalBase._hw_lock）")
    def _power_get_current(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """读取指定通道的当前电流."""
        power = _require_power(self.hal)
        name = params.get("name")
        if name is None:
            raise CommandError("name required", status=400)
        status, value = power.get_current(name)
        return {"value": value, "status": int(status)}
    @command("power.get_current_limit", schema=PowerReadNameSchema, roles=ROLES_USER, lock=None,
                description="读取指定通道的限流设定值（硬件串行化见 HalBase._hw_lock）")
    def _power_get_current_limit(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """读取指定通道的限流设定值."""
        power = _require_power(self.hal)
        name = params.get("name")
        if name is None:
            raise CommandError("name required", status=400)
        status, value = power.get_current_limit(name)
        return {"value": value, "status": int(status)}
    @command("power.read", schema=PowerReadSchema, roles=ROLES_USER, lock=None,
                description="通用电源读取接口（兼容）；不设文件锁以免长事务阻塞轮询")
    def _power_read(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """通用电源读取接口 (兼容性接口)."""
        power = _require_power(self.hal)
        name = params.get("name")
        metric = params.get("metric")
        if metric == "voltage":
            status, value = power.get_voltage(name)
        elif metric == "current":
            status, value = power.get_current(name)
        else:
            raise CommandError("Invalid metric", status=400)
        return {"name": name, "metric": metric, "value": value, "status": int(status)}
    @command("power.read_all", roles=ROLES_USER, lock=None,
                description="一键读取所有通道的电源状态（多通道间可穿插其他读；SPI 由 _hw_lock 串行）")
    def _power_read_all(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """一键读取所有通道的电源状态."""
        power = _require_power(self.hal)
        names = config.POWER_NAMES
        data = {}
        for name in names:
            try:
                _, voltage = power.get_voltage(name)
            except Exception:
                voltage = None
            try:
                _, current = power.get_current(name)
            except Exception:
                current = None
            try:
                _, enabled = power.get_en(name)
            except Exception:
                enabled = None
            try:
                _, limit = power.get_current_limit(name)
            except Exception:
                limit = None
            data[name] = {
                "voltage": voltage,
                "current": current,
                "enabled": enabled,
                "limit": limit,
            }
        return {"data": data}
    @command("power.set", schema=PowerSetSchema, roles=ROLES_USER, lock=None,
                description="通用电源设置接口（兼容）（硬件串行化见 HalBase._hw_lock）")
    def _power_set(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        """通用电源设置接口 (兼容性接口)."""
        power = _require_power(self.hal)
        name = params.get("name")
        if not name:
            raise CommandError("Power name required", status=400)
        en = params.get("enabled")
        voltage = params.get("voltage")
        limit = params.get("limit")
        try:
            status = power.set_power(name, en=en, voltage=voltage, current_limit=limit)
            return {"success": status == StatusCode.OK, "name": name, "status": int(status)}
        except Exception as e:
            raise CommandError(str(e), status=500)
    @command("power.read_version", roles=ROLES_USER, lock=None,
                description="获取电源板软件版本号")
    def _power_read_version(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        version = power.read_version()
        return {"success": True, "version": version}
    @command("power.set_en_all", roles=ROLES_USER, lock=None,
                description="一次性配置所有8路电源使能")
    def _power_set_en_all(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        en_list = params.get("en_list")
        if not en_list or not isinstance(en_list, list) or len(en_list) != 8:
            raise CommandError("en_list must be a list of 8 values", status=400)
        status = power.set_en_all(*en_list)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.set_all_voltage", roles=ROLES_USER, lock=None,
                description="一次性配置所有8路电压")
    def _power_set_all_voltage(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        v_list = params.get("v_list")
        if not v_list or not isinstance(v_list, list) or len(v_list) != 8:
            raise CommandError("v_list must be a list of 8 values", status=400)
        status = power.set_all_voltage(*v_list)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.set_all_current_limit", roles=ROLES_USER, lock=None,
                description="一次性配置所有8路限流")
    def _power_set_all_current_limit(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        c_list = params.get("c_list")
        if not c_list or not isinstance(c_list, list) or len(c_list) != 8:
            raise CommandError("c_list must be a list of 8 values", status=400)
        status = power.set_all_current_limit(*c_list)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.select_lim_gear", roles=ROLES_USER, lock=None,
                description="选择电源限流档位")
    def _power_select_lim_gear(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        idx = params.get("idx")
        gear = params.get("gear")
        status = power.select_lim_gear(idx, gear)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.set_levelshift_voltage", roles=ROLES_USER, lock=None,
                description="设置电平转换电压")
    def _power_set_levelshift_voltage(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        value = params.get("value")
        status = power.set_levelshift_voltage(value)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.read_ad_data", roles=ROLES_USER, lock=None,
                description="读取AD原始值")
    def _power_read_ad_data(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        idx = params.get("idx")
        data_type = params.get("data_type")
        gear = params.get("gear")
        status, val = power.read_ad_data(idx, data_type, gear)
        return {"success": status == StatusCode.OK, "status": int(status), "value": val}
    @command("power.read_da_data", roles=ROLES_USER, lock=None,
                description="读取DA原始值")
    def _power_read_da_data(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        idx = params.get("idx")
        status, val = power.read_da_data(idx)
        return {"success": status == StatusCode.OK, "status": int(status), "value": val}
    @command("power.write_cali_data", roles=ROLES_USER, lock=None,
                description="写入校准数据（共80个参数，分8次发送）（硬件串行化见 HalBase._hw_lock）")
    def _power_write_cali_data(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        values = params.get("values")
        if not values or not isinstance(values, list) or len(values) != 80:
            raise CommandError("values must be a list of 80 values", status=400)
        status = power.write_cali_data(*values)
        return {"success": status == StatusCode.OK, "status": int(status)}
    @command("power.enable_lim", roles=ROLES_USER, lock=None,
                description="开启/关闭所有电源的限流功能")
    def _power_enable_lim(self, params: Dict[str, Any], context: Dict[str, Any]) -> Any:
        power = _require_power(self.hal)
        en = params.get("en")
        if en is None:
            raise CommandError("Parameter 'en' is required", status=400)
        status = power.enable_lim(en)
        return {"success": status == StatusCode.OK, "status": int(status)}
