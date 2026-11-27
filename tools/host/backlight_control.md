# 两路背光 Lua 控制

上电GPIO初始化即将PE12、PA3保持低电平，收到非零设置后才启动PWM。
通道1=LED/TIM1_CH3N/PE12；通道2=BIASI/TIM2_CH4/PA3。

```lua
assert(power.set_backlight(1, 10) == 0)
assert(power.set_backlight(2, 10) == 0)
delay(1000)
assert(power.backlight_off(1) == 0)
assert(power.backlight_off(2) == 0)
```

level为整数0..80，0关闭，沿用原PWM控制刻度，并非标定mA或百分比。
通道1共用TIM1测频资源；设置背光会切换该定时器的用途。
SPI请求A0 2D channel level，成功应答A0 2D 00 42 channel level。
旧固件没有签名时返回失败。旧A0 21仍控制第一路，零值改为关闭。
上电关闭和实物亮度需烧录新版固件后验证。
