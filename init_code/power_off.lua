--[[
    dsi.write_command(0x29,{0xFF,0x10})
    dsi.write_command(0x03,{0x28})
    delay (1200)

    dsi.write_command(0x03,{0x10})
    delay (1200)

    dsi.enter_lp11()
    power:set_en(0, 0)
    power:set_en(1, 0)
    power:set_en(2, 0)
    power:set_en(3, 0)
    power:set_en(4, 0)
    power:set_en(5, 0)
    power:set_en(6, 0)
    power:set_en(7, 0)
dsi.set_reset(0)
--]]

power.set_en_all(0,0,0,0,0,0,0,0)
