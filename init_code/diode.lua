-- New Lua File
local channels = {
    0, 1, 3, 7, 8, 9, 10, 11,
    12, 13, 14, 17, 18, 19, 16, 21,
    22, 23, 25, 26, 28, 29, 31, 32,
    34, 35, 37, 38
}

local function measure_diode(a, b)
    local label = string.format("二极管(CH%02d,CH%02d)", a, b)

    if a == b then
        print(label .. ": SKIP，同一引脚")
        return
    end

    local ok, status, value = pcall(function()
        return meter.get_diode(a + 1, b + 1)
    end)

    if ok then
        -- 原样打印API返回值，避免上层已换算单位时重复乘1000。
        print(string.format(
            "%s: value=%s, status=%s",
            label,
            tostring(value),
            tostring(status)
        ))
    else
        print(label .. ": ERROR=" .. tostring(status))
    end
end

print("===== 二极管正反向交叉测试开始 =====")

for _, ch in ipairs(channels) do
    measure_diode(5, ch)
    measure_diode(ch, 5)
end

print("===== 二极管正反向交叉测试结束 =====")