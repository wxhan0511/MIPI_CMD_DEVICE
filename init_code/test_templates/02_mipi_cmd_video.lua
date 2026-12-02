-- 起始/结束均为Video模式；这是主机模式切换，不是单纯LP11暂停。
local C = require("test_templates.common")
local p = require("test_templates.profile")
local host = HalMipiDsiControl()
C.finally(function()
    for n = 1, p.rounds do
        host.set_command_mode(p.control)
        delay(p.settle_ms)
        for _, addr in ipairs(p.addresses) do C.read(host, addr, 1, 0, p.control) end
        host.set_video_mode(p.control)
        delay(p.settle_ms)
        print("CMD/VIDEO切换完成：" .. n .. "（画面恢复需实测）")
    end
end, function() host.set_video_mode(p.control) end)
