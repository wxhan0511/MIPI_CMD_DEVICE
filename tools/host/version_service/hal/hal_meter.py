import struct
import math
from hal.hal_base import HalBase, StatusCode

# 通用读写接口地址 (根据协议文档定义)
PROTOCOL_HEADERS = {
    "SET_RESISTANCE":   [0xA0, 0x18],  # 电阻配置
    "GET_RESISTANCE":   [0xA0, 0x19],  # 电阻获取 
    "GET_DIODE":        [0xA0, 0x1A],  # 二极管配置
    "GET_FREQUENCY":    [0xA0, 0x1C],  # 频率获取
    "SEL_PIN_24":       [0xA0, 0x1D],  # 选择 24Pin 测量通道中的单个引脚 (pin)
    "SEL_PIN_PN":       [0xA0, 0x1E],  # 选择差分测量引脚对 (pin_p, pin_n)
    "GET_24PIN_VOLTAGE": [0xA0, 0x1F], # 电压获取 (pin)
    "SET_NETWORK_INFO":  [0xA0, 0x28],
    "GET_PANEL_EVENT":   [0xA0, 0x29],
    "ACK_PANEL_EVENT":   [0xA0, 0x2A],
}

class HalMeterControl(HalBase):
    """万用表 HAL 控制器（SPI 通信，硬件串行化见 HalBase._hw_lock）。"""
    _instance = None
    
    def __new__(cls, *args, **kwargs):
        if cls._instance is None:
            cls._instance = super(HalMeterControl, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        """初始化 SPI 设备；单例重复构造时直接复用。"""
        if getattr(self, "_initialized", False):
            return
        super().__init__(spi_dev="/dev/spidev0.0", cs_port="7", cs_line=4)
        self._initialized = True

    def _resp_f32(self, resp, default=0.0):
        """按协议从响应帧解析 float32；异常时回退到 default。"""
        # 约定: resp[2] 为状态码, resp[3:7] 为 float32 数据
        if not isinstance(resp, (list, tuple)) or len(resp) < 7:
            self._log(f"_resp_f32 invalid resp format: {resp}")
            return default
        try:
            return struct.unpack("<f", bytes(resp[3:7]))[0]
        except Exception as e:
            self._log(f"_resp_f32 unpack error: {e}")
            return default

    def sel_pin_24(self, pin: int):
        """选择 24Pin 测量通道中的单个引脚。"""
        self._log(f"sel_pin({pin})")
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["SEL_PIN_24"], [pin])  # 选中该引脚
        if status != StatusCode.OK:
            raise Exception(f"sel_pin_24 failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status

    def sel_pin_pn(self, pin_p: int, pin_n: int):
        """选择差分测量引脚对（P/N）。"""
        self._log(f"sel_pin_pn({pin_p},{pin_n})")
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["SEL_PIN_PN"], [pin_p, pin_n])  # 选中该引脚对
        if status != StatusCode.OK:
            raise Exception(f"sel_pin_pn failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        return status

    def get_24pin_voltage(self, pin: int) -> float:
        """读取指定 24Pin 引脚电压（返回 status, voltage）。"""
        if not 1 <= pin <= 24:
            raise ValueError('24Pin pin must be between 1 and 24')
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["GET_24PIN_VOLTAGE"], [pin])  # 请求电压数据
        if status != StatusCode.OK:
            raise Exception(f"get_24pin_voltage failed, resp={resp[:8] if isinstance(resp, list) else resp}")
        voltage = self._resp_f32(resp, default=math.nan)
        if not math.isfinite(voltage):
            raise ValueError('Invalid 24Pin voltage response')
        self._log(f"get_24pin_voltage({pin}) {voltage}V")
        return status,voltage
    
    def get_resistance(self, pin_p: int,pin_n:int) -> float:
        """读取引脚对电阻值（返回 status, resistance）。"""
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["GET_RESISTANCE"] , [pin_p, pin_n])  # 请求电阻数据
        if status != StatusCode.OK:
            raise Exception(f"get_resistance failed, resp={resp[:8] if isinstance(resp, list) else resp}")
            return status,0.0
        resistance = self._resp_f32(resp, default=0.0)
        resistance_mohm = resistance / 1000000.0  # 转换为兆欧姆
        self._log(f"get_resistance({pin_p},{pin_n}) {resistance_mohm}MΩ")

        return status,resistance

    def get_diode(self, pin_p: int,pin_n:int) -> float:
        """读取引脚对二极管压降（返回 status, diode）。"""
        self.sel_pin_pn(pin_p,pin_n)
        status,resp = self._spi_exchange64(PROTOCOL_HEADERS["GET_DIODE"],[pin_p, pin_n])  # 请求二极管数据
        if status != StatusCode.OK:
            raise Exception(f"get_diode failed, resp={resp[:8] if isinstance(resp, list) else resp}")
            return status,0.0
        diode = self._resp_f32(resp, default=0.0)
        self._log(f"get_diode({pin_p},{pin_n}) {diode}mV")
        return status,diode

    def get_freq(self, ref_vol: float, te: int) -> tuple:
        """读取 TE1/TE2 频率；ref_vol 为信号高电平(mV)，阈值为其一半。

        返回 (status, frequency_hz, duty_percent, duty_status, message)。
        超时不抛异常；不可用的数值为 None。
        """
        ref_vol = float(ref_vol)
        if not math.isfinite(ref_vol) or not 0 < ref_vol <= 8190:
            raise ValueError("ref_vol must be in (0, 8190] mV")
        if isinstance(te, bool) or te not in (1, 2):
            raise ValueError("te must be 1 (TE1) or 2 (TE2)")
        payload = list(struct.pack("<fB", ref_vol, int(te)))
        # Wait for the new measurement's busy/ready handshake, not an old ready level.
        status,resp = self._spi_exchange_frame(
            PROTOCOL_HEADERS["GET_FREQUENCY"], payload,
            timeout=5.0, require_busy_edge=True)
        if status != StatusCode.OK:
            if status == StatusCode.TIMEOUT:
                message = (f"TE{te} 测频超时：未获得有效脉冲或通信超时。可能原因：未接信号/未共地、"
                           f"TE 通道选错、信号未跨过 {ref_vol / 2:g}mV 阈值、频率过低、"
                           "U15/U16/PE11 通路异常，或 STM32 固件未更新。")
            else:
                message = f"TE{te} 测频失败，状态码={int(status)}，请检查参数、SPI 通信及固件版本。"
            self._log(message)
            return status, None, None, 2, message
        freq = self._resp_f32(resp, default=0.0)
        if len(resp) < 13 or resp[12] != 0xD1:
            message = "固件未提供占空比扩展，请更新 STM32 固件。"
            self._log(message)
            return status, freq, None, 4, message
        duty_status = int(resp[11])
        duty = struct.unpack("<f", bytes(resp[7:11]))[0]
        if duty_status == 0 and (not math.isfinite(duty) or not 0 < duty < 100):
            duty_status = 3
        messages = {0: "", 1: "占空比不可用：频率超出 10Hz～20kHz 范围。",
                    2: "占空比测量超时：未捕获完整周期，可能是信号停止、脉冲过窄或阈值不合适。",
                    3: "占空比不可用：捕获丢失或信号不稳定，请检查波形、阈值和频率。"}
        message = messages.get(duty_status, "未知占空比状态，请检查固件版本。")
        if duty_status != 0:
            duty = None
            self._log(message)
        self._log(f"get_freq({ref_vol}mV, TE{te}) {freq}Hz")
        return status, freq, duty, duty_status, message

    def set_network_info(self, state: int, wifi_index: int, ipv4: str,
                         ssid: str = ""):
        """将网络状态和 IPv4 同步到电源板屏幕。"""
        try:
            octets = [int(part) for part in ipv4.split(".")]
            if len(octets) != 4 or any(part < 0 or part > 255 for part in octets):
                raise ValueError
        except (TypeError, ValueError):
            octets = [0, 0, 0, 0]

        ssid_bytes = str(ssid).encode("utf-8")[:32]
        payload = [int(state) & 0xFF, int(wifi_index) & 0xFF]
        payload.extend(octets)
        payload.append(len(ssid_bytes))
        payload.extend(ssid_bytes)
        status, resp = self._spi_exchange64(
            PROTOCOL_HEADERS["SET_NETWORK_INFO"], payload)
        self._log(
            f"set_network_info state={state} index={wifi_index} "
            f"ip={ipv4} ssid={ssid!r} status={status}")
        return status, resp

    def get_panel_event(self, timeout=10.0):
        """读取STM32锁存的面板按键事件。"""
        status, resp = self._spi_exchange_frame(
            PROTOCOL_HEADERS["GET_PANEL_EVENT"], [], timeout=timeout)
        if status != StatusCode.OK or len(resp) < 9 or resp[8] != 0x57:
            return StatusCode.FAIL, 0, 0
        event_type = int(resp[3])
        sequence = struct.unpack("<I", bytes(resp[4:8]))[0]
        return status, event_type, sequence

    def ack_panel_event(self, sequence: int):
        """确认已处理的面板事件，序号不匹配时STM32不会清除。"""
        payload = list(struct.pack("<I", int(sequence) & 0xFFFFFFFF))
        return self._spi_exchange64(
            PROTOCOL_HEADERS["ACK_PANEL_EVENT"], payload)
