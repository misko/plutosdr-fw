from pathlib import Path
import hashlib
import json
import unittest

from scripts.v075 import package
from scripts.v075.rtl import apply


class TrackedEdgeRelease(unittest.TestCase):
    def test_bitstream_must_be_exact_qualified_container(self):
        with self.assertRaisesRegex(ValueError, "bitstream qualified"):
            package.package(b"unused", b"other bitstream", "example")

    def test_pins_bind_both_board_and_new_receiver(self):
        pins = package.PINS
        self.assertEqual(apply.digest(apply.HERE / "receiver.patch"), pins["patch_sha256"])
        self.assertEqual(len(pins["receiver"]), 17)
        self.assertIn("core/edge_single_track.v", pins["receiver"])
        self.assertIn("core/edge_timing_core.v", pins["receiver"])
        canonical_inputs = (json.dumps(pins["receiver"], indent=2) + "\n").encode()
        self.assertEqual(hashlib.sha256(canonical_inputs).hexdigest(), pins["source_inputs_sha256"])
        self.assertIn(pins["public_incremental_sha256"], (apply.HERE / "build.tcl").read_text())

    def test_unrelated_receiver_source_is_rejected_before_output_created(self):
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as tmp:
            broken = Path(tmp)
            with self.assertRaises(FileNotFoundError):
                apply.materialize(broken, broken / "result")
            self.assertFalse((broken / "result").exists())


if __name__ == "__main__":
    unittest.main()
