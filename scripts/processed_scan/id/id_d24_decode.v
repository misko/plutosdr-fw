// Conditional per-frame ID bit observations from a CFO-corrected 256-point FFT.
// frame_start precedes bin_valid. Only read value/mask/flags on result_valid.
module id_d24_decode #(parameter integer CENTER_BIN = -71) (
    input wire clk, rst, frame_start, frame_ok,
    input wire bin_valid, input wire [1:0] bin_symbol, input wire [7:0] bin_index,
    input wire signed [23:0] bin_i, bin_q,
    output reg result_valid,
    output reg [14:0] code5_low15_value, code5_low15_mask,
    output reg [15:0] fullsamp_d24_value, fullsamp_d24_mask,
    output reg marker_ok,
    output wire code5_abstain, fullsamp_abstain,
    output wire code5_conditional, fullsamp_conditional
);
    `include "id_d24_geometry.vh"
    localparam [10:0] TRAIN = 11'b10101101101;
    localparam [10:0] MARK = 11'h600;  // first 11 known record bits, LSB first
    localparam IDLE=0, CAPTURE=1, RR=2, QQ=3, QR=4, RQ=5, ROTATE=6,
               NORM=7, STORE=8, AX=9, BY=10, AY=11, BX=12, DECIDE=13, FINISH=14, PWAIT=15, DWAIT=16, PROJECT=17, WEIGH=18, READ_REF=19, READ_DATA=20, ROTATE_INPUT=21, READ_INNOV=22, SET_D24=23;
    reg [4:0] state;
    reg [4:0] site;
    reg accepted;
    wire signed [10:0] k = CENTER_BIN + $signed(bin_index);
    wire [4:0] capture_site = k + 84;
    wire selected = k >= -84 && k <= -58;
    reg [26:0] have_ref, have_data;
    // One synchronous memory holds both FFT symbols. After reducing a site,
    // replace its SSS word with its 16-bit complex innovation for pass two.
    (* ram_style = "block" *) reg [47:0] site_ram[0:63];
    reg [47:0] word;
    reg signed [23:0] si, sq;
    reg signed [24:0] di, dq;
    wire signed [15:0] x = word[31:16], y = word[15:0];
    reg signed [19:0] anchor_x, anchor_y;
    reg training_complete, holdouts_ok;
    reg [14:0] code_value, code_mask;
    reg [15:0] d24_value, d24_mask;
    wire is_train = (site < 11) && TRAIN[site];
    wire expected_one = (site < 11) && MARK[site];
    wire [1:0] turns = QUARTER_TURNS[site*2 +: 2];

    // The same signed multiplier serves four differential products, then
    // four marker projections. Keep its output registered for DSP inference.
    reg signed [24:0] a;
    reg signed [23:0] b;
    always @* begin
        a = 0;
        b = 0;
        case (state)
            RR: begin a=di; b=si; end
            QQ: begin a=dq; b=sq; end
            QR: begin a=dq; b=si; end
            RQ: begin a=di; b=sq; end
            AX: begin a=x; b=anchor_x; end
            BY: begin a=y; b=anchor_y; end
            AY: begin a=y; b=anchor_x; end
            BX: begin a=x; b=anchor_y; end
        endcase
    end
    (* use_dsp = "yes" *) reg signed [47:0] product;
    reg signed [24:0] registered_a;
    reg signed [23:0] registered_b;
    always @(posedge clk) begin
        registered_a <= a;
        registered_b <= b;
        product <= registered_a * registered_b;
    end
    reg signed [48:0] partial, real_sum, rot_x, rot_y;
    wire signed [48:0] wide_product = {product[47],product};
    wire subtract = state == ROTATE || state == PROJECT;
    (* use_dsp = "yes" *) wire signed [48:0] combined =
        subtract ? partial - wide_product : partial + wide_product;
    // 16-bit innovations times 20-bit anchors need at most 37 signed bits.
    // MSB decisions overwrite less-significant comparisons. Two's-complement
    // magnitude keeps all bits through the least significant one, then inverts.
    // One serial comparator grades the fixed axis and the marker projections.
    reg projection_negative, cross_negative, past_x, past_y, strong_projection;
    reg [5:0] magnitude_index;
    reg compare_d24;
    wire magnitude_x = rot_x[0] ^ (projection_negative && past_x);
    wire magnitude_y = rot_y[0] ^ (cross_negative && past_y);
    // Shift the complex pair with a common exponent. Symmetric range avoids
    // signed-negation overflow, preserving signs even for edge inputs.
    wire fits = rot_x <= 32767 && rot_x >= -32767 &&
                rot_y <= 32767 && rot_y >= -32767;
    reg signed [15:0] nx, ny;
    wire valid_site = have_ref[site] && have_data[site] && (nx != 0 || ny != 0);
    wire anchors_ok = training_complete && (anchor_x != 0 || anchor_y != 0);
    wire all_markers_ok = anchors_ok && holdouts_ok;
    assign code5_abstain = code5_low15_mask == 0;
    assign fullsamp_abstain = fullsamp_d24_mask == 0;
    assign code5_conditional = !code5_abstain;
    assign fullsamp_conditional = !fullsamp_abstain;

    wire capturing = state == CAPTURE && bin_valid && selected &&
                     (bin_symbol == 1 || bin_symbol == 2);
    wire [5:0] write_addr = capturing ? {bin_symbol[1],capture_site} : {1'b0,site};
    wire [47:0] write_data = capturing ? {bin_i,bin_q} : {16'd0,nx,ny};
    always @(posedge clk) begin
        if (!rst && !frame_start && (capturing || state == STORE))
            site_ram[write_addr] <= write_data;
        word <= site_ram[{state == READ_DATA,site}];
    end
    // Apply the same quarter-turn to the 24-bit data before multiplication.
    // Widen by one bit before negation, including -2^23 at full scale.
    wire signed [24:0] raw_i = {word[47], word[47:24]};
    wire signed [24:0] raw_q = {word[23], word[23:0]};
    wire signed [24:0] select_i = turns[0] ? raw_q : raw_i;
    wire signed [24:0] select_q = turns[0] ? raw_i : raw_q;

    always @(posedge clk) begin
        result_valid <= 0;
        if (rst || frame_start) begin
            state <= rst ? IDLE : CAPTURE;
            accepted <= !rst && frame_ok;
            have_ref <= 0;
            have_data <= 0;
            training_complete <= !rst && frame_ok;
            holdouts_ok <= !rst && frame_ok;
            anchor_x <= 0;
            anchor_y <= 0;
            code_mask <= 0;
            code_value <= 0;
            d24_mask <= 0;
            d24_value <= 0;
            marker_ok <= 0;
            code5_low15_mask <= 0;
            code5_low15_value <= 0;
            fullsamp_d24_mask <= 0;
            fullsamp_d24_value <= 0;
            site <= 0;
        end else case (state)
            CAPTURE: if (bin_valid) begin
                if (selected && bin_symbol == 1) begin
                    have_ref[capture_site] <= 1;
                end
                if (selected && bin_symbol == 2) begin
                    have_data[capture_site] <= 1;
                end
                if (bin_symbol == 2 && bin_index == 255)
                    state <= accepted ? READ_REF : FINISH;
            end
            READ_REF: state <= READ_DATA;
            READ_DATA: begin {si,sq} <= word; state <= ROTATE_INPUT; end
            ROTATE_INPUT: begin
                di <= (turns[1] ^ turns[0]) ? -select_i : select_i;
                dq <= turns[1] ? -select_q : select_q;
                if (have_ref[site] && have_data[site]) state <= RR;
                else begin nx <= 0; ny <= 0; state <= STORE; end
            end
            RR: state <= QQ;
            QQ: state <= QR;
            QR: begin partial <= wide_product; state <= RQ; end
            RQ: begin real_sum <= combined; state <= PWAIT; end
            PWAIT: begin partial <= wide_product; state <= ROTATE; end
            ROTATE: begin
                rot_x <= real_sum;
                rot_y <= combined;
                state <= NORM;
            end
            NORM: if (fits) begin
                      nx <= rot_x[15:0];
                      ny <= rot_y[15:0];
                      state <= (site >= 11) ? SET_D24 : STORE;
                  end
                  else begin rot_x <= rot_x >>> 1; rot_y <= rot_y >>> 1; end
            SET_D24: begin
                projection_negative <= nx[15];
                cross_negative <= ny[15];
                compare_d24 <= 1;
                magnitude_index <= 15;
                past_x <= 0;
                past_y <= 0;
                strong_projection <= 0;
                state <= WEIGH;
            end
            STORE: begin
                if (valid_site && is_train) begin
                    anchor_x <= expected_one ? anchor_x - nx : anchor_x + nx;
                    anchor_y <= expected_one ? anchor_y - ny : anchor_y + ny;
                end
                if (is_train && !valid_site) training_complete <= 0;
                if (site >= 11) begin
                    d24_mask <= {valid_site && strong_projection, d24_mask[15:1]};
                    d24_value <= {valid_site && strong_projection && nx > 0, d24_value[15:1]};
                end
                if (site == 26) begin site<=0; state<=READ_INNOV; end
                else begin site<=site+1'b1; state<=READ_REF; end
            end
            READ_INNOV: state <= AX;
            AX: state <= BY;
            BY: state <= AY;
            AY: begin partial <= wide_product; state <= BX; end
            BX: begin real_sum <= combined; state <= DWAIT; end
            DWAIT: begin partial <= wide_product; state <= PROJECT; end
            PROJECT: begin
                rot_x <= real_sum;
                rot_y <= combined;
                projection_negative <= real_sum[36];
                cross_negative <= combined[36];
                compare_d24 <= 0;
                magnitude_index <= 36;
                past_x <= 0;
                past_y <= 0;
                strong_projection <= 0;
                state <= WEIGH;
            end
            WEIGH: begin
                if(magnitude_x != magnitude_y)
                    strong_projection <= magnitude_x;
                past_x <= past_x || rot_x[0];
                past_y <= past_y || rot_y[0];
                rot_x <= rot_x >>> 1;
                rot_y <= rot_y >>> 1;
                magnitude_index <= magnitude_index - 1'b1;
                if(magnitude_index==0) state <= compare_d24 ? STORE : DECIDE;
            end
            DECIDE: begin
                if (site < 11 && !is_train &&
                    !(strong_projection && (projection_negative == expected_one)))
                    holdouts_ok <= 0;
                if (site >= 11 && site <= 25) begin
                    code_mask <= {anchors_ok && strong_projection, code_mask[14:1]};
                    code_value <= {anchors_ok && strong_projection && projection_negative, code_value[14:1]};
                end
                if (site == 26) state <= FINISH;
                else begin site<=site+1'b1; state<=READ_INNOV; end
            end
            FINISH: begin
                result_valid <= 1;
                marker_ok <= all_markers_ok;
                code5_low15_value <= all_markers_ok ? code_value : 0;
                code5_low15_mask <= all_markers_ok ? code_mask : 0;
                fullsamp_d24_value <= d24_value;
                fullsamp_d24_mask <= d24_mask;
                state <= IDLE;
            end
            default: state <= IDLE;
        endcase
    end
endmodule
