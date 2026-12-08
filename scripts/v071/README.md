# Pluto+ v0.71 unified firmware

v0.71 adds a blind upper-edge pilot search in the FPGA, fractional-bin CFO estimates on both edges, and the ARM decoder for the upper-edge confidence field. The Rev.C Pluto+ FIT contains physical 1R1T and 2R2T configurations. Use 1R1T for 60 MS/s processed capture on RX1. The raw 10 MS/s scanner supports 1–48 slots, per-slot dwell and either physical configuration. [Topology, raw capture, XYZ and ID](../v070/README.md)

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

The upper receiver filters the timing stream before folding nine frame slots and searching two timing candidates. Both edges confirm a candidate with a 2,048-point spectrum. An isolated qualifying peak can receive a three-bin fractional correction. The FPGA reports unmeasured new locks with the period-valid flag clear. The ARM decoder exports the nine-bit timing contrast on its proper scale. [Receiver details](../processed_scan/edge/README.md#unified-v071-fpga)

## Install and verify

Download the desired v0.71 asset and `SHA256SUMS` from the release. The ITB is the unified FIT, the DFU file includes the DFU suffix and the FRM is the Ethernet/USB updater transport. Check the checksum for your file before installation. Use the documented PPU profile for the current installed firmware and physical topology. Verify the radio serial, version and topology after boot. [Firmware installation guide](../../flashing.md)

~~~bash
sha256sum --check --ignore-missing SHA256SUMS
pluto scan capabilities --uri "$RADIO_URI" --serial "$RADIO_SERIAL"
~~~

The release includes same-IQ replay measurements, full-device fit/timing and hardware qualification results. [Qualification](QUALIFICATION.md)
