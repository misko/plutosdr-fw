import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v070 import cabled_lower


class LowerReferenceTest(unittest.TestCase):
    def setUp(self):
        reference = json.loads(cabled_lower.REFERENCE.read_bytes())
        self.epoch = reference["candidates"][0]
        self.row = dict(
            source_phase=self.epoch["native_sample"] + reference["period_native_samples"] + 48,
            cfo_hz=self.epoch["cfo_hz"] + 1000,
            event_sample=456789,
            visit=2,
        )
        self.evidence = {
            "fixture": {"source_sha256": reference["native_fixture_sha256"]},
            "archive_verification": {"passed": True},
            "passed": False,
            "science": {
                "pilot_reference": {"secondary_reference_sha256": reference["reference_sha256"]},
                "timing": {"events": 3, "matched": 2},
                "pilot_clock_matches": {
                    "clocks": {
                        "first": {
                            "observations": [{"abs_cfo_error_hz": 9}, {"abs_cfo_error_hz": 10}],
                            "matched": 2,
                            "cfo_within_limits": True,
                        }
                    },
                    "unmatched": [self.row],
                    "distinct_observations": 2,
                },
                "rows": 3,
                "independently_confirmed": 3,
                "positive_visits": 2,
                "expected_positive_visits": 2,
                "far_off_target_rows": 0,
                "intervals": {"inconsistent": 0},
            },
        }

    def grade(self, archive=True):
        return cabled_lower.assess(self.evidence, {"passed": archive})

    def test_both_weak_coordinates_are_required_at_fixed_phase(self):
        self.assertTrue(self.grade()["passed"])
        self.assertFalse(self.grade()["strict_reference_passed"])
        self.assertEqual(len(self.grade()["additional_corroborated"]), 1)
        for key in ("source_phase", "cfo_hz"):
            with self.subTest(key=key):
                self.row[key] += 1
                self.assertFalse(self.grade()["passed"])
                self.row[key] -= 1

    def test_transport_counts_and_out_of_band_false_positives_remain_gates(self):
        self.assertFalse(self.grade(archive=False)["passed"])
        self.evidence["science"]["rows"] += 1
        self.assertFalse(self.grade()["passed"])
        self.evidence["science"]["rows"] -= 1
        self.evidence["science"]["far_off_target_rows"] = 1
        self.assertFalse(self.grade()["passed"])

    def test_fixture_source_must_match(self):
        self.evidence["fixture"]["source_sha256"] = "wrong"
        with self.assertRaises(ValueError):
            self.grade()
