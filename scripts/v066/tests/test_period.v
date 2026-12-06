// Drive the same observation and delayed SSS validation used by the native receiver.
module test_period;
  reg clk = 0, reset, observation, continuous, authenticated, timing_good;
  reg [2:0] slots;
  reg [6:0] corrected_phase;
  reg signed [6:0] raw_phase_change;
  wire signed [6:0] advance;
  sync_frame_period dut(.*);

  task tick;
    begin #2 clk = 1; #2 clk = 0; end
  endtask

  task observe(input integer gap, phase, step, input trust, input integer tolerance);
    begin
      slots = gap;
      continuous = gap != 0;
      timing_good = trust;
      corrected_phase = phase;
      // Once trained, hide the current coarse displacement. The forecast
      // must come from earlier SSS observations and the elapsed slot count.
      raw_phase_change = tolerance >= 0 ? 0 : step;
      repeat (3) tick;
      if (tolerance >= 0 && ($signed(advance) < step - tolerance ||
                             $signed(advance) > step + tolerance))
        $fatal(1, "gap %0d: predicted %0d; actual %0d", gap, $signed(advance), step);
      observation = 1; tick; observation = 0;
      repeat (3) tick;
      authenticated = 1; tick; authenticated = 0; tick;
    end
  endtask

  task track(input integer eighths_per_slot);
    integer n, elapsed, phase, previous, gap;
    begin
      reset = 1; observation = 0; authenticated = 0; tick; reset = 0;
      elapsed = 0; phase = 125;
      observe(0, phase, 0, 1, -1);
      for (n = 0; n < 52; n = n+1) begin
        case (n%8)
          0,3,4,7: gap = 3;
          1,5: gap = 1;
          2: gap = 2;
          default: gap = 4;
        endcase
        previous = phase;
        elapsed = elapsed + gap;
        phase = 125 + $rtoi($floor((eighths_per_slot*elapsed+4.0)/8.0));
        observe(gap, phase, phase-previous, 1, n>4 ? 1 : -1);
      end
      observe(4, phase+1, 0, 0, -1);
      if (dut.rate_valid || dut.anchor_valid) $fatal(1,"retained slope after ambiguous SSS");
      observe(0, 54, 0, 1, -1);
      observe(4, 80, 0, 1, -1);
      if (dut.rate_valid) $fatal(1,"used a 26-sample phase outlier");
      observe(0, 80, 0, 1, -1);
      if (dut.rate_valid) $fatal(1,"kept stale slope on reacquisition");
    end
  endtask

  initial begin
    track(7); track(-7); track(0); track(4); track(-12);
    $display("285 observations passed, including signed drift, 1–4 slots, wrap and reacquisition");
    $finish;
  end
endmodule
