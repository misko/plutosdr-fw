# Native 60 MS/s ID observations

This receiver produces two conditional per-frame ID observations from one RF tuning in physical 1R1T. The corrected native PSS, SSS and first data apertures go through a shared 256-point FFT. Only the 27 relevant SSS/data carrier pairs enter the ID engine. The receiver tracks timing and CFO autonomously. The XYZ and ID tunings each need their own dwell.

## Tuning and wiring

Use 60,000,000 complex samples/s and 56,000,000 Hz RF bandwidth. The logical center is k = −71. The physical IF is the channel center plus (k + ½) × 234,375 Hz. For a channel-2 IF center of 1,325,000,000 Hz this gives 1,308,476,562.5 Hz. Request 1,308,476,563 Hz. The half-bin offset defines the RF carrier grid. FFT bin zero represents logical −71 after channelization. Use [sync_mode.py](sync_mode.py) to generate the shared mode-selectable versions of the v0.66 sources in the FPGA staging area.

~~~sh
python3 scripts/processed_scan/id/sync_mode.py --materialize /tmp/shared-id-source
~~~

Include this directory in the Verilog header search path. Compile the four generated replacements, the original v0.66 sample extractor and CORDIC, and [id_d24_decode.v](id_d24_decode.v). The existing PSS matched filter, lag products, CFO tracker, oscillator, native sample RAM and FFT datapath serve either mode. The PSS/SSS ROM uses a 10-bit address to select its 512-word bank. ID mode selects the regenerated sign masks, lag phase offsets, PSS/SSS complex reference, 255-sample cold peak search and three FFT phase coefficients. Sync and FFT take one extra input named `id_mode`. Begin each new tuning with the tracker and in-flight symbol job reset. Latch the mode for the entire dwell. The ID IF, physical mode, sample rate and bandwidth must qualify before reporting either ID capability.

[The autonomous example](id_blind_receiver.v) shows the start, locked event, capture and result strobes. One frame's data input ranges from hardware sample start + 8 to start + 791 inclusive, with eight-sample gaps between 256-sample symbols. The CFO and period estimators also retain history from earlier confirmed frames in this dwell. The timestamp correction and held cross-frame CFO must use the same reset generation as the capture.

| Output | Physical carriers and convention |
| --- | --- |
| `code5_low15_value/mask[14:0]` | First-record offsets 11 through 25, physical k = −73 through −59, LSB first. Seven early marker sites fit common phase. All four disjoint held marker sites must agree before any confidence bit can pass. |
| `fullsamp_d24_value/mask[15:0]` | First-record offsets 11 through 26, physical k = −73 through −58. The sixteenth bit uses index 228 + 8 × 24 + 26 in the data-site list. FULLSAMP's signed soft evidence is negative for one. |
| `marker_ok`, `*_abstain`, `*_conditional` | Sample on the single-cycle `result_valid`. Zero mask means abstention. The associated value is zero. Each nonempty mask is conditional on the selected first-record D24 placement. |

The complex product is data × conj(SSS) × SSS reference / resource phase × descramble sign. Fixed-polarity D24 tests the real projection. Code5 projects on the separately estimated marker axis. Both qualify observed, nonzero sites when the absolute on-axis projection exceeds the absolute cross-axis projection. The masks encode directional evidence within 45° of either pole. A shared per-site shift preserves complex direction. Code5's FPGA observations use individual carrier references and a marker-only phase fit. CPU pooled-ID joint fitting, early/late agreement, following-symbol/displaced-time controls, parity, ephemerides and identity publication remain host operations. A complete mask on its own is a candidate field. No prior spacecraft number is used to select an ID.

For a new logical center the PSS detector signs, both phase residues, SSS/CFO search reference and shared FFT rotation must all match the RF tuning. The three per-symbol frequency-grid phases assume an integral logical center and use the corresponding start offsets 8, 272, 536. A fractional logical center would also require per-sample frequency-grid rotation. The measured configuration in this directory is k = −71.

## Tests

Icarus runs seven constructed controls, ten recorded signed-CI16 apertures, ten following-symbol controls, zero input and an unlocked frame. It compares the actual native CFO extractor, shared FFT and FPGA masks with the stored CPU reference. Timing and CFO are injected for this test only. The ten measured frames all give 0x7c68/0x7fff for Code5 and 0x7c68/0xffff for D24. The following-symbol placements give zero complete words. The explicit crafted bit-15-one control covers an outcome absent from these ten measured words.

The Verilator test performs blind acquisition, CFO tracking and decoding from the stream. A fixture made from the same ten measured apertures, spaced 80,000 samples apart, yielded nine complete words after the first cold start. A mid-capture hard reset interrupted one result and forced a second cold acquisition. Seven complete words remained. The independent noise control produced zero events. The XYZ-mode control produced zero ID records.

The optional full 50 ms run uses all 3,000,000 complex samples of the public 250 MS/s recording after projection to 60 MS/s. With one initial cold start it produced 22 confirmed timing observations, nine of ten independently CRC/parity-confirmed ID words, and thirteen partial-only observations at other times. No unmatched complete word was emitted. On the nine matched frames the maximum timing error was two samples, median absolute CFO error 3,087 Hz, and maximum 5,041 Hz. Five additional resets at native samples 603219, 1012398, 1500123, 1850203 and 2200123 produced respectively 6, 8, 4, 9 and 6 complete words across each whole 50 ms run. A reset can acquire a competing clock. The receiver can abstain throughout a short dwell.

~~~sh
cd scripts/processed_scan/id
python3 test_id.py
python3 test_blind.py --output /tmp/id-simulation
python3 generate_geometry.py --check
python3 fft_rotation.py --check
python3 sync_mode.py --check
python3 regenerate_public.py --stream /tmp/public-id-60.ci16
python3 test_blind.py --public-stream /tmp/public-id-60.ci16 --output /tmp/id-public-simulation
~~~

The committed 42,240-byte CI16 fixture contains ten 1,056-sample sections with provenance, CPU values, per-frame CFO, absolute start and digests in [the reference receipt](vectors/public-10-id.json). The generator verifies the original IQ and two full-band evidence ledgers, reconstructs the station projection, and runs the FULLSAMP07 field and marker formulas. The optional full continuous stream is 12 MB. Regeneration needs the station FULLSAMP07 Python source tree, public source IQ, NumPy, SciPy, the two report ledgers and the published SSS matrix. The default paths and overrides are in [regenerate_public.py](regenerate_public.py).

The decision engine alone routed on XC7Z010-1 in Vivado 2022.2 with 713 LUTs, 588 registers, 2 DSP48s, one RAMB36 and +1.286 ns setup slack at an 8.135 ns clock period. A shared block RAM holds reference and data bins, then innovations. The confidence comparison shares shift registers with complex normalization and preserves signed ties and full-scale input behavior. The seeded full chain took 16,086–16,092 fabric clocks after the last required sample. To reproduce the isolated route, run Vivado in a fresh writable directory using `vivado -mode batch -source /path/to/id/decision_ooc.tcl -tclargs /path/to/id`. Combined-system timing and actual RF reception require qualification of the integrated design.
