"""Verify and decode one blind 100 ms native lower-edge table in ADC counter units."""
import argparse
import csv
import struct
import sys
from pathlib import Path

TAG = 0x45544631
SCIENCE = 6_000_000
ROW = struct.Struct("<32I")
MODE_REGISTERS = struct.Struct("<4I")
FIELDS = ("center_counter", "offset_samples_q12", "cfo_hz", "flags", "qualified")


def signed(word):
    return word - (1 << 32) if word >= 1 << 31 else word


def read_seal(folder):
    arm, end, rows, status, dropped, partial = map(
        int, (Path(folder) / "edge-lower.scn").read_text().split()
    )
    return dict(arm=arm, end=end, rows=rows, status=status, dropped=dropped, partial=partial)


def decode_lower(folder, seal):
    folder = Path(folder)
    registers = MODE_REGISTERS.unpack((folder / "edge-lower.etf").read_bytes())
    if registers != (5, SCIENCE, TAG, 0):
        raise ValueError("Unexpected lower-edge mode, aperture, signature or blind cue count")
    if (seal["status"] & 7) != 2 or seal["dropped"] or seal["partial"]:
        raise ValueError("Table is unsealed, overflowing, dropped or partial")
    if not 0 <= seal["rows"] <= 96 or not 0 <= seal["arm"] < seal["end"] < (1 << 64):
        raise ValueError("Invalid counter interval or row count")
    table = (folder / "edge-lower.table").read_bytes()
    if seal["end"] - seal["arm"] != SCIENCE or len(table) != ROW.size * seal["rows"]:
        raise ValueError("ETF1 table geometry differs from the hardware interval")
    rows = []
    for words in ROW.iter_unpack(table):
        tick = words[0] | (words[1] << 32)
        flags = words[3]
        offset = signed(words[4])
        if words[5] != TAG or not seal["arm"] <= tick < seal["end"]:
            raise ValueError("Unexpected ETF1 tag or out-of-dwell timestamp")
        if flags & ~0x1f or not flags & 2 or flags & 8 or (flags & 5) == 5:
            raise ValueError("Invalid ETF1 blind row flags")
        if not -(1 << 18) <= offset < (1 << 18):
            raise ValueError("Invalid sign extension of native signed 19-bit offset")
        if rows and tick <= rows[-1]["center_counter"]:
            raise ValueError("Duplicate or out-of-order native frame")
        rows.append(dict(center_counter=tick, offset_samples_q12=offset,
                         cfo_hz=signed(words[2]), flags=flags, qualified=bool(flags & 1)))
    return rows


def verify_lower(folder, seal):
    rows = decode_lower(folder, seal)
    good = [row["center_counter"] for row in rows if row["qualified"]]
    return dict(schema="leo.etf1-witness/v1", mode=5, signature=hex(TAG), cues=0,
                science_samples=SCIENCE, table_rows=len(rows), qualified_rows=len(good),
                first_qualified_counter=good[0] if good else None, fractional_units_per_sample=4096)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    path = parser.parse_args().folder
    rows = decode_lower(path, read_seal(path))
    out = csv.DictWriter(sys.stdout, fieldnames=FIELDS)
    out.writeheader()
    out.writerows(rows)
