-- New Lua File
dsi.pause_stream()

delay(100)
local addresses = {
    0x14, 0x14, 0x15, 0x16, 0x17,
    0x18, 0x19, 0x1A, 0x1B
}

for _, addr in ipairs(addresses) do
    delay(50)
    local result = dsi.read_command(0x06, addr, 1, 1)

    -- Python list → Lua table
    local bytes = {}
    if result ~= nil then
        for value in python.iter(result) do
            bytes[#bytes + 1] = tostring(value)
        end
    end

    if #bytes > 0 then
        print(string.format(
            "地址 0x%02X，返回值: %s",
            addr, table.concat(bytes, ", ")
        ))
    else
        print(string.format(
            "地址 0x%02X，读取失败（返回空数组）",
            addr
        ))
    end
end
delay(100)
dsi.resume_stream()