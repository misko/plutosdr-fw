"""The physical weak-upper gate requires folded confirmations across both visits."""

import json
import tempfile
import unittest
from pathlib import Path

from scripts.v071.edge_bench import WEAK_CFO, grade_upper


def edge(visit, cfo, *, period=None):
    return {
        "visit": visit,
        "kind": "edge",
        "fields": {"side": "upper", "confirmation": 2},
        "metrics": {"lock_flags": 3, "period_q16": period, "cfo_hz": cfo},
    }


class FoldedReplayTest(unittest.TestCase):
    def grade(self, rows):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            (target / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            return grade_upper(None, target)

    def test_two_confirmed_visits(self):
        result = self.grade([edge(0, -125300), edge(1, -125410)])
        self.assertTrue(result["passed"])
        self.assertEqual(result["folded"], 2)

    def test_rejects_missing_visit_outlier_or_mixed_detector(self):
        cases = (
            [],
            [edge(1, WEAK_CFO)],
            [edge(0, WEAK_CFO), edge(1, WEAK_CFO + 1001)],
            [edge(0, WEAK_CFO), edge(1, WEAK_CFO), edge(1, WEAK_CFO, period=1)],
        )
        for rows in cases:
            with self.subTest(rows=rows):
                self.assertFalse(self.grade(rows)["passed"])


if __name__ == "__main__":
    unittest.main()
