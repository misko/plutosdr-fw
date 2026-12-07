// Refine the mixer-relative pilot frequency by despreading a single candidate
// and unwrapping five phase differences. No frequency-bin bank or host seed.
module edge_cfo(input clk,reset,upper,dec_valid,input_ended, input signed [23:0] dec_i,dec_q,
  input request, input [13:0] first_index, output [13:0] latest_index,
  output busy, output reg done, output reg signed [31:0] cfo_hz);
    localparam IDLE=0, WAIT_DATA=1, FETCH=2, OPERANDS=3, MULT=4, STORE=5,
        SET_LAG=6, READ_PAIR=7, PAIR_OPERANDS=8, PAIR_MULT=9, ACCUM=10,
        SCALE=11, ANGLE_START=12, ANGLE_WAIT=13, UPDATE=14, HZ=15, FINISH=16;
    reg [4:0] state;
    reg [13:0] next_index,base_index;
    assign latest_index=next_index-1'b1;
    assign busy=state!=IDLE;
    (* ram_style="block" *) reg [23:0] raw[0:16383];
    reg [23:0] raw_q;
    reg [10:0] index;
    wire [13:0] raw_address=base_index+{2'd0,index,1'b0};
    always @(posedge clk) begin
        if(dec_valid) raw[next_index]<={dec_i[22:11],dec_q[22:11]};
        raw_q<=raw[raw_address];
    end
    (* rom_style="block" *) reg [31:0] fine_coeff[0:1759];
    initial begin
        `include "edge_fine_coeff.vh"
    end
    reg [31:0] coeff;
    always @(posedge clk) coeff<=fine_coeff[index];
    wire [15:0] selected=upper ? coeff[31:16] : coeff[15:0];
    reg signed [15:0] ai,aq,bi,bq;
    reg signed [31:0] ii,qq,qi,iq;
    always @(posedge clk) begin
        ii<=ai*bi; qq<=aq*bq; qi<=aq*bi; iq<=ai*bq;
    end
    wire signed [32:0] dp_i=$signed(ii)+$signed(qq), dp_q=$signed(qi)-$signed(iq);
    (* ram_style="block" *) reg [31:0] symbols[0:1759];
    reg [31:0] now_q,back_q;
    reg [2:0] stage;
    reg energy_pass, coherent;
    reg [44:0] energy;
    reg [3:0] loglag;
    reg [8:0] lag_half;
    // One port is read/write, the other read-only.
    always @(posedge clk) begin
        if(state==STORE) symbols[index]<={dp_i[19:4],dp_q[19:4]};
        else now_q<=symbols[index];
        back_q<=symbols[index-lag_half];
    end
    reg signed [44:0] acc_i,acc_q;
    // Check both correlation axes in succession with one shared magnitude comparison.
    reg [1:0] checking;
    reg strong_axis;
    reg signed [44:0] corr_axis;
    wire [44:0] magnitude = corr_axis[44] ? -corr_axis : corr_axis;
    wire correlation_pass = energy!=0 && magnitude>=(energy>>3);
    reg signed [24:0] frequency;
    reg signed [15:0] correction;
    wire signed [15:0] expected=(frequency <<< loglag) >>> 8;
    wire cordic_done;
    wire signed [15:0] angle;
    edge_phase phase(.clk(clk),.rst(reset),.start(state==ANGLE_START),
        .re(acc_i[17:0]),.im(acc_q[17:0]),.done(cordic_done),.angle(angle));
    reg signed [47:0] hz_product;
    wire [13:0] available=latest_index-base_index;
    always @(posedge clk) begin
        done<=0;
        if(reset) begin state<=IDLE; next_index<=0; end
        else begin
            if(dec_valid) next_index<=next_index+1'b1;
            case(state)
            IDLE: if(request) begin
                base_index<=first_index; state<=WAIT_DATA;
            end
            WAIT_DATA: if(available>=3518) begin
                index<=0; stage<=0; frequency<=0; energy_pass<=1; coherent<=1; state<=FETCH;
            end else if(input_ended) state<=IDLE; // Its complete IQ support never arrived.
            FETCH: state<=OPERANDS;
            OPERANDS: begin
                ai<=$signed(raw_q[23:12]); aq<=$signed(raw_q[11:0]);
                bi<=$signed(selected[7:0]); bq<=$signed(selected[15:8]); state<=MULT;
            end
            MULT: state<=STORE;
            STORE: if(index==1759) state<=SET_LAG;
                   else begin index<=index+1'b1; state<=FETCH; end
            SET_LAG: begin
                // Native 5 MS/s lags 2, 8, 32, 128 and 512. Memory contains even samples.
                loglag<={stage,1'b1}; lag_half<=energy_pass ? 0 : 9'd1 << {stage,1'b0};
                checking<=3;
                index<=308; acc_i<=0; acc_q<=0; state<=READ_PAIR;
            end
            READ_PAIR: state<=PAIR_OPERANDS;
            PAIR_OPERANDS: begin
                {ai,aq}<=now_q; {bi,bq}<=back_q; state<=PAIR_MULT;
            end
            PAIR_MULT: state<=ACCUM;
            ACCUM: begin
                acc_i<=acc_i+dp_i; acc_q<=acc_q+dp_q;
                if(index==1759) state<=SCALE;
                else begin index<=index+1'b1; state<=READ_PAIR; end
            end
            SCALE: if(energy_pass) begin
                energy<=acc_i; energy_pass<=0; state<=SET_LAG;
            end else if(checking!=0) begin
                case(checking)
                    3: corr_axis<=acc_i;
                    2: begin corr_axis<=acc_q; strong_axis<=correlation_pass; end
                    1: if(stage>=2 && !strong_axis && !correlation_pass) coherent<=0;
                endcase
                checking<=checking-1'b1;
            end else if(acc_i[44:17]=={28{acc_i[17]}} && acc_q[44:17]=={28{acc_q[17]}})
                state<=ANGLE_START;
            else begin acc_i<=acc_i>>>1; acc_q<=acc_q>>>1; end
            ANGLE_START: state<=ANGLE_WAIT;
            ANGLE_WAIT: if(cordic_done) begin correction<=angle-expected; state<=UPDATE; end
            UPDATE: begin
                frequency<=frequency+($signed({correction,8'd0}) >>> loglag);
                if(stage==4) state<=HZ;
                else begin stage<=stage+1'b1; state<=SET_LAG; end
            end
            HZ: begin hz_product<=frequency*24'sd5000000; state<=FINISH; end
            FINISH: begin done<=coherent; cfo_hz<=hz_product>>>24; state<=IDLE; end
            default: state<=IDLE;
            endcase
        end
    end
endmodule
