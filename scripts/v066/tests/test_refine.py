"""Exercise the joint timing and carrier refiner with native-rate PSS and SSS."""
import cmath
import math
from pathlib import Path
import re
import subprocess
import sys
import tempfile

RATE = 60_000_000
# Each new gate first acquires the coarse estimate, then uses the previous preambles.
# Fields are start shift in samples, actual CFO, coarse CFO, signal present.
CASES = [
    (32, 89_000, 101_000, True),
    (-1, -245_000, -240_000, True),
    (-96, 321_000, 505_000, True),
    (96, -321_000, -505_000, True),
    (0, 0, 120_000, False),
    (0, 120_000, 120_000, True),
]


def signed_byte(value):
    return value - 256 if value >= 128 else value


def run(core):
    rtl = core / 'sync_refine_cfo.v'
    rom = rtl.read_text().split('module cfo_reference_rom(')[1].split('endmodule')[0]
    reference = [int(word, 16) for word in re.findall(r"16'h([0-9a-fA-F]{4})", rom)]
    assert len(reference) == 512
    frames = [
        (*case, cold)
        for case in CASES
        for cold in (True, False)
    ]
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        samples = []
        calls = []
        for index, (delta, hz, coarse, active, cold) in enumerate(frames):
            for t in range(900):
                value = 0j
                for start, page in [(12, 0), (276, 256)]:
                    start += 128 + delta
                    if active and start <= t < start + 240:
                        word = reference[page + t - start]
                        template = complex(signed_byte(word >> 8), signed_byte(word & 255))
                        value = 8 * template * cmath.exp(2j * math.pi * hz * t / RATE)
                lanes = ((round(value.real) & 4095) << 12) | (round(value.imag) & 4095)
                samples.append(f'{lanes:06x}')
            expected_hz = coarse if cold or not active else hz
            expected_shift = 0 if cold or not active else delta
            calls.append(f'    drive_frame({index}, {int(cold)}, {coarse}, {expected_hz}, {expected_shift});')
        (work / 'samples.hex').write_text('\n'.join(samples) + '\n')
        tb = """module tb;
  reg clk=0, reset=0, sample_valid=0, observation=0, locked=0;
  reg signed [11:0] iq_i=0, iq_q=0;
  reg signed [31:0] coarse_cfo=0;
  reg [31:0] counter=0, frame_start=0;
  wire signed [31:0] cfo;
  wire signed [8:0] time_adjust;
  // The period-tracking revision also consumes the gap since the last observation.
  wire [2:0] frame_slots = locked ? 3'd1 : 3'd0;
  reg [23:0] samples[0:LAST];
  sync_refine_cfo dut(.*);
  task tick;
    begin #1; clk=1; #1; clk=0; end
  endtask
  task drive_frame(input integer n, cold, estimate, expected, shift);
    integer t, diff;
    begin
      reset=cold; sample_valid=0; observation=0; tick; reset=0;
      frame_start=32'hffffff1f+n*80000; locked=!cold; coarse_cfo=estimate;
      for(t=0;t<900;t=t+1) begin
        if(t%5==1) begin sample_valid=0; observation=0; tick; end
        sample_valid=1; observation=t==488; counter=frame_start+t-128;
        {iq_i,iq_q}=samples[n*900+t];
        #1;
        if(observation) begin
          diff=$signed(cfo)-expected;
          if(time_adjust !== shift) $fatal(1,"frame %0d: time correction %0d, expected %0d",n,time_adjust,shift);
          if((^cfo)===1'bx || diff < -5000 || diff > 5000)
            $fatal(1,"frame %0d: got %0d Hz, expected %0d Hz",n,cfo,expected);
        end
        tick;
      end
      observation=0;
      for(t=900;t<80000;t=t+1) begin counter=frame_start+t-128; iq_i=0; iq_q=0; tick; end
    end
  endtask
  initial begin
    $readmemh("samples.hex",samples);
CALLS
    $display("Passed signed timing, both CFO signs, ambiguous coarse frequency, silence, valid gaps, counter wrap and rearm.");
    $finish;
  end
endmodule
"""
        testbench = tb.replace('LAST', str(len(samples) - 1)).replace('CALLS', '\n'.join(calls))
        (work / 'tb.v').write_text(testbench)
        subprocess.run(
            ['iverilog', '-g2012', '-s', 'tb', '-o', 'test.vvp', str(rtl.resolve()), 'tb.v'],
            cwd=work,
            check=True,
        )
        subprocess.run(['vvp', 'test.vvp'], cwd=work, check=True)


if __name__ == '__main__':
    run(Path(sys.argv[1]))
