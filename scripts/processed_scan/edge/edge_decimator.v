// Third-order 12:1 CIC. Integrators wrap modulo 2^24, safely above 12^3 * 2048.
// Each valid out_count is the nearest native tick to the linear-phase center.
module edge_decimator(
    input clk, reset, input sample_valid, input signed [11:0] adc_i, adc_q,
    input [63:0] sample_count, output reg out_valid,
    output reg signed [23:0] out_i, out_q, output reg [63:0] out_count
);
    (* use_dsp = "yes" *) reg signed [23:0] i1,i2,i3,q1,q2,q3;
    reg signed [23:0] di1,di2,di3,dq1,dq2,dq3;
    (* use_dsp = "yes" *) reg signed [23:0] ci1,ci2,cq1,cq2;
    reg [3:0] phase;
    reg [2:0] pipe;
    reg [1:0] warm;
    always @(posedge clk) begin
        out_valid <= 0;
        pipe <= {pipe[1:0],1'b0};
        if(reset) begin
            phase<=0; pipe<=0; warm<=0; i1<=0; i2<=0; i3<=0; q1<=0; q2<=0; q3<=0;
            di1<=0; di2<=0; di3<=0; dq1<=0; dq2<=0; dq3<=0;
        end else begin
            if(sample_valid) begin
                i1<=i1+$signed(adc_i); i2<=i2+i1; i3<=i3+i2;
                q1<=q1+$signed(adc_q); q2<=q2+q1; q3<=q3+q2;
                if(phase==11) begin
                    phase<=0; pipe[0]<=1;
                    di1<=i3; ci1<=i3-di1; dq1<=q3; cq1<=q3-dq1;
                    out_count<=sample_count-64'd20;
                    if(warm!=3) warm<=warm+1'b1;
                end else phase<=phase+1'b1;
            end
            if(pipe[0]) begin
                ci2<=ci1-di2; di2<=ci1; cq2<=cq1-dq2; dq2<=cq1;
            end
            if(pipe[1]) begin
                out_i<=ci2-di3; di3<=ci2; out_q<=cq2-dq3; dq3<=cq2;
                out_valid<=warm==3;
            end
        end
    end
endmodule
