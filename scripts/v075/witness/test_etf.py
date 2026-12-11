import tempfile
import unittest
from pathlib import Path

import etf


class WitnessTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.arm = (1 << 61) - 3
        self.seal = dict(arm=self.arm, end=self.arm + etf.SCIENCE, rows=1, status=2, dropped=0, partial=0)
        (self.folder / "edge-lower.etf").write_bytes(etf.MODE_REGISTERS.pack(5, etf.SCIENCE, etf.TAG, 0))
        self.table = self.folder / "edge-lower.table"
        self.table.write_bytes(self.row())

    def row(self, *, delta=29, tag=etf.TAG, flags=3, offset=-17):
        tick = self.arm + delta
        return etf.ROW.pack(tick & 0xffffffff, tick >> 32, (-208597) & 0xffffffff, flags,
                            offset & 0xffffffff, tag, *([0] * 26))

    def decode(self):
        return etf.decode_lower(self.folder, self.seal)

    def test_signed_fields_and_counter_wrap(self):
        self.assertEqual(self.decode(), [dict(center_counter=self.arm + 29, offset_samples_q12=-17,
                                              cfo_hz=-208597, flags=3, qualified=True)])

    def test_empty_sealed_dwell(self):
        self.seal["rows"] = 0
        self.table.write_bytes(b"")
        summary = etf.verify_lower(self.folder, self.seal)
        self.assertEqual(summary["qualified_rows"], 0)
        self.assertIsNone(summary["first_qualified_counter"])

    def test_failed_score_is_diagnostic(self):
        self.table.write_bytes(self.row(flags=6))
        self.assertFalse(self.decode()[0]["qualified"])

    def test_bad_seals_and_counts(self):
        for field, value in [("status", 1), ("status", 6), ("dropped", 1), ("partial", 1),
                             ("rows", 97), ("rows", -1), ("end", self.arm + 1)]:
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValueError):
                    etf.decode_lower(self.folder, dict(self.seal, **{field: value}))

    def test_bad_records(self):
        for kw in [dict(tag=0), dict(flags=11), dict(flags=7), dict(flags=1), dict(delta=-1),
                   dict(delta=etf.SCIENCE), dict(offset=1 << 25)]:
            with self.subTest(kw=kw):
                self.table.write_bytes(self.row(**kw))
                with self.assertRaises(ValueError):
                    self.decode()
        self.table.write_bytes(self.row() * 2)
        self.seal["rows"] = 2
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            self.decode()

    def test_quiet_wrong_mode_or_cue(self):
        self.seal["rows"] = 0
        self.table.write_bytes(b"")
        for mode, cues in [(3, 0), (5, 1)]:
            (self.folder / "edge-lower.etf").write_bytes(etf.MODE_REGISTERS.pack(mode, etf.SCIENCE, etf.TAG, cues))
            with self.assertRaises(ValueError):
                self.decode()


if __name__ == "__main__":
    unittest.main()
