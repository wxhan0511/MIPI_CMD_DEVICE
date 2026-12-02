-- 所有测试共用的面板参数。复制你的已验证点屏函数到对应回调，不能 require
-- main_*.lua：现有脚本结尾自动执行 main()，会引入 breakpoint/自动下电。
return {
    control = 0,
    rounds = 3,
    settle_ms = 100,
    read_gap_ms = 50,
    addresses = {0x14, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B},
    -- 写命令需填写面板支持的寄存器；不默认改面板寄存器。
    writes = {}, -- { {data_type=0x39, data={寄存器,值}, read_addr=寄存器, expected={值}} }
    -- 帧率必须填写面板/驱动支持的值，不预置任意频率。
    fps_list = {}, original_fps = nil, fps_hold_ms = 1000,
    ic = "GC7278",
    crc_profiles = {
        GC7278 = {
            -- 沿用 crc_read_7278.lua；首个0x14只作预读，不参与比较。
            addresses = {0x14,0x14,0x15,0x16,0x17,0x18,0x19,0x1A,0x1B},
            discard_first = true, hs = 1,
            expected = nil, -- SA给出的8字节，按0x14..0x1B顺序；不是固件CRC32。
        },
        -- 其他IC需添加实际CRC地址、预读规则及SA结果，不能套用7278地址。
    },
    reset_low_ms = 10, reset_release_ms = 1,
    reset_operations = {}, -- {kind="read",addr=0x0A,count=1,hs=0}
    -- 写项：{kind="write",data_type=0x39,data={...},hs=0}
    firmware_path = "", sram_address = nil, sram_length = 256, sram_chunk = 32,
    on_ms = 1000, off_ms = 1000,

    -- 以下是本模板的适配回调，不是虚构的 gcv5 API。
    -- tp_read(addr,count) -> 字节列表；tp_write(addr,bytes) -> true
    -- tp_cases = {{addr=..., data={...}}}
    tp_cases = {},
    -- set_fps(hz) -> true；read_fps() -> 实测/驱动回读Hz；fps_tolerance=0.5
    fps_tolerance = 0.5,
    -- fw_prepare(path) -> true（在这里完成文件存在、型号/大小等校验）
    -- fw_program(path) -> true；fw_verify(path) -> true；fw_finish() -> true
    -- sram_read(address,count) -> 字节列表；sram_write(address,bytes) -> true
    -- setup() -> true：config_power + config_timing，参考 用户模板.lua
    -- power_on() -> true：power_on_code + init_code（含恢复视频流）
    -- check_panel() -> true：读ID/状态等判定，不能仅打印成功
    -- power_off() -> true：power_off_code，保留本面板下电时序
}
