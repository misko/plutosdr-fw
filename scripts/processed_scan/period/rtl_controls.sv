module interval_check;
    reg clk=0, reset=1, valid=0, new_lock=0;
    always #2 clk=~clk;
    reg [18:0] stamp=520000;
    reg [2:0] slots=0;
    wire released_ok, candidate_ok;
    wire [31:0] released_period, candidate_period;
    wire [1:0] released_gap, candidate_gap;
    wire signed [9:0] released_slip, candidate_slip;
    reference old(clk,reset,valid,new_lock,1'b1,stamp,slots,released_ok,released_period,released_gap,released_slip);
    native_interval dut(clk,reset,valid,new_lock,1'b1,stamp,slots,candidate_ok,candidate_period,candidate_gap,candidate_slip);
    integer delta,gap;
    task pulse; begin valid=1; @(negedge clk); valid=0; end endtask
    initial begin
        repeat(3) @(negedge clk);
        reset=0; new_lock=1; pulse; new_lock=0;
        for(gap=1;gap<=4;gap=gap+1) for(delta=-515;delta<=515;delta=delta+1) begin
            slots=gap; stamp=stamp+80000*gap+delta; pulse;
            repeat(40) @(negedge clk);
            if(released_ok!==candidate_ok || (candidate_ok &&
                {released_period,released_gap,released_slip}!=={candidate_period,candidate_gap,candidate_slip}))
                $fatal(1,"period mismatch gap=%d slip=%d",gap,delta);
        end
        $display("4124 wrapped period cases passed"); $finish;
    end
endmodule

module prefix_check;
    reg clk=0,reset=1,frame=0;
    always #2 clk=~clk;
    localparam [31:0] epoch=32'hffff0000;
    reg [31:0] tick=0;
    reg [1:0] samples[0:79999],iq=0;
    wire request,done,estimated;
    wire signed [17:0] re,im;
    wire signed [15:0] angle;
    wire signed [21:0] estimate;
    wire [31:0] stamp;
    integer coarse,truth,expect_mark,t;
    string path;
    sync_angle cordic(clk,reset,request,re,im,done,angle);
    xyz_past_cp dut(clk,reset,1'b1,frame,iq[0],iq[1],tick,epoch,coarse[21:0],
                    request,re,im,done,angle,estimated,estimate,stamp);
    initial begin
        if(!$value$plusargs("iq=%s",path) || !$value$plusargs("truth=%d",truth) ||
           !$value$plusargs("mark=%d",expect_mark)) $fatal(1,"missing stimulus");
        $readmemh(path,samples);
        coarse=truth+4000;
        repeat(3) @(negedge clk); reset=0;
        for(t=0;t<79900;t=t+1) begin
            tick=epoch+t; frame=t==765; iq=samples[t]; @(negedge clk);
            if(estimated) begin
                if(!expect_mark || stamp!==epoch || t<=70000 ||
                   $signed(estimate)-truth>7000 || truth-$signed(estimate)>7000)
                    $fatal(1,"CFO %d at %d, expected %d",estimate,t,truth);
                $display("source %h, available %d, CFO %d, truth %d",stamp,t,estimate,truth);
                $finish;
            end
        end
        if(expect_mark) $fatal(1,"missing cyclic prefix");
        $finish;
    end
endmodule
