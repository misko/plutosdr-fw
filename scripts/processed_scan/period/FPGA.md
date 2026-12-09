# Rev.C FPGA period tracking and XYZ cyclic-prefix CFO

The Rev.C 1R1T build uses the native 60 MS/s sample counter for both readers. Each visit can preload three carrier hypotheses. On a cold native PSS observation, the FPGA projects each candidate's Q16 period to the observed slot. At most one hypothesis can pass the clock gate. A local SSS match and its independent CFO check must then qualify before the radio emits an assisted row. Native acquisition starts with an empty table and resumes through the existing missed-slot state machine when a lock fades.

## Registers and row provenance

| Register | Contents |
|---|---|
| `0x54` | Number of candidates, 0 to 3 |
| `0x58..0x6c` | Three pairs of native low-18 epoch and signed CFO in Hz, in slot order |
| `0x70` | Capability signature `0x50524431` |
| `0x74/0x78/0x7c` | Signed Q16 sample offset from 80,000 native samples per slot, one value per carrier. The scanner admits ±8 samples per slot. |
| `0x80` | Bit 0 enables period projection. Bit 1 enables past XYZ cyclic-prefix CFO at nominal IFs. Bits 8–10 mark previously measured cyclic-prefix oscillator seeds for the three slots. |

Program the table while disarmed and wait for write completion before arming. Mode and candidate count clear on disarm. Writes remain blocked until the native domain acknowledges the end of the acquisition. Epoch and CFO slots become eligible only when the caller explicitly programs the active count for the new visit.

The CP estimator pairs seven points of each 8-sample prefix with points 256 samples later. It accumulates 256 native OFDM symbols beginning at symbol 12, checks two disjoint groups, a displaced control and an incorrect-lag control, and then obtains an angle from the native-priority shared CORDIC. Its nominal XYZ fractional-bin correction is +52,563 Hz. Retuning outside those nominal center frequencies requires the associated correction to be recalibrated. To apply a local CP result, the next start must be one slot later within 48 samples, with independent native CFO within 40 kHz. The source counter prevents a result from being counted as evidence from a future or current frame.

| Extended row word | Meaning |
|---|---|
| 2 | Actual applied CFO in Hz |
| 25 | Existing local-symbol promotion tag and candidate slot |
| 26 | Independent local verifier CFO on an assisted row, or native pre-CP CFO on a native row adjusted by CP |
| 29 | Qualified local past CP estimate in signed Hz when word 30 bit 0 is set |
| 30 | Bit 0 indicates qualified local CP evidence. Bit 1 identifies a locally applied past CP result. Bit 2 identifies application of a CP seed staged by the ARM before this visit. |
| 31 | Source frame's low 32-bit native counter when word 30 bit 0 is set |

## Reproduce and verify

The local v0.72 input is the materialized Rev.C project from the released handover build. Apply the overlay in a new directory. The helper verifies the SHA-256 of each parent and result. The tests require Python with NumPy and Icarus Verilog.

~~~sh
base=/srv/bulk/leo/research/20261208-cross-reader-handover-rtl/fit/epoch-revc/project
src=scripts/processed_scan/period
python3 "$src/apply_hdl.py" --source "$base" --output "$PWD/period-overlay"
python3 "$src/verify_hdl.py" --source "$base" --overlay "$PWD/period-overlay"
~~~

The overlay contains the integrated receiver, exact serialized XYZ arithmetic and the equivalent TDD counter. Regenerate the recorder and TDD out-of-context netlists before implementing the full board. In the materialized Vivado project the TDD source also has generated copies below the block design. The recorded build stages show the exact generated paths and run commands. [Recorder build](/srv/bulk/leo/research/20261209-period-retune-ram/pl-guide/merged/build.py) · [TDD source and checked netlist staging](/srv/bulk/leo/research/20261209-period-retune-ram/pl-tdd/build.py) · [Full-board route commands](/srv/bulk/leo/research/20261209-period-retune-ram/pl-tdd/serial-guide-xyz/route.tcl)

The qualified Rev.C image uses 15,879 of 17,600 LUTs, all 4,400 slices, 60 block RAM tiles and 80 DSPs. All 33,907 nets routed. Setup, hold and pulse-width margins were +0.526, +0.012 and +0.264 ns respectively. Compared with v0.72, the critical CDC endpoints are identical. Four additional CDC warnings identify the four upper bits of the write-protected visit table, covered by 384 asynchronous arm, read and late-write test cases. The compressed bitstream is 1,124,588 bytes with SHA-256 `f79a2290416c819d91a1d140b3f5be388c4ab8ccd83e335c9b23221438d51961`. [Full-device timing, routing, CDC and DRC](/srv/bulk/leo/research/20261209-period-retune-ram/pl-tdd/serial-guide-xyz/qualified.json) · [Tuple crossing controls](/srv/bulk/leo/research/20261209-period-retune-ram/pl/serial/cdc-tests.log)

The RTL controls compare 4,124 wrapped period/gap cases against the released arithmetic. They exercise eight known CFOs from −205 to +222 kHz, plus tone, no-prefix noise and empty inputs. The exact routed HDL also reproduces all 283 archived lower/upper edge rows over 82 windows and 447.6 million IQ samples. [Control output](/srv/bulk/leo/research/20261209-period-retune-ram/pl/local-rtl-tests.log) · [Exact-source frozen edge replay](/srv/bulk/leo/research/20261209-period-retune-ram/pl-tdd/serial-guide-xyz/exact-edge-regress/models/dd862e12af50c7d48eb55650886bb38c0a4426a3331b9bc38b4ea160f9ed5287/summary.json)
