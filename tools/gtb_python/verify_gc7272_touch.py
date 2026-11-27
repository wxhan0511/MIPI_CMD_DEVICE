"""Capture 30 seconds of GC7272 touch evidence; raw HID reports remain in JSON."""
from datetime import datetime, timezone
from dataclasses import asdict
import json
from pathlib import Path
from gtb_port.protocol import GTBClient, HidTransport
from gtb_port.touch import capture_touch


def main():
    matches = [d for d in HidTransport.enumerate() if d.get("serial_number") == "0001A0000000"]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one selected GTB, found {len(matches)}")
    started = datetime.now(timezone.utc).isoformat()
    print("Touch capture started: tap and move fingers for 30 seconds", flush=True)
    with HidTransport(matches[0]["path"]) as transport:
        result = capture_touch(GTBClient(transport, timeout_ms=500), timeout_ms=30000,
                               max_frames=10000, max_reports=30000,
                               select_demo=False, configure_bridge=False)
    contacts = [c for f in result.frames for c in f.contacts]
    summary = {"started": started, "elapsed_seconds": result.elapsed_seconds,
               "stop_reason": result.stop_reason, "valid_frames": len(result.frames),
               "frames_with_contacts": sum(bool(f.contacts) for f in result.frames),
               "max_simultaneous_contacts": max((len(f.contacts) for f in result.frames), default=0),
               "contact_ids": sorted({c.id for c in contacts}),
               "coordinate_pairs": len({(c.x, c.y) for c in contacts}),
               "x_range": [min(c.x for c in contacts), max(c.x for c in contacts)] if contacts else None,
               "y_range": [min(c.y for c in contacts), max(c.y for c in contacts)] if contacts else None,
               "errors": list(result.errors), "ignored_reports": result.ignored_reports}
    evidence = {"summary": summary,
                "frames": [{"raw_hex": f.raw.hex(), "contacts": [asdict(c) for c in f.contacts]} for f in result.frames],
                "reports_hex": [r.hex() for r in result.reports]}
    output = Path(__file__).parent / "evidence" / ("touch-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    print(f"Report: {output}", flush=True)


if __name__ == "__main__":
    main()
