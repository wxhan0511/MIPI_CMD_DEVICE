"""Tk desktop for the implemented workflows; visual layout is a new design."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import queue
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import bingen
from .devices import DeviceClient
from .logs import load_log
from .protocol import (GTBClient, HidTransport, Interface, data_packets,
                       i2c_address_packet, speed_packet)


class App(ttk.Frame):
    def __init__(self, root):
        super().__init__(root, padding=10)
        self.pack(fill="both", expand=True)
        self.root = root
        self.transport = None
        self.client = None
        self.devices = []
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.events = queue.Queue()
        self.busy = False
        self.closed = False
        self.status = tk.StringVar(value="未连接设备 · 离线功能可用")
        ttk.Label(self, text="GTB Python — 逆向移植工作台", font=("Microsoft YaHei UI", 16)).pack(anchor="w")
        ttk.Label(self, text="当前为部分功能移植版：基础通信 / BIN 生成 / 日志查看。完整量产、烧录流程尚未完成。").pack(anchor="w", pady=5)
        self.tabs = ttk.Notebook(self)
        self.tabs.pack(fill="both", expand=True)
        self._communication_tab()
        self._idm_tab()
        self._bin_tab()
        self._settings_tab()
        self._log_tab()
        ttk.Label(self, textvariable=self.status).pack(anchor="w", pady=5)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(50, self._poll)

    def tab(self, name):
        frame = ttk.Frame(self.tabs, padding=10)
        self.tabs.add(frame, text=name)
        return frame

    def row(self, parent):
        frame = ttk.Frame(parent)
        frame.pack(fill="x", pady=4)
        return frame

    def field(self, parent, title, default, width=12):
        ttk.Label(parent, text=title).pack(side="left", padx=(0, 4))
        value = tk.StringVar(value=default)
        ttk.Entry(parent, textvariable=value, width=width).pack(side="left", padx=(0, 12))
        return value

    def button(self, parent, label, callback):
        def guarded():
            try:
                callback()
            except Exception as exc:
                messagebox.showerror("操作失败", str(exc), parent=self.root)
        ttk.Button(parent, text=label, command=guarded).pack(side="left", padx=3)

    def _submit(self, function, callback=None):
        if self.busy:
            raise RuntimeError("上一项操作尚未完成")
        self.busy = True
        self.status.set("处理中…")
        def run():
            try:
                self.events.put((True, function(), callback))
            except Exception as exc:
                self.events.put((False, exc, None))
        self.executor.submit(run)

    def _poll(self):
        if self.closed:
            return
        try:
            success, result, callback = self.events.get_nowait()
        except queue.Empty:
            pass
        else:
            self.busy = False
            if success:
                try:
                    if callback:
                        callback(result)
                    self.status.set("操作完成" + (" · 已连接 GTB" if self.client else " · 离线"))
                except Exception as exc:
                    messagebox.showerror("结果显示失败", str(exc), parent=self.root)
            else:
                self.status.set("操作失败")
                messagebox.showerror("操作失败", str(result), parent=self.root)
        self.root.after(50, self._poll)

    def _communication_tab(self):
        frame = self.tab("通信 / 寄存器")
        row = self.row(frame)
        self.device_choice = ttk.Combobox(row, state="readonly", width=55)
        self.device_choice.pack(side="left")
        self.button(row, "扫描 GTB", self.scan)
        self.button(row, "连接", self.connect)
        self.button(row, "断开", self.disconnect)
        row = self.row(frame)
        self.interface = ttk.Combobox(row, values=("I2C", "SPI"), state="readonly", width=8)
        self.interface.set("I2C")
        self.interface.pack(side="left", padx=4)
        self.i2c_address = self.field(row, "I2C 地址 (hex)", "26")
        self.speed = self.field(row, "原始速度索引", "2")
        self.button(row, "应用总线参数", self.configure_bus)
        self.button(row, "版本 / ID", self.identity)
        row = self.row(frame)
        self.register = self.field(row, "寄存器地址 (hex)", "0000")
        self.read_length = self.field(row, "读取字节数", "4")
        self.button(row, "读寄存器", self.read_register)
        self.button(row, "写寄存器", self.write_register)
        ttk.Label(frame, text="发送数据 (hex) · 普通寄存器协议，不等同于芯片 IDM 访问").pack(anchor="w")
        self.hex_input = scrolledtext.ScrolledText(frame, height=5)
        self.hex_input.pack(fill="x")
        row = self.row(frame)
        self.button(row, "离线报文预览", self.preview)
        self.button(row, "发送数据", self.write_data)
        self.button(row, "调试 HEX", self.debug_data)
        self.output = scrolledtext.ScrolledText(frame, height=16, state="disabled")
        self.output.pack(fill="both", expand=True)

    def show(self, value):
        self.output.configure(state="normal")
        self.output.insert("end", str(value) + "\n")
        self.output.see("end")
        self.output.configure(state="disabled")

    def scan(self):
        def display(devices):
            self.devices = devices
            self.device_choice["values"] = [f"{i}: {d.get('product_string') or 'GTB'} | {d.get('serial_number') or ''} | interface {d.get('interface_number', '?')}" for i, d in enumerate(devices)]
            if devices:
                self.device_choice.current(0)
            else:
                self.device_choice.set("")
            self.show(f"发现 {len(devices)} 个 HID 接口 (8888:EFEF)")
        self._submit(HidTransport.enumerate, display)

    def connect(self):
        if self.transport:
            raise RuntimeError("请先断开当前连接")
        index = self.device_choice.current()
        if index < 0:
            raise ValueError("请扫描并选择 GTB 接口")
        path = self.devices[index]["path"]
        def done(transport):
            self.transport = transport
            self.client = GTBClient(transport, timeout_ms=1000)
            self.show("GTB HID 已连接；尚未验证芯片通信")
        self._submit(lambda: HidTransport(path), done)

    def disconnect(self):
        if not self.transport:
            return
        transport = self.transport
        def done(_):
            self.client = self.transport = None
            self.show("已断开")
        self._submit(transport.close, done)

    def need_client(self):
        if not self.client:
            raise RuntimeError("请先连接设备")
        return self.client

    def get_data(self):
        return bytes.fromhex(self.hex_input.get("1.0", "end"))

    def get_interface(self):
        return Interface[self.interface.get()]

    def identity(self):
        client = self.need_client()
        self._submit(lambda: f"版本: 0x{client.get_version():04X}, ID: {client.get_id()}", self.show)

    def configure_bus(self):
        client = self.need_client()
        packets = [i2c_address_packet(int(self.i2c_address.get(), 16)), speed_packet(self.get_interface(), int(self.speed.get()))]
        def work():
            for packet in packets:
                client.transport.write(packet)
            return "总线参数命令已发送（无应答确认）"
        self._submit(work, self.show)

    def read_register(self):
        client, interface = self.need_client(), self.get_interface()
        address, length = int(self.register.get(), 16), int(self.read_length.get())
        self._submit(lambda: client.read_register(interface, address, length), lambda value: self.show(value.hex(" ").upper()))

    def write_register(self):
        client, interface = self.need_client(), self.get_interface()
        address, data = int(self.register.get(), 16), self.get_data()
        self._submit(lambda: client.write_register(interface, address, data), lambda _: self.show("寄存器写入完成"))

    def write_data(self):
        client, interface, data = self.need_client(), self.get_interface(), self.get_data()
        self._submit(lambda: client.write_data(interface, data), lambda _: self.show("数据写入完成"))

    def debug_data(self):
        client, data = self.need_client(), self.get_data()
        self._submit(lambda: client.send_debug(data), lambda _: self.show("调试数据已发送（无应答确认）"))

    def preview(self):
        for packet in data_packets(self.get_interface(), self.get_data()):
            self.show(packet.hex(" ").upper())

    def file_field(self, parent, title):
        row = self.row(parent)
        value = self.field(row, title, "", width=65)
        def browse():
            path = filedialog.askopenfilename(parent=self.root)
            if path:
                value.set(path)
        self.button(row, "选择文件", browse)
        return value

    def _idm_tab(self):
        frame = self.tab("芯片 IDM")
        ttk.Label(frame, text="使用通信页已连接的 GTB 和总线参数。IDM 读写及进入/退出流程支持索引 0–13。\n不会自动进入 IDM；请输入原工具的设备索引和正确地址。", justify="left").pack(anchor="w")
        row = self.row(frame)
        self.chip_index = self.field(row, "设备索引", "6", 5)
        self.idm_address = self.field(row, "IDM 地址 (hex)", "26", 8)
        self.button(row, "进入 IDM", lambda: self.idm_operation("enter"))
        self.button(row, "退出 IDM", lambda: self.idm_operation("exit"))
        row = self.row(frame)
        self.idm_register = self.field(row, "绝对地址 (hex)", "40000090")
        self.idm_length = self.field(row, "读取长度", "4", 8)
        self.button(row, "读绝对地址", lambda: self.idm_operation("read"))
        self.button(row, "写绝对地址", lambda: self.idm_operation("write"))
        ttk.Label(frame, text="写入 HEX 数据").pack(anchor="w")
        self.idm_data = scrolledtext.ScrolledText(frame, height=5)
        self.idm_data.pack(fill="x")
        self.idm_output = scrolledtext.ScrolledText(frame, height=20, state="disabled")
        self.idm_output.pack(fill="both", expand=True)

    def idm_operation(self, operation):
        device = DeviceClient(self.need_client(), int(self.chip_index.get()), self.get_interface(),
                              i2c_address=int(self.i2c_address.get(), 16))
        address = int(self.idm_register.get(), 16)
        if operation == "enter":
            idm, speed = int(self.idm_address.get(), 16), int(self.speed.get())
            work = lambda: device.enter_idm(idm, speed=speed)
        elif operation == "exit":
            i2c = int(self.i2c_address.get(), 16)
            work = lambda: device.exit_idm(i2c)
        elif operation == "read":
            length = int(self.idm_length.get())
            work = lambda: device.read_idm(address, length)
        else:
            data = bytes.fromhex(self.idm_data.get("1.0", "end"))
            work = lambda: device.write_idm(address, data)
        def done(value):
            text = value.hex(" ").upper() if isinstance(value, bytes) else "命令流程完成"
            self.idm_output.configure(state="normal")
            self.idm_output.insert("end", f"{operation}: {text}\n")
            self.idm_output.configure(state="disabled")
        self._submit(work, done)

    def _bin_tab(self):
        frame = self.tab("BIN 生成")
        row = self.row(frame)
        self.ic = ttk.Combobox(row, values=bingen.IC_NAMES, state="readonly", width=15)
        self.ic.current(1)
        self.ic.pack(side="left")
        self.mode = ttk.Combobox(row, values=("0 FW", "1 BL", "2 DP", "3 FW+BL", "4 FW+DP", "5 BL+DP", "6 FW+BL+DP"), state="readonly", width=20)
        self.mode.current(6)
        self.mode.pack(side="left", padx=10)
        self.dp_format = ttk.Combobox(row, values=bingen.DP_TEXT_FORMATS, state="readonly", width=15)
        self.dp_format.set("plain")
        self.dp_format.pack(side="left")
        self.fspi = self.field(row, "FSPI (hex)", "F0", width=6)
        self.fw = self.file_field(frame, "FW BIN")
        self.bl = self.file_field(frame, "BL BIN")
        self.dp = self.file_field(frame, "DP 文本")
        ttk.Label(frame, text="DP plain 示例：FF 10  或  B0 01 02\n生成时只读取所选合并模式需要的文件。FW/BL 长度校验，不校验原文件内的 CRC。", justify="left").pack(anchor="w", pady=12)
        row = self.row(frame)
        self.button(row, "生成 BIN…", self.generate_bin)
        self.button(row, "计算文件 CRC…", self.calculate_crc)
        self.bin_result = tk.StringVar()
        ttk.Label(frame, textvariable=self.bin_result, wraplength=800).pack(anchor="w", pady=15)

    def generate_bin(self):
        mode, ic, fmt, fspi = self.mode.current(), self.ic.current(), self.dp_format.get(), int(self.fspi.get(), 16)
        selected = bingen.MERGE_COMPONENTS[mode]
        paths = {key: Path(value.get()) for key, value in (("fw", self.fw), ("bl", self.bl), ("dp", self.dp)) if key in selected}
        output = filedialog.asksaveasfilename(parent=self.root, defaultextension=".bin", filetypes=[("BIN", "*.bin")])
        if not output:
            return
        if Path(output).resolve() in [p.resolve() for p in paths.values()]:
            raise ValueError("输出不能覆盖输入文件")
        def work():
            kwargs = {key: path.read_bytes() for key, path in paths.items() if key != "dp"}
            if "dp" in paths:
                kwargs["dp_records"] = bingen.encode_dp_records(bingen.parse_dp_text(paths["dp"].read_text(encoding="utf-8-sig"), fmt))
            data = bingen.merge_bin(mode, ic_index=ic, fspi_mode=fspi, **kwargs)
            Path(output).write_bytes(data)
            return f"已生成 {output}\n{len(data)} 字节 · CRC32/MPEG-2: {bingen.crc32(data):08X}"
        self._submit(work, self.bin_result.set)

    def calculate_crc(self):
        path = filedialog.askopenfilename(parent=self.root)
        if path:
            self._submit(lambda: f"{path}\nCRC32/MPEG-2: {bingen.crc32(Path(path).read_bytes()):08X}", self.bin_result.set)

    def _settings_tab(self):
        frame = self.tab("INI 文本")
        row = self.row(frame)
        self.button(row, "打开 INI", self.open_ini)
        self.button(row, "另存为…", self.save_ini)
        ttk.Label(frame, text="文本编辑器；尚未移植原工具全部字段联动和量产参数验证。").pack(anchor="w")
        self.ini_text = scrolledtext.ScrolledText(frame)
        self.ini_text.pack(fill="both", expand=True)

    def open_ini(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("INI", "*.ini"), ("All", "*.*")])
        if path:
            raw = Path(path).read_bytes()
            if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
                text = raw.decode("utf-16")
            else:
                try:
                    text = raw.decode("utf-8-sig")
                except UnicodeDecodeError:
                    text = raw.decode("gb18030")
            self.ini_text.delete("1.0", "end")
            self.ini_text.insert("1.0", text)

    def save_ini(self):
        path = filedialog.asksaveasfilename(parent=self.root, defaultextension=".ini")
        if path:
            # Win32 GetPrivateProfileString supports a UTF-16LE BOM.
            Path(path).write_text(self.ini_text.get("1.0", "end-1c"), encoding="utf-16")

    def _log_tab(self):
        frame = self.tab("日志")
        row = self.row(frame)
        self.button(row, "打开 CSV 日志", self.open_log)
        self.log_rows = self.field(row, "矩阵行数", "32", 5)
        self.log_columns = self.field(row, "列数", "18", 5)
        self.log_summary = tk.StringVar(value="原始 CSV 的离线回放；触点坐标自动缩放，非面板物理尺寸。")
        ttk.Label(frame, textvariable=self.log_summary, wraplength=850).pack(anchor="w")
        self.log_slider = tk.Scale(frame, from_=0, to=0, orient="horizontal", command=self.render_log)
        self.log_slider.pack(fill="x")
        self.log_canvas = tk.Canvas(frame, height=300, background="#15202b")
        self.log_canvas.pack(fill="both", expand=True)
        self.log_data = None
        self.log_text = scrolledtext.ScrolledText(frame, height=8)
        self.log_text.pack(fill="both", expand=True)

    def open_log(self):
        path = filedialog.askopenfilename(parent=self.root, filetypes=[("CSV", "*.csv")])
        if not path:
            return
        shape = int(self.log_rows.get()), int(self.log_columns.get())
        def done(log):
            self.log_data = log
            self.log_summary.set(f"{Path(path).name} · 触点帧 {len(log.touch_frames)} · 矩阵帧 {len(log.matrix_frames)} · 格式问题 {len(log.issues)}")
            frames = log.matrix_frames or log.touch_frames
            self.log_slider.configure(to=max(0, len(frames) - 1))
            self.log_slider.set(0)
            self.log_text.delete("1.0", "end")
            self.log_text.insert("end", json.dumps(log.summary(), ensure_ascii=False, indent=2))
            for issue in log.issues[:100]:
                self.log_text.insert("end", f"\nLine {issue.line}: {issue.message}")
            if len(log.issues) > 100:
                self.log_text.insert("end", "\n… 仅显示前 100 个格式问题 …")
            self.render_log("0")
        self._submit(lambda: load_log(path, expected_shape=shape), done)

    def render_log(self, value):
        canvas = self.log_canvas
        canvas.delete("all")
        log = self.log_data
        if not log:
            return
        frames = log.matrix_frames or log.touch_frames
        if not frames:
            return
        frame = frames[min(int(float(value)), len(frames) - 1)]
        width, height = max(canvas.winfo_width(), 300), max(canvas.winfo_height(), 250)
        if log.matrix_frames:
            stats = frame.statistics()
            low, high = stats["min"] or 0, stats["max"] or 0
            for y, row in enumerate(frame.values):
                for x, number in enumerate(row):
                    ratio = (number - low) / (high - low) if number is not None and high != low else 0.5
                    color = f"#{int(255 * ratio):02x}40{int(255 * (1 - ratio)):02x}" if number is not None else "#777777"
                    x1, y1 = x * width / frame.columns, y * height / frame.rows
                    x2, y2 = (x + 1) * width / frame.columns, (y + 1) * height / frame.rows
                    canvas.create_rectangle(x1, y1, x2, y2, fill=color, outline="#333333")
            canvas.create_text(8, 8, anchor="nw", fill="white", text=f"Frame {frame.number} · {frame.shape} · min={low} max={high}")
        else:
            max_x = max((p.x for f in log.touch_frames for p in f.points), default=1) or 1
            max_y = max((p.y for f in log.touch_frames for p in f.points), default=1) or 1
            for point in frame.points:
                x, y = 20 + point.x / max_x * (width - 40), 20 + point.y / max_y * (height - 40)
                canvas.create_oval(x - 8, y - 8, x + 8, y + 8, fill="#33ddbb")
                canvas.create_text(x, y - 15, fill="white", text=f"ID{point.id} ({point.x},{point.y})")
            canvas.create_text(8, 8, anchor="nw", fill="white", text=f"Frame {frame.number}")

    def close(self):
        if self.busy:
            messagebox.showinfo("操作进行中", "请在当前操作完成后关闭。", parent=self.root)
            return
        if self.transport:
            self.transport.close()
        self.closed = True
        self.executor.shutdown(wait=False)
        self.root.destroy()


def launch():
    root = tk.Tk()
    root.title("GTB Python 0.1 — 部分功能移植版")
    root.geometry("1000x760")
    App(root)
    root.mainloop()
