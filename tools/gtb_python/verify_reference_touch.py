"""Run the user-validated Lubancat touch flow without copying or editing it.

Uses its exact builder, interface mapping and TouchParser. All commands exchange
one response and preserve the source delays. No firmware download or IDM entry.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, default=Path(r"D:\pyproject\Lubancat_Touch_reporting"))
    parser.add_argument("--seconds", type=float, default=30)
    parser.add_argument("--mode", default="Demo")
    args = parser.parse_args()
    if not 0 < args.seconds <= 300:
        parser.error("seconds must be in (0, 300]")
    sys.path.insert(0, str(args.reference))
    from usb_cmd import build_touch_report_commands, build_stop_touch_report_commands
    from web_host import apply_interface_config, TouchParser
    from gtb_port.protocol import GTBClient, HidTransport, TransportTimeout
    report = {"started": datetime.now(timezone.utc).isoformat(), "mode": args.mode,
              "reference": str(args.reference), "source_sha256": {},
              "tx": [], "rx": [], "frames": [], "errors": []}
    for name in ("usb_cmd.py", "web_host.py", "settings.py"):
        report["source_sha256"][name] = hashlib.sha256((args.reference / name).read_bytes()).hexdigest()
    packets = apply_interface_config(build_touch_report_commands(args.mode), "SPI", 2, "4.5MHz", "100K")
    decoder = TouchParser(args.mode)
    output = Path(__file__).parent / "evidence" / ("reference-touch-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")

    def receive(data, phase):
        report["rx"].append({"phase": phase, "hex": data.hex()})
        if data[1] == 0xFD and decoder.feed(list(data)):
            report["frames"].append({"number": decoder.frame_count,
                                      "points": [dict(p) for p in decoder.points],
                                      "matrix": list(decoder.matrix)})

    try:
        matches = [d for d in HidTransport.enumerate() if d.get("serial_number") == "0001A0000000"]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one selected GTB, found {len(matches)}")
        with HidTransport(matches[0]["path"]) as transport:
            def exchange(p, phase):
                raw = bytes(p)
                report["tx"].append({"phase": phase, "hex": raw.hex()})
                transport.write(raw)
                try:
                    receive(transport.read(50), phase)
                except TransportTimeout:
                    pass
            started_stream = False
            try:
                for p in packets:
                    exchange(p, "setup")
                    started_stream = started_stream or p[1] == 0xFD
                    time.sleep(0.002)
                print(f"Reference {args.mode} stream started; touch panel for {args.seconds:g} seconds", flush=True)
                deadline = time.monotonic() + args.seconds
                while time.monotonic() < deadline:
                    try:
                        data = transport.read(max(1, min(100, int((deadline - time.monotonic()) * 1000))))
                    except TransportTimeout:
                        continue
                    receive(data, "capture")
            finally:
                if started_stream:
                    for p in build_stop_touch_report_commands():
                        try:
                            exchange(p, "stop")
                            time.sleep(0.01)
                        except Exception as exc:
                            report["errors"].append(f"stop: {exc}")
                            break
    except Exception as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    finally:
        points = [p for f in report["frames"] for p in f["points"]]
        report["summary"] = {"frames": len(report["frames"]),
                             "frames_with_points": sum(bool(f["points"]) for f in report["frames"]),
                             "max_contacts": max((len(f["points"]) for f in report["frames"]), default=0),
                             "distinct_xy": len({(p["x"], p["y"]) for p in points}),
                             "tx_packets": len(report["tx"]), "rx_packets": len(report["rx"]),
                             "errors": report["errors"]}
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report["summary"], ensure_ascii=False, indent=2), flush=True)
        print(f"Report: {output}", flush=True)
    return 1 if report["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
