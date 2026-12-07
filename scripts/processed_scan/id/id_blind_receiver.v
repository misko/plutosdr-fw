// One receiver instance. Reset the receiver across each tuning/clock change.
module id_blind_receiver (
    input clk,rst,arm,valid,id_mode, input signed [15:0] iq_i, iq_q,
    input [63:0] sample_counter,
    output event_valid, output [63:0] event_start, output signed [31:0] event_cfo,
    output [31:0] event_info,
    output result_valid, marker_ok, output [14:0] cv,cm, output [15:0] fv,fm
);
    wire clear = rst || !arm;
    native_frame_sync detector(.clk(clk),.rst(rst),.arm(arm),.id_mode(id_mode),
        .valid(valid),.iq_i(iq_i),.iq_q(iq_q),.sample_counter(sample_counter),
        .event_valid(event_valid),.event_start(event_start),.event_cfo(event_cfo),.event_info(event_info));
    wire extracting, sample_valid, bin_valid;
    wire [9:0] sample_index;
    wire [1:0] bin_symbol;
    wire [7:0] bin_index;
    wire signed [15:0] sample_i,sample_q;
    wire signed [23:0] bin_i,bin_q;
    reg in_flight;
    wire accept = id_mode && arm && !rst && event_valid && event_info[31] && !in_flight && !extracting;
    always @(posedge clk) begin
        if(clear || result_valid) in_flight<=0;
        else if(accept) in_flight<=1;
    end
    xyz_extract_native extract(.clk(clk),.rst(rst),.arm(arm),.sample_valid(valid),.sample_counter(sample_counter),
        .iq_i(iq_i),.iq_q(iq_q),.accept(accept),.event_cfo(event_cfo),.event_start(event_start),
        .busy(extracting),.out_valid(sample_valid),.out_index(sample_index),.out_i(sample_i),.out_q(sample_q));
    xyz_fft_frontend fft_unit(.clk(clk),.rst(clear),.id_mode(id_mode),.sample_valid(sample_valid && in_flight),
        .sample_index(sample_index),.sample_i(sample_i),.sample_q(sample_q),.bin_valid(bin_valid),
        .bin_symbol(bin_symbol),.bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q));
    id_d24_decode decide(.clk(clk),.rst(clear),.frame_start(accept),.frame_ok(accept),
        .bin_valid(bin_valid),.bin_symbol(bin_symbol),.bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q),
        .result_valid(result_valid),.marker_ok(marker_ok),.code5_low15_value(cv),.code5_low15_mask(cm),
        .fullsamp_d24_value(fv),.fullsamp_d24_mask(fm));
endmodule
