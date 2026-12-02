-- DP按显示IC reset理解，使用现有dsi.ic_reset；不是DisplayPort AUX。
-- Linux/Lua调用不是硬实时，reset_release_ms不代表精确的总线首包延迟。
local C = require("test_templates.common")
local p = require("test_templates.profile")
assert(#p.reset_operations > 0, "请填写复位释放后的读写操作")
local host = HalMipiDsiControl()
host.ic_reset(0, p.reset_low_ms)
host.ic_reset(1, p.reset_release_ms)
for _, op in ipairs(p.reset_operations) do
    if op.kind == "read" then
        local got = C.read(host, op.addr, op.count, op.hs, p.control)
        if op.expected then C.equal(got, op.expected, "reset后回读") end
    elseif op.kind == "write" then
        assert(host.write_command(op.data_type, op.data, p.control, op.hs), "reset后写失败")
    else error("未知操作：" .. tostring(op.kind)) end
end
