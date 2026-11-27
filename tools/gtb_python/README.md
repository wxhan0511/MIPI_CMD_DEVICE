# GTB Tool Python 移植

目标：逐步完整替代 `GTB_Tool_20260202_1_最新版本`。**当前为 0.1 阶段版本，不是原工具的完整替代品。**

此目录包含可运行的 Python 桌面程序、源自反编译结果的协议/算法实现、离线测试和本地分析证据。
Python 功能模块不调用原来的 EXE 或 .NET DLL。

## 启动

本机已创建 `.venv` 并安装 `hidapi 0.15.0`。双击：

```text
D:\Project\MIPI_Cmd_Device\tools\gtb_python\run_gtb.bat
```

或在当前目录执行：

```powershell
.\.venv\Scripts\python.exe -m gtb_port gui
```

其他电脑使用 Python 3.10+（GUI 需要 tkinter）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m gtb_port
```

离线 BIN、报文、日志功能只使用标准库；HID 通信才需要 `hidapi`。

## 当前能力

| 功能 | 状态 |
| --- | --- |
| 桌面界面、后台任务、错误显示 | 新建 Tk 界面，非原 WinForms 界面逐像素复制 |
| GTB HID 枚举/连接，版本及 ID 请求 | 已实机读取 `8888:EFEF`：版本 `0x1027`、ID `1` |
| I2C/SPI 数据报文、普通寄存器读写、调试 HEX | 已移植并用模拟收发验证 |
| 总线地址/速度、GPIO 等报文 | 已实现，见 `PROTOCOL.md` |
| 设备索引 0–13 的 IDM 读写和寄存器/DDI 地址映射 | 已移植，覆盖范围见 `DEVICES.md` |
| IDM 进入/退出 | 具体设备索引和条件见 `DEVICES.md` |
| BIN 7 种合并模式、3 种 IC 长度规则、CRC32/MPEG-2 | 已移植，原始 FW/BL 内部 CRC 仅读取，不做校验 |
| DP 初始化文本 | 支持 plain、SSD_SEND 以及 9 种厂商格式；Gaotong-lk/Taisite/Guoyu-RGB 等尚未支持 |
| Demo 触点、Raw/Base/Diff/CB CSV | 已解析实际日志，GUI 支持逐帧矩阵热图/触点查看 |
| INI | 提供文本打开/另存为；未移植全部设置语义和界面联动 |
| 实时触控/Raw 数据采集与绘图 | 尚未移植完整采集状态机 |
| GC7272 RAM HostDownload | 已在 SPI/速度索引2 实机写入 64 KiB，全量回读一致，完成 remap/退出 IDM；见 `DOWNLOAD.md` |
| Flash 擦写、其他芯片下载、离线烧录 | 尚未移植完整流程 |
| MP 量产测试、各芯片测试阈值、报告 | 尚未移植 |
| Wi-Fi/TCP、串口、OpenGL 轨迹、用户数据页 | 尚未移植 |

原工具包含约 24 万行反编译 C#，导出源码成功不意味着其中全部功能已转换。
HID 枚举、版本及 ID 已通过实机验证；其余通信流程的覆盖以下载记录为准，离线测试不代表全部固件版本兼容性或超时恢复已验证。

### 界面用法

1. **通信 / 寄存器**：扫描 GTB → 选择接口 → 连接 → 版本/ID。普通寄存器访问与芯片 IDM 是两种不同协议。
2. **芯片 IDM**：输入原工具的 IC 索引、IDM 地址和总线参数。读写使用绝对地址；不会自动执行进入 IDM。
3. **BIN 生成**：选择 IC 和合并模式，填入该模式所需文件。输出保存为独立 BIN；不执行烧录。
4. **日志**：打开原程序 CSV。默认矩阵形状为原样本的 32 行 × 18 列，可修改。滑块选择帧。
   同时有触点和矩阵的日志优先显示矩阵；触点坐标按日志范围缩放，非真实物理尺寸。
5. **INI 文本**：支持 UTF-8/UTF-16/GB18030 读取，另存为 Win32 INI 支持的带 BOM UTF-16。

## 命令行

### 本次 GC7272 RAM 下载

已执行成功，记录：`evidence/download-20261113-145123-827048.json`。
写入和回读均为 65536 字节，1338 个 SPI 写入包，SHA-256 与所选文件一致。
已执行 remap 并退出 IDM；未验证触控等启动后功能。RAM 下载不等同于 Flash 持久化写入。

本次使用的命令（再次运行会再次下载）：

```powershell
.\.venv\Scripts\python.exe download_gc7272.py "D:\IC_FW\7272_TDDI_trunk_20250227_65156B2G5\GC7272.bin" --settings "D:\GC上位机\GTB_TOOL\GTB_Tool_20260202_1_最新版本\GTBsetting.ini" --serial "0001A0000000"
```

该执行入口限定本次镜像 SHA-256、GC7272、SPI 和指定序列号，输出逐次下载记录。

在此目录运行（可以用 `.venv\Scripts\python.exe` 替代 `python`）：

```powershell
# 枚举 GTB；只在明确选择接口后读取其版本/ID
python -m gtb_port devices
python -m gtb_port identity --index 0

