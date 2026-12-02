# 点屏测试模板

参考 `用户模板.lua`、`mipi_cmd_video_template.lua` 和
`7278_HK_BOE/crc_read_7278.lua`。新增文件不修改原点屏脚本。

将整个 `test_templates` 文件夹放在 Lua 模块搜索路径下（通常为设备
`lua_scripts/init_code/`），编辑 `profile.lua`，再运行所需入口。
多个入口共享配置；修改配置后若运行环境缓存 require，需要重建 Lua
执行环境或清除 `package.loaded['test_templates.profile']` 再加载。

| 入口 | 用途 | 配置状态 |
|---|---|---|
|01_mipi_hs_lp_register.lua|MIPI HS/LP读写|已实现HAL调用；写入项按IC填写|
|01b_tp_register.lua|TP读写及恢复|需要连接实际TP传输回调|
|02_mipi_cmd_video.lua|CMD/VIDEO切换|已实现HAL调用，要求起始为Video|
|03_mipi_fps.lua|帧率切换和回读|需填写合法帧率及实际热切换/回读接口|
|04_dp_reset_register.lua|显示IC reset后立即读写|需填写复位参数及寄存器列表|
|05_ic_crc_compare.lua|IC CRC与SA结果比较|提供7278读取顺序；SA结果及其他IC规则待填|
|06_fw_program.lua|IC FW准备/烧录/校验/退出|需接实际IC烧录接口|
|07_sram_rw.lua|分块备份、四种码型写读、恢复|需填SRAM窗口与实际读写回调|
|08_power_cycle.lua|重复上下电并检查面板|复用已验证点屏配置、初始化及下电函数|

## 接口语义

MIPI使用已核对的方法：
`read_command(type, address, count, hs_en, control)` 和
`write_command(type, bytes, control, hs_en)`，两者参数顺序不同。
返回的Python十六进制字符串列表会转成数字再比较。
`pause_stream()`为LP11路径；`set_command_mode()`才显式改变模式标志。
模式切换接口没有可靠的布尔返回值，模板不会伪造“硬件状态已验证”。

CRC模板沿用7278脚本的重复0x14预读，默认丢弃第一次结果。这是模板约定，
需按IC/SA定义确认；未把8字节结果假定为单个CRC32，也未反转字节序。
比较前须点亮与SA结果对应的同一图案，匹配分辨率、RGB/DSC及CRC取样位置。

## 衔接你的点屏代码

`setup`放入`config_power()`及`config_timing()`；`power_on`放入
`power_on_code()`及`init_code()`；`power_off`沿用`power_off_code()`。
不要在这些回调里调用包含breakpoint/轮播/自动下电的完整`main()`。
现有电源API成功状态为0，适配回调应判断成功后显式`return true`；
现有点屏函数若不返回值，直接执行后再返回true，内部保留原assert。

TP、烧录、SRAM、帧率回调是模板适配接口，不是声称设备已有同名Lua API。
远端GTB具有Python烧录命令构造器，但不能据此直接假定Lua已暴露烧录接口。
尚需IC型号、总线/目标板、SRAM窗口和SA CRC表才能接成具体芯片的即用脚本。

DP暂按显示IC复位理解；如指DisplayPort，需要改用AUX/DP专用接口。
reset后的快速操作是Lua顺序调用，不承诺微秒级硬实时。
模板未在实物执行；异常会尝试恢复视频/寄存器或下电，进程被强制结束时
Lua清理回调不能保证执行。
