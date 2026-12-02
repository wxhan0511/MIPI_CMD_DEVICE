# GTB 的 Lua USB 接口

本组接口位于网页 Lua 指令目录的 `gtb_board` 栏。它们复用 `/gtb/` 网页的 USB HID 协议。

**固件下载指通过 GTB 向目标芯片（例如 GC7272）下载固件，不是更新中间板 STM32 固件。**
`read_version(1/2)`、`a_rst_b_clk2(1/2)`、`clk1()` 仍走原有中间板 SPI 接口，不受这些 USB 接口替换。

## 示例

将 `GC7272_NS.bin` 放在 `/home/cat/gcv5_service/lua_scripts/` 内。子目录也可以，例如 `firmware/GC7272_NS.bin`。

```lua
local cfg = {bus="SPI", spi_mode=2, spi_clock="5.0MHz", i2c_speed="100K"}
gtb_board.usb_connect() -- 默认 VID=0x8888，PID=0xEFEF
-- 需要实际下载时再执行下一行；它会改变目标芯片固件。
-- gtb_board.download_firmware("GC7272_NS.bin", cfg)
local values = gtb_board.read_register(0x10, 1, 1, cfg)
print(string.format("寄存器: 0x%02X", values[1]))
-- 写寄存器会改变硬件状态，需要时再执行：
-- gtb_board.write_register(0x10, 1, 0x55, cfg)
print("FW CRC:", gtb_board.read_crc(cfg))
gtb_board.usb_disconnect()
```

## 接口

| Lua 调用 | 返回值 |
|---|---|
| `gtb_board.usb_connect([vid[, pid]])` | 成功 `true`；默认 `0x8888 / 0xEFEF`，选择首个匹配 HID |
| `gtb_board.usb_disconnect()` | 成功 `true`，可重复调用，不断开其他会话 |
| `gtb_board.download_firmware(path[, cfg])` | 下载完成且设备 CRC 与文件保存值一致才返回 `true` |
| `gtb_board.read_register(page_id, offset[, length[, cfg]])` | 长度 1..4，返回 Lua 数组，下标从 1 开始 |
| `gtb_board.write_register(page_id, offset, data[, cfg])` | 已完成现有写命令流程返回 `true`；不代表独立读回验证通过 |
| `gtb_board.read_crc([cfg])` | 8 位十六进制字符串，按现有网页 CRC 字节序 |

`cfg` 为 Lua table，所有字段可省略：

```lua
{bus="SPI", spi_mode=2, spi_clock="5.0MHz", i2c_speed="100K", no_check=false}
```

- `bus` 指 GTB 到目标芯片的 SPI/I2C，不是鲁班猫到 GTB 的连接方式；鲁班猫到 GTB 使用 USB HID。
- `spi_mode`：0..3。`spi_clock`：0.1MHz..25.6MHz，步进 0.1MHz。`i2c_speed`：100K/400K。
- `no_check=true` 只供 SPI 下载使用；I2C 不支持。CRC 最终确认仍必须通过。
- Page ID 与网页相同：0x10、0x20..0x28、0x3A、0x3B、0x3C；offset 从 1 开始。
- 路径相对 `config.LUA_SCRIPTS_DIR`（本机为 `lua_scripts`）解析。拒绝越界绝对路径、`../`、越界软链接、非 BIN、空文件和大于 4MiB 的文件。
- 所有调用同步等待，失败抛出 Lua 异常，可用 `pcall` 处理。支持脚本停止；停止后等待当前底层调用结束，不遗留后台烧写。
- 脚本结束、异常或停止时自动断开本脚本的 USB 连接。不同脚本之间不能保留此连接。
- 网页与 Lua 共用 USB 主机；Lua 占用期间网页修改操作会拒绝，状态读取仍可用。先断开网页会话，再由 Lua 连接。
- I2C CRC 沿用现有网页实现，其缓冲区布局仍有底层待核实项；未收到 CRC 会报错，不会当作成功。

新增代码未改变 HID 包格式及现有寄存器/下载协议。模拟测试不代表已在真实目标芯片完成烧写验证。
