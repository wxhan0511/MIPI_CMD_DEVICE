"""Two middle-board updaters, sharing GCV5's existing SPI owner and HAL lock."""
from __future__ import annotations

import errno
import json
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager

from .spi_client.stm32_spi_gtb.client import Client, check_identity
from .spi_client.stm32_spi_gtb.transport import Transport
from .spi_client.stm32_spi_gtb.updater import Image, update
from .spi_client.stm32_spi_gtb.codec import IMAGE_MAX

ROOT = Path(__file__).resolve().parent / 'spi_client'
STAGES = {'queued': '等待共享SPI空闲（最长30秒）', 'info': '查询板卡INFO', 'enter_boot': '进入Bootloader',
          'boot_info': '确认Bootloader', 'begin': '擦除应用（最长60秒）',
          'data': '写入固件', 'commit': '校验并提交固件', 'reboot': '重启中间板',
          'verify': '确认应用启动', 'version': '查询运行版本', 'done': '完成', 'query': '查询中间板信息和版本', 'error': '失败'}


@contextmanager
def hardware_session(lock, timeout=30.0):
    # Queue behind ordinary HAL traffic instead of rejecting a transient poll.
    # threading is eventlet-patched in the service, so this yields to HTTP tasks.
    if not lock.acquire(timeout=timeout):
        raise RuntimeError('等待共享SPI空闲超时（%.0f秒），请检查当前硬件任务或电源板通信' % timeout)
    try:
        yield
    finally:
        lock.release()


@contextmanager
def shared_device(target):
    from hal.hal_base import HalBase
    with hardware_session(HalBase._hw_lock):
        with _shared_device_locked(target) as device:
            device.recover_required = not _clean_sessions.get(target, False)
            _clean_sessions[target] = False
            yield device
            _clean_sessions[target] = True


# Accessed only while holding the shared hardware lock. Any exception leaves
# the target dirty, so the next session performs the full no-clock recovery.
_clean_sessions = {}


@contextmanager
def _shared_device_locked(target):
    # Run this in the same (eventlet-patched) execution model as HalBase. Do not
    # move its green locks to an unrelated native thread or open a second SPI FD.
    from config import config
    if getattr(config, 'EXECUTION_BACKEND', 'legacy') != 'legacy':
        raise RuntimeError('中间板升级需在HAL所属legacy服务进程运行，当前执行后端不支持')
    from web.extensions import get_dispatcher, HAL_OBJS
    from hal.hal_base import HalBase
    from hal.hal_gtb import HalGtb
    from .spi_client.stm32_spi_gtb.linux import bus_users, verify_unrouted_spi0_cs
    get_dispatcher()
    power = HAL_OBJS.get('power')
    bus = getattr(power, 'spi_bus', None)
    if bus is None or not bus.is_real or bus.spi is None:
        raise RuntimeError('电源板共享SPI未初始化为真实硬件')
    spi = bus.spi
    saved = None
    try:
        if bus_users(0):
            raise RuntimeError('另一个进程占用了SPI总线')
        wiring = json.loads((ROOT / 'lubancat52.json').read_text())
        def pin(board, key):
            item = wiring['targets'][str(board)]
            return item[key + '_chip'].removeprefix('/dev/gpiochip'), item[key + '_line']
        if bus.device != wiring['spi']:
            raise RuntimeError('共享SPI设备与已确认配置不符')
        device = HalGtb(bus, cs1=pin(1, 'cs'), cs2=pin(2, 'cs'),
                        int1=pin(1, 'ready'), int2=pin(2, 'ready'))
        saved = {key: getattr(spi, key) for key in ('mode', 'max_speed', 'bits_per_word', 'bit_order', 'extra_flags')}
        # Deselect all known slaves before configuring controller parameters.
        bus.cs_bus.set_value(bus.cs_line_num, 1)
        for cs, _ in device._channels.values():
            device._pins[cs][1].set_value(cs[1], 1)
        spi.mode, spi.bits_per_word, spi.bit_order = 0, 8, 'msb'
        spi.max_speed = wiring.get('speed', 100000)
        try:
            spi.extra_flags = saved['extra_flags'] | 0x40  # SPI_NO_CS
        except OSError as exc:
            if exc.errno != errno.EINVAL or not wiring.get('allow_verified_unrouted_spi0_cs'):
                raise
            verify_unrouted_spi0_cs()
            spi.extra_flags = saved['extra_flags'] & ~0x40

        class SharedDevice:
            def check_frame_size(self, size):
                if size == 4096:
                    from .spi_client.stm32_spi_gtb.linux import check_boot_buffer
                    check_boot_buffer()

            def ready(self):
                return device.is_idle(target)

            def transfer(self, data):
                if len(data) not in (80, 4096):
                    raise ValueError('应用每次CS为80字节，Boot v2为4096字节')
                # Boot runs from HSI at 64 MHz with interrupt-driven SPI;
                # its 4096-byte full-duplex frames cannot sustain app speed.
                # Select per actual frame, not check_frame_size(): the updater
                # preflights 4096-byte support while it is still in app mode.
                spi.max_speed = (wiring.get('boot_speed', 100000) if len(data) == 4096
                                 else wiring.get('speed', 100000))
                return device._transfer(target, list(data))

        yield SharedDevice()
    finally:
        if saved is not None:
            for key, value in saved.items():
                setattr(spi, key, value)


