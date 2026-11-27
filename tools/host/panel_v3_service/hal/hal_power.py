import struct
from hal.hal_base import HalBase, StatusCode
import time
import math
# 电源控制器 SPI 通信协议头定义 (根据协议表)
PROTOCOL_HEADERS = {
    "GET_ID":           [0xA0, 0x10],  # 获取 ID
    "GET_VERSION":      [0xA0, 0x11],  # 获取软件版本号
    "SET_VOLTAGE":      [0xA0, 0x12],  # 电压配置
    "SET_CURRENT_LIM":  [0xA0, 0x13],  # 限流配置
    "SET_ALL_POWER_EN": [0xA0, 0x14],  # 所有电源使能
    "SET_POWER_EN":     [0xA0, 0x15],  # 单路电源使能
    "GET_VOLTAGE":      [0xA0, 0x16],  # 单路电源电压获取 tx: [idx], rx: [status, float32_voltage]
    "GET_CURRENT":      [0xA0, 0x17],  # 单路电源电流获取 tx: [idx], rx: [status, float32_current]
    "SET_ALL_POWER_VOLTAGE": [0xA0, 0x18],  # 所有电源电压配置
    "SET_ALL_POWER_CURRENT_LIM": [0xA0, 0x33],  # 0x19为电阻测量，批量限流使用独立指令
    "SELECT_LIM_GEAR": [0xA0, 0x20],  # 电源限流档位选择
    "READ_DA_DATA": [0xA0, 0x22],#读取DA值
    "READ_AD_DATA": [0xA0, 0x23],#读取AD值
    "WRITE_CALI_DATA": [0xA0, 0x24],#将校准值写入电源板
    "ENABLE_LIM":[0xA0,0x25],# 电源限流使能
    "SET_POWER_EN_SEQUENCE": [0xA0, 0x2B],  # 电源 EN 时序控制
}
class HalPowerControl(HalBase):
    _instance = None
    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(HalPowerControl, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    def __init__(self):
        if getattr(self, "_initialized", False):
            return
        super().__init__(spi_dev="/dev/spidev0.0", cs_port="7", cs_line=4)
        self.get_vol_name = ["VCC","IOVCC","VSP","VSN","AVDD","VDD","ELVDD","ELVSS","V_ADJ_P","AD_R&D","AD_24PIN","AD_V_BLAS_I","BLAS_V","AD_V_BL","V_ADJ_N"]
        self.get_cur_name = ["VCC","IOVCC","VSP","VSN","AVDD","VDD","ELVDD","ELVSS","AD_I_BLAS_I","AD_I_BLAS_V","AD_I_BL","AD_V_BLAS_I"]
        self.set_vol_name=["VCC","IOVCC","VSP","VSN","AVDD","VDD","ELVDD","ELVSS","VCC_LIMREF","IOVCC_LIMREF","VSP_LIMREF","VSN_LIMREF","AVDD_LIMREF","VDD_LIMREF","ELVDD_LIMREF","ELVSS_LIMREF","V_LEVEL_SHIFT","REF_FREQ","V_ADJ_P","V_ADJ_N"]
        self.set_vol_en_name = ["VCC","IOVCC","VSP","VSN","AVDD","VDD","ELVDD","ELVSS"]
        self.version ="0.0.0.1"  #debug only
        self._name_maps = {
            "set_vol_name": {n.upper(): i for i, n in enumerate(self.set_vol_name)},
            "get_vol_name": {n.upper(): i for i, n in enumerate(self.get_vol_name)},
            "get_cur_name": {n.upper(): i for i, n in enumerate(self.get_cur_name)},
            "set_vol_en_name": {n.upper(): i for i, n in enumerate(self.set_vol_en_name)},
        }
        self._debug = True
        self._channel_count = len(self.set_vol_en_name)
        self.power_en = [0] * len(self.set_vol_en_name)
        self.power_voltage = [0.0] * len(self.get_vol_name)
        self.power_current = [0.0] * len(self.get_cur_name)
        self.power_current_limit = [0.0] * len(self.set_vol_en_name)
        self._initialized = True
    def _coerce_int(self, v):
        try:
            return int(v)
        except Exception:
            self._log(f"_coerce_int failed for value: {v}")
            return 0
    def _resolve_index(self, num, name="set_vol_name"):
        if name not in self._name_maps:
            raise ValueError(f"Unknown name type: {name}")
        name_map = self._name_maps[name]
        size = len(name_map)
        self._log(f"_resolve_index num={num} name={name} size={size}")
        if isinstance(num, int):
            idx = num
        elif isinstance(num, str):
            s = num.strip()
            if s.isdigit():
                idx = int(s)
            else:
                key = s.upper()
                if key in name_map:
                    idx = name_map[key]
                else:
                    raise ValueError(f"Unknown power name: {num}")
        else:
            raise TypeError("num must be int or str")
        if idx < 0 or idx >= size:
            raise IndexError("index out of range")
        return idx
    def _coerce_bool01(self, v):
        try:
            return 1 if bool(int(v)) else 0
        except Exception:
            return 1 if bool(v) else 0
    def read_version(self):
        self._log(f"read_version {self.version}")
        return self.version
    def set_en(self,num,en):
        import time
        a = time.time()
        self._log(f"set_power_en {num} {en}")
        idx = self._resolve_index(num, name="set_vol_en_name")
        v = self._coerce_bool01(en)
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_POWER_EN"], [idx, v], read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            self.power_en[idx] = v
        else:
            self._log(f"set_en failed, status={status}")
        return status
    def set_voltage(self, num, value):
        self._log(f"set_voltage {num} {value}")

        # 判断是否为索引形式（整数或纯数字字符串）
        is_index = isinstance(num, int) or (isinstance(num, str) and num.strip().isdigit())

        idx = self._resolve_index(num, "set_vol_name")

        # 如果传入的是索引，且数字大于 7，直接屏蔽并返回失败
        if is_index and idx > 7:
            self._log(f"set_voltage skipped: index {idx} > 7 is not allowed")
            return StatusCode.FAIL

        v = float(value)
        if idx in (3, 7, 19) and v > 0:
            v = -v
        payload = [idx] + list(struct.pack("<f", v))
        status, resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_VOLTAGE"], payload, read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            if idx < 8:
                self.power_voltage[idx] = v
        else:
            self._log(f"set_voltage failed, status={status}")
        return status
    def set_current_limit(self,num,value):
        try:
            rail = self._resolve_index(num, "set_vol_en_name")
        except (ValueError, TypeError, IndexError):
            return StatusCode.FAIL
        idx = rail + 8
        import math
        v = float(value)
        if not math.isfinite(v) or v < 0:
            raise ValueError("current limit must be finite and non-negative")
        payload = [idx] + list(struct.pack("<f", v))
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_CURRENT_LIM"], payload, read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            self.power_current_limit[idx-8] = v
        else:
            self._log(f"set_current_limit failed, status={status}")
        return status
    def set_en_all(self, *en_list):
        if(len(en_list) != 8):
            self._log(f"set_en_all expected 8 values, got {len(en_list)}")
            return StatusCode.FAIL
        vals = [self._coerce_bool01(en) for en in en_list[:8]]
        status, resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_ALL_POWER_EN"], vals)
        if status == StatusCode.OK:
            self.power_en[:len(vals)] = vals
        else:
            self._log(f"set_en_all failed, status={status}")
        return status
    def set_en_sequence(self, events):
        """Execute 1..8 full-state EN events, >=50 us apart, on the MCU."""
        return self._set_power_sequence(events, [0xA0, 0x2B])

    def set_disable_sequence(self, events):
        """关断时序：绝对微秒时刻，1开启/0关闭，与EN完全相同。"""
        return self._set_power_sequence(events, [0xA0, 0x32])

    def _set_power_sequence(self, events, header):
        payload, count = self._encode_en_sequence(events)
        with self._hw_lock:
            self.last_en_sequence = None
            try:
                status, response = self._spi_exchange64(header, payload)
            except Exception:
                self.power_en[:] = [None] * 8
                raise
            if (len(response) < 11 or list(response[:2]) != header or
                    response[3] > 7 or response[4] > count or response[6] not in (0, 1)):
                self.power_en[:] = [None] * 8
                return StatusCode.TIMEOUT if status == StatusCode.TIMEOUT else StatusCode.FAIL
            detail, executed, mask, valid = response[3:7]
            self.last_en_sequence = {
                'result': detail, 'executed_count': executed,
                'final_mask': mask, 'state_valid': bool(valid),
                'max_lateness_us': struct.unpack('<I', bytes(response[7:11]))[0],
            }
            if valid:
                self.power_en[:] = [(mask >> i) & 1 for i in range(8)]
            elif status == StatusCode.TIMEOUT:
                self.power_en[:] = [None] * 8
            if status == StatusCode.OK and detail == 0 and executed == count and valid:
                return StatusCode.OK
            return StatusCode.TIMEOUT if status == StatusCode.TIMEOUT else StatusCode.FAIL

    @staticmethod
    def _en_sequence_array(value):
        if isinstance(value, (list, tuple)):
            return list(value)
        if type(value).__name__ == '_LuaTable':
            keys = list(value.keys())
            if set(keys) != set(range(1, len(keys) + 1)):
                raise ValueError('Sequence tables must be dense 1-based arrays')
            return [value[i] for i in range(1, len(keys) + 1)]
        raise ValueError('Expected a list or Lua array')

    @classmethod
    def _normalize_en_sequence(cls, events):
        rows = cls._en_sequence_array(events)
        if not 1 <= len(rows) <= 8:
            raise ValueError('Expected 1..8 EN events')
        result = []
        previous = None
        for row in rows:
            row = cls._en_sequence_array(row)
            if len(row) != 9:
                raise ValueError('Each event requires time_us followed by 8 EN states')
            t = row[0]
            if (isinstance(t, bool) or not isinstance(t, (int, float)) or
                    not math.isfinite(t) or int(t) != t or not 0 <= t <= 1000000):
                raise ValueError('time_us must be an integer in 0..1000000')
            t = int(t)
            if previous is None and t != 0:
                raise ValueError('First event must be at 0 us')
            if previous is not None and t - previous < 50:
                raise ValueError('Events must increase by at least 50 us')
            states = row[1:]
            if any(not isinstance(v, (int, float, bool)) or v not in (0, 1) for v in states):
                raise ValueError('EN states must be 0 or 1')
            result.append([t] + [int(v) for v in states])
            previous = t
        return result

    @classmethod
    def _encode_en_sequence(cls, events):
        rows = cls._normalize_en_sequence(events)
        payload = bytearray([1, len(rows)])
        for row in rows:
            mask = sum(v << i for i, v in enumerate(row[1:]))
            payload.extend(struct.pack('<IB', row[0], mask))
        return list(payload), len(rows)

    def set_all_voltage(self, *v_list):
        if(len(v_list) != 8):
            self._log(f"set_all_voltage expected 8 values, got {len(v_list)}")
            return StatusCode.FAIL
        vals = [float(v) for v in v_list[:8]]
        if not all(math.isfinite(v) for v in vals):
            raise ValueError('Voltage values must be finite')
        for idx in (3, 7):
            vals[idx] = -abs(vals[idx])
        payload = []
        for v in vals:
            payload += list(struct.pack("<f", v))
        status, resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_ALL_POWER_VOLTAGE"], payload)
        if status == StatusCode.OK:
            self.power_voltage[:len(vals)] = vals
        else:
            self._log(f"set_all_voltage failed, status={status}")
        return status
    def set_all_current_limit(self, *c_list):
        if(len(c_list) != 8):
            self._log(f"set_all_current_limit expected 8 values, got {len(c_list)}")
            return StatusCode.FAIL
        vals = [float(c) for c in c_list[:8]]
        if not all(math.isfinite(v) and v >= 0 for v in vals):
            raise ValueError('Current limits must be finite and nonnegative')
        payload = []
        for c in vals:
            payload += list(struct.pack("<f", c))
        status, resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_ALL_POWER_CURRENT_LIM"], payload)
        if status == StatusCode.OK:
            self.power_current_limit[:len(vals)] = vals
        else:
            self._log(f"set_all_current_limit failed, status={status}")
        return status
    def set_power(self, num, en=None, voltage=None, current_limit=None):
        # Combined rail operations are limited to the eight actual power rails.
        idx = self._resolve_index(num, "set_vol_en_name")
        res = StatusCode.OK
        if en is not None:
            s = self.set_en(idx, en)
            if s != StatusCode.OK: res = s
        if voltage is not None:
            s = self.set_voltage(idx, voltage)
            if s != StatusCode.OK: res = s
        if current_limit is not None:
            s = self.set_current_limit(idx, current_limit)
            if s != StatusCode.OK: res = s
        return res
    def get_en(self, num):
        self._log(f"get_power_en {num}")
        idx = self._resolve_index(num,"set_vol_en_name")
        with self._hw_lock:
            value = self.power_en[idx]
            return (StatusCode.FAIL if value is None else StatusCode.OK), value
    def select_lim_gear(self, idx ,gear):
        gear_idx = self._coerce_int(gear)
        idx = self._resolve_index(idx , "set_vol_en_name")
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["SELECT_LIM_GEAR"], [idx, gear_idx], read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            raise Exception(f"SELECT_LIM_GEAR failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status
    def get_voltage(self,num):
        idx = self._resolve_index(num,"get_vol_name")
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["GET_VOLTAGE"], [idx,0], read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            self.power_voltage[idx] = self._resp_f32(resp, self.power_voltage[idx])
            self._log(f"get_voltage idx={idx} voltage={self.power_voltage[idx]}")
        else:
            self._log(f"get_voltage failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status , self.power_voltage[idx]
    def get_current(self,num):
        idx = self._resolve_index(num,"get_cur_name")
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["GET_CURRENT"], [idx,1], read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            self.power_current[idx] = self._resp_f32(resp, self.power_current[idx])
        else:
            self._log(f"get_power_current failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status, self.power_current[idx]
    def get_current_limit(self, num):
        idx = self._resolve_index(num,"set_vol_name")
        return StatusCode.OK, self.power_current_limit[idx]
    def zero_current(self):
        with self._hw_lock:
            status, response = self._spi_exchange64([0xA0, 0x2E], [], read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            return status
        return StatusCode.OK if response and list(response[:4]) == [0xA0, 0x2E, 0, 0x5A] else StatusCode.FAIL

    def set_levelshift_voltage(self,value):
        v = float(value)
        payload = [16] + list(struct.pack("<f", v))
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["SET_VOLTAGE"], payload, read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            self._log(f"set_levelshift_voltage failed, status={status}")
        return status
    def read_ad_data(self, idx, data_type,gear):
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["READ_AD_DATA"], [idx,data_type,gear], read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            ad_data = self._resp_f32(resp)
            self._log(f"read_ad_data idx={idx} ad_data={ad_data}")
        else:
            ad_data = 0.0
            self._log(f"read_ad_data failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status , ad_data
    def read_da_data(self, idx):
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["READ_DA_DATA"], [idx], read_len=self.FRAME_SIZE)
        if status == StatusCode.OK:
            da_data = self._resp_f32(resp)
            self._log(f"read_da_data idx={idx} da_data={da_data}")
        else:
            da_data = 0.0
            self._log(f"read_da_data failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status , da_data
    def write_cali_data(self, *args):
        """Validate and serialize the complete eight-packet calibration write."""
        if len(args) != 80:
            return StatusCode.FAIL
        values = [float(value) for value in args]
        if any(not math.isfinite(value) or abs(value) > 1e12 or
               (index % 2 == 0 and abs(value) < 1e-12)
               for index, value in enumerate(values)):
            return StatusCode.FAIL
        with self._hw_lock:
            return self._write_cali_data_locked(*values)

    def _write_cali_data_locked(self, *args):
        """写入校准数据, 传入80个参数, 分 8 次发送, 每次发送 10 个参数 (10组 float)"""
        if len(args) != 80:
            self._log(f"write_cali_data expected 80 values, got {len(args)}")
            return StatusCode.FAIL
        CHUNK_SIZE = 10
        TOTAL_CHUNKS = 8
        for i in range(TOTAL_CHUNKS):
            time.sleep(0.2)
            chunk_start = i * CHUNK_SIZE
            chunk_end = chunk_start + CHUNK_SIZE
            chunk_data = args[chunk_start:chunk_end]

            payload = [i]
            for val in chunk_data:
                payload += list(struct.pack("<f", float(val)))

            status, resp = self._spi_exchange64(
                PROTOCOL_HEADERS["WRITE_CALI_DATA"],
                payload,
                read_len=self.FRAME_SIZE
            )
            if list(resp[:2]) != PROTOCOL_HEADERS["WRITE_CALI_DATA"]:
                return StatusCode.FAIL
            if status != StatusCode.OK:
                self._log(f"write_cali_data chunk {i+1}/{TOTAL_CHUNKS} failed, status={status}")
                return status
        self._log("write_cali_data all chunks sent successfully")
        return StatusCode.OK
    def set_backlight_pwm(self, channel, frequency_hz, duty_percent):
        if type(channel) is not int or channel not in (1, 2):
            raise ValueError('channel must be 1 or 2')
        if type(frequency_hz) is not int or not 1 <= frequency_hz <= 1000000:
            raise ValueError('frequency_hz must be an integer in 1..1000000')
        if isinstance(duty_percent, bool) or not isinstance(duty_percent, (int, float)) or not math.isfinite(duty_percent) or not 0 <= duty_percent <= 100:
            raise ValueError('duty_percent must be finite in 0..100')
        duty = int(duty_percent * 100 + .5)
        payload = [channel] + list(struct.pack('<IH', frequency_hz, duty))
        status, response = self._spi_exchange64([0xA0, 0x31], payload, read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            return {'success': False, 'status': int(status), 'error': 'PWM command failed; output state unknown'}
        if len(response) < 17 or list(response[:7]) != [0xA0, 0x31, 0, 0x50, 0x57, 1, channel]:
            return {'success': False, 'status': 1, 'error': 'Invalid PWM ACK; firmware must support A0 31'}
        clock, divider, period, high = struct.unpack('<IHHH', bytes(response[7:17]))
        if not clock or not divider or period < 2 or high > period:
            return {'success': False, 'status': 1, 'error': 'Invalid PWM timer parameters'}
        return {'success': True, 'status': 0, 'channel': channel,
                'frequency_hz': clock/(divider*period), 'duty_percent': 100*high/period,
                'requested_frequency_hz': frequency_hz, 'requested_duty_percent': duty_percent,
                'output_mode': 'low' if high == 0 else 'high' if high == period else 'pwm'}

    def get_mcu_id(self):
        """Read STM32 UID words (address order) and DBGMCU_IDCODE."""
        status, response = self._spi_exchange64([0xA0, 0x30], [], read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            return {'success': False, 'status': int(status), 'error': 'MCU identity SPI read failed'}
        if len(response) < 22 or list(response[:6]) != [0xA0, 0x30, 0, 0x49, 0x44, 1]:
            return {'success': False, 'status': int(StatusCode.FAIL),
                    'error': 'MCU identity response invalid; firmware must support A0 30'}
        w0, w1, w2, idcode = struct.unpack('<4I', bytes(response[6:22]))
        return {'success': True, 'status': 0, 'uid': f'{w0:08X}{w1:08X}{w2:08X}',
                'uid_words': [w0, w1, w2], 'idcode': idcode,
                'device_id': idcode & 0xFFF, 'revision_id': idcode >> 16}

    def write_cali_channel(self, group, channel, values):
        groups = {'voltage': (1, 4), 'ua': (3, 4), 'ma3': (5, 8)}
        if group not in groups or isinstance(channel, bool) or channel not in range(8):
            raise ValueError('invalid group or channel')
        gid, count = groups[group]
        if len(values) != count:
            raise ValueError('incorrect coefficient count')
        if not isinstance(values, (list, tuple)):
            values = [values[i] for i in range(1, count+1)]
        values = [float(v) for v in values]
        gains = (0,2,4) if group == 'ma3' else (0,2)
        if any(not math.isfinite(v) or abs(v)>1e12 for v in values) or any(abs(values[i])<1e-12 for i in gains):
            raise ValueError('invalid coefficients')
        if group != 'voltage' and any(values[i]<=0 for i in gains):
            raise ValueError('current gains must be positive')
        if group == 'ma3' and values[6]>=values[7]:
            raise ValueError('invalid thresholds')
        payload = [gid, int(channel)] + list(struct.pack('<'+'f'*count, *values))
        with self._hw_lock:
            status, response = self._spi_exchange64([0xA0,0x2F], payload, read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            return status
        return StatusCode.OK if list(response[:6]) == [0xA0,0x2F,0,0x53,gid,int(channel)] else StatusCode.FAIL

    def write_cali_group(self, group, values):
        """A0 2C group packet float32...; commit only the selected category."""
        groups = {'voltage': (1, 32), 'ma': (2, 16), 'ua': (3, 32), 'ma2': (4, 40), 'ma3': (5, 64)}
        if group not in groups:
            raise ValueError('group must be voltage, ma or ua')
        group_id, count = groups[group]
        if len(values) != count:
            raise ValueError('Expected %d coefficients' % count)
        # Lupa tables iterate keys; copy the 1-based Lua array explicitly.
        if not isinstance(values, (list, tuple)):
            values = [values[i] for i in range(1, count + 1)]
        values = [float(value) for value in values]
        if any(not math.isfinite(value) or abs(value) > 1e12 or
               ((group == 'ma2' and index % 5 in (0, 2) and value <= 1e-12) or
                (group == 'ma3' and index % 8 in (0, 2, 4) and value <= 1e-12) or
                (group not in ('ma2', 'ma3') and index % 2 == 0 and abs(value) < 1e-12))
               for index, value in enumerate(values)):
            raise ValueError('Invalid calibration coefficient')
        if group == 'ma3' and any(values[i+6] >= values[i+7] for i in range(0, 64, 8)):
            raise ValueError('ma3 thresholds must be increasing')
        with self._hw_lock:
            for packet, start in enumerate(range(0, count, 10)):
                payload = [group_id, packet]
                for value in values[start:start+10]:
                    payload.extend(struct.pack('<f', value))
                status, response = self._spi_exchange64([0xA0, 0x2C], payload,
                                                        read_len=self.FRAME_SIZE)
                if list(response[:2]) != [0xA0, 0x2C]:
                    return StatusCode.FAIL
                if status != StatusCode.OK:
                    return status
                if list(response[3:6]) != [0x43, group_id, packet]:
                    return StatusCode.FAIL
            return StatusCode.OK

    def select_all_lim_gear(self, *gears):
        """配置八路独立挡位，全部校验后依次调用单路接口。"""
        if len(gears) != 8 or any(type(v) not in (bool, int) or v not in (0, 1) for v in gears):
            raise ValueError('需要八个0/1挡位值')
        with self._hw_lock:
            for channel, gear in enumerate(gears):
                status = self.select_lim_gear(channel, gear)
                if status != StatusCode.OK:
                    return status
        return StatusCode.OK

    def enable_all_lim(self, *enabled):
        """八路限流开关；本板只有共享硬件使能，拒绝混合开关。"""
        if len(enabled) != 8 or any(type(v) not in (bool, int) or v not in (0, 1) for v in enabled):
            raise ValueError('需要八个0/1限流使能值')
        if len(set(enabled)) != 1:
            raise ValueError('当前电源板只有共享限流使能，不支持八路混合开关')
        return self.enable_lim(enabled[0])

    def enable_lim(self, en):
        """开启/关闭所有电源的限流功能"""
        self._log(f"enable_lim all {en}")
        v = self._coerce_bool01(en)
        status, resp = self._spi_exchange64(PROTOCOL_HEADERS["ENABLE_LIM"], [v], read_len=self.FRAME_SIZE)
        if status != StatusCode.OK:
            self._log(f"enable_lim failed, status={status}")
        return status

    def backlight_on(self, channel, status):
        """指定背光开关；1打开（板端默认刻度10），0关闭。"""
        if type(channel) not in (int,) or channel not in (1, 2):
            raise ValueError('背光channel必须为1或2')
        if type(status) not in (bool, int) or status not in (0, 1):
            raise ValueError('背光status必须为0或1')
        enabled = int(status)
        with self._hw_lock:
            result, response = self._spi_exchange64([0xA0, 0x34], [channel, enabled], read_len=self.FRAME_SIZE)
        if result != StatusCode.OK:
            return result
        return StatusCode.OK if list(response[:6]) == [0xA0, 0x34, 0, 0x42, channel, enabled] else StatusCode.FAIL
