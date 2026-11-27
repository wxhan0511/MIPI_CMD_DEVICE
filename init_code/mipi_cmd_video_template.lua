--[[参数集中在init_params；时序单位µs，等待单位ms，电压mV，限流mA。
playlist可按任意顺序混排folder/file/pattern；内建pattern使用现有图案生成接口。
]]
local cfg
local dsi = HalMipiDsiControl()
local playlist = {}
local runtime_print = print
local function print(...)
    if cfg and cfg.print_enabled then runtime_print(...) end
end

--[[初始化全部可配置参数。]]
function init_params()
    return {
        dsc           = {
            rate_mode       = "fixed", -- fixed固定速率；auto自动计算
            fixed_lane_kbps = 700000, -- 固定每lane速率，kbps
            pps             = {
                0x11, 0x00, 0x00, 0x89, 0x30, 0x80, 0x06, 0x40, 0x02, 0xD0, 0x00, 0x08, 0x01, 0x68, 0x01, 0x68,
                0x02, 0x00, 0x01, 0xB4, 0x00, 0x20, 0x00, 0x97, 0x00, 0x05, 0x00, 0x0C, 0x0D, 0xB7, 0x13, 0x12,
                0x18, 0x00, 0x10, 0xF0, 0x03, 0x0C, 0x20, 0x00, 0x06, 0x0B, 0x0B, 0x33, 0x0E, 0x1C, 0x2A, 0x38,
                0x46, 0x54, 0x62, 0x69, 0x70, 0x77, 0x79, 0x7B, 0x7D, 0x7E, 0x01, 0x02, 0x01, 0x00, 0x09, 0x40,
                0x09, 0xBE, 0x19, 0xFC, 0x19, 0xFA, 0x19, 0xF8, 0x1A, 0x38, 0x1A, 0x78, 0x1A, 0xB6, 0x2A, 0xF6,
                0x2B, 0x34, 0x2B, 0x74, 0x3B, 0x74, 0x6B, 0xF4, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
                0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
                0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            }, -- 128字节PPS；同时用于主机与面板
            subtract_value  = 15, -- 裕量
        }, -- DSC设置；压缩倍数从PPS解析
        images        = {
            mode     = "slideshow", -- slideshow轮播；fixed固定显示第一项
            rounds   = 3, -- 0一直切图，waitkey停止；正整数为轮数
            delay_ms = 1000, -- 每项显示时间，ms
            playlist = {
                {
                    type = "folder", -- folder目录；file单文件；pattern内建图
                    path = "", -- 图库相对路径；空字符串为根目录
                },
                {
                    type   = "pattern", -- folder目录；file单文件；pattern内建图
                    kind   = "colorbar", -- pattern类型：solid/colorbar/checker/grid/grayramp等
                    width  = 720, -- pattern宽度，像素
                    height = 1600, -- pattern高度，像素
                },
                {
                    type   = "pattern", -- folder目录；file单文件；pattern内建图
                    kind   = "checker", -- pattern类型：solid/colorbar/checker/grid/grayramp等
                    width  = 720, -- pattern宽度，像素
                    height = 1600, -- pattern高度，像素
                    cell   = 32, -- 方格或网格尺寸
                },
            }, -- 按此顺序展开目录、文件和pattern
        }, -- 显示列表，文件与pattern按playlist任意排序
        use_vesa      = true, -- true为VESA DSC；false为RGB
        power         = {
            limit_gear       = {1, 1, 1, 1, 1, 1, 1, 1}, -- 八路独立挡位；1=mA，0=µA
            limit_enable     = {1, 1, 1, 1, 1, 1, 1, 1}, -- 八路限流使能；本板共享硬件，仅支持全部0或全部1
            voltage_mv       = {2800, 1780, 6000, 6000, 2800, 1780, 6000, 6000}, -- 八路电压，mV；负压可填负值
            io_mv            = 1800, -- IO电平，mV
            current_ma       = {200, 200, 200, 200, 200, 200, 200, 200}, -- 八路限流值，mA
            en_sequence      = {
                {0, 0, 1, 0, 0, 0, 1, 0, 0},
                {10000, 0, 1, 0, 1, 0, 1, 0, 1},
                {20000, 0, 1, 1, 1, 0, 1, 1, 1},
            }, -- 每行{绝对微秒时刻,八路状态}；1开0关，至少间隔50µs
            disable_sequence = {}, -- 空表直接全部关闭；填写时用独立关断指令，格式同EN
        }, -- 八路顺序VCC/IOVCC/VSP/VSN/AVDD/VDD/ELVDD/ELVSS
        timing        = {
            v_bp         = 22, -- 垂直后肩
            h_fp         = 32, -- 水平前肩
            h_active     = 720, -- 有效宽度，像素
            v_active     = 1600, -- 有效高度，行
            v_sync       = 2, -- 垂直同步行数
            lanes        = 4, -- MIPI数据lane数量
            clock_khz    = 117468, -- 像素时钟，kHz
            h_sync       = 4, -- 水平同步宽度
            pixel_format = 0, -- 0为RGB888
            h_bp         = 36, -- 水平后肩
            flags        = 2561, -- DSI模式标志；2561视频模式
            v_fp         = 24, -- 垂直前肩，RGB/VESA共用
        }, -- 显示时序参数
        reset         = {
            pulse = {
                {0, 50},
                {1, 100},
            }, -- 每行{电平,保持毫秒}，上电后按顺序执行
        }, -- IC RESET配置
        wait          = {
            after_en_sequence_ms      = 50, -- EN时序执行后的等待，ms
            after_display_on_ms       = 120, -- 发送0x29后的等待，ms
            after_sleep_out_ms        = 200, -- 发送0x11后的等待，ms
            after_set_command_mode_ms = 100, -- 切换CMD后的等待，ms
            after_enter_lp11_ms       = 100, -- 进入LP11后的等待，ms
            after_resume_stream_ms    = 200, -- 恢复视频流后的等待，ms
        }, -- 各操作后的等待时间，ms
        print_enabled = true, -- true打印日志；false关闭本脚本print
    }
