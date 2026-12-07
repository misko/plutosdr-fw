`timescale 1ns/1ps
module test_period_synth;
    reg clk = 0, reset = 1, en = 0, cold = 1;
    reg [18:0] stamp = 0;
    reg [2:0] slots = 1;
    wire measured;
    wire [31:0] period_low;
    wire [1:0] missed;
    wire signed [9:0] slip;
    integer ticks, count;
    reg signed [63:0] expected;
    always #5 clk = !clk;
    native_interval dut(.clk(clk), .reset(reset), .event_valid(en), .new_lock(cold),
        .accept(en), .stamp(stamp), .slots(slots), .measured(measured),
        .period_low(period_low), .missed(missed), .slip(slip));

    task observe;
        input [2:0] n;
        input integer delta;
        begin
            @(negedge clk);
            stamp = stamp + n * 80000 + delta;
            slots = n;
            en = 1;
            @(negedge clk);
            en = 0;
            repeat (4) @(negedge clk);
        end
    endtask

    initial begin
        #200;
        @(negedge clk);
        reset = 0;
        observe(1, 0);
        cold = 0;
        for (count = 1; count <= 4; count = count + 1)
            for (ticks = -511; ticks <= 511; ticks = ticks + 1) begin
                observe(count, ticks);
                expected = 64'sd5242880000 + (ticks * 64'sd65536) / count;
                if (measured !== 1'b1 || missed !== count - 1 ||
                    $signed(slip) !== ticks || period_low !== expected[31:0])
                    $fatal(1, "slots=%d ticks=%d got=%h expected=%h",
                           count, ticks, period_low, expected[31:0]);
            end
        $display("Verified 4092 post-synthesis native intervals");
        $finish;
    end
endmodule
