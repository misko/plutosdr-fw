"""Verify the six SPC1 counters and return the ETF1 science offset in the five retained refills."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

# Use the released metadata decoder, including its CRC, flags and RX0 layout checks.
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from scripts.v065.verify import parse_counter
from etf import SCIENCE, read_seal, verify_lower

REFILL = 1_500_000
KEPT = 5
RATE = 60_000_000


def locate(blocks, pad, shift, arm):
    all_blocks = [pad, *blocks] if shift == 1 else [*blocks, pad]
    if len(blocks) != KEPT or shift not in (0, 1):
        raise ValueError("Invalid kept refill count or trim shift")
    for i, block in enumerate(all_blocks):
        if (block["buffer_sequence"] != i or block["samples"] != REFILL
                or block["sample_rate_hz"] != RATE or block["stream_id"] != pad["stream_id"]):
            raise ValueError("Invalid refill geometry, sequence or stream")
        if i and block["first_sample_sequence"] != all_blocks[i - 1]["end_sample_sequence"]:
            raise ValueError("Gap in ADC counters")
    wrap = 1 << 32
    first = blocks[0]["first_sample_sequence"]
    lift = ((arm - first + wrap // 2) // wrap) * wrap
    offset = arm - (first + lift)
    if not 0 <= offset <= KEPT * REFILL - SCIENCE:
        raise ValueError("FPGA science aperture falls outside saved IQ")
    return offset, lift


def verify(folder):
    folder = Path(folder)
    seal = read_seal(folder)
    result = verify_lower(folder, seal)
    count, shift, omitted = map(int, (folder / "edge-lower.trim").read_text().split())
    if count != KEPT + 1 or omitted != (0 if shift else KEPT):
        raise ValueError("Invalid capture trim receipt")
    blocks = [parse_counter((folder / f"edge-lower-{i}.meta").read_bytes()) for i in range(KEPT)]
    pad = parse_counter((folder / "edge-lower-pad.meta").read_bytes())
    offset, lift = locate(blocks, pad, shift, seal["arm"])
    full_sha = hashlib.sha256()
    science_sha = hashlib.sha256()
    start = offset * 4
    end = start + SCIENCE * 4
    combined = folder / "samples.ci16"
    if combined.exists():
        if combined.stat().st_size != KEPT * REFILL * 4:
            raise ValueError("Invalid packed IQ length")
        paths = [(0, combined)]
    else:
        paths = [(i * REFILL * 4, folder / f"edge-lower-{i}.iq") for i in range(KEPT)]
    for base, path in paths:
        if path != combined and path.stat().st_size != REFILL * 4:
            raise ValueError("Invalid refill IQ length")
        with path.open("rb") as source:
            while chunk := source.read(1 << 20):
                full_sha.update(chunk)
                left = max(0, start - base)
                right = min(len(chunk), end - base)
                if right > left:
                    science_sha.update(chunk[left:right])
                base += len(chunk)
    result.update(science_offset_bytes=start, science_bytes=end - start, science_sha256=science_sha.hexdigest(),
                  iq_bytes=KEPT * REFILL * 4, iq_sha256=full_sha.hexdigest(), raw_counter_lift=lift,
                  first_counter=blocks[0]["first_sample_sequence"], arm=seal["arm"], end=seal["end"])
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(verify(parser.parse_args().folder), indent=2))
