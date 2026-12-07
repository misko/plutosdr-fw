"""Exercise the real AXI/CDC/BRAM FSM with deterministic DSP models."""

import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORIGINAL = HERE.parents[1] / "v066/hdl/wrapper/tests/recorder_tb.sv"


def build_test(tmp):
    # Reuse the v0.66 asynchronous AXI master, stall checks and every legacy test.
    old = ORIGINAL.read_text().replace(
        "input clk,rst,arm,valid,input", "input clk,rst,arm,valid,id_mode,input"
    )
    old = old.replace(
        "output [31:0] event_info);",
        "output [31:0] event_info, output [2:0] event_slots); assign event_slots=1;",
    )
    old = old.replace(
        "module xyz_fft_frontend(input clk,rst,sample_valid,",
        "module xyz_fft_frontend(input clk,rst,sample_valid,id_mode,",
    )
    old = old.replace(
        " integer j,k,ix,pg;", (HERE / "test_boundary.svh").read_text() + "\n integer j,k,ix,pg;"
    )
    old = old.replace("initial #6000000", "initial #80000000")
    old = old.replace(
        "   $finish;", (HERE / "test_extended.svh").read_text() + "\n   $finish;"
    )
    (tmp / "tests.sv").write_text(old)
    (tmp / "processed_features.vh").write_text(
        "`define SCN_HAS_ID 1\n`define SCN_HAS_EDGE 1\n"
    )
    vvp = tmp / "tests"
    subprocess.run(
        [
            "iverilog",
            "-g2012",
            "-s",
            "recorder_tb",
            "-I",
            tmp,
            "-o",
            vvp,
            tmp / "tests.sv",
            HERE / "sync_recorder_axi.v",
            HERE / "processed_rx.v",
            HERE / "native_interval.v",
            HERE / "test_engines.v",
        ],
        check=True,
    )
    subprocess.run(["vvp", vvp], check=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        subprocess.run(
            [
                "iverilog",
                "-g2012",
                "-s",
                "test_interval",
                "-o",
                tmp / "interval",
                HERE / "native_interval.v",
                HERE / "test_interval.v",
            ],
            check=True,
        )
        subprocess.run(["vvp", tmp / "interval"], check=True)
        build_test(tmp)
