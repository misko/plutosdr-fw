"""Persistent admission binds the RAM proof, target, topology and protected state."""

import contextlib
import copy
import io
import unittest

import deploy
import ram
from test_ram import state


def records():
    binding = {
        "schema": "plutosdr-fw.wideband-fixed-artifact/v1",
        "firmware": ram.pack.VERSION,
        "variant": "1r1t",
        "ram_only": False,
        "hardware_qualified": False,
        "topology": {"target_serial": ram.SERIAL},
        "parent_dfu_sha256": ram.pack.PARENT_SHA,
        "kernel_source": "f" * 40,
        "libiio_source": deploy.LATCH_SOURCE,
        "fit_sha256": "a" * 64,
        "fit_bytes": 123456,
        "dfu_sha256": "b" * 64,
        "dfu_bytes": 123472,
        "iiod_sha256": "a" * 64,
        "libiio_sha256": "b" * 64,
    }
    qualification = {
        "schema": "plutosdr-fw.v065-bench-qualification/v1",
        "passed": True,
        "radio": {"serial": ram.SERIAL, "uri": "ip:" + ram.HOST},
        "artifact": dict(binding),
        "rates": [
            {
                "sample_rate_hz": 60_000_000,
                "rf_bandwidth_hz": 56_000_000,
                "gain_modes": [
                    {
                        "gain_mode": mode,
                        "fixed_burst_verified": True,
                        "witness_verified": True,
                        "payload_counter_interval_bracketed": True,
                        "fixed_payload_bytes": 12_000_000,
                        "payload_samples": 3_000_000,
                        "payload_clipped_samples": 0,
                        "witness_clipped_samples": 0,
                    }
                    for mode in ("manual", "slow_attack")
                ],
            }
        ],
    }
    return qualification, binding, dict(binding, variant="1r1t-ram", ram_only=True)


class DeploymentTests(unittest.TestCase):
    def test_reopened_native_records_must_still_be_the_expected_rate_mode_and_payload(
        self,
    ):
        common = {
            "verified": True,
            "serial": ram.SERIAL,
            "sample_rate_hz": 60_000_000,
            "rf_bandwidth_hz": 56_000_000,
            "gain_mode": "manual",
        }
        fixed = dict(
            common, iq_bytes=12_000_000, samples_per_rx=3_000_000, clipped_samples=0
        )
        witness = dict(
            common,
            payload_iq_bytes=12_000_000,
            payload_counter_interval_bracketed=True,
            payload_clipped_samples=0,
            witness_clipped_samples=0,
        )
        deploy.require_capture_records(fixed, witness, "manual")
        for index, changes in (
            (0, {"sample_rate_hz": 50_000_000}),
            (0, {"gain_mode": "slow_attack"}),
            (0, {"clipped_samples": 1}),
            (1, {"payload_counter_interval_bracketed": False}),
            (1, {"witness_clipped_samples": 1}),
            (1, {"payload_iq_bytes": 10_000_000}),
        ):
            records = [fixed, witness]
            records[index] = dict(records[index], **changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                deploy.require_capture_records(*records, "manual")

    def test_cli_rejects_other_endpoints_before_any_hardware_import(self):
        for extra in (["--host", "192.168.1.20"], ["--serial", "other"]):
            with (
                self.subTest(extra=extra),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit),
            ):
                deploy.main(extra)

    def test_ram_qualification_binds_target_image_both_modes_and_counter_proof(self):
        qualification, binding, ram_binding = records()
        deploy.require_qualification(qualification, binding, ram_binding)
        mutations = (
            lambda q: q.update(passed=False),
            lambda q: q["radio"].update(serial="another-radio"),
            lambda q: q["radio"].update(uri="ip:192.168.1.20"),
            lambda q: q["artifact"].update(dfu_sha256="c" * 64),
            lambda q: q["rates"][0].update(rf_bandwidth_hz=50_000_000),
            lambda q: q["rates"][0]["gain_modes"].pop(),
            lambda q: q["rates"][0]["gain_modes"][0].update(witness_verified=False),
            lambda q: q["rates"][0]["gain_modes"][0].update(
                payload_counter_interval_bracketed=False
            ),
            lambda q: q["rates"][0]["gain_modes"][1].update(witness_clipped_samples=1),
        )
        for mutate in mutations:
            q = copy.deepcopy(qualification)
            mutate(q)
            with self.subTest(q=q), self.assertRaises(ValueError):
                deploy.require_qualification(q, binding, ram_binding)

    def test_reject_ram_label_different_payload_or_foreign_persistent_target(self):
        q, binding, ram_binding = records()
        for changes in (
            {"ram_only": True},
            {"variant": "2r2t"},
            {"topology": {"target_serial": "other"}},
            {"fit_bytes": 123457},
            {"iiod_sha256": "c" * 64},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                deploy.require_qualification(q, dict(binding, **changes), ram_binding)

    def test_persistent_return_allows_only_firmware_and_environment_fit_size_update(
        self,
    ):
        _, binding, _ = records()
        before = state()
        after = dict(
            state(True, "22222222-2222-2222-2222-222222222222"),
            mtd1_sha256="d" * 64,
            mtd3_sha256="e" * 64,
        )
        env = {"fit_size": "123", "mode": "2r2t", "other": "unchanged"}
        expected = dict(env, fit_size=f"{binding['fit_bytes']:X}")
        deploy.require_persistent_return(before, after, binding, env, expected)
        for key in (
            "mtd0_sha256",
            "mtd2_sha256",
            *ram.ENVIRONMENT,
            "root_model",
            "phy_compatible",
            "iiod_sha256",
            "libiio_sha256",
            "rx_selector",
            "tx_selector",
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                deploy.require_persistent_return(
                    before, dict(after, **{key: "changed"}), binding, env, expected
                )
        for wrong in (
            dict(expected, mode="1r1t"),
            dict(expected, unexpected="key"),
            dict(expected, fit_size="wrong"),
        ):
            with self.subTest(wrong=wrong), self.assertRaises(ValueError):
                deploy.require_persistent_return(before, after, binding, env, wrong)
        with self.assertRaises(ValueError):
            deploy.require_persistent_return(
                before, dict(after, boot_id=before["boot_id"]), binding, env, expected
            )


if __name__ == "__main__":
    unittest.main()
