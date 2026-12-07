// Edge lag correlations arrive hundreds of clocks apart. Shift the CORDIC
// operands one place per clock to retain the original full-turn rounding while
// avoiding a pair of 25-bit barrel shifters.
module edge_phase(input clk, rst, start, input signed [17:0] re, im,
                  output reg done, output reg signed [15:0] angle);
    reg [1:0] state;
    localparam IDLE=0, LOAD=1, SHIFT=2, ROTATE=3;
    reg [3:0] iter, remaining;
    reg signed [24:0] x,y,shift_x,shift_y;
    reg signed [15:0] z;
    wire signed [24:0] real_input={{2{re[17]}},re,5'b0};
    wire signed [24:0] imag_input={{2{im[17]}},im,5'b0};
    reg [15:0] delta;
    always @* case(iter)
        0:delta=8192; 1:delta=4836; 2:delta=2555; 3:delta=1297;
        4:delta=651; 5:delta=326; 6:delta=163; 7:delta=81;
        8:delta=41; 9:delta=20; 10:delta=10; 11:delta=5;
        12:delta=3; 13:delta=1; 14:delta=1; default:delta=0;
    endcase
    always @(posedge clk) begin
        done<=0;
        if(rst) state<=IDLE;
        else case(state)
            IDLE: if(start) begin
                x<=re[17] ? -real_input : real_input;
                y<=re[17] ? -imag_input : imag_input;
                z<=re[17] ? 16'h8000 : 16'd0;
                iter<=0; state<=LOAD;
            end
            LOAD: begin
                shift_x<=x; shift_y<=y; remaining<=iter;
                state<=iter==0 ? ROTATE : SHIFT;
            end
            SHIFT: begin
                shift_x<=shift_x>>>1; shift_y<=shift_y>>>1;
                remaining<=remaining-1'b1;
                if(remaining==1) state<=ROTATE;
            end
            ROTATE: begin
                if(y[24]) begin x<=x-shift_y; y<=y+shift_x; z<=z-delta; end
                else begin x<=x+shift_y; y<=y-shift_x; z<=z+delta; end
                if(iter==14) begin
                    angle<=y[24] ? z-delta : z+delta; done<=1; state<=IDLE;
                end else begin iter<=iter+1'b1; state<=LOAD; end
            end
        endcase
    end
endmodule
