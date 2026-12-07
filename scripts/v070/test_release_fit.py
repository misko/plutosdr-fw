"""Local release checks. Set SPF_V070_IMAGE_DIR to the packaged release directory
and SPF_V070_LEGACY_FITS to colon-separated paths to earlier released ITBs.
Run from the firmware root with python3 -m unittest discover -s scripts/v070.
"""

import gzip
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from scripts.v070 import package, test_topology

# Run the boot command actually written by pluto-topology. Mock only the U-Boot
# primitives. fdtget reads the real device tree, including missing properties.
BOOT_HARNESS = """
fdt() {
    case "$1" in
        addr) test "$2" = "$fit_load_address";;
        get)
            test "$2" = value || return 1
            val=$(fdtget -t s "$IMAGE" "${4%/}" "$5" 2>/dev/null) || return 1
            case "$3" in
                spf_v070_cfg) spf_v070_cfg=$val;;
                fdt_choosen) fdt_choosen=$val;;
                *) return 1;;
            esac;;
        *) return 1;;
    esac
}
setenv() {
    case "$1" in
        fit_config) fit_config=$2;;
        spf_v070_cfg) unset spf_v070_cfg;;
        mode) mode=$2;;
        *) return 1;;
    esac
}
run() {
    test "$1" = adi_loadvals_pluto || return 1
    printf '%s %s %s\\n' "$fit_config" "$fdt_choosen" "$mode"
}
fit_load_address=10000000
"""


class FlashCapacity(unittest.TestCase):
    def test_qualified_first_bank(self):
        # mtd3 starts at 2 MiB. The last qualified 64 KiB sector ends at 16 MiB.
        qualified = 224 * 65536
        package.check_flash_size(qualified)
        for size in (0, qualified + 1, 14957001):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "qualified flash capacity"):
                package.check_flash_size(size)


class BootSelection(test_topology.TopologySandbox):
    def verify_boot(self, image, selection, revision, expected):
        result = self.command("select", selection)
        self.assertEqual(result.returncode, 0, result.stderr)
        env = dict(self.env, IMAGE=str(image), fit_config=f"config@{revision}", mode="1r1t")
        # Start each mock boot with the settings a previous boot could have saved.
        receipt = subprocess.run(
            ["/bin/sh"], input=BOOT_HARNESS + (self.root / "adi_loadvals").read_text(),
            capture_output=True, text=True, env=env, check=True,
        )
        self.assertEqual(receipt.stdout.split(), expected)

    def test_selector_probes_fit_and_preserves_board_fallback(self):
        image = self.root / "test.itb"
        subprocess.run(
            ["dtc", "-q", "-I", "dts", "-O", "dtb", "-o", image], check=True, text=True,
            input='''/dts-v1/; / { configurations {
                config@0 { fdt = "a"; };
                config@8 { fdt = "c"; spf,paired-config = "paired-8"; };
                paired-8 { fdt = "dual-c"; };
            }; };''',
        )
        self.verify_boot(image, "1r1t", 8, ["config@8", "c", "1r1t"])
        self.verify_boot(image, "2r2t", 8, ["paired-8", "dual-c", "2r2t"])
        self.verify_boot(image, "2r2t", 0, ["config@0", "a", "1r1t"])
        self.verify_boot(image, "1r1t", 8, ["config@8", "c", "1r1t"])

    def test_environment_write_requires_matching_readback(self):
        writer = self.root / "fw_setenv"
        writer.write_text("#!/bin/sh\nexit 0\n")
        attempt = self.command("select", "2r2t")
        self.assertNotEqual(attempt.returncode, 0)
        self.assertIn("readback failed", attempt.stderr)
        self.assertNotIn("next=2r2t", attempt.stdout)
        self.assertEqual(self.command("status").stdout, "active=1r1t\nnext=1r1t\n")

    def test_bit_reader_only_executes_on_single_rx(self):
        source = (HERE / "bit-rx").read_text()
        mode = self.root / "spf,topology"
        binary = self.root / "bit-rx-scn1"
        binary.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$STATE/reader-args"\n')
        binary.chmod(0o755)
        wrapper = source.replace("/proc/device-tree/chosen/spf,topology", str(mode))
        wrapper = wrapper.replace("/usr/lib/bit-rx-scn1", str(binary))
        args = ["--flag", "two words"]
        for topology, expected in (("2r2t", 95), ("unknown", 95), ("1r1t", 0)):
            mode.write_bytes(topology.encode() + b"\0")
            run = subprocess.run(["sh", "-s", "--", *args], input=wrapper, text=True,
                                 env=self.env, capture_output=True)
            self.assertEqual(run.returncode, expected)
            receipt = self.root / "reader-args"
            if expected == 0:
                self.assertEqual(receipt.read_text().splitlines(), args)
            else:
                self.assertFalse(receipt.exists())

    @unittest.skipUnless(os.getenv("SPF_V070_LEGACY_FITS"), "provide earlier FITs for downgrade checks")
    def test_persisted_selector_on_legacy_firmware(self):
        for name in os.environ["SPF_V070_LEGACY_FITS"].split(os.pathsep):
            image = Path(name)
            nodes = package.Fit(image.read_bytes()).nodes()
            for revision in range(11):
                with self.subTest(image=image.name, revision=revision):
                    cfg = f"config@{revision}"
                    original = nodes["/configurations/" + cfg]
                    self.assertNotIn("spf,paired-config", original)
                    self.verify_boot(image, "2r2t", revision, [
                        cfg, original["fdt"].decode().rstrip("\0"), "1r1t",
                    ])

    @unittest.skipUnless(os.getenv("SPF_V070_IMAGE_DIR"), "provide packaged release for boot checks")
    def test_default_and_selection_on_packaged_firmware(self):
        image = Path(os.environ["SPF_V070_IMAGE_DIR"]) / (package.STEM + ".itb")
        for revision in range(11):
            cfg = f"config@{revision}"
            fdt = "fdt@1" if revision == 0 else "fdt@2"
            if revision in (8, 9):
                fdt = "fdt@3"
            single = [cfg, fdt, "1r1t"]
            dual = [f"paired-{revision}", "fdt-paired-3", "2r2t"] if revision in (8, 9) else single
            with self.subTest(revision=revision):
                self.verify_boot(image, "1r1t", revision, single)
                self.verify_boot(image, "2r2t", revision, dual)


