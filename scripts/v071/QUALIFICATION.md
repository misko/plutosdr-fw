# v0.71 qualification

## Upper-edge replay

The improved FPGA returned 119 upper-edge rows on 32 archived rooftop windows. Each paired with independent GLRT timing and CFO from the same IQ. The 32 windows cover channels 1–4 at 60 MS/s, with 100 ms per visit. Each reference is a carrier in a 20 ms probe. Multiple rows matching the same reference count once. The joint gates are ±36 native samples modulo 80,000 and ±1 kHz on the same carrier in the same probe.

| Same IQ | Matched references / 184 |
|---|---:|
| Published v0.70 upper detector | 0 |
| Six-slot blind prototype with interpolated CFO | 37 |
| v0.71 blind detector | 60 |
| Spectral verification supplied with GLRT timing | 138 |

All 60 blind matches belonged to the timing-assisted set. The new search gained 26 references and lost three relative to the six-slot prototype. It matched at least one reference in 15 of 26 GLRT-positive windows. Median and 90th percentile absolute errors were 85 / 240 Hz CFO and 7.26 / 16.86 native samples in timing. All six naturally quiet upper windows and ten constructed nulls produced zero rows. An independent lower-edge replay reproduced all 121 rows of the interpolated baseline across 32 windows. These recordings form a retrospective cohort.

A passive FPGA trace located the remaining 78 timing-assisted matches. For 58, the blind search issued no FFT request within the timing gate. The other 20 received time-compatible requests that fell below the spectral threshold. On known-frequency upper controls, the new detector matched 22 of 27 distinct injected tones, up from 20. A wire replay of 871 frozen rows produced byte-identical complete records with the ARM and native iiOD encoders.

## FPGA and release image

Vivado 2022.2 routed all 33,866 nets for the XC7Z010-1. Worst setup slack was +0.150 ns and hold slack was +0.021 ns under the 16.270 ns RX constraint. The 1R1T configuration uses 15,827 of 17,600 LUTs, all 4,400 slices, 58 of 60 BRAM tiles and 78 of 80 DSPs. The release retains the two timestamp-related critical CDC crossings present in v0.70.

The two independent packaging runs cross-compiled the ARM binaries and generated the compressed bitstream from the same routed checkpoint. The ITB, DFU and FRM transports were byte-identical. FIT verification covered all 13 boot configurations, their device trees, all component hashes, and first-bank capacity. The 14,025,917-byte FIT has SHA-256 `295d4fd3126107c057b448b4579101d778fcf8e7eafc3d39b042854c2f069007`. [Packaging source](package.py) · [Release-byte tests](test_package.py)
