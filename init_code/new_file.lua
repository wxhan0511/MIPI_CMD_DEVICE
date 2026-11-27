-- New Lua File
-- local status, raw = power.read_ad_data(5, 1, 0)
-- assert(status == 0)
-- print(raw)
power.set_voltage(5,5000)
assert(power.select_lim_gear('VDD', 0) == 0) -- VCC 切换到 μA 档
-- assert(power.select_lim_gear('IOVCC', 1) == 0) -- IOVCC 切换到 mA 档