--[[用户点屏模板：公共功能来自全局库；本文件中的同名函数覆盖默认实现。]]
local template = require("veas_no_vesa_点屏模板").new()
local _ENV = template

--[[初始化参数，按面板修改。]]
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
            en_sequence      = {
                {0, 0, 1, 0, 0, 0, 1, 0, 0},
                {10000, 0, 1, 0, 1, 0, 1, 0, 1},
                {20000, 0, 1, 1, 1, 0, 1, 1, 1},
            }, -- 每行{绝对微秒时刻,八路状态}；1开0关，至少间隔50µs
            current_ma       = {200, 200, 200, 200, 200, 200, 200, 200}, -- 八路限流值，mA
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

--[[面板初始化，末尾恢复视频流。]]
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

--[[配置显示时序与MIPI速率。]]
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

--[[电源上电与IC复位。]]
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

--[[电源下电流程。]]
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

--[[用户主流程，公共功能从全局库调用。]]
function main()
    cfg = init_params()
    print_config()
    dsi.open_device()
    config_image()
    power_off_code()
    print("初始下电完成，按waitkey继续")
    breakpoint("初始下电完成，按waitkey继续")
    config_power()
    config_timing()
    power_on_code()
    init_code()
    display_images()
    print("显示已就绪，提示：按waitkey下电")
    breakpoint("按waitkey下电")
    power_off_code()
    print("已下电，脚本执行完成")
end

main()
