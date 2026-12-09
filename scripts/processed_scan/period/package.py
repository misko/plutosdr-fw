"""Build the unified period-tracking candidate by replacing the Rev.C single-RX FPGA and iiOD in unified v0.72."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.v070.package import Fit
from scripts.v071 import package as prior

BASE_SHA = "cdb149271458e85fe95af6139ee79b83de13b9ba9fe8936079c298cd665eaf77"
VERSION = "v0.73-plutoplus-spf-unified"
STEM = "plutoplus-spf-unified-v073-pluto"
RAM = "/images/ramdisk@1"
PL = "/images/fpga-revc-handover"
sha = prior.sha
require = prior.require
cpio = prior.scan.cpio


def package(parent, arm, bit_path, out):
    old = parent.read_bytes()
    require(sha(old) == BASE_SHA, "expected the installed unified v0.72 FIT")
    bit = bit_path.read_bytes()
    require(b"7z010clg400" in bit[:256], "expected a Rev.C Zynq-7010 bitstream")
    meta = json.loads((arm / "arm.json").read_bytes())
    daemon = (arm / "stage" / prior.scan.IIOD).read_bytes()
    require(
        sha(daemon) == meta["iiod_sha256"] and daemon[18:20] == b"\x28\x00",
        "invalid ARM iiOD",
    )
    require(
        meta["qualified_readers"] == 15 and meta["scn1_channel_mask"] == 255,
        "unified reader mask",
    )
    tree = Fit(old, len(old) + len(bit) + len(daemon) + 8192)
    expected = tree.nodes()
    configs = {k: v for k, v in expected.items() if k.startswith("/configurations/")}
    require(
        len(configs) == 13
        and {k for k, v in configs.items() if v["fpga"] == b"fpga-revc-handover\0"}
        == {"/configurations/config@8", "/configurations/config@9"},
        "unexpected selector map",
    )
    old_root = subprocess.check_output(["zstd", "-dqc"], input=expected[RAM]["data"])
    entries = cpio.read_newc(old_root)
    require(
        sha(entries[prior.scan.IIOD][1])
        == "3ab5463bf4d395edd8c74c9d0f35f76adbc5339a86186d538b9bf253a3a9a243",
        "base daemon mismatch",
    )
    require(
        sha(entries[prior.scan.LIBIIO][1]) == prior.LIBIIO_SHA, "base library mismatch"
    )
    require(
        bit != expected[PL]["data"] and entries[prior.scan.IIOD][1] != daemon,
        "expected new PL and ARM",
    )
    versions = entries["opt/VERSIONS"][1].decode().splitlines()
    for name, value in (
        ("device-fw", VERSION),
        ("iiod", meta["libiio"]),
        ("hdl-revc-1r1t", sha(bit)),
    ):
        versions = cpio.replace_version(versions, name, value)
    versions_data = ("\n".join(versions) + "\n").encode()
    for path, payload in ((prior.scan.IIOD, daemon), ("opt/VERSIONS", versions_data)):
        entries[path] = entries[path][0], payload
    raw = prior.scan.v064.legacy.archive(entries)
    rootfs = subprocess.check_output(
        ["zstd", "-q", "--single-thread", "-19", "--zstd=wlog=23", "-c"], input=raw
    )
    require(
        subprocess.check_output(["zstd", "-dqc"], input=rootfs) == raw,
        "rootfs verification",
    )
    for path, data in ((PL, bit), (RAM, rootfs)):
        checksum = path + "/hash@1"
        alg = expected[checksum]["algo"].rstrip(b"\0").decode()
        value = hashlib.new(alg, data).digest()
        tree.replace(checksum, "value", value)
        tree.replace(path, "data", data)
        expected[checksum]["value"] = value
        expected[path]["data"] = data
    fit = tree.packed()
    dfu = cpio.add_dfu_suffix(fit)
    require(
        cpio.fit_body(dfu) == fit and Fit(fit).nodes() == expected,
        "FIT leaf/DFU verification",
    )
    prior.previous.check_flash_size(len(fit))
    frm = fit + hashlib.md5(fit).hexdigest().encode() + b"\n"
    artifact = {
        "firmware": VERSION,
        "firmware_source": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent, text=True
        ).strip(),
        "libiio_source": meta["libiio"],
        "iiod_source": meta["libiio"],
        "iiod_sha256": sha(daemon),
        "libiio_sha256": prior.LIBIIO_SHA,
        "versions_sha256": sha(versions_data),
        "revc_bit_sha256": sha(bit),
        "fit_sha256": sha(fit),
        "fit_bytes": len(fit),
        "dfu_sha256": sha(dfu),
        "dfu_bytes": len(dfu),
        "parent_fit_sha256": BASE_SHA,
        "selector_count": len(configs),
        "frm_bytes": len(frm),
        "frm_sha256": sha(frm),
        "first_bank_headroom": prior.previous.FLASH_SIZE - len(fit),
        "initial_installation": "USB RAM; LAN promotion requires exact-image qualification",
    }
    artifact["selectors"] = {
        node.rsplit("/", 1)[1]: {
            k: props[k].rstrip(b"\0").decode()
            for k in ("kernel", "ramdisk", "fdt", "fpga")
        }
        for node, props in configs.items()
    }
    artifact["files"] = {
        STEM + "." + ext: {"bytes": len(blob), "sha256": sha(blob)}
        for ext, blob in (("itb", fit), ("dfu", dfu), ("frm", frm))
    }
    out.mkdir(exist_ok=False, parents=True)
    (out / (STEM + ".itb")).write_bytes(fit)
    (out / (STEM + ".dfu")).write_bytes(dfu)
    (out / (STEM + ".frm")).write_bytes(frm)
    (out / "artifact.json").write_text(
        json.dumps(artifact, indent=2, sort_keys=True) + "\n"
    )
    print(json.dumps(artifact, indent=2))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for key in ("parent", "arm", "bit", "output"):
        ap.add_argument("--" + key, type=Path, required=True)
    args = ap.parse_args()
    package(args.parent, args.arm, args.bit, args.output)
