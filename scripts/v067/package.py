"""Build the dual-RX variable scanner FIT and its DFU and FRM containers."""

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import re
import struct
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("v064", HERE.parent / "v064/package.py")
v064 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v064)
cpio = v064.legacy.cpio
sha, require = v064.sha, v064.require
VERSION = "v0.67-plutoplus-spf-variable-scan"
STEM = "plutoplus-spf-variable-scan-v067-2r2t-pluto"
PARENT_SHA = "b9aeeb8f4e6e8e88c3b88b8af5d69fd1e7e0ed7b5fb5bb31a22b65eea9e31ddc"
KERNEL = "/images/linux_kernel@1"
RAMDISK = "/images/ramdisk@1"
IIOD = "usr/sbin/iiod"
LIBIIO = "usr/lib/libiio.so.0.25"
EPOCH = 1796515200


def updated_rootfs(compressed, replacements, sources, *, parent_version=v064.VERSION, version=VERSION):
    entries = cpio.read_newc(gzip.decompress(compressed))
    require(set(replacements) == {IIOD, LIBIIO}, "unexpected rootfs replacement")
    for name, content in replacements.items():
        meta, old = entries[name]
        require(meta[1] & 0o170000 == 0o100000 and content, "expected a regular ELF file")
        entries[name] = (meta, content)
    meta, original = entries["opt/VERSIONS"]
    lines = original.decode().splitlines()
    for key, value in (("device-fw", version), ("linux", sources["linux"]), ("libiio", sources["libiio"])):
        current = [line for line in lines if line.startswith(key + " ")]
        require(len(current) == 1, "ambiguous version key " + key)
        if key == "device-fw":
            require(current == ["device-fw " + parent_version], "unexpected parent firmware")
        lines = cpio.replace_version(lines, key, value)
    entries["opt/VERSIONS"] = meta, ("\n".join(lines) + "\n").encode()
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", compresslevel=9, mtime=EPOCH) as stream:
        stream.write(v064.legacy.archive(entries))
    return output.getvalue()


def build(parent, source, kernel, daemon, library):
    require(sha(parent) == PARENT_SHA, "expected published v0.64 2R2T DFU")
    for component in ("linux", "libiio"):
        require(re.fullmatch("[0-9a-f]{40}", source[component]), "invalid source revision")
    for key, payload in (("kernel", kernel), ("iiod", daemon), ("libiio", library)):
        require(sha(payload) == source["sha256"][key], "component hash mismatch: " + key)
    require(len(kernel) >= 48 and struct.unpack_from("<I", kernel, 36)[0] == 0x016F2818, "expected ARM zImage")
    original = cpio.fit_body(parent)
    base_nodes = v064.Fit(original).nodes()
    rootfs = updated_rootfs(base_nodes[RAMDISK]["data"], {IIOD: daemon, LIBIIO: library}, source)
    body, unchanged = v064.replace_components(original, {KERNEL: kernel, RAMDISK: rootfs})
    dfu = cpio.add_dfu_suffix(body)
    frm = body + hashlib.md5(body).hexdigest().encode() + b"\n"
    packed = v064.Fit(cpio.fit_body(dfu)).nodes()
    entries = cpio.read_newc(gzip.decompress(packed[RAMDISK]["data"]))
    require(frm[:-33] == body and packed[KERNEL]["data"] == kernel and
            entries[IIOD][1] == daemon and entries[LIBIIO][1] == library, "packed payload mismatch")
    assets = {STEM + ".itb": body, STEM + ".dfu": dfu, STEM + ".frm": frm}
    info = {"schema": "plutosdr-fw.variable-scan-artifact/v1", "firmware": VERSION,
            "variant": "2r2t", "wire_version": 7, "maximum_targets": 48,
            "parent_dfu_sha256": PARENT_SHA, "kernel_source": source["linux"],
            "libiio_source": source["libiio"], "protected_fit_components": unchanged,
            "kernel_sha256": sha(kernel), "iiod_sha256": sha(daemon), "libiio_sha256": sha(library),
            "fit_bytes": len(body), "fit_sha256": sha(body), "dfu_sha256": sha(dfu),
            "files": {name: {"bytes": len(data), "sha256": sha(data)} for name, data in assets.items()}}
    return assets, info


def write_assets(output, assets, report):
    output.parent.mkdir(parents=True, exist_ok=True)
    require(not output.exists(), "output directory already exists")
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        stage = Path(temp) / "assets"
        stage.mkdir()
        for name, payload in assets.items():
            (stage / name).write_bytes(payload)
        (stage / "artifact.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
        stage.rename(output)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("parent", "sources", "kernel", "iiod", "libiio", "output"):
        p.add_argument("--" + name, required=True, type=Path)
    args = p.parse_args()
    v064.legacy.check_elf(args.iiod)
    v064.legacy.check_elf(args.libiio, library=True)
    assets, report = build(args.parent.read_bytes(), json.loads(args.sources.read_text()),
                           args.kernel.read_bytes(), args.iiod.read_bytes(), args.libiio.read_bytes())
    write_assets(args.output, assets, report)
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
