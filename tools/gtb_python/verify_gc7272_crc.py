"""Read GC7272 RAM trailer and hardware CRC, then resume firmware execution."""
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
import traceback

from gtb_port.bingen import crc32
from gtb_port.devices import DeviceClient
from gtb_port.download import RAM_BASE, REQUESTED_SHA256
from gtb_port.protocol import GTBClient, HidTransport, Interface, feedback_packet
from gtb_port.verification import read_gc7272_crc
import hashlib


def main():
    path = Path(r"D:\IC_FW\7272_TDDI_trunk_20250227_65156B2G5\GC7272.bin")
    image = path.read_bytes()
    if hashlib.sha256(image).hexdigest() != REQUESTED_SHA256:
        raise ValueError("Requested firmware changed")
    report = {"time": datetime.now(timezone.utc).isoformat(), "file": str(path),
              "expected_stored_crc": f"{int.from_bytes(image[-8:-4], 'big'):08X}",
              "software_crc_excluding_last8": f"{crc32(image[:-8]):08X}",
              "software_full_residue": f"{crc32(image):08X}", "passed": False}
    output = Path(__file__).parent / "evidence" / ("crc-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    try:
        matches = [d for d in HidTransport.enumerate() if d.get("serial_number") == "0001A0000000"]
        if len(matches) != 1:
            raise RuntimeError(f"Expected one selected GTB, found {len(matches)}")
        with HidTransport(matches[0]["path"]) as transport:
            client = GTBClient(transport, timeout_ms=1000)
            device = DeviceClient(client, 6, Interface.SPI, i2c_address=0x26)
            device.enter_idm(0x26, speed=2)
            try:
                trailer = device.read_idm(RAM_BASE + len(image) - 12, 12)
                report["ram_trailer_hex"] = trailer.hex(" ")
                report["trailer_matches_file"] = trailer == image[-12:]
                report["ram_stored_crc"] = f"{int.from_bytes(trailer[4:8], 'big'):08X}"
                result = read_gc7272_crc(device)
                report["hardware"] = asdict(result)
                report["passed"] = (report["trailer_matches_file"] and result.full_residue == 0
                                    and result.hardware_crc == crc32(image[:-8]))
            finally:
                client.write_data(Interface.SPI, b"\x4c\x05\xfa\x40\x00\x00\x50\x01")
                device.exit_idm(0x26)
                transport.write(feedback_packet(False))
                report["resumed"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        report["traceback"] = traceback.format_exc()
        report["passed"] = False
        raise
    finally:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)
        print(f"Report: {output}", flush=True)


if __name__ == "__main__":
    main()
