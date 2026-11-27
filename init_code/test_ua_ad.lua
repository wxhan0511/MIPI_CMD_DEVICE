-- New Lua File
power.set_en_all(1,1,1,1,1,1,1,1)
-- 打印表头，方便查看数据
print("Volt(mV)\tCH0\tCH1\tCH2\tCH3\tCH4\tCH5\tCH6\tCH7")
-- 从 1000mV 遍历到 8000mV，步长 500mV
for volt = 1000, 8000, 500 do
    -- 遍历 0-7 通道设置电压
    for i = 0, 7 do
        power.set_voltage(i, volt)
    end
    -- 稍作延时，等待电源板输出和 AD 采样稳定
    -- 行首第一个数是设置的电压值
    local line_str = string.format("%d", volt)
    -- 遍历 0-7 通道读取 AD 值
    for i = 0, 7 do
        -- 接收底层返回的状态和数据
        local status, ad_val = power.read_ad_data(i, 1, 0)
        -- 尝试转换为数字，如果转换失败(返回nil)则默认给 0.0
        local num_val = tonumber(ad_val) or 0.0
        -- 将 AD 值追加到当前行，用制表符隔开，保留4位小数
        line_str = line_str .. string.format("\t%.4f", num_val)
    end
    -- 打印整行数据
    print(line_str)
end