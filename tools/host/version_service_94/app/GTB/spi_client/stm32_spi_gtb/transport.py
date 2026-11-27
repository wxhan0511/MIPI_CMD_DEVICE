"""Two independent CS transactions, bounded retry with no-clock recovery."""
import logging
import threading
import time
from .codec import Op, ProtocolError, decode, response, layout

log = logging.getLogger('gtb.protocol')


class UncertainError(RuntimeError):
    """The request may have executed. Only identical bytes may be retried."""


class Transport:
    def __init__(self, device, retries=2, clock=time, mode='app'):
        if not 0 <= retries <= 10:
            raise ValueError('retries must be 0..10')
        self.device = device
        self.retries = retries
        self.clock = clock
        self.lock = threading.RLock()
        self.set_mode(mode)

    def set_mode(self, mode):
        _, size, _ = layout(mode)
        if hasattr(self.device, 'check_frame_size'):
            self.device.check_frame_size(size)
        self.mode, self.frame_size = mode, size

    def recover(self):
        # CS is inactive between single xfer2 calls. No dummy clocks here.
        self.clock.sleep(3.5)

    def wait_ready(self, timeout):
        deadline = self.clock.monotonic() + timeout
        while not self.device.ready():
            if self.clock.monotonic() >= deadline:
                raise TimeoutError('READY stayed low for %.1fs' % timeout)
            self.clock.sleep(.001)

    def transfer(self, tx):
        if len(tx) != self.frame_size:
            raise ProtocolError('Internal error: transfer length does not match explicit mode')
        log.debug('TX %s', tx.hex(' '))
        rx = bytes(self.device.transfer(tx))
        # Guard interval also applies if the device unexpectedly returns short.
        self.clock.sleep(.005)
        log.debug('RX %s', rx.hex(' '))
        if len(rx) != self.frame_size:
            raise ProtocolError('Short SPI transfer: %d/%d' % (len(rx), self.frame_size))
        return rx

    def exchange(self, request):
        f = decode(request, self.mode)
        timeout = 60.0 if f.op == Op.BEGIN else 10.0 if f.op == Op.COMMIT else 5.0
        with self.lock:
            for attempt in range(self.retries + 1):
                try:
                    log.debug('RPC op=%02x seq=%08x attempt=%d', f.op, f.seq, attempt + 1)
                    self.wait_ready(5.0)
                    self.transfer(request)
                    self.wait_ready(timeout)
                    raw = self.transfer(bytes(self.frame_size))
                    return response(raw, f.op, f.seq, self.mode)
                except (OSError, TimeoutError, ProtocolError) as exc:
                    log.warning('Unconfirmed op=%02x seq=%08x: %s', f.op, f.seq, exc)
                    # Even exhaustion leaves the bus clock-free and phase expired.
                    self.recover()
                    if attempt == self.retries:
                        raise UncertainError('Request outcome unknown; original request retained: ' + str(exc)) from exc
