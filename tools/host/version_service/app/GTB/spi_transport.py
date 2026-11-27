"""Native GTB callers -> one eventlet SPI owner (same HAL lock/thread model)."""
import queue
import threading

try:
    from eventlet import patcher
    if patcher.is_monkey_patched('thread'):
        queue = patcher.original('queue')
        threading = patcher.original('threading')
except ImportError:
    pass

_requests = queue.Queue()
_worker = None


def prepare_spi_actor():
    """Called by Flask in its green thread BEFORE dispatching to native tpool."""
    global _worker
    if _worker is not None:
        return
    import eventlet
    from eventlet import patcher
    if not patcher.is_monkey_patched('thread'):
        raise RuntimeError('SPI GTB requires the GCV5 eventlet service')
    _worker = eventlet.spawn(_serve)


def _serve():
    import eventlet
    while True:
        try:
            transport, operation, args, result, done = _requests.get_nowait()
        except queue.Empty:
            eventlet.sleep(.005)
            continue
        try:
            result.append((True, transport._execute(operation, *args)))
        except Exception as exc:
            result.append((False, exc))
        finally:
            done.set()
        eventlet.sleep(0)


class SpiTransport:
    name = 'spi'

    def __init__(self, device_factory=None):
        self.target = 1
        self.client = None
        self.context = None
        self.device_factory = device_factory
        self.error = ''
        self.lock = threading.RLock()

    def _call(self, operation, *args):
        if _worker is None:
            raise RuntimeError('SPI worker is not initialized; connect through GCV5 /gtb/')
        with self.lock:
            result, done = [], threading.Event()
            _requests.put((self, operation, args, result, done))
            # Never abandon queued hardware work or let a second command overtake it.
            done.wait()
            ok, value = result[0]
            if not ok:
                raise value
            return value

    def connect(self, *, target=1, **kwargs):
        if target not in (1, 2):
            raise ValueError('SPI中间板编号必须为1或2')
        self.target = target
        self._call('connect')

    def close(self):
        if self.context is not None or self.client is not None:
            self._call('close')

    def exchange(self, packet, *, timeout_ms=50, **kwargs):
        if len(packet) != 64:
            raise ValueError('GTB command must contain exactly 64 bytes')
        return self._call('exchange', bytes(packet), timeout_ms)

    def read(self, timeout_ms=100):
        return self._call('read', timeout_ms)

    def _read(self, timeout_ms):
        clock = self.client.transport.clock
        deadline = clock.monotonic() + max(0, timeout_ms) / 1000
        while True:
            data = self.client.poll()
            if data is not None:
                return list(data)
            if clock.monotonic() >= deadline:
                return None
            clock.sleep(.005)

    def _close(self):
        client, context = self.client, self.context
        self.client = self.context = None
        try:
            # An uncertain POLL/COMMAND must never be replaced by RELEASE.
            if client and client.claimed and client.pending is None and client.seq is not None:
                client.release()
        finally:
            if context is not None:
                context.__exit__(None, None, None)

    def _execute(self, operation, *args):
        from .spi_client.stm32_spi_gtb.client import Client, check_identity
        from .spi_client.stm32_spi_gtb.transport import Transport
        if operation == 'close':
            return self._close()
        try:
            if operation == 'connect':
                from .middle_board import shared_device
                self.error = ''
                protocol = Transport(None, mode='app')
                exchange = protocol.exchange
                def shared_exchange(request):
                    # Own the bus only for one complete request/response RPC.
                    # CS is selected by SharedDevice.transfer; restore the SPI
                    # settings and release the HAL lock before returning.
                    with (self.device_factory or shared_device)(self.target) as device:
                        protocol.device = device
                        try:
                            return exchange(request)
                        finally:
                            protocol.device = None
                protocol.exchange = shared_exchange
                self.client = Client(protocol)
                check_identity(self.client.sync())
                self.client.claim()
                return
            if self.client is None:
                raise RuntimeError(self.error or 'SPI未连接，请重新连接')
            if operation == 'exchange':
                packet, timeout_ms = args
                self.client.command(packet)
                return self._read(timeout_ms)
            if operation == 'read':
                return self._read(args[0])
            raise ValueError('Unknown SPI operation')
        except Exception as exc:
            self.error = str(exc)
            try:
                self._close()
            except Exception:
                pass
            raise
