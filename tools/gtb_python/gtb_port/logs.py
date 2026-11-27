"""Offline reader for GTB LogTouchData CSV; no device or GUI dependencies."""
from __future__ import annotations

import csv
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
import re
from typing import Iterable


@dataclass(frozen=True)
class LogIssue:
    line: int
    message: str


class LogParseError(ValueError):
    def __init__(self, issue: LogIssue):
        self.issue = issue
        super().__init__(f"line {issue.line}: {issue.message}")


@dataclass(frozen=True)
class TouchPoint:
    id: int
    x: int
    y: int


@dataclass(frozen=True)
class TouchFrame:
    number: int
    points: tuple[TouchPoint, ...]
    slots: int
    gesture: str | None
    checksum_error: bool
    line: int


@dataclass(frozen=True)
class MatrixFrame:
    number: int
    kind: str
    values: tuple[tuple[int | None, ...], ...]
    columns: int
    line: int
    complete: bool
    dx: tuple[int | None, ...] = ()
    dy: tuple[int | None, ...] = ()

    @property
    def rows(self) -> int:
        return len(self.values)

    @property
    def shape(self) -> tuple[int, int]:
        return self.rows, self.columns

    def statistics(self) -> dict:
        values = [v for row in self.values for v in row if v is not None]
        return {"count": len(values), "missing": self.rows * self.columns - len(values),
                "min": min(values) if values else None,
                "max": max(values) if values else None,
                "mean": sum(values) / len(values) if values else None}


@dataclass(frozen=True)
class LogData:
    kind: str
    touch_frames: tuple[TouchFrame, ...]
    matrix_frames: tuple[MatrixFrame, ...]
    issues: tuple[LogIssue, ...]
    source: str | None = None

    def summary(self) -> dict:
        """JSON-friendly overview; matrix statistics exclude missing cells."""
        stats = [frame.statistics() for frame in self.matrix_frames]
        count = sum(s["count"] for s in stats)
        return {"kind": self.kind, "touch_frames": len(self.touch_frames),
                "matrix_frames": len(self.matrix_frames),
                "shapes": [list(s) for s in sorted({f.shape for f in self.matrix_frames})],
                "touch_points": sum(len(f.points) for f in self.touch_frames),
                "max_touches": max((len(f.points) for f in self.touch_frames), default=0),
                "checksum_errors": sum(f.checksum_error for f in self.touch_frames),
                "incomplete_matrices": sum(not f.complete for f in self.matrix_frames),
                "issues": len(self.issues), "values": count,
                "missing": sum(s["missing"] for s in stats),
                "min": min((s["min"] for s in stats if s["count"]), default=None),
                "max": max((s["max"] for s in stats if s["count"]), default=None),
                "mean": sum(s["mean"] * s["count"] for s in stats if s["count"]) / count if count else None}


def load_log(path: str | Path, *, encoding: str = "utf-8-sig", **options) -> LogData:
    """Read a CSV file, inferring kind from its filename when not supplied."""
    path = Path(path)
    if "kind" not in options:
        match = re.match(r"(?:Non_Wave_|Wave_)?(Demo|Raw|Base|Diff|CB)(?:_|$)", path.stem, re.I)
        options["kind"] = match[1] if match else "unknown"
    with path.open(encoding=encoding, newline="") as stream:
        return parse_log(stream, source=str(path), **options)