@unittest.skipUnless(os.getenv("SPF_V070_IMAGE_DIR"), "provide release directory to inspect packaged bytes")
class PackagedRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(os.environ["SPF_V070_IMAGE_DIR"])
        cls.info = json.loads((cls.directory / "artifact.json").read_text())
        cls.fit = (cls.directory / (package.STEM + ".itb")).read_bytes()
        cls.nodes = package.Fit(cls.fit).nodes()

    @unittest.skipUnless(all(os.getenv(k) for k in ("SPF_V070_LEGACY_FITS", "SPF_V070_ARM", "SPF_V070_GCC")),
                         "provide both released parents, ARM stage and matching compiler")
    def test_public_parent_reconstruction(self):
        parents = {}
        for name in os.environ["SPF_V070_LEGACY_FITS"].split(os.pathsep):
            data = Path(name).read_bytes()
            parents[package.sha(data)] = data
        files, manifest = package.from_public(
            parents[package.scn1.PARENT], parents[package.rx.SCAN_FIT], self.nodes[package.BIT]["data"],
            Path(os.environ["SPF_V070_ARM"]), os.environ["SPF_V070_GCC"],
        )
        self.assertEqual(self.info, manifest)
        for name, contents in files.items():
            self.assertEqual(package.sha(contents), package.sha((self.directory / name).read_bytes()))

    def test_distribution_formats(self):
        self.assertEqual(self.info["default_topology"], "1r1t")
        self.assertLessEqual(len(self.fit), package.FLASH_SIZE)
        self.assertEqual(self.nodes["/configurations"]["default"], b"config@0\0")
        for extension in ("itb", "frm", "dfu"):
            name = package.STEM + "." + extension
            raw = (self.directory / name).read_bytes()
            self.assertEqual(self.info["files"][name], {"bytes": len(raw), "sha256": package.sha(raw)})
            if extension == "frm":
                self.assertEqual(raw, self.fit + hashlib.md5(self.fit).hexdigest().encode() + b"\n")
            if extension == "dfu":
                self.assertEqual(package.rx.scan.cpio.fit_body(raw), self.fit)

    def test_independent_bitgen_timestamp_and_configuration(self):
        bit = self.nodes[package.BIT]["data"]
        later = bit[:128].replace(b"18:38:45", b"19:11:02") + bit[128:]
        self.assertNotEqual(later, bit)
        self.assertEqual(package.release_bitstream(later), bit)
        damaged = later[:-1] + bytes([later[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "differs from the qualified release"):
            package.release_bitstream(damaged)

    def test_shared_components_and_fpga_mapping(self):
        self.assertNotEqual(self.info["single_bit_sha256"], self.info["paired_bit_sha256"])
        configs = {p.split("/")[-1] for p in self.nodes if p.startswith("/configurations/")}
        self.assertEqual(configs, {f"config@{i}" for i in range(11)} | {"paired-8", "paired-9"})
        for config in configs:
            with self.subTest(config=config):
                dual = config.startswith("paired-")
                props = self.nodes["/configurations/" + config]
                for key, expected_type, hash_key in (
                    ("fpga", "fpga", "paired_bit_sha256" if dual else "single_bit_sha256"),
                    ("kernel", "kernel", "kernel_sha256"), ("ramdisk", "ramdisk", "ramdisk_sha256"),
                ):
                    path = "/images/" + props[key].decode().rstrip("\0")
                    component = self.nodes[path]
                    self.assertEqual(component["type"], expected_type.encode() + b"\0")
                    self.assertEqual(package.sha(component["data"]), self.info[hash_key])
                    fit_hash = self.nodes[path + "/hash@1"]
                    self.assertEqual(hashlib.new(fit_hash["algo"].decode().rstrip("\0"),
                                                component["data"]).digest(), fit_hash["value"])

    def test_physical_device_trees(self):
        for name in ("fdt@1", "fdt@2", "fdt@3", "fdt-paired-3"):
            with self.subTest(name=name):
                dtb = package.Fit(self.nodes["/images/" + name]["data"]).nodes()
                dual = name == "fdt-paired-3"
                self.assertEqual(dtb["/chosen"]["spf,topology"], b"2r2t\0" if dual else b"1r1t\0")
                self.assertEqual("spf,paired-available" in dtb["/chosen"], name in ("fdt@3", "fdt-paired-3"))
                phy = dtb[package.rx.xyz.v065.PHY]
                self.assertEqual("adi,2rx-2tx-mode-enable" in phy, dual)
                dds = b"adi,axi-ad9361-dds-6.00.a\0" if dual else b"adi,axi-ad9364-dds-6.00.a\0"
                self.assertEqual(dtb[package.rx.xyz.v065.DDS]["compatible"], dds)
                if not dual:
                    self.assertEqual(int.from_bytes(phy["adi,1rx-1tx-mode-use-rx-num"], "big"), 1)
                    self.assertEqual(int.from_bytes(phy["adi,1rx-1tx-mode-use-tx-num"], "big"), 2)

    def test_common_rootfs_and_topology_guards(self):
        entries = package.rx.scan.cpio.read_newc(gzip.decompress(self.nodes[package.RAM]["data"]))
        self.assertIn(b"device-fw " + package.VERSION.encode(), entries["opt/VERSIONS"][1].splitlines())
        for name in ("pluto-topology", "bit-rx"):
            meta, contents = entries["usr/sbin/" + name]
            self.assertTrue(stat.S_ISREG(meta[1]) and meta[1] & stat.S_IXUSR)
            self.assertEqual(contents, (HERE / name).read_bytes())
        self.assertTrue(entries["usr/lib/bit-rx-scn1"][1].startswith(b"\x7fELF"))
        for member, field in (("usr/sbin/iiod", "iiod_sha256"), ("usr/lib/libiio.so.0.25", "libiio_sha256")):
            self.assertEqual(package.sha(entries[member][1]), self.info[field])


if __name__ == "__main__":
    unittest.main()
