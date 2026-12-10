# Per-carrier frame clocks across retunes

On a Rev.C Pluto+ in physical 1R1T at 60 MS/s, the radio can carry timing and frequency information from an earlier visit back to the same channel and reader. This helps recover a first payload frame when the measured period differs slightly from 80,000 ADC samples. The host submits a scan plan and reads the results.

| Setting | Operation |
|---|---|
| `blind` | Run the native timing and CFO estimators. |
| `assisted` | Use the existing edge-seeded assistance. |
| `period` | Use the payload reader’s earlier carrier-specific period and preamble CFO to predict a return. |
| `period-xyz-cp` | Use the same period prediction and allow qualified past cyclic-prefix CFO on XYZ. ID uses its preamble CFO. |

The ARM keeps up to three carriers separately for each channel and payload reader. Track IDs identify carriers within a scan session. The period is measured in ticks of the continuous 60 MHz counter. A carrier becomes eligible after independent measurements in earlier data. Its prediction expires after two seconds without a qualifying measurement. Fresh sessions start cold. A multi-sweep request lets the radio retain state across physical retunes.

The FPGA continues blind acquisition with hints loaded. An eligible native cold preamble can also trigger a local symbol check against a unique predicted clock. Timing and CFO must pass that check before the guide can promote a frame. The FPGA publishes the actual CFO applied to the word and retains its confidence mask. On XYZ, cyclic-prefix evidence carries the earlier source frame. Local and previous-visit applications are recorded separately.

## Compare on the radio

With a matching PPU client, repeat the same plan in a fresh output directory for each setting. Each visit below has 100 ms dwell. The scanner uses the channel and reader to select its nominal IF. The intended comparison uses 60 MS/s, 56 MHz RF bandwidth and a separate 20 ms guard.

~~~sh
for mode in blind period period-xyz-cp; do
    pluto scan processed \
        --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
        --target 1:xyz:100 --target 2:xyz:100 --target 1:id:100 --target 2:id:100 \
        --sweeps 8 --tracking "$mode" --output "./return-$mode" || exit 1
    pluto scan processed-verify "./return-$mode" || exit 1
done
~~~

To measure first-frame recovery, register an independently known waveform to the native sample counter, then enumerate all eligible starts following the settling guard. Starting the count at the first FPGA output would omit misses. Compare XYZ masks with the known transmitted bits. For ID, score Code5 and FULLSAMP D24 separately. A native timing row can exist even when the marker check withholds both ID words.

## Image contents

The packager takes the v0.72 parent FIT, an ARM staging directory, and a compressed Rev.C bitstream. It replaces the Rev.C 1R1T FPGA and the shared userspace daemon. It checks all thirteen configuration selectors, the retained FIT data, and the flash-bank size. The paired FPGA remains available through the existing 2R2T selector.

~~~sh
python3 scripts/processed_scan/period/package.py \
    --parent "$PARENT_ITB" --arm "$ARM_STAGE" --bit "$REVC_BIT" --output "$ASSETS"
~~~
