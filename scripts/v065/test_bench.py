import unittest

from bench import HOST, LIMIT_SECONDS, SCHEMA, SERIAL, reserve


class BudgetTests(unittest.TestCase):
    def base(self):
        return {
            "schema": SCHEMA,
            "host": HOST,
            "serial": SERIAL,
            "maximum_seconds": LIMIT_SECONDS,
            "host_boot_id": "boot",
            "first_capture_monotonic_ns": None,
            "reserved_rf_seconds": 0,
            "attempts": [],
        }

    def test_first_capture_starts_wall_window_and_failure_cannot_refund(self):
        row = self.base()
        reserve(row, 0.05, 10**9, "boot")
        self.assertEqual(row["first_capture_monotonic_ns"], 10**9)
        self.assertEqual(row["reserved_rf_seconds"], 0.05)
        reserve(row, 0.05, 2 * 10**9, "boot")
        self.assertEqual(row["reserved_rf_seconds"], 0.1)

    def test_identity_and_limit_are_fixed(self):
        for field, value in [
            ("host", "192.168.1.20"),
            ("serial", "other"),
            ("maximum_seconds", 3600),
            ("host_boot_id", "other"),
        ]:
            with self.subTest(field=field):
                row = self.base()
                row[field] = value
                with self.assertRaises(ValueError):
                    reserve(row, 0.05, 10**9, "boot")

    def test_closed_campaign_cannot_admit_another_burst(self):
        row = self.base()
        row["closed_utc"] = "2026-11-29T02:05:46Z"
        with self.assertRaisesRegex(RuntimeError, "closed"):
            reserve(row, 0.05, 10**9, "boot")

    def test_expired_wall_window_and_cumulative_limit_reject(self):
        row = self.base()
        reserve(row, 0.05, 10**9, "boot")
        with self.assertRaises(RuntimeError):
            reserve(row, 0.05, 1742 * 10**9, "boot")
        row = self.base()
        row["reserved_rf_seconds"] = 1800
        with self.assertRaises(RuntimeError):
            reserve(row, 0.05, 10**9, "boot")

    def test_nonfinite_unbounded_and_backwards_time_reject(self):
        for seconds in [float("nan"), float("inf"), 0, -1, 1.01]:
            with self.assertRaises(ValueError):
                reserve(self.base(), seconds, 10**9, "boot")
        row = self.base()
        reserve(row, 0.05, 10**9, "boot")
        with self.assertRaises(RuntimeError):
            reserve(row, 0.05, 0, "boot")


if __name__ == "__main__":
    unittest.main()
