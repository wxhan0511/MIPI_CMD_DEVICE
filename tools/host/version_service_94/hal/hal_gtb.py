"""Two STM32 targets on the existing power-board SPI bus.

Instantiate in the HAL-owning process, passing power.spi_bus. GPIO tuples are
(gpiochip identifier, line offset), NOT P6 connector pin numbers.
LubanCat-5 V2 physical pins: CS1=16, CS2=18, INT1=38, INT2=40.
Pin 38 must be released from spi0m1-cs0 in the device tree first.
No STM32 command format or response status layout is assumed here.
"""
import math
import time

from hal.hal_base import HalBase
from hal.gpio_driver import GpioDriver


class GtbCommandError(RuntimeError):
    def __init__(self, command, status):
        self.command = command
        self.status = status
        reasons = {1: '延时调用失败', 4: '不支持的命令', 5: '请求帧头错误'}
        super().__init__('GTB command 0x%02X status 0x%02X: %s' %
                         (command, status, reasons.get(status, '未知状态')))


class HalGtb:
    CMD_GET_VERSION = (0xB0, 0xF1)
    _pins = {}
    _targets = {}

    def __init__(self, spi_bus, *, cs1=('6', 5), cs2=('6', 6),
                 int1=('4', 10), int2=('4', 11)):
        """Reuse an initialized SpiDriver; active-low CS, active-high idle."""
        self.spi_bus = spi_bus
        self._lock = HalBase._hw_lock
        pins = [self._pin(p) for p in (cs1, cs2, int1, int2)]
        if len(set(pins)) != 4:
            raise ValueError('CS1, CS2, INT1 and INT2 must be distinct GPIOs')
        existing_cs = (str(spi_bus.cs_port), spi_bus.cs_line_num)
        if existing_cs in pins or ('1', 14) in pins:
            raise ValueError('GTB GPIO overlaps power-board CS or ready GPIO')
        with self._lock, HalBase._ready_lock:
            self._check_hardware()
            for pin, role in zip(pins, ('cs', 'cs', 'int', 'int')):
                if pin in self._pins and self._pins[pin][0] != role:
                    raise ValueError('GPIO already assigned a different GTB role')
                if pin not in self._pins:
                    driver = GpioDriver(pin[0])
                    if not driver.is_real:
                        raise RuntimeError('GTB requires real GPIO hardware')
                    # Do not silently reuse a GPIO owned by an unrelated HAL.
                    if pin[1] in driver._lines:
                        raise ValueError('GPIO already requested by another HAL')
                    if role == 'cs':
                        driver.request_output(pin[1], consumer='gtb_cs', default_val=1)
                    else:
                        driver.request_input(pin[1], consumer='gtb_int')
                    self._pins[pin] = (role, driver)
            self._channels = {1: (pins[0], pins[2]), 2: (pins[1], pins[3])}
            for cs, ready in self._channels.values():
                identity = (id(spi_bus), ready)
                if cs in self._targets and self._targets[cs] != identity:
                    raise ValueError('CS already bound to a different SPI bus or INT')
                self._targets[cs] = identity

    @staticmethod
    def _pin(value):
        chip, line = value
        if not isinstance(line, int) or isinstance(line, bool) or line < 0:
            raise ValueError('GPIO line must be a non-negative integer')
        chip = str(chip)
        if chip.startswith('/dev/gpiochip'):
            chip = chip[len('/dev/gpiochip'):]
        if not chip.isdigit():
            raise ValueError('Use a gpiochip number, e.g. ("1", 14)')
        return str(int(chip)), line

    def _check_hardware(self):
        if not self.spi_bus.is_real or self.spi_bus.spi is None:
            raise RuntimeError('GTB requires an initialized real SpiDriver')

    def _channel(self, target):
        if target not in (1, 2):
            raise ValueError('STM32 target must be 1 or 2')
        return self._channels[target]

    @staticmethod
    def _timeout(timeout):
        timeout = float(timeout)
        if not math.isfinite(timeout) or timeout < 0:
            raise ValueError('Timeout must be finite and non-negative')
        return timeout

    @staticmethod
    def _data(data):
        values = list(data.values()) if hasattr(data, 'values') else list(data)
        if not values or any(not isinstance(v, int) or not 0 <= v <= 255 for v in values):
            raise ValueError('SPI payload must be non-empty bytes in range 0..255')
        return values

    def is_idle(self, target):
        """Read STM32INT: True=high/idle, False=low/busy."""
        _, pin = self._channel(target)
        self._check_hardware()
        return self._pins[pin][1].get_value(pin[1]) == 1

    def _wait(self, target, idle, timeout):
        deadline = time.monotonic() + self._timeout(timeout)
        while self.is_idle(target) != idle:
            if time.monotonic() >= deadline:
                raise TimeoutError('STM32 %s did not become %s' %
                                   (target, 'idle' if idle else 'busy'))
            time.sleep(.001)

    def wait_idle(self, target, timeout=1.0):
        self._wait(target, True, timeout)
        return True

    def _transfer(self, target, data):
        cs, _ = self._channel(target)
        driver = self._pins[cs][1]
        try:
            driver.set_value(cs[1], 0)
            # SpiDriver.transfer() would select the POWER BOARD's CS0.
            # Reuse its existing SPI handle, selecting only this STM32 instead.
            return list(self.spi_bus.spi.transfer(data))
        finally:
            driver.set_value(cs[1], 1)

    def transfer(self, target, data, timeout=1.0):
        """Wait idle then perform one full-duplex transaction; return raw RX."""
        data = self._data(data)
        with self._lock:
            self._wait(target, True, timeout)
            return self._transfer(target, data)

    def exchange(self, target, data, read_len, timeout=1.0, require_busy_edge=False):
        """Separate command/read transactions, CS released between phases.

        Only use when STM32 firmware supports this protocol. High means idle,
        not necessarily response-ready. By default only the current high/idle
        level is required. The compatibility option require_busy_edge polls
        for a low level first; it does not register GPIO edge events.
        timeout applies separately to each handshake phase.
        """
        data = self._data(data)
        if not isinstance(read_len, int) or not 1 <= read_len <= 65535:
            raise ValueError('read_len must be in range 1..65535')
        timeout = self._timeout(timeout)
        with self._lock:
            self._wait(target, True, timeout)
            self._transfer(target, data)
            if require_busy_edge:
                self._wait(target, False, timeout)
            self._wait(target, True, timeout)
            return self._transfer(target, [0] * read_len)

    def read_version_raw(self, target, timeout=1.0):
        """B0 F1 + 62 zero bytes; wait high/idle; read 64 bytes."""
        return self._command(target, 0xF1, timeout)

    def _command(self, target, command, timeout):
        response = self.exchange(target, [0xB0, command] + [0] * 62, 64, timeout)
        if len(response) != 64:
            raise IOError('GTB response must be exactly 64 bytes')
        if response[:2] != [0xB0, command]:
            raise IOError('GTB response header/command mismatch: ' +
                          ' '.join('%02X' % b for b in response[:8]))
        if response[2] != 0:
            raise GtbCommandError(command, response[2])
        return response

    def read_version(self, target, timeout=1.0):
        """B0 F1 status major minor patch build: offsets 3..6."""
        response = self.read_version_raw(target, timeout)
        return '.'.join(str(value) for value in response[3:7])

    def a_rst_b_clk2(self, target, timeout=1.0):
        self._command(target, 0xF2, timeout)
        return 0

    def clk1(self, target, timeout=1.0):
        self._command(target, 0xF3, timeout)
        return 0

    # No close(): SPI and GPIO resources belong to the shared HAL process.


