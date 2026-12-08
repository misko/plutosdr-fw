// Stream FFT magnitudes in hardware read order and check the signed Q12 result.
`timescale 1ns/1ps
module test_subbin;
    reg clk=0, reset=0, start=0, valid=0, peak=0;
    reg [10:0] address;
    reg [15:0] magnitude;
    wire signed [12:0] correction;
    always #5 clk=~clk;
    edge_subbin dut(.clk(clk),.reset(reset),.start(start),.bin_valid(valid),
        .new_peak(peak),.address(address),.magnitude(magnitude),.correction_q12(correction));

    task automatic check(input integer winner, left, right, outer, expected);
        integer n, highest;
        begin
            @(negedge clk); start=1; valid=0; peak=0;
            @(negedge clk); start=0; highest=0;
            for(n=0;n<2048;n=n+1) begin
                valid=1; address=n; magnitude=1;
                if(n==winner-1) magnitude=left;
                if(n==winner) magnitude=100;
                if(n==winner+1) magnitude=right;
                if(n==winner+2) magnitude=outer;
                peak=n>=369 && n<=1679 && magnitude>highest;
                if(peak) highest=magnitude;
                @(negedge clk); valid=0; peak=0;
                @(negedge clk);
            end
            if($signed(correction)!=expected)
                $fatal(1,"bin %0d, neighbours %0d/%0d, rival %0d: Q12 %0d, expected %0d",
                    winner,left,right,outer,$signed(correction),expected);
        end
    endtask

    initial begin
        // The 7-series simulation model releases its global startup reset at 100 ns.
        #120;
        reset=1; @(negedge clk); reset=0;
        check(1024,20,60,1,682);
        check(1010,60,20,1,-682);
        check(1050,60,60,1,0);
        check(1050,20,60,80,0);
        check(1050,20,100,1,0);
        check(369,20,60,1,0);
        check(1679,60,20,1,0);
        check(1678,60,20,1,-682);
        $display("edge_subbin signed correction, rival/plateau and band boundary checks passed");
        $finish;
    end
endmodule
