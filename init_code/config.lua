dsi = HalMipiDsiControl()
dsi.open_device()

-- Hardware Configuration
clk = 117468
h_active = 720
v_active = 1600
h_sync = 4
h_bp = 36
h_fp = 32
v_sync = 2
v_bp = 22
v_fp = 340
flags = 0
pixel_format = 0
lanes = 4
mipi_protocol = "MIPI_DPHY_Video"

-- Image List
images = {
    "8.bmp",
    "3.bmp",
    "0.bmp",
    "012.bmp",
    "012_pixels_450x1920.bmp",
    "015.bmp",
    "042.bin",
    "043.ppm.bmp",
    "1.jpg",
    "111.bmp",
    "4.bmp",
    "5.bmp",
    "6.bmp",
    "7.bmp",
    "9.bmp",
    "GC7278_Trunk.bin",
    "c.bmp",
    "gauss_rand_var_sel3_res1080x2408.dsc",
    "gauss_rand_var_sel3_res1080x2408_1080x2408.bin",
    "ptn_colorbar_720x1600.png",
    "ptn_solid_128_128_128_720x1600.png",
    "ptn_solid_255_255_255_720x1600.png",
    "red_1080x2408_1080x2408.bin",
    "test1.PNG",
}

-- Power Configuration
VCC_EN = 1
VCC_VOLT = 6
VCC_CURR_LIMIT = 2
IOVCC_EN = 1
IOVCC_VOLT = 0
IOVCC_CURR_LIMIT = 0
VSP_EN = 0
VSP_VOLT = 0
VSP_CURR_LIMIT = 100
VSN_EN = 1
VSN_VOLT = 0
VSN_CURR_LIMIT = 100
AVDD_EN = 0
AVDD_VOLT = 0
AVDD_CURR_LIMIT = 0
VDD_EN = 0
VDD_VOLT = 0
VDD_CURR_LIMIT = 0
ELVDD_EN = 0
ELVDD_VOLT = 0
ELVDD_CURR_LIMIT = 0
ELVSS_EN = 0
ELVSS_VOLT = 0
ELVSS_CURR_LIMIT = 0

local current_image_num = 1
function loop_image()
    drm.show_image(images[current_image_num])
    current_image_num = current_image_num + 1
    if current_image_num > #images then
        current_image_num = 1
    end
end

function config_timing()
    print("config", clk, h_active, v_active, h_sync, h_bp, h_fp, v_sync, v_bp, v_fp, flags, pixel_format, lanes)
    timing = DisplayTiming(clk, h_active, v_active, h_sync, h_bp, h_fp, v_sync, v_bp, v_fp, flags, pixel_format, lanes)
    dsi.set_timing(timing)
    dsi.enter_lp11()
end

function config_power_value()
    power:set_voltage("VCC", VCC_VOLT or 0);        power:set_current_limit("VCC", VCC_CURR_LIMIT or 0)
    power:set_voltage("IOVCC", IOVCC_VOLT or 0);    power:set_current_limit("IOVCC", IOVCC_CURR_LIMIT or 0)
    power:set_voltage("VSP", VSP_VOLT or 0);        power:set_current_limit("VSP", VSP_CURR_LIMIT or 0)
    power:set_voltage("VSN", VSN_VOLT or 0);        power:set_current_limit("VSN", VSN_CURR_LIMIT or 0)
    power:set_voltage("AVDD", AVDD_VOLT or 0);      power:set_current_limit("AVDD", AVDD_CURR_LIMIT or 0)
    power:set_voltage("VDD", VDD_VOLT or 0);        power:set_current_limit("VDD", VDD_CURR_LIMIT or 0)
    power:set_voltage("ELVDD", ELVDD_VOLT or 0);    power:set_current_limit("ELVDD", ELVDD_CURR_LIMIT or 0)
    power:set_voltage("ELVSS", ELVSS_VOLT or 0);    power:set_current_limit("ELVSS", ELVSS_CURR_LIMIT or 0)
end

--[[
function config_power_en()
    power:set_power_en("VCC", VCC_EN or 0)         
    delay(10)                                      
    power:set_power_en("IOVCC", IOVCC_EN or 0)     
    delay(10)                                      
    power:set_power_en("VSP", VSP_EN or 0)         
    delay(10)                                      
    power:set_power_en("VSN", VSN_EN or 0)         
    delay(10)                                      
    power:set_power_en("AVDD", AVDD_EN or 0)       
    delay(10)                                      
    power:set_power_en("VDD", VDD_EN or 0)         
    delay(10)                                      
    power:set_power_en("ELVDD", ELVDD_EN or 0)     
    delay(10)                                      
    power:set_power_en("ELVSS", ELVSS_EN or 0)     
    delay(10)                                      
end
--]]