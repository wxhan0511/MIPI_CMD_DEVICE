local C = require("test_templates.common")
local p = require("test_templates.profile")
local set = C.hook(p, "set_fps")
local read = C.hook(p, "read_fps")
assert(#p.fps_list > 0 and p.original_fps, "请填写测试帧率及原始帧率")
C.finally(function()
    for n = 1, p.rounds do
        for _, hz in ipairs(p.fps_list) do
            assert(set(hz) == true, "帧率切换失败：" .. hz)
            delay(p.fps_hold_ms)
            local actual = assert(tonumber(read()), "帧率回读失败")
            assert(math.abs(actual - hz) <= p.fps_tolerance, "帧率回读超差")
            print(string.format("轮次%d 目标%.3fHz 回读%.3fHz", n, hz, actual))
        end
    end
end, function() assert(set(p.original_fps) == true, "恢复原始帧率失败") end)
