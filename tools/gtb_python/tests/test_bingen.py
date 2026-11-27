"""Source-derived format checks; no original application is loaded or run."""
import unittest

from gtb_port.bingen import (
    DPRegister, build_dp_header, crc32, encode_dp_records, inspect_bin,
    merge_bin, parse_dp_text,
)


class BinGenTests(unittest.TestCase):
    def test_vendor_formats_produce_same_registers_and_bin(self):
        expected = [DPRegister(0xB0, b"\x12\x34")]
        cases = {
            "MTK-lk": "{0xB0,2,{0x12,0x34}},",
            "MTK-kernel": "lcm_dcs_write_seq_static(ctx,0xB0,0x12,0x34);",
            "Sikai": "MIPI_WR(0x39,0xB0,0x12,0x34);",
            "Gaotong-kernel": "29 01 00 00 00 00 03 B0 12 34",
            "kit": "{0x39,0x01,0x00,0x00,0x32,0x00,0x03,0xB0,0x12,0x34},",
            "Spreadtrum": "39 00 00 03 B0 12 34",
            "Jieli": "_BEGIN_, 0xB0, 0x12, 0x34, 0xEE, _END_,",
            "UDC": "0x9200, 5, 3, 0, B0, 12, 34",
            "TXD": "39 B0 12 34",
            "Guoyu": "SSD_SEND(0x11,0xB0,0x12,0x34);",
            "Others": "B0 12 34",
        }
        expected_bin = build_dp_header(bytes.fromhex("B0 00 12 B0 01 34"))
        for format, row in cases.items():
            with self.subTest(format=format):
                parsed = parse_dp_text("// vendor row\n" + row + " // comment", format)
                self.assertEqual(parsed, expected)
                self.assertEqual(build_dp_header(encode_dp_records(parsed)), expected_bin)

    def test_vendor_short_writes_and_source_quirks(self):
        expected = [DPRegister(0xB0, b"\x12")]
        for format, row in (
            ("UDC", "0x9200 2 B0 12"),
            ("MTK-lk", "{0xB0,1,{0x12}}"),
            ("Spreadtrum", "15 00 00 02 B0 12"),
            ("Gaotong-kernel", "15 01 00 00 00 00 02 B0 12"),
            ("MTK-kernel", "lcm_dcs_write_seq_static(ctx,0xB0,0x12);"),
            ("Jieli", "_BEGIN_, B0, 12, EE, _END_"),
        ):
            with self.subTest(format=format):
                self.assertEqual(parse_dp_text(row, format), expected)
        # Jieli drops the final numeric byte, even for a single-value write.
        self.assertEqual(parse_dp_text("_BEGIN_, B0, 12, _END_", "Jieli"), [])
        # No-parameter commands are not DP register writes in these branches.
        self.assertEqual(parse_dp_text("05 01 00 00 00 00 01 11", "kit"), [])
        self.assertEqual(parse_dp_text("lcm_dcs_write_seq_static(ctx,0x11);", "MTK-kernel"), [])

    def test_vendor_decimal_counts_and_invalid_syntax(self):
        values = ",".join("0x12" for _ in range(10))
        parsed = parse_dp_text("{0xB0,10,{" + values + "}}", "MTK-lk")
        self.assertEqual(parsed, [DPRegister(0xB0, b"\x12" * 10)])
        parsed = parse_dp_text("0x9200 12 11 00 B0 " + "12 " * 10, "UDC")
        self.assertEqual(parsed, [DPRegister(0xB0, b"\x12" * 10)])
        cases = (
            ("MTK-lk", "{0xB0,2,{0x12}}"),
            ("MTK-lk", "{0xB0,0A,{" + values + "}}"),
            ("kit", "39 01 00 00 32 00 04 B0 12 34"),
            ("Spreadtrum", "39 00 00 04 B0 12 34"),
            ("UDC", "0x9200 5 4 0 B0 12 34"),
            ("Jieli", "_BEGIN_, B0, 12"),
            ("MTK-kernel", "lcm_dcs_write_seq_static(ctx->dev,0xB0,0x12);"),
            ("TXD", "unsigned char data[] = {39,B0,12};"),
            ("Sikai", "Delay(120);"),
            ("Gaotong-lk", "Galaxycore_Qualcomm_cmd"),
            ("Taisite", "LCD_CtrlWrite(0xB0);"),
            ("Guoyu-RGB", "Write_LCD_REG(0,0x00B0);"),
        )
        for format, row in cases:
            with self.subTest(format=format, row=row):
                with self.assertRaises(ValueError):
                    parse_dp_text(row, format)

    def test_crc_mpeg2_known_vector_and_prefix(self):
        self.assertEqual(crc32(b"123456789"), 0x0376E6E7)
        self.assertEqual(crc32(b""), 0xFFFFFFFF)
        self.assertEqual(crc32(b"123456789ignored", 9), 0x0376E6E7)
        # Appending a big-endian MPEG-2 CRC has a zero residue.
        self.assertEqual(crc32(b"123456789\x03\x76\xe6\xe7"), 0)
        with self.assertRaises(ValueError):
            crc32(b"x", 2)

    def test_metadata_endianness_and_lengths(self):
        data = bytearray(65536)
        data[-12:] = bytes.fromhex("34 12 78 56 89 AB CD EF DE AD BE EF")
        info = inspect_bin(data)
        self.assertEqual((info.version_major, info.version_minor), (0x1234, 0x5678))
        self.assertEqual(info.stored_crc, 0x89ABCDEF)
        self.assertEqual(inspect_bin(bytes(81920), ic_index=0).length, 81920)
        self.assertEqual(inspect_bin(bytes(4096), "bl").length, 4096)
        for length in (0, 11, 65535, 81920):
            with self.assertRaises(ValueError):
                inspect_bin(bytes(length))

    def test_dp_page_selection_unlock_and_indices(self):
        records = encode_dp_records([
            DPRegister(0xFF, b"\x72\x75\x01"),
            DPRegister(0xFF, b"\x26"),
            DPRegister(0xB0, b"\x12\x34"),
        ])
        self.assertEqual(records, bytes.fromhex("FF 00 26 B0 00 12 B0 01 34"))
        # Initial page defaults to 26; ordinary writes need no explicit FF.
        self.assertEqual(encode_dp_records([DPRegister(1, b"\x02")]), b"\x01\x00\x02")
        wrapped = encode_dp_records([DPRegister(1, bytes(257))])
        self.assertEqual(wrapped[-6:], b"\x01\xff\x00\x01\x00\x00")
        for vals in (b"", b"\x00", b"\x26\x20"):
            with self.assertRaises(ValueError):
                encode_dp_records([DPRegister(255, vals)])

    def test_header_layout_padding_and_crc_residues(self):
        records = bytes.fromhex("B0 00 12")
        block = build_dp_header(records)
        self.assertEqual(len(block), 20)
        self.assertEqual(block[:8], bytes.fromhex("00 14 00 01 F0 0F 00 00"))
        self.assertEqual(block[12:16], records + b"\x00")
        self.assertEqual(crc32(block[:12]), 0)
        self.assertEqual(crc32(block), 0)
        for count in range(1, 5):
            block = build_dp_header(b"\x01\x00\x02" * count, 0x35)
            self.assertEqual(int.from_bytes(block[:2], "big"), len(block))
            self.assertEqual(int.from_bytes(block[2:4], "big"), count)
            self.assertEqual(block[4:6], b"\x35\xca")
            self.assertEqual(crc32(block), 0)
        for invalid in (b"", b"a", b"ab", b"abcd"):
            with self.assertRaises(ValueError):
                build_dp_header(invalid)

    def test_all_merge_layouts(self):
        fw, bl, dp = b"F" * 65536, b"B" * 4096, b"\x01\x00\x02"
        header = build_dp_header(dp)
        cases = [
            ({"fw": fw}, fw), ({"bl": bl}, bl),
            ({"dp_records": dp}, header),
            ({"fw": fw, "bl": bl}, fw + bl),
            ({"fw": fw, "dp_records": dp}, fw + b"\xff" * 4096 + header),
            ({"bl": bl, "dp_records": dp}, bl + header),
            ({"fw": fw, "bl": bl, "dp_records": dp}, fw + bl + header),
        ]
        for mode, (inputs, expected) in enumerate(cases):
            with self.subTest(mode=mode):
                self.assertEqual(merge_bin(mode, **inputs), expected)
        self.assertEqual(merge_bin(1, bl=bl, ic_index=2), bl)
        with self.assertRaises(ValueError):
            merge_bin(6, fw=fw)
        with self.assertRaises(ValueError):
            merge_bin(0, fw=fw, ic_index=0)

    def test_supported_text_formats_and_rejection(self):
        plain = "// comment\nFF 26\n/* comment\nignored\n*/\nB0, 12, 34 // tail"
        ssd = "SSD_SEND(0x10,0xFF,0x26);\nSSD_SEND(0x11,0xB0,0x12,0x34);"
        self.assertEqual(parse_dp_text(plain), parse_dp_text(ssd, "ssd_send"))
        for text in ("B0 GG", "Delay(120);", "{0xB0,1,{0x12}}", "B0 /* x */ 12"):
            with self.assertRaises(ValueError):
                parse_dp_text(text)


if __name__ == "__main__":
    unittest.main()
