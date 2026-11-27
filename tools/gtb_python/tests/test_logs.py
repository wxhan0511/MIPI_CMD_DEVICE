"""Small literal excerpts of supplied captures, plus source-derived edge cases."""
import tempfile
from pathlib import Path
import unittest

from gtb_port.logs import LogParseError, load_log, parse_log


# Demo_20260820_141155_SPI_4.5MHZ.csv, lines 1-4 (verbatim).
DEMO = """,ID1,,ID2,,ID3,,ID4,,ID5,,ID6,,ID7,,ID8,,ID9,,ID10,,
Frame,X,Y,X,Y,X,Y,X,Y,X,Y,X,Y,X,Y,X,Y,X,Y,X,Y,
LINE_1,222,368,,,,,,,,,,,,,,,,,,,
LINE_2,222,368,,,,,,,,,,,,,,,,,,,
"""

# Diff_20260924_114808_I2C_100K.csv, first 3 lines; cropped to two
# complete rows, with an explicit blank terminator added for this small fixture.
DIFF = """RAWDATA_1,X1,X2,X3,X4,X5,X6,X7,X8,X9,X10,X11,X12,X13,X14,X15,X16,X17,X18,
Y1,,-4,2,0,-3,0,0,-4,,,0,-2,0,2,0,2,2,,
Y2,-2,-1,0,0,-2,-2,-2,-1,2,0,2,0,1,2,-2,2,0,0,

"""

# Raw_20260901_164415_SPI_4.5MHZ.csv, lines 3-6; same row crop.
RAW = """LINE_1,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,-,Gesture:,
RAWDATA_1,X1,X2,X3,X4,X5,X6,X7,X8,X9,X10,X11,X12,X13,X14,X15,X16,X17,X18,
Y1,,90,119,84,161,121,95,90,,,152,104,119,131,96,120,172,,
Y2,123,91,97,58,155,104,64,73,94,147,146,64,153,135,58,141,55,121,

"""


class LogTests(unittest.TestCase):
    def test_real_demo(self):
        result = parse_log(DEMO, kind="Demo", strict=True)
        self.assertEqual(len(result.touch_frames), 2)
        self.assertEqual(result.touch_frames[0].slots, 10)
        point = result.touch_frames[0].points[0]
        self.assertEqual((point.id, point.x, point.y), (1, 222, 368))
        self.assertEqual(result.summary()["max_touches"], 1)

    def test_real_signed_and_notch_cells(self):
        result = parse_log(DIFF, kind="Diff", expected_shape=(2, 18), strict=True)
        frame = result.matrix_frames[0]
        self.assertEqual(frame.shape, (2, 18))
        self.assertEqual(frame.values[0][:4], (None, -4, 2, 0))
        self.assertIsNone(frame.values[0][-1])
        self.assertEqual(frame.statistics()["missing"], 4)
        self.assertEqual(frame.statistics()["count"], 32)
        self.assertEqual(result.summary()["min"], -4)
        self.assertEqual(result.summary()["max"], 2)

    def test_real_mixed_touch_and_raw(self):
        header = "\n".join(DEMO.splitlines()[:2]) + "\n"
        result = parse_log(header + RAW + header + RAW.replace("_1,", "_2,"), strict=True)
        self.assertEqual([f.number for f in result.matrix_frames], [1, 2])
        self.assertEqual([f.number for f in result.touch_frames], [1, 2])
        self.assertEqual(result.touch_frames[0].points, ())
        self.assertEqual(result.touch_frames[0].gesture, "")
        self.assertEqual(result.matrix_frames[0].values[1][-1], 121)

    def test_kind_from_path_and_bom(self):
        with tempfile.TemporaryDirectory() as temp:
            for kind in ("Raw", "Base", "Diff", "CB"):
                path = Path(temp) / f"{kind}_fixture.csv"
                path.write_text(DIFF, encoding="utf-8-sig")
                result = load_log(path, strict=True)
                self.assertEqual(result.kind, kind)
                self.assertEqual(result.matrix_frames[0].kind, kind)
                self.assertEqual(result.source, str(path))

    def test_hex_debug_and_checksum_source_variants(self):
        text = ("Frame,X,Y,X,Y,\nLINE_7,0,100,,,\n"
                "LINE_8,-,-,-,-,Gesture:,Double Click,Checksum error\n"
                "RAWDATA_8,X1,X2,Dx\nY1,0xFFFF,,12\nDy,1,2,3,\n\n")
        result = parse_log(text, strict=True)
        frame = result.matrix_frames[0]
        self.assertEqual(frame.values, ((65535, None),))
        self.assertEqual(frame.dx, (12,))
        self.assertEqual(frame.dy, (1, 2, 3))
        self.assertEqual(result.touch_frames[-1].gesture, "Double Click")
        self.assertEqual(result.summary()["checksum_errors"], 1)

    def test_truncation_and_shape_validation(self):
        for text, shape in ((DIFF.rstrip() + "\n", None),
                            (DIFF, (32, 18)),
                            ("RAWDATA_1,X1,\n\n", None),
                            ("RAWDATA_1,X1,X2,\nY1,1\n\n", None)):
            with self.subTest(text=text, shape=shape):
                result = parse_log(text, expected_shape=shape)
                self.assertTrue(result.issues)
                self.assertFalse(result.matrix_frames[0].complete)
                with self.assertRaises(LogParseError):
                    parse_log(text, expected_shape=shape, strict=True)

    def test_inferred_height_and_recovery(self):
        result = parse_log(DIFF + "RAWDATA_2,X1,X2,\nY1,1,2,\n\n")
        self.assertEqual(len(result.matrix_frames), 2)
        self.assertTrue(result.matrix_frames[0].complete)
        self.assertFalse(result.matrix_frames[1].complete)
        self.assertIn("shape", result.issues[0].message)

    def test_malformed_records_are_explicit(self):
        cases = ["", "hello\n", "Frame,X,Z,\n", "LINE_1,2,3,\n",
                 "Frame,X,Y,\nLINE_1,2\n", "Frame,X,Y,\nLINE_1,2,,\n",
                 "RAWDATA_1,X2,\nY1,1,\n\n",
                 "RAWDATA_1,X1,\nY2,NaN,\n\n", '"unterminated']
        for text in cases:
            with self.subTest(text=text):
                self.assertTrue(parse_log(text).issues)
                with self.assertRaises(LogParseError):
                    parse_log(text, strict=True)

    def test_header_only_capture_and_empty_stats(self):
        # Actual Demo_20260923_183227_SPI_4.5MHZ.csv is header-only.
        result = parse_log("\n".join(DEMO.splitlines()[:2]), strict=True)
        self.assertEqual(result.touch_frames, ())
        self.assertIsNone(result.summary()["mean"])
        self.assertEqual(result.issues, ())


if __name__ == "__main__":
    unittest.main()
