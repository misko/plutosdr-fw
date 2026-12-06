#!/usr/bin/env bash
# Materialize the three exact source trees in an empty directory.
set -euo pipefail
if [[ $# != 1 ]]; then
    echo "Usage: $0 EMPTY_BUILD_DIRECTORY" >&2
    exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
firmware=$(git -C "$here" rev-parse --show-toplevel)
fw_repo=${FW_REPO:-$firmware}
hdl_repo=${HDL_REPO:-$firmware/hdl}
quant_repo=${QUANT_REPO:-$firmware/hdl-quantulum}
fw_pin=6daeac5f75e23e2c339851863404e52a1c1e27f1
hdl_pin=145bd47e55d5c5537e0ba49d53cb25a5393f66ba
quant_pin=364b3dc7e770c3971d1f41a75c00e6cae76e2e6d
git -C "$fw_repo" cat-file -e "$fw_pin:hdl-tandem"
git -C "$hdl_repo" cat-file -e "$hdl_pin:projects/pluto/system_bd.tcl"
git -C "$quant_repo" cat-file -e "$quant_pin^{tree}"
mkdir -p "$1"
dest=$(cd "$1" && pwd)
shopt -s nullglob dotglob
entries=("$dest"/*)
if (( ${#entries[@]} )); then
    echo "Build directory must be empty: $dest" >&2
    exit 1
fi
mkdir "$dest/hdl" "$dest/hdl-quantulum"
git -C "$fw_repo" archive "$fw_pin" hdl-tandem | tar -x -C "$dest"
git -C "$hdl_repo" archive "$hdl_pin" | tar -x -C "$dest/hdl"
git -C "$quant_repo" archive "$quant_pin" | tar -x -C "$dest/hdl-quantulum"
cp -R "$here/hdl/core" "$here/hdl/wrapper" "$dest/"
(cd "$dest" && patch --batch --fuzz=0 -p1 < "$here/hdl/integration.patch" && sha256sum --check "$here/hdl/SHA256SUMS")
