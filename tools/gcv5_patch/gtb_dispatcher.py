"""GTB commands shared by TCP and USB CDC transports."""
from core.registry import command
from core.dispatchers._base import CommandError, ROLES_USER
from hal.hal_gtb import GtbBoard, GtbCommandError


class GtbCommandsMixin:
    def _gtb_call(self, method, params):
        target = 2 if method == 'clk1' else params.get('target', 1)
        if type(target) is not int or target not in (1, 2):
            raise CommandError('target must be 1 or 2', status=400)
        if method == 'clk1' and params:
            raise CommandError('clk1 takes no parameters; target is fixed at 2', status=400)
        if set(params) - {'target'}:
            raise CommandError('Only target is accepted; timeout is fixed at 1 second', status=400)
        power = self.hal.get('power')
        if power is None:
            raise CommandError('Power SPI HAL unavailable', status=503)
        try:
            board = GtbBoard(power)
            value = board.clk1() if method == 'clk1' else getattr(board, method)(target)
        except GtbCommandError as exc:
            return {'success': False, 'target': target, 'status': exc.status,
                    'command': exc.command, 'error': str(exc)}
        except TimeoutError as exc:
            raise CommandError(str(exc), status=504) from exc
        except (OSError, RuntimeError) as exc:
            raise CommandError(str(exc), status=502) from exc
        result = {'success': True, 'target': target, 'status': 0}
        if method == 'read_version':
            result['version'] = value
        return result

    @command('gtb_board.read_version', roles=ROLES_USER, lock='power',
             description='GTB B0 F1 version query')
    def _gtb_read_version(self, params, context):
        return self._gtb_call('read_version', params)

    @command('gtb_board.a_rst_b_clk2', roles=ROLES_USER, lock='power',
             description='GTB B0 F2 A_RST_B_CLK2')
    def _gtb_a_rst_b_clk2(self, params, context):
        return self._gtb_call('a_rst_b_clk2', params)

    @command('gtb_board.clk1', roles=ROLES_USER, lock='power',
             description='GTB B0 F3 CLK1')
    def _gtb_clk1(self, params, context):
        return self._gtb_call('clk1', params)
