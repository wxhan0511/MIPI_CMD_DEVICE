"""Execute the user-selected GC7272 RAM download using the original saved settings."""
import argparse
import configparser
from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import traceback

from gtb_port.devices import DeviceClient
from gtb_port.download import REQUESTED_SHA256, download_ram
from gtb_port.protocol import GTBClient, HidTransport, Interface


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--settings", required=True, type=Path)
    parser.add_argument("--serial", required=True)
    args = parser.parse_args()
    image = args.file.read_bytes()
    config = configparser.ConfigParser(interpolation=None)
    config.read(args.settings, encoding="utf-8-sig")
    settings = config["MP_SETTING"]
    if settings.getint("IC_index") != 6 or settings.getint("Interface_mode") != 1:
        parser.error("This execution profile requires GC7272/index6 and SPI")
    address = int(settings.get("I2C_address", "26"), 16)
    cpol, cpha = settings.getint("SPI_CPOL"), settings.getint("SPI_CPHA")
    if cpol not in (0, 1) or cpha not in (0, 1):
        parser.error("Invalid saved SPI mode selectors")
    bus_mode = 3 - (cpol * 2 + cpha)
    report = {"started": datetime.now(timezone.utc).isoformat(), "file": str(args.file),
              "sha256": hashlib.sha256(image).hexdigest(), "size": len(image),
              "mode": "RAM HostDownload", "serial": args.serial,
              "settings": {"chip": 6, "interface": "SPI", "speed": settings.getint("Interface_speed"),
                           "address": address, "bus_mode": bus_mode,
                           "t2_enable": settings.getboolean("CB1", fallback=False)},
              "success": False}
    output = Path(__file__).parent / "evidence" / ("download-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        if len(image) != 65536 or report["sha256"] != REQUESTED_SHA256:
            raise ValueError("Firmware differs from the user-selected 64 KiB image")
        matches = [d for d in HidTransport.enumerate() if d.get("serial_number") == args.serial]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one selected GTB interface, found {len(matches)}")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        with HidTransport(matches[0]["path"]) as transport:
            client = GTBClient(transport, timeout_ms=1000)
            report["gtb_version"] = f"{client.get_version():04X}"
            report["gtb_id"] = client.get_id()
            print("GTB connected; starting RAM transfer and full readback verification", flush=True)
            device = DeviceClient(client, 6, Interface.SPI, i2c_address=address)
            report["result"] = asdict(download_ram(
                device, image, expected_sha256=REQUESTED_SHA256,
                idm_address=address, exit_address=address,
                speed=settings.getint("Interface_speed"), bus_mode=bus_mode,
                t2_enable=settings.getboolean("CB1", fallback=False)))
            report["success"] = True
            print(json.dumps(report["result"], indent=2), flush=True)
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        raise
    finally:
        report["finished"] = datetime.now(timezone.utc).isoformat()
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"Execution report: {output}", flush=True)


if __name__ == "__main__":
    main()
