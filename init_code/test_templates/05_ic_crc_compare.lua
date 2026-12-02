local C = require("test_templates.common")
local p = require("test_templates.profile")
local cfg = assert(p.crc_profiles[p.ic], "尚未配置该IC的CRC读取规则")
assert(cfg.expected and #cfg.expected > 0, "请填写SA提供的CRC字节")
assert(#cfg.expected == #cfg.addresses - (cfg.discard_first and 1 or 0), "SA字节数与读取规则不一致")
assert(p.control == 0, "pause/resume只支持默认DSI0")
local host = HalMipiDsiControl()
local actual = {}
C.finally(function()
    host.pause_stream()
    delay(p.settle_ms)
    for i, addr in ipairs(cfg.addresses) do
        delay(p.read_gap_ms)
        local got = C.read(host, addr, 1, cfg.hs, p.control)
        if not (cfg.discard_first and i == 1) then actual[#actual + 1] = got[1] end
    end
    C.equal(actual, cfg.expected, p.ic .. " SA CRC比较")
end, function() host.resume_stream() end)