class MiddleBoardManager:
    def __init__(self, root=ROOT, device_factory=shared_device):
        self.root = Path(root)
        self.device_factory = device_factory
        self.lock = threading.RLock()
        self.states = {n: dict(target=n, running=False, stage='idle', percent=0,
                               message='待机', ok=None, info=None, error=None) for n in (1, 2)}

    def check_target(self, target):
        if target not in (1, 2):
            raise ValueError('中间板编号必须为1或2')

    def state(self, target):
        self.check_target(target)
        with self.lock:
            active = next((n for n, s in self.states.items() if s['running']), None)
            return dict(self.states[target], active_target=active)

    def set_state(self, target, **values):
        with self.lock:
            self.states[target].update(values)

    def save_package(self, target, binary):
        self.check_target(target)
        data = binary.read(IMAGE_MAX + 1)
        if not 8 <= len(data) <= IMAGE_MAX:
            raise ValueError('BIN大小必须为8字节..512KiB')
        package_id = uuid.uuid4().hex
        folder = self.root / 'uploads' / str(target) / package_id
        folder.mkdir(parents=True)
        try:
            (folder / 'application.bin').write_bytes(data)
            image = Image.load(folder / 'application.bin')
            # Internal integrity record, not an externally supplied manifest.
            (folder / 'integrity.json').write_text(json.dumps(dict(size=len(data), crc=image.crc)))
        except Exception:
            shutil.rmtree(folder)
            raise
        return dict(package_id=package_id, target=target, size=len(image.data),
                    crc='%08X' % image.crc)

    def package(self, target, package_id):
        self.check_target(target)
        if not isinstance(package_id, str) or not re.fullmatch('[0-9a-f]{32}', package_id):
            raise ValueError('请选择并上传该中间板的BIN')
        folder = self.root / 'uploads' / str(target) / package_id
        image = Image.load(folder / 'application.bin')
        integrity = json.loads((folder / 'integrity.json').read_text())
        if integrity != dict(size=len(image.data), crc=image.crc):
            raise ValueError('固件包上传后发生变化，请重新上传')
        return image

    def start(self, target, package_id=None, probe=False, mode='app'):
        self.check_target(target)
        if mode not in ('app', 'boot'):
            raise ValueError('mode必须为app或boot，不自动探测或回退')
        # Revalidate the package on every start, never accept a caller-supplied path.
        image = None if probe else self.package(target, package_id)
        with self.lock:
            if any(s['running'] for s in self.states.values()):
                raise RuntimeError('另一项中间板操作正在运行，两块板必须串行操作')
            self.states[target] = dict(target=target, running=True, stage='queued', percent=0,
                                       message=STAGES['queued'], ok=None, info=None, error=None,
                                       size=len(image.data) if image else 0, rate=0)
            worker = threading.Thread(target=self.run, args=(target, image, mode), daemon=True)
            try:
                worker.start()
            except Exception:
                self.states[target]['running'] = False
                raise

    def run(self, target, image, mode='app'):
        try:
            with self.device_factory(target) as device:
                client = Client(Transport(device, mode=mode))
                if image is None:
                    self.set_state(target, stage='query', message=STAGES['query'])
                    info = check_identity(client.sync())
                    info.update(client.version_info() if mode == 'app' else
                                dict(version=None, version_status='BOOT_MODE'))
                else:
                    def progress(done, total, rate):
                        self.set_state(target, percent=round(done * 100 / total, 1), sent=done,
                                       rate=round(rate), message='%d/%d 字节 · %.0f B/s' % (done, total, rate))
                    def stage(name):
                        self.set_state(target, stage=name, message=STAGES[name])
                    info = update(client, image, progress, stage)
            version = info.get('version') or ('版本不可用：' + info.get('version_status', 'UNKNOWN'))
            self.set_state(target, running=False, stage='done', ok=True, info=info,
                           percent=100 if image else 0,
                           message=('升级完成，CRC校验通过；版本号：' + version if image else '查询成功；版本号：' + version))
        except Exception as exc:
            self.set_state(target, running=False, stage='error', ok=False, error=str(exc),
                           message='操作失败：' + str(exc))


manager = MiddleBoardManager()
