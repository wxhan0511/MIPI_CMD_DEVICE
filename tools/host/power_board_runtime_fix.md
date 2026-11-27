# 电源板更新：独立硬件进程兼容修复

## 故障原因

`EXECUTION_BACKEND=process` 时，`runtime_worker` 已持有 gpiochip1 line14。
旧的 `/power_board/*` 路由在 Web 进程创建 `PowerBoardUpdater`，重复申请
ready GPIO，导致上传返回 `[Errno 16] Device or resource busy`。

## 部署

在 gcv5_service 目录中：

1. 备份 `core/runtime_worker.py` 和 `web/routes/power_board.py`。
2. 将本仓库 `tools/gcv5_patch/power_board_runtime.py` 安装为
   `core/power_board_runtime.py`。
3. 应用 `tools/host/gcv5_service_power_board_runtime.patch`（`patch -p1`）。
4. 使用服务虚拟环境、服务用户运行
   `PYTHONPATH=. venv/bin/python /path/to/test_power_board_runtime.py`。
5. 确认任务空闲后重启 `gcv5.service`。

路由通过现有私有 IPC 调用硬件进程，上传二进制有 512KB 上限。
版本查询、升级、还原沿用 runtime maintenance 准入机制；后台升级线程退出后
释放 maintenance，期间状态轮询继续可用。legacy 模式仍使用原本的本地升级器。

## 192.168.10.167 部署记录

- 原文件备份：`/home/cat/gcv5_backups/power-board-runtime-20261105/`。
- 5 项测试通过，3 个修改/新增 Python 模块语法检查通过。
- 服务重启后状态查询正常，版本读取为 `0.0.0.1`。
- 实际 HTTP 路由前缀为 `/power_board/`，不含 `/api`。
- 用户随后上传 524288 字节固件并启动升级，状态进入 `erase`；
  升级期间再次上传正确被拒绝。
- 最终状态 `done`、`ok=true`、100%，版本 `0.0.0.1`，文件及 FLASH CRC
  均为 `785DAC22`，升级成功。
