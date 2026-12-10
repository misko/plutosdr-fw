"""Check all frozen implementation inputs before synthesis."""
import argparse
import hashlib
import json
from pathlib import Path
from apply import check_files

HERE = Path(__file__).resolve().parent
BOARD_HASH = "d4437bbc93d3028b92dcfdb64cb1207f8cdc7129a6bc1f70691c7fac6ef2988c"

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("board", type=Path)
    root = parser.parse_args().board
    inventory = (root / "board-inputs.json").read_bytes()
    if hashlib.sha256(inventory).hexdigest() != BOARD_HASH:
        raise ValueError("incorrect board input inventory")
    check_files(root, json.loads(inventory))
    pins = json.loads((HERE / "pins.json").read_bytes())
    check_files(root / "hdl/projects/pluto", pins["pluto_project_inputs"])
    check_files(root, {key: item["v074"] for key, item in pins["receiver"].items()})
    print("All board inputs and receiver sources match the release.")
