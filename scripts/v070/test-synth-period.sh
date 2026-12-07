#!/bin/bash
# Run the FPGA vendor's synthesized primitive netlist against every representable
# slip for each supported 1-, 2-, 3- and 4-slot native interval.
set -euo pipefail
project=$(realpath "${1:?pass the materialized project}")
destination=$(realpath -m "${2:?pass a fresh results directory}")
vivado_root=${XILINX_VIVADO:-/opt/Xilinx/Vivado/2022.2}
here=$(cd "$(dirname "$0")" && pwd)
mkdir "$destination"
cd "$destination"
sed -n '/^module native_interval(/,/^endmodule/p' "$project/wrapper/sync_recorder_axi.v" > native_interval.v
test -s native_interval.v
cat > netlist.tcl <<'TCL'
read_verilog native_interval.v
synth_design -mode out_of_context -top native_interval -part xc7z010clg400-1
write_verilog -mode funcsim -force netlist.v
TCL
# Source the same compatibility libraries as the full design.
set +u
source "$vivado_root/settings64.sh"
set -u
export LD_LIBRARY_PATH="$project/compat${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
mkdir shared-memory
bwrap --bind / / --dev-bind /dev /dev --bind "$destination/shared-memory" /dev/shm -- \
    vivado -mode batch -source netlist.tcl > synthesis.log 2>&1
# Vendor simulation primitives release their global startup reset at 100 ns.
iverilog -g2012 -s test_period_synth -s glbl -y "$vivado_root/data/verilog/src/unisims" \
    -o simulation "$here/test_period_synth.v" netlist.v "$vivado_root/data/verilog/src/glbl.v"
vvp simulation | tee simulation.log
