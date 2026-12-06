# Per-frequency dwell on Pluto+

The v0.68 2R2T scanner accepts **1–48 ordered IFs with 20–100 ms of valid IQ per entry**, in whole milliseconds. Both receivers share the RX LO and run at 10 MS/s with an 8 MHz analog bandwidth. For every visit, the radio recalls and verifies the profile, waits a separate 20 ms settling guard, then captures the requested dwell. The radio repeats the plan autonomously until STOP. An IF can appear more than once with a different dwell each time.

## Record a 20/100/20/100 ms scan

Use the companion Pluto Plus Utils revision in `sources.json` and its ABI-3 native runtime. Supply a fresh local output directory. Each dwell corresponds to the IF at the same position in the list.

```sh
python -m pluto_plus.position_scan_record \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --output ./mixed-dwell --duration 5 --gain-db 40 \
  --if-hz 1081328125 --dwell-ms 20 \
  --if-hz 1096328125 --dwell-ms 100 \
  --if-hz 1111328125 --dwell-ms 20 \
  --if-hz 1331328125 --dwell-ms 100

python -m pluto_plus.position_scan_verify ./mixed-dwell --minimum-sweeps 2
```

A single `--dwell-ms` applies to every entry. To specify different durations, provide one dwell for each IF. With explicit IFs and no dwell option, the recorder selects the v7 fixed-20 ms protocol. With neither option it selects the original v6 station plan. When dwell durations are requested the host checks v8 capabilities before preparing the radio.

| Valid IQ per visit | Complex samples per receiver | Dual-RX CI16 bytes |
|---|---:|---:|
| 20 ms | 200,000 | 1,600,000 |
| 37 ms | 370,000 | 2,960,000 |
| 100 ms | 1,000,000 | 8,000,000 |

The v8 recorder requests 24 DMA blocks of 200,000 dual-RX samples each (38.4 MB). The radio keeps two blocks available for acquisition. Blocks can span visit boundaries, so a 100 ms visit can hold six DMA blocks while its IQ drains. The previous buffer count is restored on close.

For the four-entry example, one sweep contains 240 ms of IQ and 80 ms of guards. Allow additional time for recall, lock, and scheduling. Read the verifier's measured revisit interval when sizing a recording. A longer dwell increases the average Ethernet throughput needed to drain the scan. Check complete visits, skipped and invalid visits, terminal accounting and saved-IQ verification for the actual plan.

The archive includes the IFs and dwell list, the calibrated profiles, and a tuning receipt and hardware sample-counter interval for every visit. The checked archive format binds each COMPLETE payload to its own target and requested dwell. [Prior 2R2T scanner and host runtime](../v067/README.md)

## Rebuild and qualify

The release uses the v0.67 dual-RX firmware as its parent. The package changes the ARM scanner daemon and its userspace library and version stamp. The parent Linux image, FPGA and device trees retain their hashes. To reproduce the release from its published component bundle, download `sources.json`, `variable-dwell-build-inputs.tar.gz`, `artifact.json`, and the published v0.67 DFU, then run from the firmware checkout:

```sh
tar -xzf variable-dwell-build-inputs.tar.gz
python3 scripts/v068/package.py \
  --parent plutoplus-spf-variable-scan-v067-2r2t-pluto.dfu \
  --sources sources.json --iiod iiod --libiio libiio.so.0.25 --output rebuilt
cmp artifact.json rebuilt/artifact.json
```

To compile the two ARM components from source, use the release's `daemon-build.sh` with the libiio revision in `sources.json`, metadata commit `3294365ff44da26b261be4a2ccb241b7896d23ad`, and the same Linaro ARM hard-float GCC 7.3.1 Buildroot SDK used for v0.67. The script verifies hashes of the installed ELFs. The kernel and FPGA are supplied by the pinned parent DFU.

```sh
git clone --branch codex/variable-dwell-v068 https://github.com/misko/libiio.git libiio
git -C libiio checkout --detach "$(jq -r .libiio sources.json)"
git clone --branch iio-throughput-sampler-wake-v5-source/metadata-v1 --depth 1 \
  https://github.com/misko/plutosdr-fw.git metadata
test "$(git -C metadata rev-parse HEAD)" = 3294365ff44da26b261be4a2ccb241b7896d23ad
bash daemon-build.sh arm libiio metadata "${PLUTO_HOST_SDK:?Set the Buildroot output/host path}" out-arm
cmp iiod out-arm/stage/usr/sbin/iiod
cmp libiio.so.0.25 out-arm/stage/usr/lib/libiio.so.0.25
```

The cabled qualification on development radio `.15` uses TX2 through 30 dB attenuation and a splitter to both receivers. Each 20 ms section of each matched tone window is checked on both RX lanes. The checks also include repeated IFs, intermediate millisecond lengths, 48-target lists, and v5/v6/v7 compatibility. For each boot, run the release's host recorder environment with a fast temporary directory, then retain the evidence directory for independent offline regrading.

```sh
python scripts/v068/qualify.py ram --hardware-root ./hardware --artifact ./artifact.json
python scripts/v068/qualify.py flash --hardware-root ./hardware --artifact ./artifact.json
```

The release includes measured per-plan revisit intervals and complete window counts for RAM and persistent boots, plus representative 20 ms and 100 ms IQ windows. [Hardware results](https://github.com/misko/plutosdr-fw/releases/download/v0.68-plutoplus-spf-variable-dwell/qualification.md) · [Example IQ and receipts](https://github.com/misko/plutosdr-fw/releases/download/v0.68-plutoplus-spf-variable-dwell/representative-dwell-iq.tar.gz)

The serial-bound promotion procedure verifies the exact image on USB and Ethernet before and after flashing. For a compatible Pluto+ using its standard USB mass-storage updater, verify the release checksums and copy the named 2R2T FRM as `pluto.frm`. [Installation guide](../../flashing.md)
