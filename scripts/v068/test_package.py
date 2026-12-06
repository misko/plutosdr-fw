import unittest
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v068 import package


class PackageTests(unittest.TestCase):
    def test_only_accepts_exact_v067_parent(self):
        with self.assertRaisesRegex(ValueError, "v0.67"):
            package.build(b"foreign", {}, b"daemon", b"library")

    def test_userspace_hashes_are_checked_before_reading_fit(self):
        raw = b"fixture"
        pins = {"linux": package.KERNEL_SOURCE, "libiio": "4" * 40,
                "sha256": {"iiod": "5" * 64, "libiio": "6" * 64}}
        with patch.object(package, "PARENT_SHA", package.sha(raw)):
            with self.assertRaisesRegex(ValueError, "component hash"):
                package.build(raw, pins, b"other daemon", b"library")
