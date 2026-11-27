# 点屏批量接口与连续背光更新

## 固件

- `A0 14`：八路使能状态统一通过一次锁存器写入生效，1开启、0关闭。
- `A0 32`：关断时序，编码与 `A0 2B` 完全相同。首事件0µs，至少间隔50µs，最多8行，最大1秒；每行都是八路完整状态，1开启、0关闭。名称不意味着自动全部下电。
- `A0 33`：八个float32小端限流阈值，按照VCC/IOVCC/VSP/VSN/AVDD/VDD/ELVDD/ELVSS顺序。旧服务使用的0x19实际为电阻测量，不可用于批量限流。
- 通道1背光采用连续互补PWM启动，不再走第一次更新中断即停止的有限脉冲接口。

## 服务与Lua

- 背光指令页统一位于`power`：`power.backlight_on(channel, status)`，status=1打开、0关闭，板端默认刻度10。使用新指令A0 34。旧set_backlight/set_backlight_cur/backlight_off及Lua别名、dispatcher入口已删除；板端旧A0 21/A0 2D处理也已删除，不保留兼容。

- `power.set_disable_sequence(events)`：返回0成功；完整状态、微秒时间。
- `power.set_all_voltage(v0,...,v7)`：八路电压mV；VSN/ELVSS规范为负值。
- `power.select_all_lim_gear(g0,...,g7)`：先校验全部参数再逐路配置；1=mA、0=µA。
- `power.set_all_current_limit(i0,...,i7)`：八路阈值。
- `power.enable_all_lim(e0,...,e7)`：只接受八路相同开关。硬件仅有共享`d_5 bit0`，不伪装支持独立使能；任何µA挡仍抑制共享限流。
- `gui.pattern(options)`：桥接现有`image.generate_pattern`，强制show=true/save=false，支持分辨率及图案参数。

模板中的`rounds=0`持续轮播，通过原有slideshow session/interruptible delay接收waitkey。停止切图后停在下电断点。
模板中的`print_enabled=false`仅关闭本脚本的print，不屏蔽服务日志或错误。
PPS压缩倍数由RGB的`3 * bits_per_component / bits_per_pixel`计算，不适用于未经适配的原生YUV模式。

2026-11-19 已通过设备升级，最新应用CRC32=0BE7F0EC，版本仍为0.0.0.1。实机新背光开关协议的两路关闭应答通过；背光持续点亮及各电源边沿尚需实物/示波器验证。
