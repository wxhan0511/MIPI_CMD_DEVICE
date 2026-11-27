-- New Lua File
-- local s, d = meter.get_diode(29, 31)
-- print(d)
-- local s, r = meter.get_resistance(4, 12)
-- print(r)




-- local function measure_resistance(a, b)
--     local ok, s, r = pcall(function()
--         return meter.get_resistance(a + 1, b + 1)
--     end)

--     if ok then
--         print(string.format(
--             "电阻(CH%02d,CH%02d): status=%s, R=%s",
--             a, b, tostring(s), tostring(r)
--         ))
--     else
--         print(string.format(
--             "电阻(CH%02d,CH%02d): ERROR=%s",
--             a, b, tostring(s)
--         ))
--     end
-- end

-- for b = 0, 27 do
--     if b ~= 3 then
--         measure_resistance(3, b)
--     end
-- end

-- measure_resistance(1, 5)

-- for i = 1, 5 do
--     local ok, s, r = pcall(function()
--         return meter.get_resistance(4, 1) -- CH03与CH00，已加1
--     end)

--     if ok then
--         print(string.format(
--             "第%d次 CH03-CH00: status=%s, R=%s",
--             i, tostring(s), tostring(r)
--         ))
--     else
--         print(string.format("第%d次失败: %s", i, tostring(s)))
--     end
-- end

-- 参数已经加1：CH03 → 4，CH00 → 1
-- local ok, err = pcall(function()
--     meter.get_resistance(4, 1)
-- end)

-- if not ok then
--     print("诊断调用返回异常：" .. tostring(err))
-- end

-- print("请查看电源板串口，等待 RD10M END；期间不要重发测量。")


-- local ok, err = pcall(function()
--     meter.get_resistance(4, 1)
-- end)

-- if not ok then
--     print(tostring(err))
-- end

-- local function measure_resistance(a, b)
--     local ok, s, r = pcall(function()
--         return meter.get_resistance(a + 1, b + 1)
--     end)

--     if ok then
--         print(string.format(
--             "电阻(CH%02d,CH%02d) 新参数(%d,%d): status=%s, R=%s",
--             a, b, a + 1, b + 1, tostring(s), tostring(r)
--         ))
--     else
--         print(string.format(
--             "电阻(CH%02d,CH%02d) 新参数(%d,%d): ERROR=%s",
--             a, b, a + 1, b + 1, tostring(s)
--         ))
--     end
-- end

-- for b = 0, 27 do
--     if b == 3 then
--         print("电阻(CH03,CH03): 跳过同一引脚，新固件不支持")
--     else
--         measure_resistance(3, b)
--     end

--     -- 若需对应旧程序的 Delay(10)，在此调用你环境支持的10ms延时函数。
-- end

-- -- 旧设备 Get_Diode(28,30,1)
-- -- 对应新设备 meter.get_resistance(29,31)
-- measure_resistance(28, 30)

-- CH03–CH27
local s, r = meter.get_resistance(4, 28)
print(s, r)

