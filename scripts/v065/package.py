"""Create default, RAM-only and explicit persistent RX0/TX2 v0.65 artifacts."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import importlib.util
import json
import stat
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "v064_package", ROOT / "scripts/v064/package.py"
)
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
Fit, require, sha = base.Fit, base.require, base.sha
cpio = base.legacy.cpio

VERSION = "v0.65-plutoplus-spf-wideband-fixed"
PARENT_VERSION = "v0.64-plutoplus-spf-position-scan"
PARENT_SHA = "b9aeeb8f4e6e8e88c3b88b8af5d69fd1e7e0ed7b5fb5bb31a22b65eea9e31ddc"
EPOCH = 1795910400
SERIAL = "104000b29905000e17000800065934759d"
PHY = "/amba/spi@e0006000/ad9361-phy@0"
DDS = "/fpga-axi@0/cf-ad9361-dds-core-lpc@79024000"
ADC = "/fpga-axi@0/cf-ad9361-lpc@79020000"
DTBS = tuple("/images/fdt@" + str(index) for index in (1, 2, 3))
DEFAULT_VARIANTS = ("2r2t", "1r1t-ram")
VARIANTS = (*DEFAULT_VARIANTS, "1r1t")
EXECUTABLES = {"usr/sbin/iiod", "usr/lib/libiio.so.0.25"}


def replace_rootfs(compressed, replacements=None, libiio_source=None):
    replacements = replacements or {}
    require(
        not replacements or set(replacements) == EXECUTABLES,
        "unexpected executable inventory",
    )
    require(
        bool(replacements) == bool(libiio_source), "userspace bundle/source mismatch"
    )
    if libiio_source:
        require(
            len(libiio_source) == 40
            and all(c in "0123456789abcdef" for c in libiio_source),
            "invalid libiio source commit",
        )
    entries = cpio.read_newc(gzip.decompress(compressed))
    original = dict(entries)
    for name, data in replacements.items():
        require(
            name in entries and stat.S_ISREG(entries[name][0][1]),
            "missing regular file " + name,
        )
        entries[name] = (entries[name][0], data)
    name = "opt/VERSIONS"
    require(
        name in entries and stat.S_ISREG(entries[name][0][1]),
        "missing regular VERSIONS",
    )
    lines = entries[name][1].decode().splitlines()
    require(
        sum(line.startswith("device-fw ") for line in lines) == 1,
        "ambiguous device-fw version",
    )
    require("device-fw " + PARENT_VERSION in lines, "parent version mismatch")
    lines = cpio.replace_version(lines, "device-fw", VERSION)
    if libiio_source:
        require(
            sum(line.startswith("libiio ") for line in lines) == 1,
            "ambiguous libiio version",
        )
        lines = cpio.replace_version(lines, "libiio", libiio_source)
    entries[name] = (entries[name][0], ("\n".join(lines) + "\n").encode())
    changed = {
        key: {"before": sha(original[key][1]), "after": sha(payload)}
        for key, (_, payload) in entries.items()
        if payload != original[key][1]
    }
    require(
        name in changed and set(changed) <= set(replacements) | {name},
        "unexpected rootfs mutation",
    )
    return gzip.compress(
        base.legacy.archive(entries), compresslevel=9, mtime=EPOCH
    ), changed


def narrow_dtb(data):
    """Use the reviewed topology tool and verify the complete DTB property delta."""
    before = Fit(data).nodes()
    require(
        PHY in before and DDS in before and ADC in before, "missing Pluto radio nodes"
    )
    require(
        before[ADC].get("compatible") == b"adi,axi-ad9361-6.00.a\0",
        "unexpected ADC counter path",
    )
    require(
        sum(path.startswith("/amba/spi@e0006000/ad9361-phy@") for path in before) == 1,
        "expected one AD9361 PHY",
    )
    expected = {path: dict(props) for path, props in before.items()}
    expected[PHY].pop("adi,2rx-2tx-mode-enable", None)
    expected[PHY]["adi,1rx-1tx-mode-use-rx-num"] = struct.pack(">I", 1)
    expected[PHY]["adi,1rx-1tx-mode-use-tx-num"] = struct.pack(">I", 2)
    # AD9364 DDS compatibility selects one TX. The PHY must remain AD9361,
    # because pretending the physical transceiver is AD9364 disables its lease.
    expected[PHY]["compatible"] = b"adi,ad9361\0"
    expected[DDS]["compatible"] = b"adi,axi-ad9364-dds-6.00.a\0"
    with tempfile.TemporaryDirectory(prefix="v065-dtb-") as temporary:
        path = Path(temporary) / "radio.dtb"
        path.write_bytes(data)
        subprocess.run(
            [
                "bash",
                str(ROOT / "scripts/feature103/apply_rx0_tx2_topology.sh"),
                str(path),
            ],
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["fdtput", "-t", "s", str(path), PHY, "compatible", "adi,ad9361"],
            check=True,
            capture_output=True,
        )
        result = path.read_bytes()
    require(Fit(result).nodes() == expected, "unexpected DTB mutation")
    return result


def replace_components(body, replacements):
    """Preserve FIT shape and verify every existing hash, including unchanged images."""
    require(
        set(replacements) <= {"/images/ramdisk@1", *DTBS}
        and "/images/ramdisk@1" in replacements,
        "unexpected FIT replacement inventory",
    )
    fit = Fit(body, len(body) + sum(map(len, replacements.values())) + 4096)
    before = fit.nodes()
    require(
        not any("signature" in path for path in before), "signed FIT is not supported"
    )
    require(
        before.get("/images/ramdisk@1", {}).get("compression") == b"gzip\0",
        "unexpected ramdisk compression",
    )
    expected = {path: dict(props) for path, props in before.items()}
    hash_count = {}
    for path, props in before.items():
        if path.startswith("/images/") and path.count("/") == 2:
            require(
                props.get("data")
                and not {"data-offset", "data-position", "data-size"} & props.keys(),
                "expected inline FIT component",
            )
        if path.startswith("/images/") and path.count("/") == 3:
            algo = props.get("algo", b"").removesuffix(b"\0").decode()
            require(algo in {"md5", "sha1", "sha256"}, "unsupported FIT hash")
            parent = path.rsplit("/", 1)[0]
            require(
                props.get("value")
                == hashlib.new(algo, before[parent]["data"]).digest(),
                "parent FIT hash mismatch",
            )
            hash_count[parent] = hash_count.get(parent, 0) + 1
            if parent in replacements:
                value = hashlib.new(algo, replacements[parent]).digest()
                fit.replace(path, "value", value)
                expected[path]["value"] = value
    for path in ("/images/linux_kernel@1", "/images/fpga@1", "/images/ramdisk@1"):
        require(hash_count.get(path, 0), "missing protected component hash " + path)
    for path, data in replacements.items():
        require(path in before, "missing FIT component " + path)
        fit.replace(path, "data", data)
        expected[path]["data"] = data
    result = fit.packed()
    require(Fit(result).nodes() == expected, "protected FIT property changed")
    return result


def build_variant(parent_fit, variant, replacements=None, libiio_source=None):
    require(variant in VARIANTS, "unsupported topology variant")
    replacements = replacements or {}
    before = Fit(parent_fit).nodes()
    rootfs, rootfs_changes = replace_rootfs(
        before["/images/ramdisk@1"]["data"], replacements, libiio_source
    )
    fit_replacements = {"/images/ramdisk@1": rootfs}
    if variant in ("1r1t-ram", "1r1t"):
        for path in DTBS:
            require(path in before, "missing FIT DTB " + path)
            fit_replacements[path] = narrow_dtb(before[path]["data"])
    result = replace_components(parent_fit, fit_replacements)
    after = Fit(result).nodes()
    original = cpio.read_newc(gzip.decompress(before["/images/ramdisk@1"]["data"]))
    installed = cpio.read_newc(gzip.decompress(after["/images/ramdisk@1"]["data"]))
    require(list(installed) == list(original), "rootfs inventory/order changed")
    for name, (metadata, payload) in installed.items():
        old_metadata, old_payload = original[name]
        require(
            metadata[:6] + metadata[7:] == old_metadata[:6] + old_metadata[7:],
            "rootfs metadata changed " + name,
        )
        if name != "opt/VERSIONS":
            require(
                payload == replacements.get(name, old_payload),
                "unexpected installed file " + name,
            )
    components = {
        path: {
            "before": sha(props["data"]),
            "after": sha(after[path]["data"]),
            "embedded_hashes": sum(key.startswith(path + "/") for key in before),
        }
        for path, props in before.items()
        if path.startswith("/images/") and path.count("/") == 2
    }
    binding = {
        "variant": variant,
        "ram_only": variant == "1r1t-ram",
        "hardware_qualified": False,
        "changed_rootfs_files": rootfs_changes,
        "kernel_sha256": components["/images/linux_kernel@1"]["after"],
        "iiod_sha256": sha(installed["usr/sbin/iiod"][1]),
        "libiio_sha256": sha(installed["usr/lib/libiio.so.0.25"][1]),
        "components": components,
        "kernel_and_fpga_preserved": all(
            components[path]["before"] == components[path]["after"]
            for path in ("/images/linux_kernel@1", "/images/fpga@1")
        ),
        "rootfs_inventory_metadata_and_unapproved_files_preserved": True,
        "fit_configuration_and_other_properties_preserved": True,
        "userspace_override_source": libiio_source,
        "requires_runtime_topology_attestation": True,
        "uboot_environment_write_requested": False,
        "uboot_environment_write_scope": (
            "no topology-setting changes; persistent updater changes fit_size only"
        ),
        "topology": (
            {
                "physical_rx": 1,
                "rx_logical_channel": 0,
                "physical_tx": 2,
                "iio_rx_scan_channels": ["voltage0", "voltage1"],
                "phy": "adi,ad9361",
                "dds": "adi,axi-ad9364-dds-6.00.a",
                "target_serial": SERIAL,
                "recovery": (
                    "reboot to unchanged persistent image"
                    if variant == "1r1t-ram"
                    else "reflash the SHA-pinned v0.64 2R2T parent image"
                ),
            }
            if variant in ("1r1t-ram", "1r1t")
            else {"inherited_from_parent": True}
        ),
        "qualification": {
            "50_msps": False,
            "60_msps": False,
            "48_mhz_usable_bandwidth": False,
        },
    }
    return result, binding


def artifact_payloads(fit, variant):
    """Container promotion changes filenames and adds FRM; FIT/DFU stay exact."""
    require(variant in VARIANTS, "unsupported topology variant")
    dfu = cpio.add_dfu_suffix(fit)
    require(cpio.fit_body(dfu) == fit, "DFU round-trip mismatch")
    stem = (
        "plutoplus-spf-wideband-fixed-v065"
        + ("-" + variant if variant != "2r2t" else "")
        + "-pluto"
    )
    payloads = {"itb": fit, "dfu": dfu}
    if variant != "1r1t-ram":
        payloads["frm"] = fit + hashlib.md5(fit).hexdigest().encode() + b"\n"
    return stem, payloads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--variant",
        choices=(*VARIANTS, "both"),
        default="both",
        help="both retains the default 2r2t and RAM-only artifacts; persistent 1r1t is explicit",
    )
    parser.add_argument("--iiod", type=Path)
    parser.add_argument("--libiio", type=Path)
    parser.add_argument("--libiio-source", type=Path)
    parser.add_argument("--libiio-source-commit")
    args = parser.parse_args()
    bundle = (args.iiod, args.libiio, args.libiio_source, args.libiio_source_commit)
    require(
        not any(bundle) or all(bundle), "provide complete iiOD/libiio/source bundle"
    )
    replacements, dependencies = {}, {}
    if all(bundle):
        base.checked_source(args.libiio_source, args.libiio_source_commit)
        dependencies = {
            "iiod": base.legacy.check_elf(args.iiod),
            "libiio": base.legacy.check_elf(args.libiio, library=True),
        }
        replacements = {
            "usr/sbin/iiod": args.iiod.read_bytes(),
            "usr/lib/libiio.so.0.25": args.libiio.read_bytes(),
        }
    parent = args.parent.read_bytes()
    require(sha(parent) == PARENT_SHA, "parent differs from published v0.64 DFU")
    parent_fit = cpio.fit_body(parent)
    source = base.legacy.run("git", "-C", str(ROOT), "rev-parse", "HEAD")
    require(
        not base.legacy.run(
            "git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=no"
        ),
        "dirty tracked firmware source",
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(ROOT),
            "ls-files",
            "--error-unmatch",
            "scripts/v065/package.py",
        ],
        check=True,
        capture_output=True,
    )
    inherited_manifest = ROOT / "manifests/position-scan-v064-source.yaml"
    inherited = dict(
        line.split(": ", 1)
        for line in inherited_manifest.read_text().splitlines()
        if ": " in line and not line.startswith("#")
    )
    args.output.mkdir(parents=True, exist_ok=False)
    index = {}
    for variant in DEFAULT_VARIANTS if args.variant == "both" else (args.variant,):
        fit, details = build_variant(
            parent_fit, variant, replacements, args.libiio_source_commit
        )
        stem, payloads = artifact_payloads(fit, variant)
        dfu = payloads["dfu"]
        binding = {
            "schema": "plutosdr-fw.wideband-fixed-artifact/v1",
            "firmware": VERSION,
            "firmware_source": source,
            "packaging": "version-topology-userspace-replacement-over-v064",
            "parent_dfu_sha256": PARENT_SHA,
            "parent_fit_sha256": sha(parent_fit),
            "inherited_source_manifest": inherited_manifest.name,
            "inherited_source_manifest_sha256": sha(inherited_manifest.read_bytes()),
            "kernel_source": inherited["submodule_linux"],
            "kernel_config_sha256": inherited["kernel_config_sha256"],
            "libiio_source": args.libiio_source_commit
            or inherited["libiio_0_25_source"],
            "elf_dependencies": dependencies,
            "installed_userspace": {
                name: sha(data) for name, data in replacements.items()
            },
            **details,
            "files": {
                stem + "." + suffix: {"sha256": sha(data), "bytes": len(data)}
                for suffix, data in payloads.items()
            },
            "fit_sha256": sha(fit),
            "dfu_sha256": sha(dfu),
            "fit_bytes": len(fit),
            "dfu_bytes": len(dfu),
        }
        directory = args.output / variant
        directory.mkdir()
        for suffix, data in payloads.items():
            (directory / (stem + "." + suffix)).write_bytes(data)
        (directory / "artifact.json").write_text(
            json.dumps(binding, indent=2, sort_keys=True) + "\n"
        )
        index[variant] = binding
    (args.output / "artifacts.json").write_text(
        json.dumps(index, indent=2, sort_keys=True) + "\n"
    )
    print(json.dumps(index, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
