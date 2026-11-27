--[[
4.0名称(3101) 5.0名称
IOVCC : AVDD  
VDD(AVDD):VSP
VSP(VDDA):ELVDD
(elvdd):AVDD
(ELVSS):ELVSS

3101各路电压:
ELVDD 4.6
ELVSS -3.5
IOVCC:1.8
VDDA:3
AVDD:7.5
--]]

require("config_3101")
--[[
power.set_en_all(0,0,0,0,0,0,0,0)
delay(1000)
power.select_lim_gear(0,1)
power.set_current_limit(0,100)
power.select_lim_gear(1,1)
power.set_current_limit(0,100)
power.select_lim_gear(2,1)
power.set_current_limit(0,100)
power.select_lim_gear(3,1)
power.set_current_limit(0,100)
power.select_lim_gear(4,1)
power.set_current_limit(0,100)
power.select_lim_gear(5,1)
power.set_current_limit(0,100)
power.select_lim_gear(6,1)
power.set_current_limit(0,100)
power.select_lim_gear(7,1)
power.set_current_limit(0,100)
--]]
power.set_voltage(7,1900)--3101 iovcc
power.set_voltage(0,4800)--3101 ELVDD
power.set_voltage(3,3500)--3101 ELVSS
power.set_voltage(6,3100)--3101 VDDA
power.set_voltage(2,7500)--3101 AVDD
power.set_voltage(4,1800)
power.set_voltage(1,1800)
power.set_en(4,1)--iovcc

delay(500)
power.set_en(6,1)--vdda
delay(500)

power.set_en_all(0,1,1,1,1,1,1,1)