end

--[[面板初始化，最后恢复视频流。]]
function init_code()
    -- 在这里填写面板寄存器初始化及VESA PPS下发命令。
    assert(dsi.write_command(0x05, {0x11}), "退出睡眠命令发送失败")
    delay(cfg.wait.after_sleep_out_ms)
    print("已发送退出睡眠命令")
    assert(dsi.write_command(0x05, {0x29}), "开启显示命令发送失败")
    delay(cfg.wait.after_display_on_ms)
    print("已发送开启显示命令")
    dsi.resume_stream()
    delay(cfg.wait.after_resume_stream_ms)
end

--[[从PPS解析每分量位深和压缩后bpp，计算RGB压缩倍数。]]
function compression_ratio()
    local pps = cfg.dsc.pps
    assert(#pps == 128, "PPS必须为128字节")
    local bpc = math.floor(pps[4] / 16)
    local bpp = ((pps[5] % 4) * 256 + pps[6]) / 16
    assert(bpc > 0 and bpp > 0, "PPS位深或bpp无效")
    return bpc * 3 / bpp
end

--[[配置时序、PPS和速率。]]
function config_timing()
    local t = cfg.timing
    local v_fp = t.v_fp
    local timing = DisplayTiming(
        t.clock_khz, t.h_active, t.v_active,
        t.h_sync, t.h_bp, t.h_fp,
        t.v_sync, t.v_bp, v_fp,
        t.flags, t.pixel_format, t.lanes
    )
    local rgb_kbps = timing.calc_lane_rate(nil, "kbps")
    local lane_kbps = rgb_kbps
    if cfg.use_vesa then
        assert(cfg.dsc.rate_mode == "fixed" or cfg.dsc.rate_mode == "auto", "VESA速率模式必须为fixed或auto")
        assert(compression_ratio() > 0, "压缩倍数必须大于零")
        lane_kbps = cfg.dsc.rate_mode == "fixed" and cfg.dsc.fixed_lane_kbps or
            math.floor(rgb_kbps / compression_ratio()) - cfg.dsc.subtract_value
        assert(lane_kbps > 0 and lane_kbps % 1 == 0, "MIPI速率必须为正整数kbps")
        assert(#cfg.dsc.pps == 128, "DSC PPS 必须包含 128 字节")
        assert(cfg.dsc.pps[9] * 256 + cfg.dsc.pps[10] == cfg.timing.h_active and
               cfg.dsc.pps[7] * 256 + cfg.dsc.pps[8] == cfg.timing.v_active, "PPS 分辨率与显示时序不一致")
        assert(cfg.timing.clock_khz % 2 == 0, "RK3588 的 DSC 像素时钟必须为偶数 kHz")
        assert(dsi.configure_display(timing, 1, lane_kbps, cfg.dsc.pps),
               "DSC 显示配置失败")
        local actual = {}
        for byte in string.gmatch(assert(dsi.get_pps_hex(), "无法读取主机 PPS"), "%x%x") do
            actual[#actual + 1] = tonumber(byte, 16)
        end
        assert(#actual == 128, "主机 PPS 回读长度错误，必须为 128 字节")
        for i = 1, 128 do
            assert(actual[i] == cfg.dsc.pps[i], "主机 PPS 数据不一致，字节偏移：" .. (i - 1))
        end
    else
        assert(dsi.configure_display(timing, 0, timing.calc_lane_rate(nil, "kbps")),
               "RGB 显示配置失败")
    end
    local refresh_hz = t.clock_khz * 1000 /
        ((t.h_active + t.h_sync + t.h_bp + t.h_fp) * (t.v_active + t.v_sync + t.v_bp + v_fp))
    print(string.format("当前模式：%s", cfg.use_vesa and "VESA（DSC 压缩）" or "NO VESA（RGB888 非压缩）"))
    print(string.format("MIPI 配置速率：每通道 %.3f Mbps，共 %d 条通道", lane_kbps / 1000, cfg.timing.lanes))
    print(string.format("当前时序刷新率：%.3f Hz（按配置时序计算）", refresh_hz))
end

--[[批量配置电压、八路挡位与阈值；限流使能受共享硬件限制。]]
function config_power()
    assert(power.set_all_voltage(table.unpack(cfg.power.voltage_mv)) == 0, "批量电压设置失败")
    assert(power.set_levelshift_voltage(cfg.power.io_mv) == 0, "IO电平设置失败")
    assert(power.select_all_lim_gear(table.unpack(cfg.power.limit_gear)) == 0, "批量限流挡位设置失败")
    assert(power.set_all_current_limit(table.unpack(cfg.power.current_ma)) == 0, "批量限流值设置失败")
    assert(power.enable_all_lim(table.unpack(cfg.power.limit_enable)) == 0, "限流使能设置失败")
end

--[[展开播放列表，支持BMP/JPG/JPEG/PNG及任意pattern顺序。]]
function config_image()
    assert(cfg.images.mode == "fixed" or cfg.images.mode == "slideshow", "图片模式应为fixed或slideshow")
    assert(cfg.images.rounds >= 0 and cfg.images.rounds % 1 == 0, "轮数必须为非负整数")
    assert(cfg.images.delay_ms > 0, "显示时间必须大于0")
    playlist = {}
    for _, item in ipairs(cfg.images.playlist) do
        if item.type == "folder" then
            local names = assert(gui.list_images(item.path), "无法读取图库目录")
            for i = 1, #names do
                local name = tostring(names[i])
                local ext = name:lower():match("%.([^%.]+)$")
                if ext == "bmp" or ext == "jpg" or ext == "jpeg" or ext == "png" then
                    playlist[#playlist + 1] = {type="file", path=name}
                end
            end
        elseif item.type == "file" or item.type == "pattern" then
            playlist[#playlist + 1] = item
        else
            error("未知播放项类型：" .. tostring(item.type))
        end
    end
    assert(#playlist > 0, "播放列表没有有效图片或pattern")
end

--[[按项显示文件或自定义分辨率pattern。]]
function show_item(item)
    local result
    if item.type == "file" then
        result = gui.set_image(item.path, "fit")
    else
        local options = {}
        for key, value in pairs(item) do
            if key ~= "type" then options[key] = value end
        end
        result = gui.pattern(options)
    end
    assert(result and result.success, "显示失败：" .. tostring(item.path or item.kind))
end

--[[fixed保持第一项；rounds=0持续轮播，waitkey只停止轮播，下一次waitkey才下电。]]
function display_images()
    if cfg.images.mode == "fixed" then
        show_item(playlist[1])
        return
    end
    clear_slideshow_break()
    slideshow_session_begin()
    local ok, err = pcall(function()
        local round = 0
        while cfg.images.rounds == 0 or round < cfg.images.rounds do
            round = round + 1
            print(string.format("开始第%d轮，按waitkey停止切图", round))
            for _, item in ipairs(playlist) do
                if slideshow_break_requested() then return end
                show_item(item)
                if not delay_interruptible(cfg.images.delay_ms) then return end
            end
        end
    end)
    slideshow_session_end()
    clear_slideshow_break()
    if not ok then error(err) end
end

--[[执行上电及IC复位序列。]]
function power_on_code()
    dsi.enter_lp11()
    delay(cfg.wait.after_enter_lp11_ms)
    local status = power.set_en_sequence(cfg.power.en_sequence)
    assert(status == 0, "电源使能时序失败：" .. tostring(status))
    delay(cfg.wait.after_en_sequence_ms)
    for _, step in ipairs(cfg.reset.pulse) do
        dsi.ic_reset(step[1], step[2])
    end
end

--[[发送下电准备命令，然后同时关闭八路；可选使用MCU关断时序。]]
function power_off_code()
    dsi.write_command(0x29, {0xFF, 0x10})
    dsi.write_command(0x39, {0xFF, 0x28})
    delay(250)
    dsi.write_command(0x39, {0xFF, 0x10})
    delay(250)
    if #cfg.power.disable_sequence > 0 then
        local s = power.set_disable_sequence(cfg.power.disable_sequence)
        assert(s == 0, "关断时序执行失败")
    else
        assert(power.set_en_all(0,0,0,0,0,0,0,0) == 0, "关闭全部电源失败")
    end
end

--[[打印关键参数及电源时序。]]
function print_config()
    print("========== 本次点屏配置 ==========")
    print("图片显示模式：" .. (cfg.images.mode == "fixed" and "固定模式" or "轮播模式"))
    print(string.format("播放项：%d；轮数：%s；每项停留：%g ms", #cfg.images.playlist, cfg.images.rounds == 0 and "持续（waitkey停止）" or tostring(cfg.images.rounds), cfg.images.delay_ms))
    print("VESA：" .. (cfg.use_vesa and "已开启（DSC压缩）" or "未开启（RGB非压缩）"))
    if cfg.use_vesa then
        print(string.format("VESA压缩倍数：%g", compression_ratio()))
        if cfg.dsc.rate_mode == "fixed" then
            print(string.format("VESA速率模式：固定；每lane设定速率：%g kbps", cfg.dsc.fixed_lane_kbps))
        else
            print(string.format("VESA速率模式：自动；计算式：floor(RGB速率 / %g) - %g（减数直接参与计算，不换算）", compression_ratio(), cfg.dsc.subtract_value))
        end
    end
    local names = {"VCC", "IOVCC", "VSP", "VSN", "AVDD", "VDD", "ELVDD", "ELVSS"}
    local previous = {0, 0, 0, 0, 0, 0, 0, 0}
    local previous_us = 0
    local sequence = {}
    for index, step in ipairs(cfg.power.en_sequence) do
        if index > 1 or step[1] > 0 then
            sequence[#sequence + 1] = string.format("%gms", (step[1] - previous_us) / 1000)
        end
        local changes = {}
        for channel = 0, 7 do
            local value = step[channel + 2]
            if value ~= previous[channel + 1] then
                changes[#changes + 1] = string.format("%s %gmV %s", names[channel + 1], cfg.power.voltage_mv[channel + 1], value == 1 and "on" or "off")
            end
            previous[channel + 1] = value
        end
        sequence[#sequence + 1] = #changes > 0 and table.concat(changes, ", ") or "保持"
        previous_us = step[1]
    end
    print("电源时序：" .. table.concat(sequence, " → "))
    if cfg.power.limit_enable[1] == 1 or cfg.power.limit_enable[1] == true then
        local limits = {}
        for channel = 1, 8 do
            limits[channel] = tostring(cfg.power.current_ma[channel])
        end
        print("限流：[" .. table.concat(limits, ", ") .. "] mA")
    end
    print(string.format("IO电平：%gmV", cfg.power.io_mv))
    print("==================================")
end

--[[主流程。]]
function main()
    cfg = init_params()
    print_config()
    dsi.open_device()
    config_image()
    power_off_code()
    print("初始下电完成，按waitkey继续")
    breakpoint("初始下电完成，按waitkey继续")
    config_power()
    dsi.ic_reset(1, 0)
    config_timing()
    power_on_code()
    init_code()
    print("当前传输模式：VIDEO 视频模式；按waitkey切换到CMD命令模式")
    breakpoint("按waitkey切换到CMD命令模式")
    dsi.pause_stream()
    -- 在此填写面板端进入CMD的命令，按屏规格确定发送顺序。
    dsi.set_command_mode()
    delay(cfg.wait.after_set_command_mode_ms)
    print("已调用主机CMD切换接口，请确认面板状态；CMD刷新率由写帧频率和TE同步决定")
    -- 在此填写CMD显存写入/读寄存器测试；gui.set_image不等于CMD写帧。
    print("CMD测试阶段，按waitkey切回VIDEO视频模式")
    breakpoint("按waitkey切回VIDEO视频模式")
    -- 在此填写面板端返回VIDEO的命令。
    dsi.set_video_mode()
    config_timing()
    dsi.resume_stream()
    delay(cfg.wait.after_resume_stream_ms)
    print("已调用主机VIDEO切换接口并恢复视频流，请确认显示")
    display_images()
    print("显示已就绪，提示：按waitkey下电")
    breakpoint("按waitkey下电")
    power_off_code()
    print("已下电，脚本执行完成")
end

main()
