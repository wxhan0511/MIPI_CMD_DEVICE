import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, "-m", "gtb_port", *map(str, args)],
                              cwd=ROOT, capture_output=True, text=True)

    def test_crc_vector_through_cli(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "vector.bin"
            source.write_bytes(b"123456789")
            result = self.run_cli("crc", source)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "0376E6E7")

    def test_merge_creates_binary_and_refuses_clobber(self):
        with tempfile.TemporaryDirectory() as folder:
            source, output = Path(folder) / "init.txt", Path(folder) / "out.bin"
            source.write_text("FF 10\nB0 01 02\n", encoding="utf-8")
            args = ("merge", "--mode", "2", "--dp", source, "--output", output)
            result = self.run_cli(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = output.read_bytes()
            self.assertEqual(int.from_bytes(data[:2], "big"), len(data))
            self.assertEqual(data[12:21], bytes.fromhex("FF0010 B00001 B00102"))
            result = self.run_cli(*args)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), data)

    def test_invalid_hex_is_actionable_error(self):
        result = self.run_cli("packets", "GG")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
