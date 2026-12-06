"""Repack published v0.67 2R2T with the per-target dwell scanner."""
import argparse
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v067 import package as parent

v064, cpio = parent.v064, parent.cpio
sha, require = parent.sha, parent.require
KERNEL, RAMDISK, IIOD, LIBIIO = parent.KERNEL, parent.RAMDISK, parent.IIOD, parent.LIBIIO
VERSION = "v0.68-plutoplus-spf-variable-dwell"
STEM = "plutoplus-spf-variable-dwell-v068-2r2t-pluto"
PARENT_SHA = "cabdfb014f530d4ee16fd3f37d4991fd019350e21c2609663e2f7273126d1f11"
KERNEL_SOURCE = "52b5f8dbb6d82f0adc2ae5d3b703dd548ded6cea"


def build(raw, pins, daemon, library):
    require(sha(raw) == PARENT_SHA, "expected published v0.67 DFU")
    require(pins["linux"] == KERNEL_SOURCE and re.fullmatch("[a-f0-9]{40}", pins["libiio"]),
            "incorrect source pins")
    require(sha(daemon) == pins["sha256"]["iiod"] and sha(library) == pins["sha256"]["libiio"],
            "ARM component hash mismatch")
    fit = cpio.fit_body(raw)
    nodes = v064.Fit(fit).nodes()
    kernel = nodes[KERNEL]["data"]
    require(sha(kernel) == pins["sha256"]["kernel"], "unexpected Linux image")
    updated = parent.updated_rootfs(nodes[RAMDISK]["data"], {IIOD: daemon, LIBIIO: library},
                                    pins, parent_version=parent.VERSION, version=VERSION)
    fit, unchanged = v064.replace_components(fit, {KERNEL: kernel, RAMDISK: updated})
    unchanged[KERNEL] = sha(kernel)
    dfu = cpio.add_dfu_suffix(fit)
    frm = fit + hashlib.md5(fit).hexdigest().encode() + b"\n"
    packed = v064.Fit(cpio.fit_body(dfu)).nodes()
    entries = cpio.read_newc(gzip.decompress(packed[RAMDISK]["data"]))
    require(entries[IIOD][1] == daemon and entries[LIBIIO][1] == library
            and all(sha(packed[name]["data"]) == value for name, value in unchanged.items()),
            "packed components failed verification")
    assets = {STEM + ".dfu": dfu, STEM + ".itb": fit, STEM + ".frm": frm}
    report = dict(schema="plutosdr-fw.variable-dwell-artifact/v1", firmware=VERSION,
                  variant="2r2t", wire_version=8, maximum_targets=48, minimum_dwell_ms=20,
                  maximum_dwell_ms=100, guard_ms=20, parent_dfu_sha256=PARENT_SHA,
                  kernel_source=KERNEL_SOURCE, libiio_source=pins["libiio"],
                  kernel_sha256=sha(kernel), iiod_sha256=sha(daemon), libiio_sha256=sha(library),
                  fit_sha256=sha(fit), fit_bytes=len(fit), dfu_sha256=sha(dfu),
                  protected_fit_components=unchanged,
                  files={name: {"bytes": len(data), "sha256": sha(data)} for name, data in assets.items()})
    return assets, report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("parent", "sources", "iiod", "libiio", "output"):
        cli.add_argument("--" + name, required=True, type=Path)
    args = cli.parse_args()
    v064.legacy.check_elf(args.iiod)
    v064.legacy.check_elf(args.libiio, library=True)
    assets, report = build(args.parent.read_bytes(), json.loads(args.sources.read_bytes()),
                           args.iiod.read_bytes(), args.libiio.read_bytes())
    parent.write_assets(args.output, assets, report)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
