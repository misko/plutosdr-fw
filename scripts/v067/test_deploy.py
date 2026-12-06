"""Verify the variable scan flash gate before any radio access."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.v067 import deploy


class QualificationGate(unittest.TestCase):
    def setUp(self):
        store = tempfile.TemporaryDirectory()
        self.addCleanup(store.cleanup)
        self.root = Path(store.name)
        self.binding = {"dfu_sha256": "a" * 64, "fit_sha256": "b" * 64}
        data = b"checked raw IQ"
        (self.root / "proof").write_bytes(data)
        self.report = dict(self.binding, schema="plutosdr-fw.variable-scan-qualification/v1",
                           phase="ram", serial=deploy.ram.SERIAL, firmware=deploy.pack.VERSION,
                           verified=True, restored=True, tones_verified=True, legacy_verified=True,
                           plans=[dict(target_count=n, complete_sweeps=2, all_targets_verified=True,
                                       iq_counter_verified=True, restored=True) for n in (21, 48)],
                           evidence_sha256={"proof": deploy.pack.sha(data)})
        self.gate = patch.object(deploy, "verify_ram_boot")
        self.gate.start()
        self.addCleanup(self.gate.stop)

    def verify(self):
        (self.root / "ram-qualification.json").write_text(json.dumps(self.report))
        return deploy.verify_qualification(self.root, self.binding)

    def test_accepts_both_plans_and_bound_evidence(self):
        self.assertEqual(self.verify(), self.report)

    def test_requires_both_target_lists(self):
        self.report["plans"].pop()
        with self.assertRaisesRegex(ValueError, "48 targets"):
            self.verify()

    def test_fails_after_iq_mutation(self):
        (self.root / "proof").write_bytes(b"new")
        with self.assertRaisesRegex(ValueError, "evidence differs"):
            self.verify()

    def test_other_device_or_image_rejected(self):
        for field, replacement in [("serial", "foreign"), ("fit_sha256", "c" * 64),
                                   ("dfu_sha256", "d" * 64), ("verified", False),
                                   ("legacy_verified", False), ("tones_verified", False), ("restored", False)]:
            with self.subTest(field=field), patch.dict(self.report, {field: replacement}):
                with self.assertRaisesRegex(ValueError, "qualification"):
                    self.verify()

    def test_evidence_outside_root_rejected(self):
        self.report["evidence_sha256"] = {"../proof": "f" * 64}
        with self.assertRaisesRegex(ValueError, "evidence binding"):
            self.verify()
