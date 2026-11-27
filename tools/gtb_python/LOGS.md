# Offline GTB logs

`gtb_port.logs` is a standard-library-only, read-only CSV parser. It does not
load GTB assemblies, launch the original tool, or access hardware.

```python
from gtb_port.logs import load_log, parse_log

log = load_log("Diff_capture.csv", expected_shape=(32, 18))
print(log.summary())
for frame in log.matrix_frames:
    # GUI heat map: values[y][x]; None is a masked/missing cell, not zero.
    print(frame.number, frame.shape, frame.complete, frame.statistics())
for frame in log.touch_frames:
    print(frame.number, [(p.id, p.x, p.y) for p in frame.points])
for issue in log.issues:
    print(issue.line, issue.message)
```

## Public API

- `load_log(path, *, encoding="utf-8-sig", kind=..., expected_shape=None,
  strict=False)` reads a file. Kind defaults to the Demo/Raw/Base/Diff/CB filename
  prefix (including optional `Wave_`/`Non_Wave_`); otherwise `unknown`.
- `parse_log(text_or_line_iterable, *, kind="unknown", expected_shape=None,
  strict=False, source=None)` parses memory text or a text stream.
- Both return immutable `LogData(kind, touch_frames, matrix_frames, issues,
  source)`. Frames remain in file order within each collection; `number` and
  1-based source `line` support linking and timeline presentation. Frame numbers
  are preserved, including gaps and repetitions.
- `TouchFrame`: `number`, active-coordinate `points` (`TouchPoint.id/x/y`),
  `slots`, `gesture` (None if absent, empty string if explicitly empty),
  `checksum_error`, `line`. CSV does not retain touch down/move/up states.
- `MatrixFrame`: `number`, `kind`, `values` (row-major tuple of tuples), `rows`,
  `columns`, `shape` (rows, columns), `complete`, `line`, optional `dx`/`dy`
  debug vectors. `statistics()` returns count/missing/min/max/mean, excluding
  None. Hex values are unsigned literals; no unproven signed reinterpretation.
- `LogData.summary()` returns a JSON-friendly dictionary of frame/point counts,
  shapes, checksum errors, issue/incomplete counts and pooled matrix statistics.
- `LogIssue(line, message)` reports malformed/unsupported data. `strict=True`
  raises `LogParseError(ValueError)` with `.issue` at the first such issue.

## Supported format and evidence

Source references are under `evidence/decompiled/GTB_Tool/GTB_Tool/FormDebug.cs`:

- `LogTouchDataHead`, lines 7409–7428: ID and repeated X,Y headers.
- `LogTouchData`, lines 7528–7675: `LINE_n`, empty inactive pairs, all-up `-,-`,
  gesture and checksum annotations; `RAWDATA_n`, sequential X/Y labels,
  notch blanks, decimal/`0x` values, optional Dx/Dy and blank frame separators.
- Import inspection, lines 14630–14728: LINE/Y recognition, sequential sensor
  dimensions and decimal/hex detection. This implementation deliberately uses
  stricter structural validation rather than copying permissive substring matching.

Raw, Base, Diff and CB all use `RAWDATA_n`; contents cannot identify which kind
was captured. Demo headers can occur once or repeatedly before mixed frames.
The supplied Raw/CB files also contain touch records. Missing cells are preserved
even at the right edge; only the extra CSV delimiter field is removed.

Tests embed small literal excerpts from read-only supplied captures:
`Demo/Demo_20260820_141155_SPI_4.5MHZ.csv` lines 1–4,
`Raw/Raw_20260901_164415_SPI_4.5MHZ.csv` lines 3–6, and
`Diff/Diff_20260924_114808_I2C_100K.csv` lines 1–3. Matrix fixtures explicitly
crop height to two rows and add a blank separator. Debug/hex and malformed cases
are source-derived synthetic fixtures. No large captures are copied.

## Malformed/truncated input and limits

Default tolerant mode retains recoverable matrices, flags `complete=False`,
and reports every detected problem with its line. Bad numeric cells become None;
short rows are padded and long rows trimmed **with explicit issues**. Invalid
touch records are omitted with issues. Strict mode stops immediately.

The writer supplies no declared Y count. Supply `expected_shape=(rows, columns)`
for reliable sensor-size validation. Otherwise the first complete matrix establishes
the expected shape for later frames. A missing blank terminator at EOF or before
another record flags possible truncation. A shortened first frame with a valid
separator cannot be distinguished from a genuinely smaller sensor without an
expected shape. A header-only Demo capture is valid and empty.

Unlabelled raw-only exports, AFG S/N/SNR matrices, original packet-byte appendices,
other vendor import formats and MP reports are not decoded; unsupported records
produce explicit issues. Numeric matrix values supported here are integers only.
Files are read incrementally but returned frames are retained in memory; choose
appropriately sized captures for GUI use. No timestamps are invented.

Run tests from `tools/gtb_python`:

```console
python -m unittest discover -s tests -p test_logs.py -v
```
