# Pluto+ v0.71 unified firmware

v0.71 adds a blind upper-edge pilot search in the FPGA, fractional-bin CFO estimates for folded detections on both edges, and the ARM decoder for the upper-edge confidence field. The Rev.C Pluto+ FIT contains physical 1R1T and 2R2T configurations. Use 1R1T for 60 MS/s processed capture on RX1. The raw 10 MS/s scanner supports 1–48 slots, per-slot dwell and either physical configuration. [Topology, raw capture, XYZ and ID](../v070/README.md)

## Capture the lower and upper edges

On the radio, run `pluto-topology status`. If a change is needed, run `pluto-topology select 1r1t` between captures, reboot, and verify that `active` reads `1r1t`. A verified edge capture uses **60 MS/s complex RX1**, a **56 MHz RF bandwidth**, and a **20 ms tuning guard** before each requested dwell. TX is unnecessary for receive-only capture.

Use PPU on the host. Set `RADIO_URI` (for example, `ip:192.168.1.15`) and `RADIO_SERIAL` to the intended radio. This records a separate short block per edge on channels 1–4. Each block has four sweeps with 100 ms of valid dwell per channel. Use fresh output directories.

~~~bash
for edge in edge-lower edge-upper; do
    pluto scan processed --uri "$RADIO_URI" --serial "$RADIO_SERIAL" \
        --target "1:$edge:100" --target "2:$edge:100" \
        --target "3:$edge:100" --target "4:$edge:100" \
        --sweeps 4 --gain-mode manual --gain-db 30 --output "$edge" || exit 1
    pluto scan processed-verify "$edge" || exit 1
done
~~~

A 100 ms dwell is 6,000,000 native samples. Each visit may return several pilot observations or a fully covered visit with zero rows. Longer scans can repeat verified batches. Use the native counters to measure elapsed scan time and coverage. Gain 30 dB was suitable for the archived rooftop cohort. Gain and clipping depend on the local RF chain.

With the 9.75 GHz LNB plan, the channel 2 lower and upper IFs are 1,209,687,500 and 1,440,312,500 Hz respectively. Add `(channel − 2) × 250,000,000 Hz` for channels 1–8. The processed plan chooses the IF from the channel and reader. The resulting `records.jsonl` contains `kind=edge`, `channel`, `fields.side`, `event_sample` and signed `metrics.cfo_hz`. The CFO is relative to the selected IF and includes receive-reference error. Multiple carriers may appear on the same channel. [Processed scan API](../processed_scan/README.md)

The upper receiver filters the timing stream before folding nine frame slots and searching two timing candidates. On both edges, the FPGA confirms folded candidates with a 2,048-point spectrum. Strong fingerprint detections use the existing coherent CFO estimator. An isolated qualifying peak can receive a three-bin fractional correction. The FPGA reports unmeasured new locks with the period-valid flag clear. The ARM decoder exports the nine-bit timing contrast on its proper scale. [Receiver details](../processed_scan/edge/README.md#unified-v071-fpga)

## Install and verify

Download the desired v0.71 asset and `SHA256SUMS` from the release. The ITB is the unified FIT. PPU’s Ethernet installer accepts the pinned DFU asset and constructs its FRM transport. The supplied FRM is also suitable for the Pluto+ mass-storage updater. Check the checksum for your file before installation. For an already-installed v0.70 Rev.C Pluto+ in physical 1R1T with 1R1T queued for its next boot, use PPU profile `unified-v071-from-v070-1r1t`. Verify the radio serial, version and topology after boot. [PPU installation instructions](https://github.com/misko/pluto-plus-utils/blob/e478ee57dc7478c761e303e25d0b4c9139209715/README.md#guarded-persistent-flash-over-lan) · [Firmware installation guide](../../flashing.md)

~~~bash
sha256sum --check --ignore-missing SHA256SUMS
pluto scan capabilities --uri "$RADIO_URI" --serial "$RADIO_SERIAL"
~~~

The release includes same-IQ replay measurements, full-device fit/timing and hardware qualification results. [Qualification](QUALIFICATION.md)

## Reproduce the release package

Use the published v0.70 ITB as `PARENT_FIT`, the qualified compressed v0.71 1R1T bitstream as `SINGLE_BIT`, and a clean checkout of `misko/libiio` at `unified-v071-source/libiio-v1` as `LIBIIO_SOURCE`. Set `PLUTO_HOST_SDK` to the Linaro GCC 7.3.1 Buildroot host SDK and use fresh ARM and image output directories. The packager checks the bitstream, parent and ARM payload hashes before writing the transports. [FPGA source materialization](../v070/materialize.py) · [ARM build](../processed_scan/build-arm.sh)

~~~sh
bash scripts/processed_scan/build-arm.sh "$LIBIIO_SOURCE" "$PLUTO_HOST_SDK" "$ARM_OUTPUT" \
    3a9bcb15efecad042c4bd376443d541e23322e82
python3 scripts/v071/package.py --public-v070 "$PARENT_FIT" \
    --single-bit "$SINGLE_BIT" --arm "$ARM_OUTPUT" --output "$IMAGE_OUTPUT"
SPF_V071_IMAGE_DIR="$IMAGE_OUTPUT" SPF_V071_PARENT="$PARENT_FIT" \
    python3 -m unittest -v scripts.v071.test_package
~~~
