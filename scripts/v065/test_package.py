"""Check DTB-only topology edits, paired userspace updates and inherited payloads."""

import gzip
import hashlib
import subprocess
import tempfile
import unittest
from collections import OrderedDict
from pathlib import Path

import package as pack


class PackagingTests(unittest.TestCase):
    def entries(self):
        entries = OrderedDict()
        versions = (
            "device-fw "
            + pack.PARENT_VERSION
            + "\nlinux pinned-linux\nlibiio pinned-iiod\n"
        ).encode()
        for index, (name, mode, payload) in enumerate(
            (
                ("usr/sbin/iiod", 0o100755, b"unchanged-daemon"),
                ("usr/lib/libiio.so.0.25", 0o100755, b"unchanged-library"),
                ("usr/lib/libiio.so.0", 0o120777, b"libiio.so.0.25"),
                ("dev/console", 0o020600, b""),
                ("opt/VERSIONS", 0o100644, versions),
            ),
            1,
        ):
            entries[name] = (
                [index, mode, 4, 5, 1, 123, len(payload), 2, 3, 5, 1, len(name) + 1, 0],
                payload,
            )
        return entries

    def dtb(self, two_rx=True):
        source = """/dts-v1/; / {
            model = "Analog Devices PlutoSDR Rev.C (Z7010/AD9363)";
            amba { spi@e0006000 { ad9361-phy@0 { compatible = "adi,ad9363a";
                adi,frequency-division-duplex-mode-enable; ENABLE
                adi,rx-path-clock-frequencies = <983040000 245760000 122880000 61440000 30720000 30720000>;
            }; }; };
            fpga-axi@0 {
                cf-ad9361-dds-core-lpc@79024000 { compatible = "adi,axi-ad9361-dds-6.00.a"; reg = <0x79024000 0x10000>; };
                cf-ad9361-lpc@79020000 { compatible = "adi,axi-ad9361-6.00.a";
                    reg = <0x79020000 0x10000>; dmas = <1 0>; dma-names = "rx"; };
            };
        };""".replace("ENABLE", "adi,2rx-2tx-mode-enable;" if two_rx else "")
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "test.dts").write_text(source)
            subprocess.run(
                [
                    "dtc",
                    "-q",
                    "-I",
                    "dts",
                    "-O",
                    "dtb",
                    "-o",
                    str(path / "test.dtb"),
                    str(path / "test.dts"),
                ],
                check=True,
            )
            return (path / "test.dtb").read_bytes()

    def fit(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary)
            (path / "rootfs").write_bytes(
                gzip.compress(pack.base.legacy.archive(self.entries()))
            )
            (path / "radio.dtb").write_bytes(self.dtb())
            source = """/dts-v1/; / { timestamp = <123>; images {
                fdt@1 { data = /incbin/("radio.dtb"); compression = "none"; type = "flat_dt"; };
                fdt@2 { data = /incbin/("radio.dtb"); compression = "none"; type = "flat_dt"; };
                fdt@3 { data = /incbin/("radio.dtb"); compression = "none"; type = "flat_dt"; };
                linux_kernel@1 { data = [01 02]; compression = "none"; hash@1 { algo = "sha256"; value = [00]; }; };
                ramdisk@1 { data = /incbin/("rootfs"); compression = "gzip"; hash@1 { algo = "md5"; value = [00]; }; };
                fpga@1 { data = [05 06]; hash@1 { algo = "sha256"; value = [00]; }; };
            }; configurations { default = "config@0"; config@0 { kernel = "linux_kernel@1";
                ramdisk = "ramdisk@1"; fpga = "fpga@1"; fdt = "fdt@3"; }; }; };"""
            (path / "fit.dts").write_text(source)
            subprocess.run(
                [
                    "dtc",
                    "-q",
                    "-I",
                    "dts",
                    "-O",
                    "dtb",
                    "-o",
                    str(path / "fit.itb"),
                    str(path / "fit.dts"),
                ],
                check=True,
            )
            fit = pack.Fit((path / "fit.itb").read_bytes())
            nodes = fit.nodes()
            for name, props in nodes.items():
                if name.startswith("/images/") and name.count("/") == 3:
                    parent = name.rsplit("/", 1)[0]
                    algo = props["algo"].rstrip(b"\0").decode()
                    fit.replace(
                        name, "value", hashlib.new(algo, nodes[parent]["data"]).digest()
                    )
            return fit.packed()

    def test_rootfs_version_only_preserves_metadata_order_and_executables(self):
        before = self.entries()
        original = gzip.compress(pack.base.legacy.archive(before))
        output, changed = pack.replace_rootfs(original)
        after = pack.cpio.read_newc(gzip.decompress(output))
        self.assertEqual(list(after), list(before))
        self.assertEqual(set(changed), {"opt/VERSIONS"})
        for name, (metadata, payload) in after.items():
            self.assertEqual(
                metadata[:6] + metadata[7:], before[name][0][:6] + before[name][0][7:]
            )
            if name != "opt/VERSIONS":
                self.assertEqual(payload, before[name][1])
        self.assertIn(("device-fw " + pack.VERSION).encode(), after["opt/VERSIONS"][1])
        self.assertIn(
            b"linux pinned-linux\nlibiio pinned-iiod", after["opt/VERSIONS"][1]
        )
        self.assertEqual(output, pack.replace_rootfs(original)[0])

    def test_userspace_bundle_replaces_only_approved_files_and_identity(self):
        before = self.entries()
        original = gzip.compress(pack.base.legacy.archive(before))
        replacements = {
            "usr/sbin/iiod": b"new-daemon",
            "usr/lib/libiio.so.0.25": b"new-library",
        }
        output, changed = pack.replace_rootfs(original, replacements, "a" * 40)
        after = pack.cpio.read_newc(gzip.decompress(output))
        self.assertEqual(set(changed), set(replacements) | {"opt/VERSIONS"})
        self.assertIn(b"libiio " + b"a" * 40, after["opt/VERSIONS"][1])
        self.assertIn(b"linux pinned-linux", after["opt/VERSIONS"][1])
        for name, data in replacements.items():
            self.assertEqual(after[name][1], data)
        self.assertEqual(after["usr/lib/libiio.so.0"], before["usr/lib/libiio.so.0"])

    def test_reject_partial_bundle_or_unapproved_executable(self):
        original = gzip.compress(pack.base.legacy.archive(self.entries()))
        for replacements, source in (
            ({"usr/sbin/iiod": b"new"}, "a" * 40),
            ({"dev/console": b"bad"}, "a" * 40),
            ({name: b"new" for name in pack.EXECUTABLES}, None),
            ({}, "a" * 40),
        ):
            with self.subTest(replacements=replacements), self.assertRaises(ValueError):
                pack.replace_rootfs(original, replacements, source)

    def test_default_preserves_dtbs_kernel_fpga_and_configuration(self):
        original = self.fit()
        output, binding = pack.build_variant(original, "2r2t")
        before, after = pack.Fit(original).nodes(), pack.Fit(output).nodes()
        self.assertEqual(
            before["/configurations/config@0"], after["/configurations/config@0"]
        )
        for path in (*pack.DTBS, "/images/linux_kernel@1", "/images/fpga@1"):
            self.assertEqual(before[path], after[path])
        self.assertFalse(binding["ram_only"])
        self.assertFalse(binding["hardware_qualified"])
        self.assertTrue(binding["kernel_and_fpga_preserved"])

    def test_ram_variant_rx0_tx2_retains_ad9361_counter_path_and_board_model(self):
        original = self.fit()
        replacements = {
            "usr/sbin/iiod": b"new-daemon",
            "usr/lib/libiio.so.0.25": b"new-library",
        }
        output, binding = pack.build_variant(
            original, "1r1t-ram", replacements, "a" * 40
        )
        before, after = pack.Fit(original).nodes(), pack.Fit(output).nodes()
        self.assertTrue(binding["ram_only"])
        self.assertFalse(binding["uboot_environment_write_requested"])
        self.assertFalse(binding["hardware_qualified"])
        self.assertTrue(binding["requires_runtime_topology_attestation"])
        for path in pack.DTBS:
            dtb, original_dtb = (
                pack.Fit(after[path]["data"]).nodes(),
                pack.Fit(before[path]["data"]).nodes(),
            )
            self.assertNotIn("adi,2rx-2tx-mode-enable", dtb[pack.PHY])
            self.assertEqual(dtb[pack.PHY]["compatible"], b"adi,ad9361\0")
            self.assertEqual(dtb[pack.PHY]["adi,1rx-1tx-mode-use-rx-num"], b"\0\0\0\1")
            self.assertEqual(dtb[pack.PHY]["adi,1rx-1tx-mode-use-tx-num"], b"\0\0\0\2")
            self.assertEqual(
                dtb[pack.DDS]["compatible"], b"adi,axi-ad9364-dds-6.00.a\0"
            )
            self.assertEqual(dtb[pack.ADC], original_dtb[pack.ADC])
            self.assertEqual(dtb["/"], original_dtb["/"])
        self.assertEqual(
            before["/images/linux_kernel@1"], after["/images/linux_kernel@1"]
        )
        self.assertEqual(before["/images/fpga@1"], after["/images/fpga@1"])
        self.assertEqual(
            output, pack.build_variant(original, "1r1t-ram", replacements, "a" * 40)[0]
        )

    def test_reject_corrupt_unchanged_parent_component(self):
        fit = pack.Fit(self.fit())
        fit.replace("/images/fpga@1", "data", b"corrupt")
        with self.assertRaisesRegex(ValueError, "parent FIT hash mismatch"):
            pack.build_variant(fit.packed(), "2r2t")

    def test_persistent_promotion_keeps_exact_ram_fit_and_dfu_without_qualifying_it(
        self,
    ):
        original = self.fit()
        replacements = {
            "usr/sbin/iiod": b"new-daemon",
            "usr/lib/libiio.so.0.25": b"new-library",
        }
        ram_fit, ram_binding = pack.build_variant(
            original, "1r1t-ram", replacements, "a" * 40
        )
        installed_fit, installed_binding = pack.build_variant(
            original, "1r1t", replacements, "a" * 40
        )
        self.assertEqual(installed_fit, ram_fit)
        ram_stem, ram_payloads = pack.artifact_payloads(ram_fit, "1r1t-ram")
        stem, payloads = pack.artifact_payloads(installed_fit, "1r1t")
        self.assertEqual(stem, "plutoplus-spf-wideband-fixed-v065-1r1t-pluto")
        self.assertNotEqual(stem, ram_stem)
        self.assertEqual(payloads["itb"], ram_payloads["itb"])
        self.assertEqual(payloads["dfu"], ram_payloads["dfu"])
        self.assertNotIn("frm", ram_payloads)
        self.assertEqual(
            payloads["frm"],
            installed_fit + hashlib.md5(installed_fit).hexdigest().encode() + b"\n",
        )
        self.assertFalse(installed_binding["ram_only"])
        self.assertFalse(installed_binding["hardware_qualified"])
        self.assertTrue(
            all(value is False for value in installed_binding["qualification"].values())
        )
        self.assertIn("reflash", installed_binding["topology"]["recovery"])
        self.assertIn("v0.64", installed_binding["topology"]["recovery"])
        self.assertIn("reboot", ram_binding["topology"]["recovery"])
        self.assertEqual(installed_binding["components"], ram_binding["components"])

    def test_default_artifact_containers_keep_original_names_and_frm(self):
        fit, _ = pack.build_variant(self.fit(), "2r2t")
        stem, payloads = pack.artifact_payloads(fit, "2r2t")
        self.assertEqual(stem, "plutoplus-spf-wideband-fixed-v065-pluto")
        self.assertEqual(set(payloads), {"itb", "dfu", "frm"})
        self.assertEqual(pack.cpio.fit_body(payloads["dfu"]), fit)
        with self.assertRaisesRegex(ValueError, "unsupported topology variant"):
            pack.artifact_payloads(fit, "unknown")

    def test_reject_kernel_or_other_unapproved_replacement(self):
        with self.assertRaisesRegex(ValueError, "replacement inventory"):
            pack.replace_components(self.fit(), {"/images/linux_kernel@1": b"changed"})

    def test_reject_missing_counter_adc_identity(self):
        fit = pack.Fit(self.dtb())
        fit.replace(pack.ADC, "compatible", b"adi,another-adc\0")
        with self.assertRaisesRegex(ValueError, "ADC counter path"):
            pack.narrow_dtb(fit.packed())

    def test_single_rx_parent_keeps_unrelated_properties(self):
        after = pack.Fit(pack.narrow_dtb(self.dtb(two_rx=False))).nodes()
        self.assertNotIn("adi,2rx-2tx-mode-enable", after[pack.PHY])
        self.assertIn("adi,frequency-division-duplex-mode-enable", after[pack.PHY])

    def test_reject_wrong_parent_version_and_duplicate_identity(self):
        for versions in (
            b"device-fw wrong\n",
            ("device-fw " + pack.PARENT_VERSION + "\n").encode() * 2,
        ):
            with self.subTest(versions=versions):
                entries = self.entries()
                entries["opt/VERSIONS"] = (entries["opt/VERSIONS"][0], versions)
                with self.assertRaises(ValueError):
                    pack.replace_rootfs(
                        gzip.compress(pack.base.legacy.archive(entries))
                    )


if __name__ == "__main__":
    unittest.main()
