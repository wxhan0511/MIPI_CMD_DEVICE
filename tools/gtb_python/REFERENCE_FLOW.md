# Lubancat 报点 flow 对照

用户指定的可用实现：`D:\pyproject\Lubancat_Touch_reporting`。
这份源码为当前报点流程的优先依据，原目录未修改。

## 已确认差异

1. `web_host.py:802–829` 对 SPI 使用独立 `build_touch_report_commands`。
   `usb_cmd.py:1240–1259` 的 Demo 选择 report_type=2，动态长度 0x04C1。
   先前 `touch.py` 选择 report_type=0、长度0x41，不能视为同一 flow。
2. 原 Demo 为18条初始化命令，包含 F1/F2/F0、GPIO、时钟、debug/INT、E1、SPI设置、feedback及mode select。
   先前省略了多个初始化步骤。
3. `HidTransport.exchange`（web_host.py:273–288）每次写入后读取64字节回复，超时50ms；
   `Host.send` 再间隔2ms。先前配置命令多为连续 write，不读回复。
4. `usb_cmd.py:233–256` 停止为18次FD FF E0、一次FA普通总线模式命令、一次40 FA 04 00。
   `Host.stop_touch` 每包 exchange 后等待10ms。先前停止序列不同。
5. 旧拼包器只支持56+9；参考 Demo 是1217字节，必须使用匹配的多包解析器。

## 当前验证入口

```powershell
.\.venv\Scripts\python.exe verify_reference_touch.py --seconds 30
```

直接导入参考项目的 `usb_cmd` 构造器、`apply_interface_config` 与 `TouchParser`，
使用相同顺序、读回复及等待规则。保留严格HID写入失败检查和原始TX/RX。
不会下载固件或进入IDM。该入口依赖参考目录存在。

注意：参考解析器的矩阵提交计数不是逐字节checksum验证结果，不应混称为已校验报文。

首次执行在第一条F1版本请求即失败，尚未执行新报点序列：
`evidence/reference-touch-20261113-152351-419886.json`。
hidapi错误来自 `hid_write/WaitForSingleObject`，错误码0x3E5（重叠I/O进行中）。
这只能证明该次USB写操作未完成，不能证明原因是固件或接线，也不能证明新flow已经实机通过。
此前芯片硬件CRC0x354CF33F已验证；动态报点仍待连接恢复后测试。
