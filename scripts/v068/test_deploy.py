"""Test v8 promotion geometry, boot identity and independent evidence binding."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

from scripts.v068 import deploy


class DwellQualificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.binding = {"fit_sha256": "f" * 64, "dfu_sha256": "d" * 64}
        evidence = b"verified IQ"
        (self.root / "archive").write_bytes(evidence)
        self.report = dict(self.binding, schema=deploy.RELEASE.qualification_schema, phase="ram",
                           firmware=deploy.package.VERSION, serial=deploy.scanner.ram.SERIAL, verified=True,
                           archived_iq_regraded=True, restored=True, tones_verified=True, legacy_verified=True,
                           evidence_sha256={"archive": deploy.package.sha(evidence)},
                           plans=[dict(target_count=n, dwell_ms=[20, 100] * (n // 2), complete_sweeps=2,
                                       iq_counter_verified=True, restored=True, all_targets_verified=n == 4)
                                  for n in (4, 48)])

    def verify(self):
        (self.root / "ram-qualification.json").write_text(json.dumps(self.report))
        with patch.object(deploy.scanner, "verify_ram_boot") as verify_boot:
            report = deploy.scanner.verify_qualification(self.root, self.binding, deploy.RELEASE)
            verify_boot.assert_called_once_with(self.root, self.binding, deploy.RELEASE)
            return report

    def test_complete_evidence_and_dual_baseline(self):
        self.assertEqual(self.verify(), self.report)
        self.assertFalse(deploy.RELEASE.baseline_single)
        self.assertEqual(deploy.RELEASE.baseline, "v0.67-plutoplus-spf-variable-scan")

    def test_rejects_changed_dwell_order_or_partial_coverage(self):
        for index, changes in ((0, {"dwell_ms": [100, 20] * 2}), (0, {"all_targets_verified": False}),
                               (1, {"dwell_ms": [20] * 48}), (1, {"complete_sweeps": 1}),
                               (1, {"restored": False}), (1, {"iq_counter_verified": False})):
            with self.subTest(index=index, changes=changes), patch.dict(self.report["plans"][index], changes):
                with self.assertRaises(ValueError):
                    self.verify()

    def test_rejects_old_or_changed_proofs(self):
        for changes in ({"firmware": deploy.RELEASE.baseline}, {"archived_iq_regraded": False},
                        {"phase": "flash"}, {"dfu_sha256": "c" * 64}):
            with self.subTest(changes=changes), patch.dict(self.report, changes):
                with self.assertRaises(ValueError):
                    self.verify()
        (self.root / "archive").write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "qualification evidence differs"):
            self.verify()
