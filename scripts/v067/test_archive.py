import tempfile
import unittest
from pathlib import Path

from qualify import record_locally


class ArchiveTests(unittest.TestCase):
    def test_archive_is_exposed_after_the_capture_returns(self):
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "target"

            def capture(path):
                self.assertFalse(target.exists())
                path.mkdir()
                (path / "visits.bin").write_bytes(b"dual RX")
                self.assertFalse(target.exists())

            record_locally(target, capture)
            self.assertEqual((target / "visits.bin").read_bytes(), b"dual RX")
            with self.assertRaises(FileExistsError):
                record_locally(target, capture)

    def test_partial_receipts_survive_a_capture_error(self):
        with tempfile.TemporaryDirectory() as scratch:
            target = Path(scratch) / "target"

            def capture(path):
                path.mkdir()
                (path / "fixture.json").write_text('{"restored": true}')
                raise RuntimeError("START failed")

            with self.assertRaisesRegex(RuntimeError, "START failed"):
                record_locally(target, capture)
            self.assertTrue((target / "fixture.json").is_file())
