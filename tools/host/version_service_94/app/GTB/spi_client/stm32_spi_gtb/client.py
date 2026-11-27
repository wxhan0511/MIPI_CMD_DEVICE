import secrets
import struct
import threading
from contextlib import contextmanager
from .codec import BOARD_ID, APP_BASE, IMAGE_MAX, Op, Status, encode
from .transport import UncertainError


class DeviceError(RuntimeError):
    def __init__(self, op, frame):
        self.op, self.frame = op, frame
        super().__init__('%s seq=%08x status=%s(%d) payload=%s' %
                         (Op(op).name, frame.seq, frame.status.name, frame.status, frame.payload.hex()))


def info_dict(frame):
    p = frame.payload
    board, base, maximum = struct.unpack('<III', p[:12])
    result = dict(board_id=board, app_base=base, image_max=maximum, mode=p[12])
    if p[12] == 0:
        result.update(claimed=bool(p[13]), queued=p[14], overflow=bool(p[15]))
    else:
        result.update(image_valid=bool(p[13]), update_active=bool(p[14]),
                      offset=struct.unpack('<I', p[16:20])[0], image_size=struct.unpack('<I', p[20:24])[0])
    return result


def check_identity(info):
    if (info['board_id'], info['app_base'], info['image_max']) != (BOARD_ID, APP_BASE, IMAGE_MAX):
        raise ValueError('Board identity/address/capacity mismatch: %r' % info)
    return info


class Client:
    def __init__(self, transport):
        self.transport = transport
        self.seq = None
        self.pending = None
        self.lock = threading.RLock()
        self.claimed = False

    def set_mode(self, mode):
        with self.lock:
            if self.pending is not None:
                raise UncertainError('Cannot change mode with unresolved request')
            self.transport.set_mode(mode)
            self.seq = None
            self.claimed = False

    def _complete(self):
        op, raw = self.pending
        frame = self.transport.exchange(raw)
        self.pending = None
        # Rejected framing / conflicting sequence do not advance the board.
        self.seq = None if frame.status in (Status.BAD_FRAME, Status.SEQUENCE) else (frame.seq + 1) & 0xffffffff
        if frame.status != Status.OK:
            raise DeviceError(op, frame)
        return frame

    def retry_pending(self):
        with self.lock:
            if self.pending is None:
                raise ValueError('No pending request')
            return self._complete()

    def rpc(self, op, payload=b''):
        with self.lock:
            if self.pending is not None:
                raise UncertainError('Previous request unresolved; use retry_pending(), never INFO/new command')
            if self.seq is None:
                raise RuntimeError('Session requires explicit INFO synchronization')
            raw = encode(op, self.seq, payload, mode=self.transport.mode)
            self.pending = (op, raw)
            return self._complete()

    def sync(self):
        with self.lock:
            if self.pending is not None:
                raise UncertainError('INFO cannot replace an unresolved request')
            if getattr(self.transport.device, 'recover_required', True):
                self.transport.recover()
            for _ in range(4):
                self.seq = secrets.randbits(32)
                try:
                    return info_dict(self.rpc(Op.INFO))
                except DeviceError as exc:
                    if exc.frame.status != Status.SEQUENCE:
                        raise
            raise RuntimeError('INFO sequence collision retry exhausted')

    def claim(self):
        self.rpc(Op.CLAIM)
        self.claimed = True

    def version(self):
        major, minor, patch = struct.unpack('<III', self.rpc(Op.VERSION).payload)
        return '%d.%d.%02d' % (major, minor, patch)

    def version_info(self):
        try:
            return dict(version=self.version(), version_status='OK')
        except DeviceError as exc:
            if exc.frame.status not in (Status.BAD_STATE, Status.UNSUPPORTED):
                raise
            return dict(version=None, version_status=exc.frame.status.name)

    def firmware_identity(self):
        try:
            payload = self.rpc(Op.IDENTITY).payload
        except DeviceError as exc:
            if exc.frame.status == Status.UNSUPPORTED:
                return dict(self.version_info(), crc32=None, crc_status='UNSUPPORTED')
            raise
        if len(payload) != 12 or payload[:4] != b'CRC1':
            raise ValueError('Invalid firmware identity response')
        return dict(version='.'.join(map(str, payload[4:8])),
                    crc32='%08X' % struct.unpack('<I', payload[8:12])[0], crc_status='OK')

    def release(self):
        self.rpc(Op.RELEASE)
        self.claimed = False

    @contextmanager
    def ownership(self):
        self.claim()
        try:
            yield
        finally:
            # Never discard an uncertain POLL/COMMAND by sending RELEASE.
            if self.claimed and self.pending is None and self.seq is not None:
                self.release()

    def command(self, command):
        if len(command) != 64:
            raise ValueError('GTB command must be exactly 64 bytes')
        return self.rpc(Op.COMMAND, bytes(command))

    def poll(self):
        try:
            return self.rpc(Op.POLL).payload
        except DeviceError as exc:
            if exc.frame.status == Status.EMPTY:
                return None
            raise

    def reports(self, follow=False, idle_timeout=.25, interval=.02):
        if idle_timeout < 0 or interval <= 0:
            raise ValueError('Invalid polling interval/idle timeout')
        clock = self.transport.clock
        idle_since = clock.monotonic()
        while True:
            data = self.poll()
            if data is not None:
                idle_since = clock.monotonic()
                yield data
            else:
                if not follow and clock.monotonic() - idle_since >= idle_timeout:
                    return
                clock.sleep(interval)
