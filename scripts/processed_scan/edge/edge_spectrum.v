// In-place radix-2 DIT spectrum of 2048 bit-reversed complex samples.
// Both ports and four real multipliers are shared with the original fine CFO.
// The largest in-band bin must exceed six times the full-spectrum mean.
module edge_spectrum(input clk,reset,start,
    output reg [10:0] addr_a,addr_b, output write_a,write_b,
    input [31:0] read_a,read_b, output [31:0] data,
    output signed [15:0] ai,aq,bi,bq,
    input signed [32:0] product_i, product_q,
    output reg finished,accepted,output reg signed [10:0] peak_bin,output signed [12:0] correction_q12);
    localparam IDLE=0, READ_PAIR=1, OPERANDS=2, MULTIPLY=3, STORE=4,
               READ_BIN=5, SCORE=6, DECIDE=7, STORE_DIFF=8;
    reg [3:0] state;
    reg [10:0] span,cursor,twiddle_step,bin;
    reg [9:0] twiddle;
    wire [10:0] next_cursor=((cursor|span)+11'd1)&~span;
    reg signed [15:0] keep_i,keep_q;
    reg scale,wide;
    // A single registered BRAM holds the half-circle twiddles used by DIT.
    (* rom_style="block" *) reg [23:0] rotations[0:127];
    initial begin
        `include "edge_rotations.vh"
    end
    reg [23:0] rotation;
    always @(posedge clk) rotation<=rotations[twiddle[9:3]];
    assign ai=$signed(read_b[31:16]);
    assign aq=$signed(read_b[15:0]);
    assign bi=$signed(rotation[23:12]);
    assign bq=$signed(rotation[11:0]);
    wire signed [17:0] tr=product_i>>>10, ti=product_q>>>10;
    wire subtract=state==STORE_DIFF;
    wire signed [17:0] re=subtract ? $signed(keep_i)-tr : $signed(keep_i)+tr;
    wire signed [17:0] im=subtract ? $signed(keep_q)-ti : $signed(keep_q)+ti;
    wire signed [15:0] wr=scale ? re>>>2 : re;
    wire signed [15:0] wi=scale ? im>>>2 : im;
    wire widened=(wr[15:13]!={3{wr[12]}} || wi[15:13]!={3{wi[12]}});
    assign data={wr,wi};
    assign write_a=state==STORE;
    assign write_b=subtract;
    always @* begin
        addr_a=state==READ_BIN || state==SCORE ? bin : cursor;
        addr_b=cursor|span;
    end
    wire [15:0] mag_i=read_a[31] ? -read_a[31:16] : read_a[31:16];
    wire [15:0] mag_q=read_a[15] ? -read_a[15:0] : read_a[15:0];
    wire [16:0] magnitude=mag_i>mag_q ? {1'b0,mag_i}+(mag_q>>1) : {1'b0,mag_q}+(mag_i>>1);
    reg [26:0] total;
    reg [15:0] bin_norm;
    reg [10:0] last_bin;
    wire [10:0] physical_bin={~last_bin[10],last_bin[9:0]};
    wire last_in_band=physical_bin<=655 || physical_bin>=1393;
    reg last_valid;
    reg [15:0] peak;
    reg deciding;
    edge_subbin refine(.clk(clk),.reset(reset),.start(start),
        .bin_valid(state==READ_BIN && last_valid),.address(last_bin),.magnitude(bin_norm),
        .new_peak(last_in_band && bin_norm>peak),.correction_q12(correction_q12));
    always @(posedge clk) begin
        finished<=0;
        if(reset) begin state<=IDLE; accepted<=0; end
        else case(state)
            IDLE: if(start) begin
                span<=1; cursor<=0; twiddle<=0; twiddle_step<=1024;
                scale<=1; wide<=0; state<=READ_PAIR;
            end
            READ_PAIR: state<=OPERANDS;
            OPERANDS: begin
                {keep_i,keep_q}<=read_a;
                state<=STORE;
            end
            MULTIPLY: state<=STORE;
            STORE: begin wide<=wide|widened; state<=STORE_DIFF; end
            STORE_DIFF: begin
                wide<=wide|widened; state<=READ_PAIR;
                cursor<=next_cursor; twiddle<=twiddle+twiddle_step[9:0];
                if(next_cursor==0) begin
                    scale<=wide|widened; wide<=0; span<=span<<1; twiddle_step<=twiddle_step>>1;
                    if(span==1024) begin bin<=0; total<=0; peak<=0; last_valid<=0; deciding<=0; state<=READ_BIN; end
                end
            end
            READ_BIN: begin
                if(last_valid) begin
                    total<=total+bin_norm;
                    if(last_in_band && bin_norm>peak) begin peak<=bin_norm; peak_bin<=physical_bin; end
                end
                state<=deciding ? DECIDE : SCORE;
            end
            SCORE: begin
                bin_norm<=magnitude; last_valid<=1; last_bin<=bin;
                bin<=bin+1'b1;
                deciding<=bin==2047; state<=READ_BIN;
            end
            DECIDE: begin
                accepted<=peak!=0 && {peak,10'b0}>=({1'b0,total}+{total,1'b0});
                finished<=1; state<=IDLE;
            end
            default: state<=IDLE;
        endcase
    end
endmodule

// Three-bin magnitude interpolation for the 2,048-bin edge FFT.
// Inputs follow increasing storage addresses. In-band k=-655..655 occupies
// addresses 369..1679 in this spectrum. Compute the fraction on the trailing
// out-of-band scan, before the existing FFT completion pulse.
module edge_subbin(
    input clk, reset, start, bin_valid, new_peak,
    input [10:0] address,
    input [15:0] magnitude,
    output reg signed [12:0] correction_q12
);
    reg [15:0] prev1, prev2, prev3, prev4;
    reg [15:0] left, center, right, competitor;
    reg [10:0] winner;
    wire [15:0] prev_outer = prev2 > prev3 ? prev2 : prev3;
    wire [10:0] after_peak = address - winner;
    wire [16:0] curvature = {center,1'b0} - left - right;
    wire [15:0] difference = right > left ? right - left : left - right;
    wire [18:0] competitor_x5 = {1'b0,competitor,2'b0} + competitor;
    wire shape_ok = center > left && center > right && competitor_x5 < {1'b0,center,2'b0};
    reg [17:0] denominator, remainder;
    wire [18:0] doubled = {remainder,1'b0};
    wire quotient_bit = doubled >= {1'b0,denominator};
    reg [11:0] quotient;
    wire [11:0] next_quotient = {quotient[10:0],quotient_bit};
    reg negative;
    reg [3:0] steps;

    always @(posedge clk) begin
        if(reset || start) begin
            correction_q12<=0; steps<=0; winner<=0;
            left<=0; right<=0; center<=0; competitor<=0;
            prev1<=0; prev2<=0; prev3<=0; prev4<=0;
        end else begin
            if(bin_valid) begin
                prev1<=magnitude; prev2<=prev1; prev3<=prev2; prev4<=prev3;
                if(new_peak) begin
                    winner<=address; center<=magnitude; left<=prev1; right<=0;
                    competitor<=prev_outer > prev4 ? prev_outer : prev4;
                end else if(after_peak==1) right<=magnitude;
                else if(after_peak>=2 && after_peak<=4 && magnitude>competitor)
                    competitor<=magnitude;

                if(address==1684 && winner>369 && winner<1679 && shape_ok) begin
                    negative<=left>right;
                    denominator<={curvature,1'b0};
                    remainder<=difference; quotient<=0; steps<=12;
                end
            end
            if(steps!=0) begin
                remainder<=quotient_bit ? doubled-denominator : doubled;
                quotient<=next_quotient; steps<=steps-1'b1;
                if(steps==1) correction_q12<=negative ? -$signed({1'b0,next_quotient})
                                                        : $signed({1'b0,next_quotient});
            end
        end
    end
endmodule