def parse_log(text: str | Iterable[str], *, kind: str = "unknown",
              expected_shape: tuple[int, int] | None = None,
              strict: bool = False, source: str | None = None) -> LogData:
    """Parse text or an iterable of lines. Shape is (rows/Y, columns/X).

    Tolerant mode retains recoverable frames and reports line-numbered issues.
    Strict mode raises LogParseError at the first issue. A matrix at EOF without
    the writer's blank separator is incomplete. Heights otherwise are inferred;
    supply expected_shape to detect loss of whole rows in the first frame.
    """
    if expected_shape is not None and (len(expected_shape) != 2 or
            any(not isinstance(n, int) or n <= 0 for n in expected_shape)):
        raise ValueError("expected_shape must contain positive (rows, columns)")
    kind = {k.lower(): k for k in ("Demo", "Raw", "Base", "Diff", "CB", "unknown")}.get(kind.lower(), kind)
    touches, matrices, issues = [], [], []
    slots = 0
    pending = None
    known_shape = expected_shape
    recognized = False
    line_number = 0

    def issue(line, message):
        item = LogIssue(line, message)
        if strict:
            raise LogParseError(item)
        issues.append(item)

    def number(cell):
        if not cell:
            return None
        if re.fullmatch(r"[+-]?\d+", cell):
            return int(cell, 10)
        if re.fullmatch(r"0[xX][0-9a-fA-F]+", cell):
            return int(cell, 16)
        raise ValueError(f"invalid integer {cell!r}")

    def finish(terminated):
        nonlocal pending, known_shape
        if pending is None:
            return
        p = pending
        if not terminated:
            issue(p["line"], "matrix missing blank terminator (possibly truncated)")
            p["complete"] = False
        shape = (len(p["values"]), p["columns"])
        if not shape[0]:
            issue(p["line"], "matrix has no rows")
            p["complete"] = False
        if known_shape and shape != known_shape:
            issue(p["line"], f"matrix shape {shape} differs from expected {known_shape}")
            p["complete"] = False
        if p.pop("debug") and len(p["dy"]) != p["columns"] + 1:
            issue(p["line"], "debug matrix missing Dy row")
            p["complete"] = False
        if known_shape is None and p["complete"]:
            known_shape = shape
        for key in ("values", "dx", "dy"):
            p[key] = tuple(p[key])
        matrices.append(MatrixFrame(**p))
        pending = None

    stream = StringIO(text.lstrip("\ufeff")) if isinstance(text, str) else text
    reader = csv.reader(stream, strict=True)
    try:
        for cells in reader:
            line_number = reader.line_num
            cells = [c.strip() for c in cells]
            if cells:
                cells[0] = cells[0].lstrip("\ufeff")
            if not cells or not any(cells):
                finish(True)
                continue
            tag = cells[0]
            if pending and not (re.fullmatch(r"Y\d+", tag) or tag == "Dy"):
                finish(False)
            if tag == "Frame":
                header = cells[1:]
                if header and header[-1] == "":
                    header.pop()
                if not header or header != [v for _ in range(len(header) // 2) for v in ("X", "Y")]:
                    issue(line_number, "invalid touch X,Y header")
                else:
                    slots = len(header) // 2
                    recognized = True
                continue
            if not tag and len(cells) > 1 and cells[1] == "ID1":
                continue
            match = re.fullmatch(r"LINE_(\d+)", tag)
            if match:
                recognized = True
                if not slots:
                    issue(line_number, "touch record requires Frame X,Y header")
                    continue
                if len(cells) < 1 + 2 * slots:
                    issue(line_number, "truncated touch record")
                    continue
                points = []
                valid = True
                for index in range(slots):
                    x, y = cells[1 + 2 * index:3 + 2 * index]
                    if (x, y) in (("", ""), ("-", "-")):
                        continue
                    try:
                        px, py = number(x), number(y)
                        if px is None or py is None:
                            raise ValueError("partial touch coordinate")
                        points.append(TouchPoint(index + 1, px, py))
                    except ValueError as exc:
                        issue(line_number, str(exc))
                        valid = False
                tail = cells[1 + 2 * slots:]
                gesture = None
                if "Gesture:" in tail:
                    idx = tail.index("Gesture:")
                    gesture = tail[idx + 1] if idx + 1 < len(tail) else ""
                if valid:
                    touches.append(TouchFrame(int(match[1]), tuple(points), slots, gesture,
                                              "Checksum error" in tail, line_number))
                continue
            match = re.fullmatch(r"RAWDATA_(\d+)", tag)
            if match:
                recognized = True
                header = cells[1:]
                if header and header[-1] == "":
                    header.pop()
                debug = bool(header and header[-1] == "Dx")
                if debug:
                    header.pop()
                if not header or header != [f"X{i + 1}" for i in range(len(header))]:
                    issue(line_number, "matrix requires sequential X1..Xn columns")
                    continue
                pending = dict(number=int(match[1]), kind=kind, values=[], columns=len(header),
                               line=line_number, complete=True, dx=[], dy=[], debug=debug)
                continue
            if pending and (re.fullmatch(r"Y\d+", tag) or tag == "Dy"):
                p = pending
                width = p["columns"] + (1 if p["debug"] else 0)
                if tag == "Dy":
                    width = p["columns"] + 1
                    if not p["debug"] or p["dy"]:
                        issue(line_number, "unexpected or duplicate Dy row")
                        p["complete"] = False
                elif int(tag[1:]) != len(p["values"]) + 1:
                    issue(line_number, "matrix rows must be sequential Y1..Yn")
                    p["complete"] = False
                row = cells[1:]
                if len(row) == width + 1 and row[-1] == "":
                    row.pop()
                if len(row) != width:
                    issue(line_number, f"matrix row has {len(row)} cells, expected {width}")
                    p["complete"] = False
                    row = (row + [""] * width)[:width]
                values = []
                for cell in row:
                    try:
                        values.append(number(cell))
                    except ValueError as exc:
                        issue(line_number, str(exc))
                        p["complete"] = False
                        values.append(None)
                if tag == "Dy":
                    p["dy"] = values
                else:
                    p["values"].append(tuple(values[:p["columns"]]))
                    if p["debug"]:
                        p["dx"].append(values[-1])
                continue
            issue(line_number, f"unsupported record {tag!r}")
    except csv.Error as exc:
        issue(reader.line_num, f"invalid CSV: {exc}")
    finish(False)
    if not recognized:
        issue(line_number or 1, "no supported GTB records found")
    return LogData(kind, tuple(touches), tuple(matrices), tuple(issues), source)
