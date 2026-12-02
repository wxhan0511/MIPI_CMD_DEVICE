local M = {}

-- HAL read_command 返回 Python 的十六进制字符串列表，也兼容 Lua 数组。
function M.bytes(result)
    assert(result ~= nil, "读取返回 nil")
    local out = {}
    local function add(v)
        local n = tonumber(v)
        if not n then n = tonumber(tostring(v)) end
        assert(n and n >= 0 and n <= 255 and n % 1 == 0, "非法字节：" .. tostring(v))
        out[#out + 1] = n
    end
    if type(result) == "table" then
        for _, v in ipairs(result) do add(v) end
    else
        for v in python.iter(result) do add(v) end
    end
    return out
end

function M.hex(bytes)
    local out = {}
    for i, b in ipairs(bytes) do out[i] = string.format("%02X", b) end
    return table.concat(out, " ")
end

function M.equal(actual, expected, name)
    assert(#actual == #expected, name .. " 长度不一致")
    for i, value in ipairs(expected) do
        assert(actual[i] == value, string.format("%s 偏移%d 实测%02X 预期%02X",
            name, i - 1, actual[i], value))
    end
    print(name .. " PASS：" .. M.hex(actual))
end

-- cleanup 成功不掩盖原始错误；不吞掉用户停止脚本的异常。
function M.finally(body, cleanup)
    local ok, err = xpcall(body, function(e) return tostring(e) end)
    local clean_ok, clean_err = pcall(cleanup)
    if not ok then
        if not clean_ok then print("恢复失败：" .. tostring(clean_err)) end
        error(err, 0)
    end
    assert(clean_ok, clean_err)
end

function M.read(dsi, addr, count, hs, control)
    local bytes = M.bytes(dsi.read_command(0x06, addr, count, hs, control or 0))
    assert(#bytes == count, string.format("0x%02X 读取失败，期望%d字节，实际%d",
        addr, count, #bytes))
    print(string.format("DSI%d %s 0x%02X：%s", control or 0,
        hs == 1 and "HS" or "LP", addr, M.hex(bytes)))
    return bytes
end

function M.hook(cfg, name)
    assert(type(cfg[name]) == "function", "请在 profile.lua 配置 " .. name .. " 回调")
    return cfg[name]
end
return M
