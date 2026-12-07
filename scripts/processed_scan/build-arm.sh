#!/usr/bin/env bash
# Cross-compile the engineering SCN1 scanner with the released metadata provider.
set -euo pipefail
if (( $# < 3 || $# > 4 )); then
    echo "Usage: bash build-arm.sh LIBIIO_SOURCE BUILDROOT_HOST OUTPUT [EXPECTED_COMMIT]" >&2
    exit 2
fi
lib=$(realpath "$1")
sdk=$(realpath "$2")
mkdir -p "$3"
out=$(realpath "$3")
repo=$(cd "$(dirname "$0")/../.." && pwd)
pin=${4:-2f06f2ae58177bdba94f51157eb0329de582076b}
if [[ ! "$pin" =~ ^[0-9a-f]{40}$ || "$(git -C "$lib" rev-parse HEAD)" != "$pin" || -n "$(git -C "$lib" status --porcelain)" ]]; then
    echo "Expected clean libiio source at $pin" >&2
    exit 1
fi
metadata="$out/metadata"
mkdir -p "$metadata"
git -C "$repo" archive 3294365ff44da26b261be4a2ccb241b7896d23ad -- 'spf_*.c' 'spf_*.h' |
    tar -x -C "$metadata"
sources="$lib/iiod/spf-tandem-session.c;$lib/iiod/spf-tandem-metadata.c"
for provider in spf_radio_frame_v3 spf_gain_read spf_gain_sampler spf_rssi_read spf_thread_join spf_time_anchor; do
    sources+=";$metadata/$provider.c"
done
cmake -S "$lib" -B "$out/build" \
    -DCMAKE_BUILD_TYPE=Release -DCMAKE_TOOLCHAIN_FILE="$sdk/share/buildroot/toolchainfile.cmake" \
    -DCMAKE_INSTALL_PREFIX=/usr -DCMAKE_SKIP_RPATH=ON -DWITH_IIOD=ON -DWITH_IIOD_USBD=ON \
    -DWITH_IIOD_SERIAL=OFF -DWITH_AIO=ON -DWITH_USB_BACKEND=ON -DWITH_SERIAL_BACKEND=OFF \
    -DHAVE_DNS_SD=OFF -DPYTHON_BINDINGS=OFF -DENABLE_PACKAGING=OFF -DWITH_ZSTD=OFF \
    -DWITH_DOC=OFF -DWITH_MAN=OFF -DWITH_EXAMPLES=OFF -DWITH_TESTS=OFF \
    -DWITH_UPSTART=OFF -DWITH_SYSVINIT=OFF -DWITH_SYSTEMD=OFF \
    -DIIOD_PROCESSED_SCAN_BIT1=ON -DIIOD_SCN1_QUALIFIED_READERS=15 \
    -DIIOD_SCN1_CHANNEL_MASK=255 -DIIOD_PROCESSED_SCAN_ENGINEERING=ON \
    -DIIOD_BUFFER_METADATA_PROVIDER="$lib/iiod/spf-buffer-metadata.c" \
    -DIIOD_BUFFER_METADATA_PROVIDER_EXTRA_SOURCES="$sources" \
    -DIIOD_BUFFER_METADATA_INCLUDE_DIRS="$metadata;$sdk/arm-buildroot-linux-gnueabihf/sysroot/usr/include"
cmake --build "$out/build" --parallel 8
DESTDIR="$out/stage" cmake --install "$out/build"
python3 - "$out" "$pin" "$0" <<'MANIFEST'
import hashlib
import json
from pathlib import Path
import sys

out, commit, script = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

manifest = {
    "libiio": commit,
    "metadata_commit": "3294365ff44da26b261be4a2ccb241b7896d23ad",
    "qualified_readers": 15,
    "scn1_channel_mask": 255,
    "engineering": True,
    "qualification_status": "engineering reader availability; see the separate physical qualification report",
    "architecture": "ARM EABI5 hard-float",
    "build_script_sha256": digest(script),
    "iiod_sha256": digest(out / "stage/usr/sbin/iiod"),
    "libiio_sha256": digest(out / "stage/usr/lib/libiio.so.0.25"),
}
(out / "arm.json").write_text(json.dumps(manifest, indent=2) + "\n")
MANIFEST
