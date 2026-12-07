#!/usr/bin/env bash
# Cross-compile the scanner with the same metadata provider as the released scanner.
set -euo pipefail
if [[ $# != 3 ]]; then
    echo "Usage: bash build-arm.sh LIBIIO_SOURCE BUILDROOT_HOST OUTPUT" >&2
    exit 2
fi
lib=$(realpath "$1")
sdk=$(realpath "$2")
mkdir -p "$3"
out=$(realpath "$3")
repo=$(cd "$(dirname "$0")/../.." && pwd)
pin=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["libiio"])' "$repo/scripts/rx1_scan_xyz/arm.json")
if [[ "$(git -C "$lib" rev-parse HEAD)" != "$pin" || -n "$(git -C "$lib" status --porcelain)" ]]; then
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
    -DIIOD_BUFFER_METADATA_PROVIDER="$lib/iiod/spf-buffer-metadata.c" \
    -DIIOD_BUFFER_METADATA_PROVIDER_EXTRA_SOURCES="$sources" \
    -DIIOD_BUFFER_METADATA_INCLUDE_DIRS="$metadata;$sdk/arm-buildroot-linux-gnueabihf/sysroot/usr/include"
cmake --build "$out/build" --parallel 8
DESTDIR="$out/stage" cmake --install "$out/build"
