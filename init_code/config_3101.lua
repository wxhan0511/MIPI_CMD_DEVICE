dsi = HalMipiDsiControl()
dsi.open_device()

-- Hardware Configuration
clk = 75000*2
h_active = 1080
v_active = 2400
h_sync = 4
h_bp = 80
h_fp = 80
v_sync = 4
v_bp = 7
v_fp = 21
flags = 2561
pixel_format = 0
lanes = 4
mipi_protocol = "MIPI_DPHY_Video"

-- Image List
images = {
    "8.bmp",
    "2.bmp",
    "3.bmp",
    "1.bmp",
    "4.bmp",
    "5.bmp",
    "6.bmp",
    "7.bmp",
    "9.bmp",
}

-- Power Configuration
VCC_EN = 1
VCC_VOLT = 6
VCC_CURR_LIMIT = 2
IOVCC_EN = 0
IOVCC_VOLT = 0
IOVCC_CURR_LIMIT = 0
VSP_EN = 0
VSP_VOLT = 0
VSP_CURR_LIMIT = 0
VSN_EN = 1
VSN_VOLT = 0
VSN_CURR_LIMIT = 0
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
config_timing()
dsi.resume_stream()