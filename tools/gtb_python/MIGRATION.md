# 完整替代工作清单

## 已完成的调查

- [x] REA 安装、连接、实际读取目标。
- [x] 17 个程序集的身份、摘要和反编译项目保留。
- [x] 确认主程序是 .NET Framework CIL，元数据可完整读取。
- [x] 找到 USB/HID 64 字节报文结构及芯片 IDM 地址协议。
- [x] 找到 BinGen 的合并顺序、头部和 CRC 规则。
- [x] 找到触点和矩阵 CSV 格式，并验证原始日志。

## 原功能对应关系

路径相对于 `evidence/decompiled`。状态只表示已实现范围，不表示实机等价。

| 原模块 | Python / 状态 | 完整替代仍需 |
| --- | --- | --- |
| kernel/GenericHid/USBHID.cs | protocol.HidTransport | 原异步接收队列、插拔恢复、多接口匹配验证 |
| kernel/GTB/protocol.cs | protocol.py 部分 | 全部命令、长数据采集、升级和离线下载命令 |
| kernel/GTB/device.cs + device_N | devices.py 部分 | 每个芯片的固件/Flash/状态查询、DMA、完整错误恢复 |
| BinGen_Tool/FormMain.cs | bingen.py 核心 | 所有厂商文本解析器、完整批处理/命名行为 |
| GTB_Tool/FormMain.cs | gui.py 新界面 | 原工具页面路由、状态联动、设备热插拔 |
| GTB_Tool/FormDebug*.cs | 基础 HEX/寄存器入口 | 原脚本、循环测试、串口、完整命令面板 |
| GTB_Tool/FormReg.cs | 基础 IDM 入口 | 原寄存器表格、页切换、读改写及 chip-specific 行为 |
| GTB_Tool/User_RawData.cs | logs.py 离线数据 | 触控/Raw 数据实时采集、帧校验、切换状态机 |
| GTB_Tool/GLControlRenderer.cs 等 | Tk 离线热图/触点 | 原 3D/曲线/轨迹绘制与交互 |
| GTB_Tool/FormISP.cs | 未移植 | 烧录前置条件、擦除、分块写入、读取验证、失败恢复 |
| kernel/GTB/mp_test.cs + mp_test_N | 未移植 | 全部量产项目、判定规则、芯片特化 |
| GTB_Tool/FormMPTest*.cs / User_MPTest.cs | 未移植 | 多设备调度、重测、条码/SN、结果落盘 |
| GTB_Tool/FormDataAnalyze.cs | logs.py 部分输入 | 量产数据/晶圆批次统计、Excel 报表 |
| kernel/GTB/ini_config.cs | INI 文本编辑 | 全部字段类型、默认值、保存和联动约束 |
| GTB_Tool/FormWifi.cs / kernel/GTB/wifi.cs | 未移植 | Wi-Fi 配网、网络会话和断线处理 |
| GTB_Tool/FormUserData.cs | 未移植 | 用户区结构、编辑、校验、写入 |

## 实机验证入口

2026-11-13 首次枚举为空；用户连接设备后已识别一个 `8888:EFEF` HID 接口，
序列号 `0001A0000000`，实机读取版本 `0x1027`、ID `1`。
用户确认 GC7272、SPI、沿用速度索引 2，并授权将下列文件 HostDownload 到 RAM：
`D:\IC_FW\7272_TDDI_trunk_20250227_65156B2G5\GC7272.bin`。
该文件 65536 字节，SHA-256 为 `76aba61546571ecd414c3a53d51ab15cc46a5aa138da45f3b4b9a97918e45a65`。
随后已执行 GC7272 SPI RAM 下载，结果记录在
`evidence/download-20261113-145123-827048.json`：写入 65536 字节，回读 65536 字节完全一致，
SHA-256 与原文件匹配，1338 个写入包；校验后已 remap 并退出 IDM。
尚未验证启动后的固件版本、触点及其他应用功能；未写入 Flash。

用户断电重连后，已再次下载并全量校验：`evidence/download-20261113-150146-243978.json`。
随后的芯片硬件 CRC 验证通过：`evidence/crc-20261113-150212-407520.json`。
RAM 尾部 CRC、文件软件 CRC、芯片硬件 CRC 均为 `0x354CF33F`，全镜像硬件余数为 0；
检查结束已 remap/退出 IDM。
报点采集首条配置命令即发生 HID 写入返回 -1，清理停止命令同样失败，尚无有效采集帧。
后续设备枚举 15 秒内未完成；报点结论保持未验证，不能将其归因于固件功能。

随后重上电下载 `download-20261113-150721-412073.json` 和芯片 CRC
`crc-20261113-150728-462236.json` 再次通过。用户又用原 GTB_Tool 下载并确认正常报点后关闭工具。
Python 沿用现有配置（不选模式、不重配桥接）采集 30 秒，得到 1 帧 checksum 正确的无触点帧，
见 `evidence/touch-20261113-151314-219141.json`；没有动态坐标证据。
停止后再次启动出现 HID write -1，版本查询超时。原工具可工作的用户反馈与 Python 行为不一致，
当前排查重点为 Python 采集生命周期和传输实现；不能据此宣称触控固件异常。

继续时需记录：原工具的 IC 名称/索引、GTB 固件版本、所用 I2C/SPI 接口、设备枚举路径。
已有 INI 中 `IC_index=6`、`I2C_address=26`、`Interface_mode=1`、`Interface_speed=2`；
这些只是文件保存值，不代表当前实际接线或芯片身份。

先比较版本/ID及已知只读寄存器，再比较采集帧。通过这些检查后才能评估烧录和量产流程的等价性。
原 EXE 未启动，原安装目录未修改。
