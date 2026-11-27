from hal.hal_power import HalPowerControl, StatusCode
from core.hal_proxy import LockedHalProxy
from core.lua_api_catalog import LUA_API
from threading import RLock
from lupa import LuaRuntime

p = object.__new__(HalPowerControl)
p._hw_lock = RLock()
packets = []
def exchange(header, payload, read_len):
    packets.append(payload)
    return StatusCode.OK, header + [0, 0x42] + payload + [0]*58
p._spi_exchange64 = exchange
lua = LuaRuntime()
lua.globals().power = LockedHalProxy(p, 'power')
lua.execute('assert(power.set_backlight(1,10)==0); assert(power.set_backlight(2,80)==0); assert(power.backlight_off(1)==0); assert(power.backlight_off(2)==0)')
assert packets == [[1,10], [2,80], [1,0], [2,0]]
for ch, level in [(0,10), (3,10), (1,-1), (2,81), (1,1.5), (1,float('nan')), (True,10)]:
    try:
        p.set_backlight(ch, level)
    except ValueError:
        pass
    else:
        raise AssertionError((ch, level))
p._spi_exchange64 = lambda *a, **kw: (StatusCode.OK, [0xA0,0x2D,0]+[0]*61)
assert p.set_backlight(1,10) == StatusCode.FAIL
assert any(g['group'] == '背光控制' for g in LUA_API)
print('PASS Lua: both channels, off, bounds, invalid old ACK, command catalog')
