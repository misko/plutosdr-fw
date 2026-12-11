"""Package the qualified Rev.C receiver into the pinned, unified v0.73 FIT."""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.processed_scan.period import package as prior
from scripts.v070.package import Fit, check_flash_size

VERSION = "v0.74-plutoplus-spf-unified"
STEM = "plutoplus-spf-unified-v074-pluto"
PARENT_SHA = "6fb0744ec58c42b141dce24957823330ed989fba3fcf4543b9fb7135619e44dc"
IIOD_SOURCE = "1cfe3b88ddc91ed4088869386e108dd7f243b574"
IIOD_SHA = "500e9e8caa3cc47960fb3682e00dd3b14da907dd71b0e7320e158d721521daba"
LIBIIO_SHA = prior.prior.LIBIIO_SHA
RAM, PL = prior.RAM, prior.PL
cpio, scan = prior.cpio, prior.prior.scan
require, sha = prior.require, prior.sha


def ramdisk(compressed, old_bit, new_bit, parent_version=prior.VERSION, version=VERSION):
    raw = subprocess.check_output(["zstd", "-dqc"], input=compressed)
    entries = cpio.read_newc(raw)
    require(sha(entries[scan.IIOD][1]) == IIOD_SHA, "parent iiOD mismatch")
    require(sha(entries[scan.LIBIIO][1]) == LIBIIO_SHA, "parent libiio mismatch")
    meta, original = entries["opt/VERSIONS"]
    lines = original.decode().splitlines()
    for key, old, new in (
        ("device-fw", parent_version, version),
        ("hdl-revc-1r1t", sha(old_bit), sha(new_bit)),
    ):
        require([tag for tag in lines if tag.startswith(key+" ")] == [f"{key} {old}"],
                f"parent {key} mismatch")
        lines = cpio.replace_version(lines, key, new)
    data = ("\n".join(lines) + "\n").encode()
    entries["opt/VERSIONS"] = meta, data
    updated = scan.v064.legacy.archive(entries)
    compressed = subprocess.check_output(
        ["zstd", "-q", "--single-thread", "-19", "--zstd=wlog=23", "-c"], input=updated,
    )
    require(subprocess.check_output(["zstd", "-dqc"], input=compressed) == updated,
            "compressed rootfs differs from verified archive")
    return compressed, sha(data)


def package(parent, bit, route, source_commit, *, parent_sha=PARENT_SHA,
            parent_version=prior.VERSION, version=VERSION, stem=STEM):
    require(sha(parent) == parent_sha, "expected exact " + parent_version + " base")
    require(route["compressed"]["sha256"] == sha(bit) and b"7z010clg400" in bit[:256],
            "bitstream differs from the qualified Rev.C container")
    fit = Fit(parent, len(parent) + 2 * len(bit) + 32768)
    expected = fit.nodes()
    selectors = {
        n.rsplit("/", 1)[-1]: {
            k: props[k].rstrip(b"\0").decode() for k in ("kernel", "ramdisk", "fdt", "fpga")
        } for n, props in expected.items() if n.startswith("/configurations/")
    }
    require(len(selectors) == 13 and
            {k for k, v in selectors.items() if v["fpga"] == "fpga-revc-handover"}
            == {"config@8", "config@9"}, "expected unified selector inventory")
    old_bit = expected[PL]["data"]
    require(old_bit != bit, "expected updated gateware")
    root, versions = ramdisk(expected[RAM]["data"], old_bit, bit, parent_version, version)
    for node, data in ((PL, bit), (RAM, root)):
        h = node+"/hash@1"
        alg = expected[h]["algo"].rstrip(b"\0").decode()
        require(hashlib.new(alg, expected[node]["data"]).digest() == expected[h]["value"],
                f"invalid base component digest: {node}")
        value = hashlib.new(alg, data).digest()
        for path, prop, contents in ((node, "data", data), (h, "value", value)):
            fit.replace(path, prop, contents)
            expected[path][prop] = contents
    body = fit.packed()
    check_flash_size(len(body))
    dfu = cpio.add_dfu_suffix(body)
    require(cpio.fit_body(dfu) == body and Fit(body).nodes() == expected, "FIT/DFU readback")
    frm = body + hashlib.md5(body).hexdigest().encode() + b"\n"
    files = {stem + "." + ext: value for ext, value in
             (("itb", body), ("dfu", dfu), ("frm", frm))}
    artifact = dict(
        schema="plutosdr-fw.unified/v1", firmware=version, firmware_source=source_commit,
        parent_fit_sha256=parent_sha, revc_bit_sha256=sha(bit),
        paired_bit_sha256=sha(expected["/images/fpga-paired"]["data"]),
        versions_sha256=versions, iiod_sha256=IIOD_SHA, libiio_sha256=LIBIIO_SHA,
        iiod_source=IIOD_SOURCE, libiio_source=IIOD_SOURCE, selectors=selectors,
        selector_count=len(selectors), fit_sha256=sha(body), fit_bytes=len(body),
        dfu_sha256=sha(dfu), dfu_bytes=len(dfu), frm_sha256=sha(frm), frm_bytes=len(frm),
        first_bank_headroom=prior.prior.previous.FLASH_SIZE - len(body),
        files={n: dict(bytes=len(data), sha256=sha(data)) for n, data in files.items()},
    )
    return files, artifact


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("parent", "bit", "route", "output"):
        p.add_argument("--" + flag, type=Path, required=True)
    args = p.parse_args()
    source = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=Path(__file__).resolve().parent, text=True,
    ).strip()
    files, report = package(args.parent.read_bytes(), args.bit.read_bytes(),
                            json.loads(args.route.read_bytes()), source)
    encoded = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    files["SHA256SUMS"] = "".join(
        f"{sha(data)}  {name}\n" for name, data in sorted({**files, "artifact.json": encoded}.items())
    ).encode()
    scan.write_assets(args.output, files, report)


if __name__ == "__main__":
    main()
