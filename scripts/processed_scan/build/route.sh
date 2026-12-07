#!/usr/bin/env bash
set -eu
root=$(realpath "${1:?pass the staged project directory}")
here=$(cd "$(dirname "$0")" && pwd)
test -s "$root/processed-hdl.json"
exec bwrap --bind / / --dev-bind /dev /dev --bind "$root/work-shm" /dev/shm -- \
    bash -c 'set -e; source /opt/Xilinx/Vivado/2022.2/settings64.sh; export LD_LIBRARY_PATH="$1/compat:$LD_LIBRARY_PATH"; cd "$1"; exec vivado -mode batch -source "$2/route.tcl" -tclargs "$1"' bash "$root" "$here"
