
    // The 10-bit signed slip is divided by 1..4 in Q16 with C/Verilog's
    // truncate-toward-zero rule. For /3 split (slip+512) into radix-16
    // digits. A 6-input table maps each digit+carry to quotient/remainder.
    // 512 = 3*171-1, so the unsigned numerator needs a final +1 carry.
    // Constant drivers for each complete entry also survive Vivado synthesis.
    // Partial writes to an initialized distributed memory became undriven in 2022.2.
    wire [6:0] div3_digit[0:63];
    genvar digit;
    generate for (digit=0; digit<64; digit=digit+1) begin : div3_constants
        localparam [4:0] QUOTIENT = digit / 3;
        localparam [1:0] REMAINDER = digit % 3;
        assign div3_digit[digit] = {QUOTIENT, REMAINDER};
    end endgenerate
    wire [9:0] biased_slip={~slip[9],slip[8:0]};
    wire [6:0] high_digit=div3_digit[biased_slip[9:4]];
    wire [6:0] low_digit=div3_digit[{high_digit[1:0],biased_slip[3:0]}];
    wire [8:0] whole_thirds={high_digit[6:2],low_digit[5:2]};
    wire [15:0] third_floor=16'd14293+whole_thirds+(low_digit[1:0]==2);
    reg [15:0] third_fraction;
    always @* case(low_digit[1:0])
        0: third_fraction=slip[9] ? 16'h5556 : 16'h5555;
        1: third_fraction=slip[9] ? 16'haaab : 16'haaaa;
        default: third_fraction=0;
    endcase
    wire signed [9:0] integer_slip=missed==0 ? slip : missed==1 ? (slip>>>1) : (slip>>>2);
    wire [15:0] power_floor=16'd14464+{{6{integer_slip[9]}},integer_slip};
    wire [15:0] power_fraction=missed==0 ? 16'd0 :
                               missed==1 ? {slip[0],15'd0} : {slip[1:0],14'd0};
    always @(posedge clk) if(load)
        period_low<=missed==2 ? {third_floor,third_fraction} : {power_floor,power_fraction};
