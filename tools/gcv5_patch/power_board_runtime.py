"""Route power-board operations to the process that owns the HAL."""
import io
import threading

from core.power_board_update import PB_FLASH_MAX, PowerBoardUpdateError

_operation_lock = threading.Lock()


class RemotePowerBoardUpdater:
    def __init__(self, gateway):
        self.gateway = gateway

    def _call(self, method, **kwargs):
        from core.dispatchers._base import CommandError
        try:
            return self.gateway.rpc('control', dict(
                kind='power_board', method=method, **kwargs))
        except CommandError as exc:
            raise PowerBoardUpdateError(str(exc)) from exc

    def get_state(self):
        return self._call('get_state')

    def read_running_version(self):
        return self._call('read_running_version')

    def save_bin(self, stream, filename):
        data = stream.read(PB_FLASH_MAX + 1)
        if len(data) > PB_FLASH_MAX:
            raise PowerBoardUpdateError('固件文件超过 512KB')
        return self._call('save_bin', data=data, filename=filename)

    def start_update(self, path=None):
        return self._call('start_update', path=path)

    def start_restore(self):
        return self._call('start_restore')


def get_power_board_updater():
    from web.extensions import get_dispatcher
    from core.power_board_update import get_power_board_updater as local_updater
    dispatcher = get_dispatcher()
    if callable(getattr(dispatcher, 'rpc', None)):
        return RemotePowerBoardUpdater(dispatcher)
    return local_updater()


def handle_power_board(request, engine):
    """Called only in runtime_worker, sharing its HAL and admission policy."""
    from core.power_board_update import get_power_board_updater as local_updater
    from core.runtime_policy import RuntimeBusy
    method = request.get('method')
    if method not in {'get_state', 'save_bin', 'read_running_version',
                      'start_update', 'start_restore'}:
        raise ValueError('Unsupported power-board operation')
    with _operation_lock:
        updater = local_updater()
        if method == 'get_state':
            return updater.get_state()
        if method == 'save_bin':
            return updater.save_bin(io.BytesIO(request['data']), request['filename'])
        # Reserve hardware for the entire update, including its background thread.
        with engine._admission_lock, engine.policy.lock:
            if (engine.policy.maintenance or engine.policy.active_calls or
                    any(getattr(engine, s + '_running') for s in engine.LUA_SLOTS)):
                raise RuntimeBusy('请先结束 Lua 任务或硬件操作，再操作电源板更新')
            gui = engine.hal_objs.get('gui')
            if gui and (gui.loop_status().get('running') or
                        gui.slideshow_status().get('running')):
                raise RuntimeBusy('请先停止图片轮播，再操作电源板更新')
            engine.policy.maintenance = True

        def release():
            with engine._admission_lock, engine.policy.lock:
                engine.policy.maintenance = False

        asynchronous = False
        try:
            if method == 'read_running_version':
                return updater.read_running_version()
            if method == 'start_update':
                updater.start_update(request.get('path'))
            else:
                updater.start_restore()
            thread = updater._thread

            def wait_finished():
                try:
                    thread.join()
                finally:
                    release()

            threading.Thread(target=wait_finished, daemon=True,
                             name='power-board-maintenance').start()
            asynchronous = True
            return None
        finally:
            if not asynchronous:
                release()
