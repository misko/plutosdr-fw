`timescale 1ns/1ps
module tb_id_raw;
    reg clk=0, rst=1, frame_start=0, frame_ok=1, sample_valid=0;
    reg [63:0] counter=0;
    reg signed [31:0] cfo=0;
    reg signed [15:0] i_sample=0, q_sample=0;
    wire extract_valid, bin_valid, result_valid, marker_ok;
    wire [9:0] sample_index;
    wire [1:0] bin_symbol;
    wire [7:0] bin_index;
    wire signed [15:0] cfo_i,cfo_q;
    wire signed [23:0] bin_i,bin_q;
    wire [14:0] cv,cm;
    wire [15:0] fv,fm;
    wire ca,fa,cc,fc;
    always #4 clk=~clk;
    xyz_extract_native extract(
        .clk(clk),.rst(rst),.arm(1'b1),.sample_valid(sample_valid),
        .sample_counter(counter),.iq_i(i_sample),.iq_q(q_sample),
        .accept(frame_start),.event_start(64'd0),.event_cfo(cfo),
        .out_valid(extract_valid),.out_index(sample_index),.out_i(cfo_i),.out_q(cfo_q));
    xyz_fft_frontend fft_unit(
        .clk(clk),.rst(rst),.id_mode(1'b1),.sample_valid(extract_valid),.sample_index(sample_index),
        .sample_i(cfo_i),.sample_q(cfo_q),.bin_valid(bin_valid),
        .bin_symbol(bin_symbol),.bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q));
    id_d24_decode id_unit(
        .clk(clk),.rst(rst),.frame_start(frame_start),.frame_ok(frame_ok),
        .bin_valid(bin_valid),.bin_symbol(bin_symbol),.bin_index(bin_index),
        .bin_i(bin_i),.bin_q(bin_q),.result_valid(result_valid),.marker_ok(marker_ok),
        .code5_low15_value(cv),.code5_low15_mask(cm),.fullsamp_d24_value(fv),
        .fullsamp_d24_mask(fm),.code5_abstain(ca),.fullsamp_abstain(fa),
        .code5_conditional(cc),.fullsamp_conditional(fc));

    reg [31:0] iq[0:791];
    reg [1023:0] source;
    integer n,cycles;
    initial begin
        if (!$value$plusargs("iq=%s",source) || !$value$plusargs("cfo=%d",cfo) ||
            !$value$plusargs("ok=%d",frame_ok)) $fatal(1, "missing arguments");
        $readmemh(source,iq);
        repeat(4) @(negedge clk);
        rst=0;
        for(n=0;n<792;n=n+1) begin
            @(negedge clk);
            counter=n;
            sample_valid=1;
            frame_start=n==640;
            {i_sample,q_sample}=iq[n];
            @(negedge clk);
            sample_valid=0;
            frame_start=0;
        end
        for(cycles=0;cycles<25000;cycles=cycles+1) begin
            @(negedge clk);
            if(result_valid) begin
                $display("ID %04x %04x %04x %04x %b %b %b %b %b %d",
                         cv,cm,fv,fm,marker_ok,ca,fa,cc,fc,cycles);
                $finish;
            end
        end
        $fatal(1,"ID result timeout");
    end
endmodule