# 无硬件报文预览
python -m gtb_port packets "01 02 03" --interface SPI

# CRC-32/MPEG-2，不是 zlib 的反射 CRC32
python -m gtb_port crc firmware.bin

# 固件尾部长度/版本/存储 CRC 信息
python -m gtb_port bin-info firmware.bin --kind fw --ic 1

# DP-only BIN；输出路径必须不存在
python -m gtb_port merge --mode 2 --dp init.txt --format plain --output dp.bin

# FW+BL+DP
python -m gtb_port merge --mode 6 --ic 1 --fw fw.bin --bl bl.bin --dp init.txt --output merged.bin

# 原程序 CSV 分析
python -m gtb_port log-info "path\Raw_20260901_163923_SPI_4.5MHZ.csv" --shape 32 18 --strict
```

DP plain 示例（按十六进制解释）：

```text
FF 10
B0 01 02
```

合并模式：`0 FW`、`1 BL`、`2 DP`、`3 FW+BL`、`4 FW+DP`、`5 BL+DP`、`6 FW+BL+DP`。
IC：`0 GC7274C0`、`1 GC7275`、`2 GC7276`。这些是 **BinGen 的索引**，不是设备插件 0–13 的索引。

## 安装的逆向工具

- REA `6.9.0`：`%LOCALAPPDATA%\Programs\REA`
- REA 专用 Node.js `24.22.3`：同目录 `node_modules\node-win-x64\bin\node.exe`
- 快捷命令：`%LOCALAPPDATA%\Programs\REA\rea.cmd`
- ILSpyCmd `9.1.0.7988`：同目录 `ilspy\package\tools\net8.0\any\ilspycmd.dll`
- OpenCode 配置：`%USERPROFILE%\.config\opencode\opencode.json`
- 官方 setup 自动备份：同目录 `opencode.json.rea.backup`
- 工作流：`%USERPROFILE%\.agents\skills\reverse-engineer-anything`

REA 已实际连接并读取目标。`doctor --client opencode` 报告 `healthy: true`；
`environment_healthy: false` 表示未配备所有可选分析引擎，.NET 静态分析不依赖这些引擎。
当前桌面构建实测使用官方 setup 生成的 MCP 配置可连接；切换文档中的嵌套结构时连接消失，已恢复有效配置。

官方教程：<https://rea.tools/get-started/>。

## 证据与复现

- `evidence/manifest.json`：17 个目标程序集的 SHA-256、大小和原路径。
- `evidence/*.rea.json`：REA 的完整程序集身份报告，包含各自 Evidence ID。
- `evidence/decompiled/`：主程序、BinGen、kernel、device_0–13 的逐类型 C# 和资源。
- `PROTOCOL.md`、`DEVICES.md`、`LOGS.md`：源码位置、报文格式和移植边界。
- `MIGRATION.md`：完整替代的功能清单与剩余工作。

主程序 SHA-256：`38030667965cdb47c178bd706d502017a5231aa2a034413bf7cff4df75bb5eae`。
程序集版本 `1.0.1.34`，实际 TargetFrameworkAttribute 为 `.NETFramework,Version=v4.5`。
EXE.config 中的 v4.0 启动配置不等于程序集编译目标框架。

本地证据/反编译产物默认被此目录的 `.gitignore` 忽略，仍保存在磁盘上。
重新采集身份报告：

```powershell
python collect_evidence.py "D:\GC上位机\GTB_TOOL\GTB_Tool_20260202_1_最新版本"
```

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

测试覆盖协议字节、分包边界、应答错误、CRC 已知向量、BIN 布局、设备序列、实际 CSV 节选和 CLI。
已验证 GUI 可构建及离线报文预览。没有将真实硬件等价性当作已通过项。
