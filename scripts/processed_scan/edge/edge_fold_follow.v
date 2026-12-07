// Select a *recorded*, complete instance of each coarse epoch from the fine
// engine's IQ ring. All ticks are relative to a single cold-start visit.
// Retrying +/- one and two 5 MS/s samples resolves coarse grid quantization.
module edge_fold_follow(input clk,reset,disable_search,input dec_valid,
    input [63:0] dec_count,input [13:0] latest_index,
    input proposal,input [16:0] phase,input [63:0] origin,
    input [8:0] exact_score,control_score,input available,
    output request,output reg [63:0] stamp,output reg [13:0] address,
    output reg [8:0] exact,ctrl);
    localparam IDLE=0, REDUCE=1, DIVIDE=2, ALIGN=3, SEND=4;
    reg [2:0] state;
    reg prev_proposal,pending,have_secondary;
    reg [16:0] primary,secondary;
    reg [8:0] primary_exact,secondary_exact,mean_score;
    reg [3:0] trial;
    reg [63:0] last_count,snapshot;
    reg [13:0] last_index,anchor_index;
    reg [23:0] age;
    reg [15:0] dividend;
    reg [1:0] remainder;
    reg [4:0] bits;
    // Correct rounding to the nearest 12-native-tick ADC grid. The division
    // by three is serial; the factor of four is a wiring shift.
    wire [2:0] next_remainder={remainder,dividend[15]};
    wire [17:0] native_delta=({2'b0,dividend}<<3)+({2'b0,dividend}<<2);
    wire [16:0] selected_phase=trial[0] ? secondary : primary;
    reg signed [6:0] adjustment;
    always @* case(trial[3:1])
        1: adjustment=-12;
        2: adjustment=12;
        3: adjustment=-24;
        4: adjustment=24;
        default: adjustment=0;
    endcase
    wire [23:0] delta_from_origin=last_count[23:0]-origin[23:0];
    // Visits are bounded to 100 ms (six million ticks), comfortably below 2^23.
    wire [23:0] adjusted_phase={7'b0,selected_phase}+{{17{adjustment[6]}},adjustment};
    wire [23:0] initial_age=delta_from_origin-adjusted_phase-24'd42240;
    assign request=state==SEND && available && !disable_search;
    always @(posedge clk) begin
        prev_proposal<=proposal;
        if(reset) begin state<=IDLE; prev_proposal<=0; pending<=0; trial<=0; end
        else begin
            if(dec_valid) begin last_count<=dec_count; last_index<=latest_index+1'b1; end
            if(disable_search) begin pending<=0; state<=IDLE; end
            else if(proposal) begin
                if(!prev_proposal) begin have_secondary<=0; primary<=phase; primary_exact<=exact_score; mean_score<=control_score; end
                else begin have_secondary<=1; secondary<=phase; secondary_exact<=exact_score; end
                state<=IDLE; trial<=0; pending<=1;
            end else case(state)
                IDLE: if(pending && available) begin
                    snapshot<=last_count; anchor_index<=last_index; age<=initial_age;
                    exact<=trial[0] ? secondary_exact : primary_exact; ctrl<=mean_score;
                    if(!initial_age[23]) state<=REDUCE;
                end
                REDUCE: if(age>=80000) age<=age-80000;
                    else begin dividend<=(age+24'd42246)>>2; remainder<=0; bits<=16; state<=DIVIDE; end
                DIVIDE: begin
                    dividend<={dividend[14:0],next_remainder>=3};
                    remainder<=next_remainder>=3 ? next_remainder-3 : next_remainder;
                    bits<=bits-1'b1; if(bits==1) state<=ALIGN;
                end
                ALIGN: begin
                    address<=anchor_index-dividend[13:0]; stamp<=snapshot-native_delta; state<=SEND;
                end
                SEND: if(available) begin
                    state<=IDLE; if(trial>=8 && (!have_secondary || trial[0])) pending<=0;
                    else trial<=trial+(have_secondary ? 4'd1 : 4'd2);
                end else state<=IDLE; // a legacy request won; select a fresh IQ epoch
                default: state<=IDLE;
            endcase
        end
    end
endmodule
