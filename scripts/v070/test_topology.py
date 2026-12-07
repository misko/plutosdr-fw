import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class TopologySandbox(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        source = Path(__file__).with_name("pluto-topology").read_text()
        self.tool = self.root / "pluto-topology"
        self.tool.write_text(source.replace("/proc/device-tree/chosen/", temp.name + "/")
                            .replace("/run/lock/", temp.name + "/"))
        self.tool.chmod(0o755)
        self.original = "fdt get value fdt_choosen /configurations/${fit_config}/ fdt; run adi_loadvals_pluto"
        (self.root / "adi_loadvals").write_text(self.original + "\n")
        (self.root / "attr_val").write_text("ad9361\n")
        (self.root / "spf,topology").write_bytes(b"1r1t\0")
        (self.root / "spf,paired-available").touch()
        for name, script in (
            ("fw_printenv", 'test "$1" = -n && cat "$STATE/$2"'),
            ("fw_setenv", 'printf "%s\\n" "$2" > "$STATE/$1" && echo write >> "$STATE/writes"'),
        ):
            path = self.root / name
            path.write_text("#!/bin/sh\n" + script + "\n")
            path.chmod(0o755)
        self.env = dict(os.environ, STATE=temp.name, PATH=temp.name + ":" + os.environ["PATH"])

    def command(self, *args):
        return subprocess.run([self.tool, *args], env=self.env, text=True, capture_output=True)


class TopologyCommand(TopologySandbox):
    def test_roundtrip_and_idempotency(self):
        self.assertEqual(self.command("status").stdout, "active=1r1t\nnext=1r1t\n")
        for _ in range(2):
            result = self.command("select", "2r2t")
            self.assertEqual((result.returncode,result.stdout), (0, "active=1r1t\nnext=2r2t\n"))
        self.assertEqual((self.root/"writes").read_text(), "write\n")
        self.assertEqual(self.command("select", "1r1t").returncode, 0)
        self.assertEqual((self.root/"adi_loadvals").read_text(), self.original+"\n")

    def test_rejects_incompatible_modes(self):
        self.assertNotEqual(self.command("select", "invalid").returncode, 0)
        (self.root/"attr_val").write_text("ad9364\n")
        self.assertNotEqual(self.command("select", "2r2t").returncode, 0)
        (self.root/"attr_val").write_text("ad9361\n")
        (self.root/"spf,paired-available").unlink()
        self.assertNotEqual(self.command("select","2r2t").returncode, 0)
        self.assertFalse((self.root/"writes").exists())

    def test_keeps_custom_loader_intact(self):
        (self.root/"adi_loadvals").write_text("custom-board-boot\n")
        self.assertNotEqual(self.command("select","2r2t").returncode, 0)
        self.assertEqual((self.root/"adi_loadvals").read_text(),"custom-board-boot\n")


if __name__ == "__main__":
    unittest.main()
