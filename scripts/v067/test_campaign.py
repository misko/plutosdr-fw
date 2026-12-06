"""Exercise offline qualification with stale receipts and changed raw bytes."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import campaign


class ArchiveGate(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_ordinary_compares_saved_bytes_with_the_original_hardware_receipt(self):
        iq = self.root / "ordinary.ci16"
        iq.write_bytes(bytes(32768))
        campaign.save(self.root / "ordinary.json", {
            "passed": True, "serial": campaign.SERIAL, "bytes": 32768,
            "sha256": campaign.digest(iq),
        })
        result, paths = campaign.grade_ordinary(self.root, self.root)
        self.assertTrue(result["passed"])
        self.assertEqual(set(paths), {"ordinary.ci16", "ordinary.json"})
        iq.write_bytes(b"x" * 32768)
        with self.assertRaisesRegex(ValueError, "ordinary dual-RX"):
            campaign.grade_ordinary(self.root, self.root)

    def test_changed_input_during_verification_cannot_be_bound(self):
        p = self.root / "archive"
        p.write_bytes(b"before")

        def interrupted_grade():
            p.write_bytes(b"changed")
            return {"verified": True}

        proof = self.root / "proof.json"
        with self.assertRaisesRegex(ValueError, "changed during"):
            campaign.bind_grade(self.root, [p], interrupted_grade, proof)
        self.assertFalse(proof.exists())

    def test_geometry_regrades_the_archive_and_keeps_the_original_iq_ledger(self):
        case = self.root / "geometry-1"
        case.mkdir()
        for name in campaign.SCAN_FILES:
            (case / name).write_bytes(b"raw")
        campaign.save(case / "plan.json", {"schema": "spf.variable-scan-plan/v1", "frequencies_hz": [88]})
        campaign.save(case / "capture.json", {"uri": campaign.URI, "serial": campaign.SERIAL})
        campaign.save(case / "verification.json", {"verified": True, "cached": True})
        verifier = ModuleType("pluto_plus.position_scan_verify")

        def inspect(directory, *, minimum_sweeps):
            self.assertEqual(minimum_sweeps, 2)
            if (directory / "visits.bin").read_bytes() != b"raw":
                raise ValueError("original IQ hash mismatch")
            return {"verified": True, "complete": 2}

        verifier.verify_position_scan = inspect
        with patch.dict(sys.modules, {verifier.__name__: verifier}):
            result, paths = campaign.grade_scan(self.root, case, [88])
            self.assertEqual(campaign.read(case / "verification.json"), result)
            self.assertNotIn("cached", result)
            self.assertEqual(set(paths), {f"geometry-1/{name}" for name in (*campaign.SCAN_FILES, "verification.json")})
            self.assertEqual(paths["geometry-1/iq-hashes.jsonl"], hashlib.sha256(b"raw").hexdigest())
            with self.assertRaisesRegex(ValueError, "plan or radio"):
                campaign.grade_scan(self.root, case, [99])
            (case / "visits.bin").write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "IQ hash"):
                campaign.grade_scan(self.root, case, [88])

    def test_persistent_evidence_requires_the_deployed_fit_and_distinct_boot(self):
        d = self.root / "flash"
        d.mkdir()
        binding = dict(dfu_sha256="dfu", fit_sha256="fit", libiio_sha256="lib", iiod_sha256="daemon")
        before = {"boot_id": "a"}
        after = dict(boot_id="b", serial=campaign.SERIAL, firmware=campaign.VERSION, physical_2r2t="1",
                     libiio_sha256="lib", iiod_sha256="daemon")
        att = dict(serial=campaign.SERIAL, firmware=campaign.VERSION, fit_sha256="fit",
                   persistent_qspi_fit_verified=True, physical_2r2t=True, protected_regions_verified=True,
                   usb_lan_verified=True)
        for name, data in {
            "candidate-binding": binding, "plan": dict(target_serial=campaign.SERIAL, image_sha256="dfu",
                      fit_sha256="fit", expected_firmware=campaign.VERSION),
            "result": dict(outcome="success", returned_serial=campaign.SERIAL, returned_firmware=campaign.VERSION),
            "before": before, "after": after, "lan-after": after, "attestation": att,
        }.items():
            campaign.save(d / (name + ".json"), data)
        paths = campaign.phase_evidence(self.root, "flash", binding)
        self.assertIn("flash/attestation.json", paths)
        self.assertEqual(len(paths), 7)
        campaign.save(d / "before.json", after)
        with self.assertRaisesRegex(ValueError, "persistent QSPI"):
            campaign.phase_evidence(self.root, "flash", binding)
        campaign.save(d / "before.json", before)
        campaign.save(d / "attestation.json", {**att, "fit_sha256": "wrong"})
        with self.assertRaisesRegex(ValueError, "persistent QSPI"):
            campaign.phase_evidence(self.root, "flash", binding)

    def test_legacy_v5_requires_both_captured_rates(self):
        (self.root / "2500000").mkdir()
        campaign.save(self.root / "2500000/report.json", {"passed": True})
        with self.assertRaisesRegex(ValueError, "both legacy v5 rates"):
            campaign.grade_v5(self.root, self.root)


if __name__ == "__main__":
    unittest.main()
