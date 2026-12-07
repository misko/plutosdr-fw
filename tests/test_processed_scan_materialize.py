"""Check mixed-reader materialization from the authenticated v0.66 input HDL."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "scripts/v066/hdl"
BUILD = ROOT / "scripts/processed_scan/build"


class ProcessedScanMaterializationTest(unittest.TestCase):
    def test_angle_sharing_only_for_compact_edge_builds(self):
        for readers, compact in (
            (["xyz", "id", "edge"], True),
            (["xyz", "edge"], True),
            (["xyz", "id"], True),
            (["xyz"], True),
            (["xyz", "id", "edge"], False),
        ):
            with (
                self.subTest(readers=readers, compact=compact),
                tempfile.TemporaryDirectory() as tmp,
            ):
                dest = Path(tmp)
                for directory in ("core", "wrapper"):
                    shutil.copytree(REFERENCE / directory, dest / directory)
                args = [
                    sys.executable,
                    "-B",
                    BUILD / "materialize.py",
                    dest,
                    "--readers",
                    *readers,
                ]
                if compact:
                    args.append("--compact-rom")
                subprocess.run(args, check=True, capture_output=True)
                manifest = json.loads((dest / "processed-hdl.json").read_text())
                self.assertEqual(manifest["readers"], readers)
                for relative, digest in manifest["sha256"].items():
                    self.assertEqual(
                        hashlib.sha256((dest / relative).read_bytes()).hexdigest(),
                        digest,
                    )

                core = (dest / "core/native_frame_sync.v").read_text()
                wrapper = (dest / "wrapper/sync_recorder_axi.v").read_text()
                self.assertNotRegex(
                    wrapper, re.compile(r'^\s*`include "', re.MULTILINE)
                )
                shared = compact and "edge" in readers
                self.assertEqual((dest / "compact-edge").exists(), shared)
                self.assertEqual("sync_angle shared_cordic(" in wrapper, shared)
                self.assertEqual("sync_angle cordic(" in core, not shared)
                self.assertEqual(
                    "edge_phase phase(" in wrapper, "edge" in readers and not compact
                )
                self.assertEqual(
                    "module pss_taps_sum " in (dest / "core/sync_pss.v").read_text(),
                    shared,
                )
                self.assertEqual(
                    "RATIO_RUN:" in (dest / "core/xyz_bit_decide.v").read_text(), shared
                )
                compact_interval = (BUILD / "compact_period.vh").read_text().strip()
                self.assertEqual(compact_interval in wrapper, shared)


if __name__ == "__main__":
    unittest.main()
