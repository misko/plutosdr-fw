// Keep one candidate per 80,000-sample bucket. Confirm its repeat phase against
// peaks from the previous 12 buckets. No nominal or measured frame is emitted
// for a missed slot. Native ticks are retained across the low-word wrap.
module edge_clock_tracker(input clk,reset,finish,input score_valid,input [63:0] frame_start,
  input [13:0] sample_index,input [8:0] exact_score,control_score,
  output reg candidate, output reg [63:0] start, output reg [13:0] address,
  output reg [8:0] exact,ctrl,output reg [15:0] missed,output reg signed [15:0] slip,
  output reg [63:0] period_q16,output reg new_lock,output search_busy);
    reg initialized, have_best;
    // Scores are 12 native ticks apart and the longest bucket is 80,000.
    // Signed modular subtraction therefore needs only 18 counter bits.
    reg [17:0] boundary;
    reg [63:0] best_start;
    reg [13:0] best_index;
    reg [8:0] best_margin,best_exact,best_control;
    wire [8:0] margin=exact_score>control_score ? exact_score-control_score : 9'd0;
    wire acceptable=exact_score>=9'd42 && margin>=9'd36;
    reg [23:0] history[0:11];
    reg [11:0] present;
    reg [3:0] searching;
    reg [63:0] check_at, prev_at;
    reg [13:0] check_index;
    reg [8:0] check_exact,check_ctrl;
    reg check_present, prev_confirmed;
    reg [3:0] prev_age;
    // Advance the expected timestamp by one slot each probe, comparing small
    // deltas in the bounded visit (<2^23 ticks), independently of counter epoch.
    reg [23:0] expected_delta;
    wire signed [24:0] residual=$signed({1'b0,check_at[23:0]-history[searching]})
                                -$signed({1'b0,expected_delta});
    wire match_ok=present[searching] && residual>=-25'sd36 && residual<=25'sd36;
    // Last-confirmed clock is independent of the per-bucket peaks. It
    // disambiguates missed slots if two search buckets straddle frame phase.
    wire signed [23:0] from_prior=check_at[23:0]-prev_at[23:0];
    wire signed [24:0] predicted={1'b0,prev_age}*25'sd80000;
    wire signed [24:0] prior_error=from_prior-predicted;
    wire continuation=prev_confirmed && prev_age!=0 && prior_error>=-36 && prior_error<=36;
    reg signed [15:0] accepted_error;
    reg [3:0] accepted_slots;
    reg signed [17:0] ticks_per_slot;
    always @* case(accepted_slots)
            4'd1: ticks_per_slot=18'sd65536;
            4'd2: ticks_per_slot=18'sd32768;
            4'd3: ticks_per_slot=18'sd21845;
            4'd4: ticks_per_slot=18'sd16384;
            4'd5: ticks_per_slot=18'sd13107;
            4'd6: ticks_per_slot=18'sd10923;
            4'd7: ticks_per_slot=18'sd9362;
            4'd8: ticks_per_slot=18'sd8192;
            4'd9: ticks_per_slot=18'sd7282;
            4'd10: ticks_per_slot=18'sd6554;
            4'd11: ticks_per_slot=18'sd5958;
            4'd12: ticks_per_slot=18'sd5461;
            4'd13: ticks_per_slot=18'sd5041;
            4'd14: ticks_per_slot=18'sd4681;
            4'd15: ticks_per_slot=18'sd4369;
            default: ticks_per_slot=0;
    endcase
    // Admitted residual is within 36 native samples (7 signed bits).
    wire signed [24:0] period_delta=$signed(accepted_error[6:0])*ticks_per_slot;
    reg send_period;
    assign search_busy=searching<=12 || send_period || candidate;
    wire new_bucket=score_valid && (!initialized || $signed(frame_start[17:0]-boundary)>=0);
    integer i;
    always @(posedge clk) begin
        candidate<=0;
        send_period<=0;
        if(reset) begin
            initialized<=0; have_best<=0; present<=0; searching<=15;
            prev_confirmed<=0; prev_age<=0; send_period<=0;
        end else begin
            if(initialized && (new_bucket || finish)) begin
                check_at<=best_start; check_index<=best_index; check_exact<=best_exact; check_ctrl<=best_control;
                check_present<=have_best; searching<=0; expected_delta<=80000;
                boundary<=boundary+18'd80000;
                if(prev_confirmed && prev_age!=15) prev_age<=prev_age+1'b1;
            end
            if(finish) begin
                initialized<=0; have_best<=0;
            end else if(score_valid) begin
                if(new_bucket) begin
                    if(!initialized) begin
                        initialized<=1; boundary<=frame_start[17:0]+18'd80000;
                    end
                    have_best<=acceptable; best_margin<=margin;
                    best_start<=frame_start; best_index<=sample_index;
                    best_exact<=exact_score; best_control<=control_score;
                end else if(acceptable && (!have_best || margin>best_margin)) begin
                    have_best<=1; best_margin<=margin; best_start<=frame_start; best_index<=sample_index;
                    best_exact<=exact_score; best_control<=control_score;
                end
            end
            if(searching<12) begin
                if(check_present && match_ok) begin
                    start<=check_at; address<=check_index; exact<=check_exact; ctrl<=check_ctrl;
                    accepted_slots<=continuation ? prev_age : searching+1'b1;
                    accepted_error<=continuation ? prior_error[15:0] : residual[15:0];
                    new_lock<=!continuation; prev_confirmed<=1; prev_age<=0; prev_at<=check_at;
                    send_period<=1; searching<=12;
                end else begin
                    searching<=searching+1'b1; expected_delta<=expected_delta+80000;
                end
            end else if(searching==12) begin
                for(i=11;i>0;i=i-1) history[i]<=history[i-1];
                history[0]<=check_at[23:0]; present<={present[10:0],check_present}; searching<=15;
            end
            if(send_period) begin
                candidate<=1; slip<=accepted_error; missed<=accepted_slots-1'b1;
                period_q16<=64'd5242880000+{{39{period_delta[24]}},period_delta};
            end
        end
    end
endmodule
