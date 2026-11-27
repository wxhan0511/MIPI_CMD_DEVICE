"""Run with python -m gtb_port; no arguments opens the desktop application."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from . import bingen
from .protocol import GTBClient, HidTransport, Interface, data_packets


def main():
    parser = argparse.ArgumentParser(description="GTB Python — source-derived port")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("gui", help="Open the desktop application")
    commands.add_parser("devices", help="Enumerate GTB HID interfaces")
    identity = commands.add_parser("identity", help="Read version/ID from an explicitly selected GTB interface")
    identity.add_argument("--index", type=int, required=True)
    crc = commands.add_parser("crc", help="Calculate CRC-32/MPEG-2")
    crc.add_argument("file", type=Path)
    info = commands.add_parser("bin-info", help="Read original FW/BL trailer metadata")
    info.add_argument("file", type=Path)
    info.add_argument("--kind", choices=("fw", "bl"), default="fw")
    info.add_argument("--ic", type=int, choices=range(3), default=1)
    merge = commands.add_parser("merge", help="Generate a BIN without using the original DLL")
    merge.add_argument("--mode", type=int, choices=range(7), required=True)
    merge.add_argument("--ic", type=int, choices=range(3), default=1)
    for name in ("fw", "bl", "dp"):
        merge.add_argument(f"--{name}", type=Path)
    merge.add_argument("--format", choices=bingen.DP_TEXT_FORMATS, default="plain")
    merge.add_argument("--fspi", type=lambda s: int(s, 0), default=0xF0)
    merge.add_argument("--output", type=Path, required=True)
    packets = commands.add_parser("packets", help="Preview USB packets without hardware")
    packets.add_argument("hex_data")
    packets.add_argument("--interface", choices=("I2C", "SPI"), default="I2C")
    packets.add_argument("--read", action="store_true")
    logs = commands.add_parser("log-info", help="Inspect GTB captured touch/matrix CSV")
    logs.add_argument("file", type=Path)
    logs.add_argument("--shape", nargs=2, type=int, metavar=("ROWS", "COLS"))
    logs.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    try:
        if args.command in (None, "gui"):
            from .gui import launch
            launch()
        elif args.command == "crc":
            print(f"{bingen.crc32(args.file.read_bytes()):08X}")
        elif args.command in ("devices", "identity"):
            devices = HidTransport.enumerate()
            if args.command == "devices":
                print(json.dumps(devices, ensure_ascii=False, indent=2,
                                 default=lambda value: value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)))
            else:
                if not 0 <= args.index < len(devices):
                    raise ValueError(f"No GTB interface at index {args.index}; found {len(devices)}")
                with HidTransport(devices[args.index]["path"]) as transport:
                    client = GTBClient(transport, timeout_ms=1000)
                    print(json.dumps({"version_hex": f"{client.get_version():04X}", "id": client.get_id()}))
        elif args.command == "bin-info":
            print(json.dumps(asdict(bingen.inspect_bin(args.file.read_bytes(), args.kind, args.ic)), indent=2))
        elif args.command == "packets":
            for p in data_packets(Interface[args.interface], bytes.fromhex(args.hex_data), read=args.read):
                print(p.hex(" ").upper())
        elif args.command == "log-info":
            from .logs import load_log
            result = load_log(args.file, expected_shape=tuple(args.shape) if args.shape else None, strict=args.strict)
            print(json.dumps({"summary": result.summary(), "issues": [asdict(i) for i in result.issues]}, ensure_ascii=False, indent=2))
        elif args.command == "merge":
            dp = None
            if args.dp:
                dp = bingen.encode_dp_records(bingen.parse_dp_text(args.dp.read_text(encoding="utf-8-sig"), args.format))
            result = bingen.merge_bin(args.mode, ic_index=args.ic,
                                      fw=args.fw.read_bytes() if args.fw else None,
                                      bl=args.bl.read_bytes() if args.bl else None,
                                      dp_records=dp, fspi_mode=args.fspi)
            with args.output.open("xb") as stream:
                stream.write(result)
            print(f"{args.output}: {len(result)} bytes")
    except (OSError, ValueError, ImportError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
