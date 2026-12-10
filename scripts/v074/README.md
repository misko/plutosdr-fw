# Unified Pluto+ v0.74

In physical 1R1T on a Rev.C Pluto+, the 60 MS/s receiver uses per-carrier timing from earlier visits for XYZ and ID while continuing blind acquisition. The stronger XYZ preamble check can confirm a weak forecast before the normal detector finds its first frame. The receiver can preserve one confirmed blind frame in the existing IQ history while a guided payload finishes. Both rows keep their own time, applied CFO, decoded values and confidence masks. A visit can report dropped candidates when the decoder cannot keep up. The native drop count measures decoder scheduling. IQ continuity is checked separately using the ADC counters.

The paired 2R2T image and the other boot selectors come from the pinned parent FIT. The new receiver runs in the Rev.C physical 1R1T selectors. Use [the unified mode guide](../v070/README.md), [the per-carrier tracking guide](../processed_scan/period/README.md), and [the processed scan API](../processed_scan/README.md) for radio setup. The processed scanner's channel and reader choose the nominal IF. A 100 ms visit has a separate 20 ms settling guard. Cyclic-prefix CFO is optional for XYZ through `period-xyz-cp`. ID publishes the marker-qualified Code5 and FULLSAMP D24 fields separately.

## Installation

Verify the downloaded asset against `SHA256SUMS`. The DFU file contains the unified FIT and serves both USB RAM testing and Ethernet installation with a digest-pinned PPU profile. The FRM is the mass-storage updater format. The ITB is the FIT body read back after installation. During a persistent upgrade, use a profile for the exact installed source firmware and verify the radio serial, physical topology, firmware and QSPI FIT digest after reboot. [Firmware installation guide](../../flashing.md)

The v0.74 archive includes the source overlay and the ARM daemon source bundle. The source recipe identifies the verified v0.73 build inputs and the checks that bind the routed Rev.C bitstream to the release package. The asset manifest records SHA-256 digests and all 13 FIT selectors. [Gateware and packaging](rtl/README.md)

## Operate at 60 MS/s

With a matching PPU client and a radio in physical 1R1T, run a receiver-only scan with the nominal IFs. The scanner records which CFO it applies and the provenance of assisted rows. The 60 MS/s raw recordings can be sampled separately to inspect continuity and compare receiver versions on identical ADC samples.

~~~sh
pluto scan processed --uri "$RADIO_URI" --serial "$RADIO_SERIAL" \
    --target 1:xyz:100 --target 1:id:100 \
    --target 1:edge-lower:100 --target 1:edge-upper:100 \
    --sweeps 8 --tracking period --output ./v074-ch1
pluto scan processed-verify ./v074-ch1
~~~

A sparse-IQ schedule captures one 100 ms dwell every 30 seconds, rotating channels and readers. At 60 MS/s CI16 each science interval is 24 MB. Five contiguous 25 ms refills retain an additional alignment margin for 30 MB per recording, about 1 MB/s averaged over wall time. Each window's metadata identifies the byte offset of the exact FPGA interval.
