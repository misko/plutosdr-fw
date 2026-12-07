"""Apply SCN1 to an authenticated v0.66 core and pin every generated HDL file."""

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
UPSTREAM = HERE.parent / "v066/hdl"


def expanded(path, headers):
    return re.sub(
        r'^[ \t]*`include "([^"]+)"\s*$',
        lambda m: headers[m[1]],
        path.read_text(),
        flags=re.MULTILINE,
    )


def materialize(
    dest, readers, adi_single=False, compact=False, fdd_only=False, fixed_gain=False
):
    use_id = "id" in readers
    use_edge = "edge" in readers
    # Verify the complete baseline even for local experiments that reuse a checkpoint.
    subprocess.run(["sha256sum", "-c", UPSTREAM / "SHA256SUMS"], cwd=dest, check=True)
    headers = {
        p.name: p.read_text()
        for part in ("id", "edge")
        for p in (HERE / part).glob("*.vh")
    }
    headers["processed_features.vh"] = (
        f"`define SCN_HAS_ID {int(use_id)}\n`define SCN_HAS_EDGE {int(use_edge)}\n"
    )
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(
            [sys.executable, HERE / "id/sync_mode.py", "--materialize", tmp], check=True
        )
        for f in Path(tmp).glob("*.v"):
            text = expanded(f, headers)
            if f.name == "native_frame_sync.v":
                old = "  output [31:0] event_info\n);"
                if text.count(old) != 1:
                    raise ValueError("native frame interface changed")
                text = text.replace(
                    old, "  output [31:0] event_info, output [2:0] event_slots\n);"
                )
                old = "  reg [2:0] misses, observed_slots;"
                if text.count(old) != 1:
                    raise ValueError("native slot tracker changed")
                text = text.replace(old, old + "\n  assign event_slots=observed_slots;")
            (dest / "core" / f.name).write_text(text)
    # Keep the existing BD module-reference synthesis source inventory intact.
    # Vivado's generated OOC IP refers to the files that existed at BD export.
    sources = [
        HERE / "recorder/sync_recorder_axi.v",
        HERE / "recorder/processed_rx.v",
        HERE / "recorder/native_interval.v",
    ]
    if use_id:
        sources.append(HERE / "id/id_d24_decode.v")
    if use_edge:
        sources += sorted((HERE / "edge").glob("edge*.v"))
    module = dest / "wrapper/sync_recorder_axi.v"
    module.write_text("\n".join(expanded(src, headers) for src in sources))
    if compact:
        from compact_rom import modify

        modify(dest)
        if use_edge:
            from compact_receivers import modify as compact_receivers

            compact_receivers(dest)
            (dest / "compact-edge").touch(exist_ok=False)
    if adi_single:
        bd = dest / "hdl/projects/pluto/system_bd.tcl"
        text = bd.read_text()
        old = "ad_ip_parameter axi_ad9361 CONFIG.MODE_1R1T 0"
        if text.count(old) != 1:
            raise ValueError("unexpected ADI source topology")
        bd.write_text(text.replace(old, old[:-1] + "1"))
        (dest / "adi-single").touch(exist_ok=False)
    if fdd_only:
        if not adi_single:
            raise ValueError("FDD-only is an experimental physical 1R1T profile")
        bd = dest / "hdl/projects/pluto/system_bd.tcl"
        s = bd.read_text()
        token = "ad_ip_parameter axi_ad9361 CONFIG.MODE_1R1T 1"
        if s.count(token) != 1:
            raise ValueError("wrong native board topology")
        bd.write_text(
            s.replace(
                token, token + "\nad_ip_parameter axi_ad9361 CONFIG.TDD_DISABLE 1"
            )
        )
        (dest / "native-fdd").touch(exist_ok=False)
    if fixed_gain:
        if not fdd_only:
            raise ValueError("fixed paired gain requires the native FDD profile")
        from fixed_gain import modify

        modify(dest)
        (dest / "fixed-gain").touch(exist_ok=False)
    manifest = {
        str(p.relative_to(dest)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(list((dest / "core").glob("*.v")) + [module])
    }
    if fixed_gain:
        key = "hdl-tandem/tandem_agc_axi.v"
        manifest[key] = hashlib.sha256((dest / key).read_bytes()).hexdigest()
    (dest / "processed-hdl.json").write_text(
        json.dumps(
            {
                "readers": readers,
                "adi_single": adi_single,
                "compact_rom": compact,
                "native_fdd_only": fdd_only,
                "board_tdd_preserved": True,
                "frozen_mode_register": True,
                "native_period": True,
                "sha256": manifest,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path)
    ap.add_argument(
        "--readers",
        nargs="+",
        choices=("xyz", "id", "edge"),
        default=["xyz", "id", "edge"],
    )
    ap.add_argument(
        "--adi-single",
        action="store_true",
        help="synthesize ADI only for physical 1R1T",
    )
    ap.add_argument(
        "--compact-rom",
        action="store_true",
        help="compact lookup tables and share arithmetic in mixed edge/native builds",
    )
    ap.add_argument(
        "--native-fdd",
        action="store_true",
        help="omit the transceiver-internal TDD, retain the board AXI TDD",
    )
    ap.add_argument(
        "--fixed-gain",
        action="store_true",
        help="omit the physically unavailable paired gain actuator",
    )
    opts = ap.parse_args()
    if "xyz" not in opts.readers:
        ap.error("the standard XYZ reader is required")
    materialize(
        opts.directory.resolve(),
        opts.readers,
        opts.adi_single,
        opts.compact_rom,
        opts.native_fdd,
        opts.fixed_gain,
    )
