#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$here/hdl"
sha256sum --check SHA256SUMS
iverilog -g2012 -s recorder_tb -o "$work/recorder" wrapper/sync_recorder_axi.v wrapper/tests/recorder_tb.sv
vvp "$work/recorder"
iverilog -g2012 -s test_period -o "$work/period" core/sync_refine_cfo.v "$here/tests/test_period.v"
vvp "$work/period"
python3 "$here/tests/test_refine.py" "$here/hdl/core"
python3 "$here/tests/check.py" "$here/hdl/core"
