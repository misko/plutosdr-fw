"""Offline readback tests. Set SPF_V071_IMAGE_DIR and SPF_V071_PARENT to run all."""
import gzip
import hashlib
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v071 import package


class InputValidation(unittest.TestCase):
    def test_rejects_unrecognized_firmware_and_bitstream(self):
        with self.assertRaisesRegex(ValueError, "published v0.70"):
            package.package(b"other FIT", b"other PL", None)
        with self.assertRaisesRegex(ValueError, "verified route"):
            package.release_bitstream(b"other PL")


@unittest.skipUnless(os.getenv("SPF_V071_IMAGE_DIR") and os.getenv("SPF_V071_PARENT"),
                     "provide the v0.71 assets directory and public parent FIT")
class ReleasedBytes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = Path(os.environ["SPF_V071_IMAGE_DIR"])
        cls.fit = (cls.folder / (package.STEM + ".itb")).read_bytes()
        cls.report = json.loads((cls.folder / "artifact.json").read_bytes())
        parent = Path(os.environ["SPF_V071_PARENT"]).read_bytes()
        if hashlib.sha256(parent).hexdigest() != package.PARENT:
            raise AssertionError("incorrect parent fixture")
        cls.nodes = package.previous.Fit(cls.fit).nodes()
        cls.parent_nodes = package.previous.Fit(parent).nodes()

    def test_wrappers_checksums_and_first_bank(self):
        frm = (self.folder / (package.STEM + ".frm")).read_bytes()
        self.assertEqual(frm, self.fit + hashlib.md5(self.fit).hexdigest().encode() + b"\n")
        dfu = (self.folder / (package.STEM + ".dfu")).read_bytes()
        self.assertEqual(dfu, package.scan.cpio.add_dfu_suffix(self.fit))
        self.assertEqual(package.scan.cpio.fit_body(dfu), self.fit)
        subprocess.run(["sha256sum", "--check", "SHA256SUMS"], cwd=self.folder, check=True)
        # Qualified mtd3 address 0x200000, first-bank exclusive end 0x1000000.
        rounded_end = 0x200000 + ((len(self.fit) + 65535) // 65536) * 65536
        self.assertLessEqual(rounded_end, 0x1000000)
        self.assertEqual(self.report["first_bank_headroom"], 0xe00000 - len(self.fit))
        self.assertEqual(self.report["firmware"], package.VERSION)
        for name, metadata in self.report["files"].items():
            data = (self.folder / name).read_bytes()
            self.assertEqual(metadata, {"bytes": len(data), "sha256": package.sha(data)})

    def test_only_two_updated_fit_payloads_and_hashes(self):
        self.assertEqual(self.nodes.keys(), self.parent_nodes.keys())
        changes = set()
        for n, props in self.nodes.items():
            original = self.parent_nodes[n]
            self.assertEqual(original.keys(), props.keys())
            changes.update((n, k) for k, v in props.items() if v != original[k])
            if "/hash@" in n:
                algorithm = props["algo"].rstrip(b"\0").decode()
                expected = hashlib.new(algorithm, self.nodes[n.rsplit("/", 1)[0]]["data"]).digest()
                self.assertEqual(props["value"], expected)
        self.assertEqual(changes, {(node, "data") for node in (package.previous.BIT, package.previous.RAM)} |
                         {(node + "/hash@1", "value") for node in (package.previous.BIT, package.previous.RAM)})

    def test_rejects_different_configuration_packets(self):
        bit = self.nodes[package.previous.BIT]["data"]
        self.assertEqual(package.sha(bit), package.BIT_SHA)
        other_clock = bit[:128].replace(b"23:04:26", b"00:00:00") + bit[128:]
        self.assertNotEqual(other_clock, bit)
        self.assertEqual(package.release_bitstream(other_clock), bit)
        with self.assertRaisesRegex(ValueError, "verified route"):
            package.release_bitstream(other_clock[:-1] + bytes([other_clock[-1] ^ 1]))

    def test_physical_topologies_all_board_revisions(self):
        configs = {n.removeprefix("/configurations/") for n in self.nodes if n.startswith("/configurations/")}
        self.assertEqual(configs, {f"config@{i}" for i in range(11)} | {"paired-8", "paired-9"})
        for name in configs:
            with self.subTest(name=name):
                cfg = self.nodes["/configurations/" + name]
                paired = name.startswith("paired-")
                image = self.nodes["/images/" + cfg["fpga"].rstrip(b"\0").decode()]["data"]
                self.assertEqual(package.sha(image), package.PAIRED_SHA if paired else package.BIT_SHA)
                data = self.nodes["/images/" + cfg["fdt"].rstrip(b"\0").decode()]["data"]
                tree = package.previous.Fit(data).nodes()
                self.assertEqual(tree["/chosen"]["spf,topology"], b"2r2t\0" if paired else b"1r1t\0")
                self.assertEqual("spf,paired-available" in tree["/chosen"],
                                 name in {"config@8", "config@9", "paired-8", "paired-9"})
                phy = tree[package.previous.rx.xyz.v065.PHY]
                self.assertEqual("adi,2rx-2tx-mode-enable" in phy, paired)
                if not paired:
                    self.assertEqual(int.from_bytes(phy["adi,1rx-1tx-mode-use-rx-num"], "big"), 1)
                    self.assertEqual(int.from_bytes(phy["adi,1rx-1tx-mode-use-tx-num"], "big"), 2)

    def test_rootfs_inventory_metadata_and_payloads(self):
        def root(nodes):
            return package.scan.cpio.read_newc(gzip.decompress(nodes[package.previous.RAM]["data"]))
        before, after = root(self.parent_nodes), root(self.nodes)
        self.assertEqual(list(after), list(before))
        changed = set()
        for n, (meta, data) in after.items():
            old_meta, old = before[n]
            self.assertEqual(meta[:6] + meta[7:], old_meta[:6] + old_meta[7:], n)
            if data != old:
                changed.add(n)
        self.assertEqual(changed, {package.scan.IIOD, package.scan.LIBIIO, "opt/VERSIONS"})
        self.assertEqual(package.sha(after[package.scan.IIOD][1]), package.IIOD_SHA)
        self.assertEqual(package.sha(after[package.scan.LIBIIO][1]), package.LIBIIO_SHA)
        versions = dict(l.split(" ", 1) for l in after["opt/VERSIONS"][1].decode().splitlines())
        self.assertEqual(versions["device-fw"], package.VERSION)
        self.assertEqual(versions["libiio"], package.LIBIIO_REVISION)
        self.assertEqual(versions["hdl"], package.previous.rx.xyz.HDL_BASE + "+unified."
                         + package.BIT_SHA[:12] + "." + package.PAIRED_SHA[:12])


if __name__ == "__main__":
    unittest.main()
