module bit_pipeline(input clk, input rst, input start, input signed [31:0] cfo_hz,
 input sample_valid, input [9:0] sample_index, input signed [15:0] sample_i,sample_q,
 output done, output [63:0] x_bits,x_mask,y_bits,y_mask,z_bits,z_mask);
 wire bin_valid;
 wire [1:0] bin_symbol;
 wire [7:0] bin_index;
 wire signed [23:0] bin_i,bin_q;
 xyz_fft_frontend fft_i(.clk(clk),.rst(rst),.sample_valid(sample_valid),.sample_index(sample_index),
  .sample_i(sample_i),.sample_q(sample_q),.bin_valid(bin_valid),.bin_symbol(bin_symbol),
  .bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q));
 xyz_bit_decide bit_i(.clk(clk),.rst(rst),.start(start),.cfo_hz(cfo_hz),
  .bin_valid(bin_valid),.bin_symbol(bin_symbol),.bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q),
  .x_bits(x_bits),.x_mask(x_mask),.y_bits(y_bits),.y_mask(y_mask),.z_bits(z_bits),.z_mask(z_mask),.done(done));
endmodule
