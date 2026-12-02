local C = require("test_templates.common")
local p = require("test_templates.profile")
local read, write = C.hook(p, "sram_read"), C.hook(p, "sram_write")
assert(p.sram_address and p.sram_address >= 0, "请填写可测试SRAM首地址")
assert(p.sram_length > 0 and p.sram_length % 1 == 0, "SRAM长度无效")
assert(p.sram_chunk > 0 and p.sram_chunk % 1 == 0, "分包长度无效")
for offset = 0, p.sram_length - 1, p.sram_chunk do
    local addr = p.sram_address + offset
    local size = math.min(p.sram_chunk, p.sram_length - offset)
    local original = C.bytes(read(addr, size))
    assert(#original == size, "SRAM备份读取失败")
    C.finally(function()
        for _, pattern in ipairs({0x00, 0xFF, 0x55, 0xAA}) do
            local bytes = {}
            for i = 1, size do bytes[i] = pattern end
            assert(write(addr, bytes) == true, "SRAM写入失败")
            C.equal(C.bytes(read(addr, size)), bytes, string.format("SRAM 0x%08X", addr))
        end
    end, function()
        assert(write(addr, original) == true, "SRAM恢复失败")
        C.equal(C.bytes(read(addr, size)), original, "SRAM恢复校验")
    end)
end
