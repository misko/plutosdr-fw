"""Reproject the ten public, parity-confirmed frames and run the FULLSAMP CPU reference."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
TRUTH_SHA = "36c5703361effa6bfbb0e950073cc3e1062c5544d206e2394f778beafcce98a4"
LEDGER_SHA = "f241d2d801ab3d16c2dd0d04c5e6dac9c482302b7cd68d26afb8322a23d2915e"
RAW_SHA = "c69e82022d45173cdcaf1a5fdc8a2b864e2d61e85ae819af54b16002044adae3"


def pinned(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"unexpected SHA-256 at {path}")
    return data


def word(bits):
    return sum(int(b) << i for i, b in enumerate(bits))


def regenerate(args):
    sys.path[:0] = [str(args.receiver), str(args.receiver / "src")]
    from leo.analysis.starlink.interior_waveform import project
    from tools.rooftop_burst_replay.field_soft import field_soft

    # The field_soft loader has added its release-specific report directories.
    # isort: split
    from layout_probe import DATA, PN, products
    from pooled_id import HELD, MARKER_SIGNS, TRAIN

    ledger = json.loads(
        pinned(
            args.reports / "2026_11_29_xyz_layouts/full-band-public-replay.json",
            LEDGER_SHA,
        )
    )
    reference = json.loads(
        pinned(
            args.reports / "2026_12_01_frame_bit_recovery/public-receiver.json",
            TRUTH_SHA,
        )
    )
    raw = np.frombuffer(
        pinned(args.iq or Path(ledger["full_band_source"]["path"]), RAW_SHA),
        dtype="<i2",
    ).reshape(-1, 2)
    iq = raw[:, 0].astype("float32") + 1j * raw[:, 1].astype("float32")
    # 250 MS/s recorded RF includes its own center-to-channel offset.
    shift = -70.5 * 234375 - (ledger["capture_center_hz"] - ledger["carrier_hz"])
    iq = project(iq, ledger["sample_rate_hz"], 60_000_000, 56_000_000, shift)
    scale = 1800 / max(np.max(abs(iq.real)), np.max(abs(iq.imag)))
    ci16 = np.rint(np.stack((iq.real, iq.imag), axis=-1) * scale).astype("<i2")
    if args.stream:
        args.stream.write_bytes(ci16.tobytes())
    available = abs(DATA + 71) <= 100
    payload = 8 * 24 + np.arange(27)
    descramble = 1 - 2 * PN[(21465 + (payload ^ 7)) % 32767].astype(int)
    rows, chunks = [], []
    valid_layouts = [r for r in ledger["rows"] if r["status"] == "validated_word"]
    assert len(valid_layouts) == len(reference["fullband_words"]) == 10
    for truth, layout in zip(reference["fullband_words"], valid_layouts, strict=True):
        assert (
            layout["directory_bytes"] == 24
            and layout["directory_crc_ok"]
            and layout["h1_crc_ok"]
        )
        assert (
            layout["failed_parity"] == 0 and layout["refined_time_s"] == truth["time_s"]
        )
        start = round(truth["time_s"] * 60_000_000)
        cfo = round(truth["cfo_hz"])
        # Keep the following data symbol for the physical wrong-placement control.
        cut = ci16[start : start + 1056]
        samples = cut[:, 0].astype("float32") + 1j * cut[:, 1].astype("float32")
        grid = products(samples, 0, cfo, -71)
        soft = field_soft(grid[0], available)["id"]
        raw_code = grid[0, 228 + payload] * descramble
        phase = raw_code[TRAIN] @ MARKER_SIGNS[TRAIN]
        aligned = raw_code * phase.conjugate()
        low15 = word(aligned[11:26].real < 0)
        d24 = word(soft < 0)
        assert low15 == truth["id16"] & 0x7FFF and d24 == truth["id16"]
        assert all(aligned[HELD].real * MARKER_SIGNS[HELD] > 0)
        chunks.append(cut.tobytes())
        rows.append(
            {
                "start": start,
                "cfo_hz": cfo,
                "code5_marker_low15": low15,
                "fullsamp_d24": d24,
                "reference_id": truth["id16"],
                "min_abs_d24_cosine": round(float(abs(soft).min()), 5),
            }
        )
    out = args.output
    out.mkdir(exist_ok=True, parents=True)
    raw_path = out / "public-10-id.ci16"
    raw_path.write_bytes(b"".join(chunks))
    receipt = {
        "sample_rate": 60_000_000,
        "samples_per_frame": 1056,
        "receiver_revision": json.loads((args.receiver / "RELEASE.json").read_bytes())[
            "git_commit"
        ],
        "original_iq_sha256": RAW_SHA,
        "ledger_sha256": LEDGER_SHA,
        "fullband_word_sha256": TRUTH_SHA,
        "projected_sha256": hashlib.sha256(raw_path.read_bytes()).hexdigest(),
        "continuous_projection_sha256": hashlib.sha256(ci16.tobytes()).hexdigest(),
        "logical_center_bin": -71,
        "channel2_if_hz": 1308476562.5,
        "ci16_scale": float(scale),
        "rows": rows,
    }
    (out / "public-10-id.json").write_text(json.dumps(receipt, indent=2) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--reports",
        type=Path,
        default=Path("/home/mouse9911/gits/leo-tracker-reduxredux/reports"),
    )
    parser.add_argument(
        "--receiver", type=Path, default=Path("/opt/leo-rooftop-minute/current")
    )
    parser.add_argument("--iq", type=Path)
    parser.add_argument(
        "--stream",
        type=Path,
        help="save complete continuous projection for a blind replay",
    )
    parser.add_argument("--output", type=Path, default=HERE / "vectors")
    regenerate(parser.parse_args())