class GtbBoard:
    """Lua facade; request GPIO only on first use, not at service startup."""
    def __init__(self, power):
        self._power = power
        self._gtb = None

    def read_version(self, target):
        return self._call('read_version', target, 1.0)

    def a_rst_b_clk2(self, target):
        return self._call('a_rst_b_clk2', target, 1.0)

    def clk1(self):
        return self._call('clk1', 2, 1.0)

    def _call(self, method, target, timeout):
        if target not in (1, 2):
            raise ValueError('STM32 target must be 1 or 2')
        HalGtb._timeout(timeout)
        from app.GTB.middle_board import shared_device, Client, Transport, check_identity
        with shared_device(target) as device:
            # These synchronous commands start immediately, including first use.
            device.recover_required = False
            client = Client(Transport(device))
            info = check_identity(client.sync())
            if info['mode'] != 0:
                raise RuntimeError('Interface board is in Boot mode')
            if method == 'read_version':
                result = client.firmware_identity()
                if not result.get('version'):
                    raise RuntimeError('Interface board version is unavailable')
                return result['version']
            command = {'a_rst_b_clk2': 0xF2, 'clk1': 0xF3}[method]
            with client.ownership():
                client.command(bytes([0xB0, command]) + bytes(62))
                deadline = time.monotonic() + timeout
                while True:
                    reply = client.poll()
                    if reply is not None:
                        if len(reply) != 64 or reply[:2] != bytes([0xB0, command]):
                            raise IOError('GTB command report header/length mismatch')
                        if reply[2] != 0:
                            raise GtbCommandError(command, reply[2])
                        return 0
                    if time.monotonic() >= deadline:
                        raise TimeoutError('GTB command report timed out')
                    time.sleep(.01)
