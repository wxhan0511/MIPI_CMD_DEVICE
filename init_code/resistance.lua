local channels = {
    0, 1, 3, 7, 8, 9, 10, 11,
    12, 13, 14, 17, 18, 19, 16, 21,
    22, 23, 25, 26, 28, 29, 31, 32,
    34, 35, 37, 38
}

local function format_resistance(r)
    if type(r) ~= "number" then
        return tostring(r)
    elseif r ~= r then
        return "NaN ohm"
    elseif r == math.huge or r == -math.huge then
        return tostring(r) .. " ohm"
    elseif math.abs(r) >= 1000000 then
        return string.format("%.3f MΩ", r / 1000000)
    elseif math.abs(r) >= 1000 then
        return string.format("%.3f kΩ", r / 1000)
    else
        return string.format("%.3f Ω", r)
    end
end

local function measure_resistance(a, b)
    local label = string.format("电阻(CH%02d,CH%02d)", a, b)

    if a == b then
        print(label .. ": SKIP，同一引脚")
        return
    end

    local ok, status, value = pcall(function()
        return meter.get_resistance(a + 1, b + 1)
    end)

    if ok then
        print(string.format(
            "%s: %s, status=%s, raw_ohm=%s",
            label,
            format_resistance(value),
            tostring(status),
            tostring(value)
        ))
    else
        print(label .. ": ERROR=" .. tostring(status))
    end
end

print("===== 电阻交叉测试开始 =====")

for _, ch in ipairs(channels) do
    measure_resistance(3, ch)
    measure_resistance(ch, 5)
end

print("===== 电阻交叉测试结束 =====")