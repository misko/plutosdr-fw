"""Offline target, persistent-state, topology, and key-rotation guard checks."""

import contextlib
import dataclasses
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import ram


def state(single=False, boot="11111111-1111-1111-1111-111111111111"):
    return dict(
        ram.ENVIRONMENT,
        serial=ram.SERIAL,
        firmware=ram.pack.VERSION if single else ram.pack.PARENT_VERSION,
        boot_id=boot,
        root_model=ram.MODEL,
        eth0_mac="02:11:22:33:44:55",
        phy_compatible="adi,ad9361",
        physical_2r2t="0" if single else "1",
        rx_selector="00000001" if single else "unset",
        tx_selector="00000002" if single else "unset",
        **{f"mtd{n}_sha256": str(n) * 64 for n in range(4)},
        iiod_sha256="a" * 64,
        libiio_sha256="b" * 64,
    )


def output(fields):
    return "\n".join(k + "=" + v for k, v in fields.items()) + "\n"


class RamTests(unittest.TestCase):
    def test_cli_rejects_other_radios_and_unbounded_wait_before_importing_ppu(self):
        required = [
            "--evidence",
            "/missing",
            "--known-hosts",
            "/missing",
            "--password-file",
            "/missing",
        ]
        for extra in (
            ["--host", "192.168.1.20"],
            ["--serial", "other"],
            ["--usb-path", "/sys/bus/usb/devices/5-2"],
            ["--timeout", "0"],
            ["--timeout", "181"],
            [],
        ):
            with self.subTest(extra=extra), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as failure:
                    ram.main(required + extra)
                self.assertEqual(failure.exception.code, 2)

    def test_snapshot_rejects_identity_environment_and_malformed_fields(self):
        original = state()
        self.assertEqual(ram.parse_snapshot(output(original)), original)
        for key, value in (
            ("serial", "other"),
            ("root_model", "v0.65 modified board"),
            ("attr_val", "ad9363a"),
            ("mode", "1r1t"),
            ("eth0_mac", "01:11:22:33:44:55"),
            ("eth0_mac", "00:00:00:00:00:00"),
            ("mtd0_sha256", "bad"),
            ("boot_id", "bad"),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                ram.parse_snapshot(output(dict(original, **{key: value})))
        for bad in (
            output(original) + "serial=" + ram.SERIAL,
            output({k: v for k, v in original.items() if k != "mtd3_sha256"}),
        ):
            with self.assertRaises(ValueError):
                ram.parse_snapshot(bad)

    def test_phy_compatible_accepts_uboot_alias_but_preserves_exact_spelling(self):
        before = dict(state(), phy_compatible="ad9361")
        self.assertEqual(ram.parse_snapshot(output(before))["phy_compatible"], "ad9361")
        self.assertEqual(
            ram.parse_snapshot(output(state()))["phy_compatible"], "adi,ad9361"
        )
        after = dict(
            state(True, "22222222-2222-2222-2222-222222222222"), phy_compatible="ad9361"
        )
        ram.require_preserved(before, after)
        with self.assertRaises(ValueError):
            ram.require_preserved(before, dict(after, phy_compatible="adi,ad9361"))
        for alias in ("ad9363a", "adi,ad9364", "ad9361\0"):
            with self.subTest(alias=alias), self.assertRaises(ValueError):
                ram.parse_snapshot(output(dict(before, phy_compatible=alias)))

    def test_main_holds_station_and_radio_locks_then_attests_paused_automation(self):
        events = []

        @contextlib.contextmanager
        def guard(name):
            events.append(name + " enter")
            try:
                yield
            finally:
                events.append(name + " exit")

        modules = {
            name: types.ModuleType(name)
            for name in (
                "pluto_plus",
                "pluto_plus.hardware",
                "pluto_plus.hardware.preflight",
                "pluto_plus.radio_lock",
                "pluto_plus.release_candidate_lifecycle",
                "pluto_plus.volatile_firmware",
                "bench",
            )
        }
        modules["pluto_plus"].bootstrap_firmware = Mock()
        modules["pluto_plus.hardware.preflight"].verify_metadata_runtime = Mock()
        modules[
            "pluto_plus.release_candidate_lifecycle"
        ].validate_password_file = Mock()
        modules["pluto_plus.radio_lock"].acquire_radio_lock = lambda serial: guard(
            "radio"
        )
        for name in (
            "SshRamBootTransition",
            "execute_ram_boot_plan",
            "prepare_ram_boot_plan",
        ):
            setattr(modules["pluto_plus.volatile_firmware"], name, Mock())
        modules["bench"].station_lock = lambda: guard("station")
        modules["bench"].automation_state = lambda: events.append("automation paused")
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            ram.save(
                evidence / "candidate-binding.json",
                {"firmware": ram.pack.VERSION, "ram_only": True},
            )
            password = evidence / "password"
            password.write_text("mock password")
            with (
                patch.dict(sys.modules, modules),
                patch.object(ram, "register_profile", return_value=("id", "profile")),
                patch.object(
                    ram, "restore", side_effect=lambda *args: events.append("restore")
                ),
            ):
                ram.main(
                    [
                        "--restore",
                        "--evidence",
                        str(evidence),
                        "--known-hosts",
                        str(evidence / "pin"),
                        "--password-file",
                        str(password),
                    ]
                )
        self.assertEqual(
            events,
            [
                "station enter",
                "radio enter",
                "automation paused",
                "restore",
                "radio exit",
                "station exit",
            ],
        )

    def test_all_four_qspi_partitions_and_tuple_are_required_unchanged(self):
        before = state()
        after = state(True, "22222222-2222-2222-2222-222222222222")
        ram.require_preserved(before, after)
        for key in [
            *(f"mtd{n}_sha256" for n in range(4)),
            *ram.ENVIRONMENT,
            "serial",
            "root_model",
            "phy_compatible",
        ]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                ram.require_preserved(before, dict(after, **{key: "changed"}))
        with self.assertRaises(ValueError):
            ram.require_preserved(before, dict(after, boot_id=before["boot_id"]))

    def test_single_topology_requires_rx0_tx2_and_correct_firmware(self):
        for fields in (
            state(),
            dict(state(True), rx_selector="00000002"),
            dict(state(True), tx_selector="00000001"),
            dict(state(True), firmware=ram.pack.PARENT_VERSION),
        ):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                ram.snapshot(
                    Mock(run=Mock(return_value=output(fields))),
                    firmware=ram.pack.VERSION,
                    single=True,
                )
        transport = Mock(run=Mock(return_value=output(state(True))))
        ram.snapshot(transport, firmware=ram.pack.VERSION, single=True)
        self.assertEqual(transport.run.call_args.kwargs["stdin"], ram.SNAPSHOT)

    def test_artifact_header_rejects_persistent_other_version_or_parent_before_loading_image(
        self,
    ):
        binding = {
            "schema": "plutosdr-fw.wideband-fixed-artifact/v1",
            "firmware": ram.pack.VERSION,
            "variant": "1r1t-ram",
            "ram_only": True,
            "hardware_qualified": False,
            "parent_dfu_sha256": ram.pack.PARENT_SHA,
            "topology": {"target_serial": ram.SERIAL},
        }
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            for key, value in (
                ("variant", "2r2t"),
                ("ram_only", False),
                ("hardware_qualified", True),
                ("parent_dfu_sha256", "0" * 64),
                ("firmware", "v0.64"),
            ):
                (directory / "artifact.json").write_text(
                    json.dumps(dict(binding, **{key: value}))
                )
                with self.subTest(key=key), self.assertRaises(ValueError):
                    ram.validate_image_dir(directory)

    def test_dynamic_profile_is_ram_only_exact_bytes_and_single_return(self):
        @dataclasses.dataclass
        class Profile:
            policy: object
            persistent_allowed: bool = True
            metadata_abi: int = 1
            source_iio_layout: object = None
            return_iio_layout: object = None
            allowed_before_firmwares: tuple = ()

        policy = Mock()
        policy.model_copy.side_effect = lambda *, update: update
        ppu = types.SimpleNamespace(
            STANDALONE_FLASH_PROFILES={"base": Profile(policy)},
            PAIRED_RX_TX_CAPABLE_LAYOUT="paired",
            SINGLE_RX_TX_CAPABLE_LAYOUT="single",
        )
        doctor = types.ModuleType("pluto_plus.doctor")
        doctor.FEATURE_103_V1_RELEASE_RAM_POLICY = types.SimpleNamespace(
            profile_id="base"
        )
        binding = {
            "dfu_sha256": "a" * 64,
            "firmware": ram.pack.VERSION,
            "fit_sha256": "b" * 64,
            "fit_bytes": 123,
            "libiio_source": "c" * 40,
            "firmware_source": "d" * 40,
        }
        with patch.dict(
            sys.modules,
            {"pluto_plus": types.ModuleType("pluto_plus"), "pluto_plus.doctor": doctor},
        ):
            identity, profile = ram.register_profile(ppu, binding, Path(ram.IMAGE))
        self.assertIs(ppu.STANDALONE_FLASH_PROFILES[identity], profile)
        self.assertFalse(profile.persistent_allowed)
        self.assertEqual(profile.metadata_abi, 3)
        self.assertEqual(
            (profile.source_iio_layout, profile.return_iio_layout), ("paired", "single")
        )
        self.assertEqual(profile.allowed_before_firmwares, (ram.pack.PARENT_VERSION,))
        self.assertEqual(profile.policy["asset_sha256"], binding["dfu_sha256"])
        self.assertEqual(profile.policy["fit_body_sha256"], binding["fit_sha256"])
        self.assertFalse(profile.policy["hardware_qualified"])

    def test_lan_key_rotation_requires_attested_serial_and_backs_up_pin(self):
        class KeyChanged(RuntimeError):
            pass

        helper = types.ModuleType("pluto_plus.setup_helper")
        helper.SetupSshHostKeyChangedError = KeyChanged
        ppu = Mock()
        ppu._inspect_iio_context.return_value = {"hw_serial": ram.SERIAL}
        before, after = state(), state(True, "22222222-2222-2222-2222-222222222222")
        after["eth0_mac"] = "02:22:33:44:55:66"
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            pin = evidence / "lan.known_hosts"
            pin.write_text("old pin")
            with (
                patch.dict(
                    sys.modules,
                    {
                        "pluto_plus": types.ModuleType("pluto_plus"),
                        "pluto_plus.setup_helper": helper,
                    },
                ),
                patch.object(ram, "attest_iio") as attest,
                patch.object(ram, "snapshot", side_effect=[KeyChanged(), after]),
                patch.object(ram.subprocess, "run") as run,
            ):
                ram.returned_lan(
                    ppu,
                    "profile",
                    "secret",
                    pin,
                    evidence,
                    before,
                    after,
                    firmware=ram.pack.VERSION,
                    single=True,
                    timeout=30,
                )
                attest.assert_called_once()
                self.assertEqual(
                    run.call_args.args[0],
                    [
                        "sudo",
                        "-n",
                        "ip",
                        "neigh",
                        "replace",
                        ram.HOST,
                        "lladdr",
                        after["eth0_mac"],
                        "dev",
                        "enp132s0",
                        "nud",
                        "reachable",
                    ],
                )
                self.assertEqual(
                    (evidence / "lan-pre-rotation.known_hosts").read_text(), "old pin"
                )
                ppu.rotate_lan_ssh_host_key_after_attested_return.assert_called_once()
            ppu.reset_mock()
            with (
                patch.dict(
                    sys.modules,
                    {
                        "pluto_plus": types.ModuleType("pluto_plus"),
                        "pluto_plus.setup_helper": helper,
                    },
                ),
                patch.object(
                    ram, "attest_iio", side_effect=ValueError("foreign serial")
                ),
                patch.object(ram.subprocess, "run"),
            ):
                with self.assertRaises(ValueError):
                    ram.returned_lan(
                        ppu,
                        "profile",
                        "secret",
                        pin,
                        evidence,
                        before,
                        after,
                        firmware=ram.pack.VERSION,
                        single=True,
                        timeout=30,
                    )
                ppu.rotate_lan_ssh_host_key_after_attested_return.assert_not_called()

    def test_restore_reconciles_uncertain_reboot_without_repeating_it(self):
        before = state()
        current = state(True, "22222222-2222-2222-2222-222222222222")
        after = state(False, "33333333-3333-3333-3333-333333333333")
        ppu, transport = Mock(), Mock()
        transport.run.side_effect = OSError("reboot closed SSH")
        ppu.BoundSshBootstrapTransport.return_value = transport
        with tempfile.TemporaryDirectory() as temporary:
            evidence = Path(temporary)
            ram.save(evidence / "before.json", before)
            (evidence / "returned-usb.known_hosts").write_text("pin")
            args = types.SimpleNamespace(evidence=evidence, execute=True, timeout=30)
            with (
                patch.object(ram, "snapshot", side_effect=[current, after]),
                patch.object(ram, "attest_iio"),
                patch.object(ram, "usb_interface", return_value="usb-test"),
                patch.object(
                    ram,
                    "enroll_usb",
                    return_value=({"usb_interface": "usb-test"}, Mock()),
                ),
                patch.object(ram, "returned_lan") as lan,
            ):
                ram.restore(args, ppu, "profile", "secret")
            transport.run.assert_called_once()
            command = transport.run.call_args.args[0]
            self.assertIn(ram.SERIAL, command)
            self.assertIn(current["boot_id"], command)
            self.assertIn("/sbin/reboot", command)
            self.assertNotIn("saveenv", command)
            self.assertNotIn("fw_setenv", command)
            lan.assert_called_once()
            self.assertTrue(
                json.loads((evidence / "restore/result.json").read_text())["restored"]
            )


if __name__ == "__main__":
    unittest.main()
