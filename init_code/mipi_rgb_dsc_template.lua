-- MIPI DSI 通用点屏模板（RGB888 / VESA DSC）
-- 使用方法：填写 CONFIG、电源方案、屏厂初始化命令，再运行完整脚本。
-- 本文件是结构模板，不是任意屏幕都能直接使用的通用初始化代码。
-- 示例使用720x1600四lane；屏厂私有寄存器、供电顺序、PPS不能跨屏照搬。

local CONFIG = {
    use_dsc = false,          -- false=普通RGB视频；true=VESA DSC压缩视频
    pixel_clock_khz = 117468, -- 像素时钟，单位kHz，不是MIPI每lane速率
    width = 720,
    height = 1600,
    hsync = 4, hbp = 36, hfp = 32,
    vsync = 2, vbp = 22, vfp = 24,
    flags = 2561,            -- 示例值；按当前HAL/驱动定义和屏幕要求填写
    pixel_format = 0,        -- 当前接口的RGB888示例值
    lanes = 4,
    rgb_lane_kbps = nil,     -- nil=由DisplayTiming计算；也可填显式kbps值
    dsc_lane_kbps = 700000,  -- DSC示例700Mbps/lane；需按屏幕和主机要求配置
    gray = 128,             -- 首屏灰阶：0~255
    sleep_out_ms = 200,     -- 0x11之后等待时间，以屏幕规格为准
    display_on_ms = 120,    -- 0x29之后等待时间，以屏幕规格为准
}

-- 电源通道编号为电源板真实通道，并不是屏幕引脚名：
-- 0=VCC，1=IOVCC，2=VSP，3=VSN，4=AVDD，5=VDD，6=ELVDD，7=ELVSS。
-- 旧转换脚本中的“VCC→0/4”等仅是特定夹具映射，不能作为通用映射。
-- 下面只是“IOVCC+VCC”两路示例。按实际接线增加偏压等通道。
-- set_voltage使用当前HAL的mV参数约定；负压通道是否传幅值应核对接口。
local POWER_EXAMPLE = {
    voltages = {{1, 1800}, {0, 2800}},
    levelshift_mv = 1800,
    -- 每行：等待毫秒数，然后八路EN（VCC/IOVCC/VSP/VSN/AVDD/VDD/ELVDD/ELVSS）。
    -- 延时发生在这一行EN设置之后；示例先IO，再VCC。
    on = {
        {10, 0,1,0,0,0,0,0,0},
        {20, 1,1,0,0,0,0,0,0},
    },
    off = {
        {10, 0,1,0,0,0,0,0,0},
        {20, 0,0,0,0,0,0,0,0},
    },
}

-- DSC PPS必须使用屏厂确认、且与主机编码器兼容的128字节参数。
-- 字节示例（不是完整PPS，不能直接发送）：
--   11 00 00 89 30 80 06 40 02 D0 00 08 01 68 01 68 ...
-- 对应示例：DSC1.1、720x1600、slice宽360/高8、chunk 360字节。
-- 不要只改宽高：RC参数、slice相关参数等也需要重新计算/确认。
local DSC_PPS = {
    -- 在这里粘贴完整128字节，例如：0x11, 0x00, ...
}

local dsi = HalMipiDsiControl()

-- 当前DSI接口返回布尔成功值；不把“Lua中0为真”当作成功判断。
local function dsi_ok(result, operation)
    assert(result == true, operation .. " failed")
end

local function write_packet(data_type, bytes)
    dsi_ok(dsi.write_command(data_type, bytes),
           string.format("DSI type=0x%02X first=0x%02X", data_type, bytes[1] or 0))
end

-- DCS命令助手：无参数用0x05，一个参数用0x15，多参数用0x39。
-- 注意：write_command的第一个参数是DSI包类型，不是屏幕寄存器地址。
local function dcs(command, ...)
    local bytes = {command, ...}
    local packet_type = #bytes == 1 and 0x05 or (#bytes == 2 and 0x15 or 0x39)
    write_packet(packet_type, bytes)
end

-- 屏厂若要求Generic包，应明确使用write_packet而不是dcs：
-- write_packet(0x23, {0xFF, 0x10})          -- Generic short write，2字节
-- write_packet(0x29, {0xFF,0x55,0xAA,0x66}) -- Generic long write
-- dcs(0x35, 0x00)                         -- DCS TE开启示例
-- 三个例子仅说明调用方法，不会自动执行。

