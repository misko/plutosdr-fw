// Search all selected pilot phases without a timing or frequency seed. A delayed
// complex product removes the unknown carrier rotation up to a constant phase.
// Six-slot groups accumulate in one RAM. While that RAM is being searched the
// sample clock and delay line continue, preserving the visit's phase origin.
module edge_fold_acquire(
    input clk, reset, enable, upper, dec_valid,
    input signed [23:0] dec_i, dec_q,
    input [63:0] dec_count,
    output reg proposal,
    output reg [16:0] phase,
    output reg [63:0] origin,
    output reg [8:0] exact_score, control_score
);
    localparam COLLECT=0, START=1, ISSUE=2, FLUSH=3, MAG=4,
               RANK=5, NORMALIZE=6, FIRST=7, SECOND=8, WAIT_FRAME=9;
    reg [3:0] state;

    // Retain alternate 5 MS/s samples. Three frame slots contain exactly
    // 10,000 points. The rounded frame starts are 0, 3333, 6667 and 10000.
    reg half_sample, have_origin;
    wire take = dec_valid && !half_sample;
    reg [11:0] position, store_addr;
    reg [1:0] third;
    wire last_position = (third == 1) ? position == 3333 : position == 3332;
    reg [3:0] group_slot;
    reg [2:0] groups;
    wire end_group = upper ? group_slot==8 : group_slot==5;
    reg overwrite;
    wire collecting = state == COLLECT || (state == WAIT_FRAME && position == 0);
    reg store_point, clear_point, final_point;

    reg [23:0] delay_line[0:43];
    wire signed [11:0] cic_i = dec_i[22:11];
    reg signed [11:0] fir_i[0:1];
    integer fir_index_i;
    always @(posedge clk) if (enable && dec_valid) begin
        fir_i[0] <= cic_i;
        for (fir_index_i=1;fir_index_i<2;fir_index_i=fir_index_i+1)
            fir_i[fir_index_i] <= fir_i[fir_index_i-1];
    end
    wire signed [13:0] prefilter_i = $signed(cic_i) + ($signed(fir_i[0]) <<< 1) + $signed(fir_i[1]);
    wire signed [11:0] sample_i = upper ? $signed(prefilter_i >>> 2) : cic_i;
    wire signed [11:0] cic_q = dec_q[22:11];
    reg signed [11:0] fir_q[0:1];
    integer fir_index_q;
    always @(posedge clk) if (enable && dec_valid) begin
        fir_q[0] <= cic_q;
        for (fir_index_q=1;fir_index_q<2;fir_index_q=fir_index_q+1)
            fir_q[fir_index_q] <= fir_q[fir_index_q-1];
    end
    wire signed [13:0] prefilter_q = $signed(cic_q) + ($signed(fir_q[0]) <<< 1) + $signed(fir_q[1]);
    wire signed [11:0] sample_q = upper ? $signed(prefilter_q >>> 2) : cic_q;
    integer k;
    always @(posedge clk) if (enable && take) begin
        delay_line[0] <= {sample_i,sample_q};
        for(k=1;k<44;k=k+1) delay_line[k] <= delay_line[k-1];
    end
    reg [5:0] warm;
    reg signed [11:0] ai, aq, bi, bq;
    reg [2:0] step;
    wire signed [11:0] lhs = (step==2 || step==3) ? aq : ai;
    wire signed [11:0] rhs = (step==2 || step==4) ? bq : bi;
    (* use_dsp="yes", keep="true" *) reg signed [23:0] product;
    always @(posedge clk) product <= lhs * rhs;
    (* use_dsp="no" *) reg signed [23:0] partial;
    (* use_dsp="no" *) reg signed [24:0] real_product, imag_product;

    // Three RAMB36 tiles on a 7-series part in 4096 x 9 mode.
    (* ram_style="block" *) reg [25:0] folded[0:3332];
    reg [25:0] ram_q, write_data;
    reg [11:0] correlation_addr;
    wire scanning = state!=COLLECT && state!=WAIT_FRAME;
    wire [11:0] read_addr = scanning ? correlation_addr : store_addr;
    always @(posedge clk) begin
        ram_q <= folded[read_addr];
        if (enable && !reset && step==7 && store_point)
            folded[store_addr] <= write_data;
    end
    function [12:0] sum_saturated;
        input signed [12:0] old_value;
        input signed [24:0] new_value;
        reg signed [16:0] sum;
        begin
            sum = $signed(old_value) + ($signed(new_value) >>> 9);
            if (sum > 4095) sum_saturated = 13'h0fff;
            else if (sum < -4096) sum_saturated = 13'h1000;
            else sum_saturated = sum[12:0];
        end
    endfunction

    (* rom_style="distributed" *) reg [13:0] kernel[0:255];
    initial begin
        `include "edge_fold_coeff.vh"
    end
    reg [6:0] tap;
    reg [11:0] bin, peak_bin, other_bin;
    reg [13:0] coeff;
    reg [11:0] coeff_bin;
    reg coeff_valid, addr_valid, data_valid, coeff_last, addr_last, data_last;
    reg [1:0] addr_rot, data_rot;
    wire [12:0] unwrapped_addr = {1'b0,coeff_bin} + {1'b0,coeff[11:0]};
    wire signed [12:0] cell_re = ram_q[25:13], cell_im = ram_q[12:0];
    reg signed [13:0] rotated_re,rotated_im;
    always @* case (data_rot)
        0: begin rotated_re=cell_re;  rotated_im=cell_im; end
        1: begin rotated_re=cell_im;  rotated_im=-$signed({cell_re[12],cell_re}); end
        2: begin rotated_re=-$signed({cell_re[12],cell_re}); rotated_im=-$signed({cell_im[12],cell_im}); end
        3: begin rotated_re=-$signed({cell_im[12],cell_im}); rotated_im=cell_re; end
    endcase
    reg signed [20:0] acc_re, acc_im;
    wire [20:0] abs_re = acc_re[20] ? -acc_re : acc_re;
    wire [20:0] abs_im = acc_im[20] ? -acc_im : acc_im;
    reg [20:0] magnitude, peak, other;
    reg [32:0] total;
    reg [20:0] background;
    wire [11:0] bin_distance = bin>=peak_bin ? bin-peak_bin : peak_bin-bin;
    wire separate = bin_distance>3 && bin_distance<3330;
    function [16:0] native_phase;
        input [11:0] index;
        begin native_phase = {1'b0,index,4'b0}+{2'b0,index,3'b0}; end
    endfunction

    always @(posedge clk) begin
        proposal <= 0;
        if (reset || !enable) begin
            state<=COLLECT; step<=0; half_sample<=0; have_origin<=0; warm<=0;
            position<=0; third<=0; group_slot<=0; groups<=0; overwrite<=1;
            coeff_valid<=0; addr_valid<=0; data_valid<=0;
            store_point<=0; final_point<=0;
        end else begin
            if (dec_valid) half_sample<=!half_sample;
            if (take) begin
                if (!have_origin) begin origin<=upper ? dec_count-64'd12 : dec_count; have_origin<=1; end
                if (warm<44) warm<=warm+1'b1;
                if (last_position) begin
                    position<=0; third<=(third==2) ? 0 : third+1'b1;
                end else position<=position+1'b1;
                if (collecting) begin
                    if (state==WAIT_FRAME) state<=COLLECT;
                    ai<=sample_i; aq<=sample_q;
                    bi<=warm==44 ? (upper ? $signed(delay_line[27][23:12]) : $signed(delay_line[43][23:12])) : 12'sd0;
                    bq<=warm==44 ? (upper ? $signed(delay_line[27][11:0]) : $signed(delay_line[43][11:0])) : 12'sd0;
                    store_addr<=position; store_point<=position!=3333;
                    clear_point<=overwrite;
                    final_point<=last_position && end_group;
                    if (last_position) begin
                        overwrite<=0;
                        group_slot<=end_group ? 0 : group_slot+1'b1;
                    end
                    step<=1;
                end
            end
            if (step!=0) begin
                step<=step+1'b1;
                case (step)
                    2,4: partial<=product;
                    3: real_product<=$signed(partial)+$signed(product);
                    5: imag_product<=$signed(partial)-$signed(product);
                    6: write_data<={
                        sum_saturated(clear_point ? 13'sd0 : $signed(ram_q[25:13]),real_product),
                        sum_saturated(clear_point ? 13'sd0 : $signed(ram_q[12:0]),imag_product)};
                    7: if (final_point) begin
                        state<=START; groups<=groups+1'b1;
                    end
                endcase
            end

            coeff_valid<=state==ISSUE;
            if (state==ISSUE) begin
                coeff<=kernel[{upper,tap}]; coeff_bin<=bin; coeff_last<=tap==127;
            end
            addr_valid<=coeff_valid;
            if (coeff_valid) begin
                correlation_addr<=unwrapped_addr>=3333 ? unwrapped_addr-13'd3333 : unwrapped_addr;
                addr_rot<=coeff[13:12]; addr_last<=coeff_last;
            end
            data_valid<=addr_valid;
            data_rot<=addr_rot; data_last<=addr_last;
            if (data_valid) begin
                acc_re<=acc_re+rotated_re; acc_im<=acc_im+rotated_im;
                if (data_last) state<=MAG;
            end
            case (state)
                START: begin
                    bin<=0; tap<=0; peak<=0; other<=0; peak_bin<=0; other_bin<=0;
                    total<=0; acc_re<=0; acc_im<=0; state<=ISSUE;
                end
                ISSUE: begin
                    tap<=tap+1'b1;
                    if (tap==127) state<=FLUSH;
                end
                MAG: begin
                    magnitude<=abs_re>=abs_im ? abs_re+(abs_im>>1) : abs_im+(abs_re>>1);
                    state<=RANK;
                end
                RANK: begin
                    if (magnitude>peak) begin
                        if(separate) begin other<=peak; other_bin<=peak_bin; end
                        peak<=magnitude; peak_bin<=bin;
                    end else if(separate && magnitude>other) begin
                        other<=magnitude; other_bin<=bin;
                    end
                    total<=total+magnitude; acc_re<=0; acc_im<=0;
                    if (bin==3332) state<=NORMALIZE;
                    else begin bin<=bin+1'b1; state<=ISSUE; end
                    background <= (total+magnitude)>>12;
                end
                NORMALIZE: begin
                    if (peak>511) begin peak<=peak>>1; other<=other>>1; background<=background>>1; end
                    else state<=FIRST;
                end
                FIRST: begin
                    proposal<=peak>background && peak!=0;
                    phase<=native_phase(peak_bin); exact_score<=peak[8:0]; control_score<=background[8:0];
                    state<=SECOND;
                end
                SECOND: begin
                    proposal<=other>background && other!=0;
                    phase<=native_phase(other_bin); exact_score<=other[8:0]; control_score<=background[8:0];
                    if(upper ? groups==7 : groups==4) begin groups<=0; overwrite<=1; end
                    state<=WAIT_FRAME;
                end
            endcase
        end
    end
endmodule
