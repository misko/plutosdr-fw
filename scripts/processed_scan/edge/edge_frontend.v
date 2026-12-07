// Raw native-clock input to the signed, dimensionless exact/control scores.
module edge_frontend(input clk, reset, upper, sample_valid,
    input signed [11:0] adc_i, adc_q, input [63:0] sample_count,
    output score_valid, output [63:0] frame_start, output [8:0] exact_score, control_score,
    output dec_valid, output [63:0] dec_count, output signed [23:0] dec_i,dec_q);
    edge_decimator cic(.clk(clk),.reset(reset),.sample_valid(sample_valid),
        .adc_i(adc_i),.adc_q(adc_q),.sample_count(sample_count),.out_valid(dec_valid),
        .out_i(dec_i),.out_q(dec_q),.out_count(dec_count));
    wire [1:0] quadrant={dec_q[23],dec_q[23]^dec_i[23]};
    edge_fingerprint detector(.clk(clk),.reset(reset),.upper(upper),.sample_valid(dec_valid),
        .quadrant(quadrant),.sample_count(dec_count),.score_valid(score_valid),
        .frame_start(frame_start),.exact_score(exact_score),.control_score(control_score));
endmodule