local function validate_pps()
    assert(#DSC_PPS == 128, "Fill the complete 128-byte DSC PPS first")
    for i = 1, 128 do
        local b = DSC_PPS[i]
        assert(type(b) == "number" and b >= 0 and b <= 255 and b % 1 == 0,
               "Invalid PPS byte " .. (i - 1))
    end
    local function u16(offset)
        return DSC_PPS[offset + 1] * 256 + DSC_PPS[offset + 2]
    end
    assert(u16(8) == CONFIG.width and u16(6) == CONFIG.height,
           "PPS picture size does not match timing")
    assert(u16(10) > 0 and u16(12) > 0 and u16(14) > 0,
           "Invalid PPS slice size or chunk size")
    -- 此项是当前RK3588方案的时钟约束，不是所有DSC主机的通用限制。
    assert((CONFIG.pixel_clock_khz * 1000) % 16 == 0,
           "Current RK3588 DSC path requires pixel clock divisible by 16 Hz")
end

local function verify_host_pps()
    local text = assert(dsi.get_pps_hex(), "Cannot read host PPS")
    local actual = {}
    for byte in string.gmatch(text, "%x%x") do
        actual[#actual + 1] = tonumber(byte, 16)
    end
    assert(#actual == 128, "Host PPS must contain 128 bytes")
    for i = 1, 128 do
        assert(actual[i] == DSC_PPS[i], "Host PPS mismatch at byte " .. (i - 1))
    end
end

local function configure_host()
    local c = CONFIG
    local timing = DisplayTiming(c.pixel_clock_khz, c.width, c.height,
        c.hsync, c.hbp, c.hfp, c.vsync, c.vbp, c.vfp,
        c.flags, c.pixel_format, c.lanes)
    if c.use_dsc then
        dsi_ok(dsi.configure_display(timing, 1, c.dsc_lane_kbps, DSC_PPS),
               "Configure DSC host")
        verify_host_pps()
    else
        local rate = c.rgb_lane_kbps or timing.calc_lane_rate(nil, "kbps")
        dsi_ok(dsi.configure_display(timing, 0, rate), "Configure RGB host")
    end
end

local function apply_power_steps(steps)
    for _, s in ipairs(steps) do
        -- power接口返回值应按部署版本协议检查，不能照搬DSI的布尔规则。
        power.set_en_all(s[2],s[3],s[4],s[5],s[6],s[7],s[8],s[9])
        delay(s[1])
    end
end

local function panel_reset()
    -- 示例：供电稳定后再复位；两个参数含义沿用当前HAL的MIPI/LCD RESET。
    -- 实际有效电平、脉宽、上电与复位关系必须以屏幕规格为准。
    dsi.set_reset(1, 1)
    delay(10)
    dsi.set_reset(0, 0)
    delay(20)
    dsi.set_reset(1, 1)
    delay(100)
end

local function panel_init_common()
    -- 填入两种模式共用的屏厂初始化：解锁、供电、GIP、gamma等。
    -- 示例：dcs(0x35, 0x00) -- 仅在屏幕要求TE时启用。
    -- 不在这里重复发送Sleep Out(0x11)/Display On(0x29)，主流程统一发送。
    error("Please fill panel_init_common() with your panel initialization")
end

local function panel_init_mode()
    if CONFIG.use_dsc then
        -- 填写屏厂指定的DSC使能和PPS下发方式。
        -- 方法A示意：屏厂私有寄存器分块写PPS；页号、寄存器、分块长度均依屏而定。
        -- 方法B示意：标准PPS包（仅限主机接口和屏端均支持时）：
        -- write_packet(0x0A, DSC_PPS)
        -- 标准PPS包载荷是PPS本身，不应无依据地在前面追加0x70。
        -- 这两种方式不能未经确认混用；PPS相同也不代表私有DSC配置可跨屏使用。
        error("Please fill panel DSC enable and PPS programming")
    else
        -- 填写屏厂的RGB模式/DSC关闭命令。
        -- 只有已确认硬复位默认关闭DSC时，这里才可以保持为空。
        -- 不沿用上一轮DSC状态，不在显示过程中仅切换use_dsc。
    end
end

local function panel_power_off()
    -- 示例DCS关屏流程；屏厂可能要求特殊关机命令或保持视频若干帧。
    -- pause_stream与关屏命令的先后关系也应按驱动及屏幕规格确定。
    dcs(0x28) -- Display Off
    delay(20)
    dcs(0x10) -- Sleep In
    delay(120)
    apply_power_steps(POWER_EXAMPLE.off)
end

local function run()
    -- 先检查PPS，避免填错参数后才开始上电。
    if CONFIG.use_dsc then validate_pps() end
    dsi.open_device()
    power.set_en_all(0,0,0,0,0,0,0,0)
    delay(100)
    for _, item in ipairs(POWER_EXAMPLE.voltages) do
        power.set_voltage(item[1], item[2])
    end
    power.set_levelshift_voltage(POWER_EXAMPLE.levelshift_mv)
    configure_host()
    dsi.enter_lp11()
    delay(100)
    apply_power_steps(POWER_EXAMPLE.on)
    panel_reset()
    panel_init_common()
    panel_init_mode()
    dcs(0x11)
    delay(CONFIG.sleep_out_ms)
    dcs(0x29)
    delay(CONFIG.display_on_ms)
    -- 两种模式均可送普通RGB灰阶；DSC模式由主机编码器实时压缩。
    -- 预压缩.bin是另一条数据路径，不应直接与此灰阶示例混用。
    local result = gui.set_color(CONFIG.gray, CONFIG.gray, CONFIG.gray)
    assert(result and result.success, "Set gray image failed")
    dsi.resume_stream()
    delay(200)
    print(CONFIG.use_dsc and "DSC display ready" or "RGB display ready")
    print("Continue at breakpoint will power off the panel")
    breakpoint()
    panel_power_off()
end

-- Lua异常时尝试关闭输出并保留原始错误；整机掉电/崩溃时此清理无法执行。
local ok, err = pcall(run)
if not ok then
    local off_ok, off_err = pcall(function()
        power.set_en_all(0,0,0,0,0,0,0,0)
    end)
    if not off_ok then print("Power-off cleanup raised error: " .. tostring(off_err)) end
    error(err)
end
