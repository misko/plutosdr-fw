#!/usr/bin/env python3
"""Print FPGA value/mask pairs from the ARM helper's headerless stop-fields stream."""
import argparse
import json
from pathlib import Path
import struct

FIELDS = struct.Struct("<6Q")

def read_fields(data):
    if len(data) % FIELDS.size or len(data) > 40 * FIELDS.size:
        raise ValueError("expected up to 40 complete 48-byte BIT1 fields records")
    for fields in FIELDS.iter_unpack(data):
        yield {
            axis: {"value": f"{value:016x}", "mask": f"{mask:016x}"}
            for axis, value, mask in zip("XYZ", fields[::2], fields[1::2], strict=True)
        }

if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("file", type=Path)
    args = p.parse_args()
    for row in read_fields(args.file.read_bytes()):
        print(json.dumps(row))
