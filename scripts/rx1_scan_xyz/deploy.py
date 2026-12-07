"""Boot and qualify v0.69 on .15, with exact RAM evidence required before persistent installation."""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.rx1_scan_xyz import release
from scripts.v067 import deploy as scanner
from scripts.v068 import package as previous

FIT_SHA = "019f51bbcf921e49880188b15bbf80095921c54d236dcc00540f7280d85474dd"
MANIFEST_SHA = "f4be31ea296ec2756158866f8699ad774e5fa01f433490ac4c0b3f9af05e6380"
require = scanner.require


def artifact(directory):
    raw = (directory / "artifact.json").read_bytes()
    require(release.sha(raw) == MANIFEST_SHA, "expected v0.69 release manifest")
    manifest = json.loads(raw)
    image = directory / (release.STEM + ".dfu")
    fit = image.with_suffix(".itb").read_bytes()
    dfu = image.read_bytes()
    frm = image.with_suffix(".frm").read_bytes()
    require(release.sha(fit) == FIT_SHA == manifest["fit_sha256"]
            and release.scan.cpio.fit_body(dfu) == fit
            and frm == fit + hashlib.md5(fit).hexdigest().encode() + b"\n",
            "v0.69 release containers differ")
    for suffix, data in ((".itb", fit), (".dfu", dfu), (".frm", frm)):
        require(manifest["files"][image.with_suffix(suffix).name]
                == {"sha256": release.sha(data), "bytes": len(data)}, "mismatched v0.69 release artifact")
    return manifest, image


def check_qualification(report, after):
    require(report.get("boot_id") == after["boot_id"], "qualification ran on a different RAM boot")
    scan, xyz = report["scan"], report["xyz"]
    dwells, frequencies = scan["dwell_ms"], scan["if_hz"]
    require(len(frequencies) == len(dwells) and 1 <= len(dwells) <= 48
            and len(set(frequencies)) < len(frequencies)
            and all(20 <= dwell <= 100 for dwell in dwells) and {20, 100} <= set(dwells),
            "mixed dwell and repeated IFs required")
    require(scan["sample_rate_hz"] == 10_000_000 and scan["receiver_count"] == 1
            and scan["complete_sweeps"] >= 2 and scan["restored"] is True
            and scan["iq_bytes"] % 4 == 0
            and scan["iq_bytes"] >= 4 * 10_000 * sum(dwells) * scan["complete_sweeps"]
            and scan["iq_counter_verified"] is True and scan["tones_verified"] is True,
            "incomplete 10 MS/s mixed-dwell RX1 qualification")
    require(xyz["input_iq_sha256"] == "09826037d901e2936a5312c5aec479017738099a244ff82a7704c9a4d307d602"
            and xyz["sample_rate_hz"] == 60_000_000 and xyz["rx_iq_bytes"] == 0
            and 1 <= xyz["complete_xyz_matches"] <= xyz["raw_frame_count"]
            and 192 * xyz["complete_xyz_matches"] <= xyz["qualified_bits"] <= 192 * xyz["raw_frame_count"]
            and xyz["qualified_bit_errors"] == 0
            and xyz["known_replay_verified"] is True, "incomplete 60 MS/s FPGA XYZ replay qualification")


RELEASE = scanner.Release(
    package=release, artifact_schema="plutosdr-fw.rx1-scan-xyz-artifact/v1", wire_version=8,
    qualification_schema="plutosdr-fw.rx1-scan-xyz-qualification/v1", profile_prefix="rx1-scan-xyz-v069",
    baseline=previous.VERSION, baseline_fit_bytes=12_819_423,
    baseline_fit_sha256=release.ram.SCAN_FIT, baseline_single=False, target_single=True,
    verify_plans=None, artifact_reader=artifact, qualification_proof=check_qualification,
)


if __name__ == "__main__":
    scanner.main(RELEASE)
