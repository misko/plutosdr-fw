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
               NORM=7, STORE=8, AX=9, BY=10, AY=11, BX=12, DECIDE=13, FINISH=14, PWAIT=15, DWAIT=16, PROJECT=17, WEIGH=18;
    reg [4:0] state;
    reg [4:0] site;
    reg accepted;
    wire signed [10:0] k = CENTER_BIN + $signed(bin_index);
    wire [4:0] capture_site = k + 84;
    wire selected = k >= -84 && k <= -58;
    reg [26:0] have_ref, have_data;
    reg [47:0] reference[0:26], payload[0:26];
    reg [31:0] innovations[0:26];
    wire signed [23:0] si = reference[site][47:24], sq = reference[site][23:0];
    wire signed [23:0] di = payload[site][47:24], dq = payload[site][23:0];
    wire signed [15:0] x = innovations[site][31:16], y = innovations[site][15:0];
    reg signed [19:0] anchor_x, anchor_y;
    reg [3:0] anchors, held_correct;
    reg [14:0] code_value, code_mask;
    reg [15:0] d24_value, d24_mask;
    wire is_train = (site < 11) && TRAIN[site];
    wire expected_one = (site < 11) && MARK[site];
    wire [1:0] turns = QUARTER_TURNS[site*2 +: 2];

    // The same signed multiplier serves four differential products, then
    // four marker projections. Keep its output registered for DSP inference.
    reg signed [23:0] a, b;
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
    reg signed [23:0] registered_a, registered_b;
    always @(posedge clk) begin
        registered_a <= a;
        registered_b <= b;
        product <= registered_a * registered_b;
    end
    reg signed [48:0] partial, real_sum, rot_x, rot_y;
    wire signed [48:0] wide_product = {product[47],product};
    wire signed [48:0] imag_diff = partial - wide_product;
    // 16-bit innovations times 20-bit anchors need at most 37 signed bits.
    reg signed [36:0] projection_x, projection_y;
    reg [36:0] abs_re, abs_im;
    reg projection_negative;
    wire strong_projection = abs_re > abs_im;
    // Shift the complex pair with a common exponent. Symmetric range avoids
    // signed-negation overflow, preserving signs even for edge inputs.
    wire fits = rot_x <= 32767 && rot_x >= -32767 &&
                rot_y <= 32767 && rot_y >= -32767;
    wire signed [15:0] nx = rot_x[15:0], ny = rot_y[15:0];
    wire [15:0] abs_nx = nx[15] ? -nx : nx;
    wire [15:0] abs_ny = ny[15] ? -ny : ny;
    wire valid_site = have_ref[site] && have_data[site] && (nx != 0 || ny != 0);
    wire anchors_ok = anchors == 7 && (anchor_x != 0 || anchor_y != 0);
    wire all_markers_ok = anchors_ok && held_correct == 4;
    assign code5_abstain = code5_low15_mask == 0;
    assign fullsamp_abstain = fullsamp_d24_mask == 0;
    assign code5_conditional = !code5_abstain;
    assign fullsamp_conditional = !fullsamp_abstain;

    always @(posedge clk) begin
        result_valid <= 0;
        if (rst || frame_start) begin
            state <= rst ? IDLE : CAPTURE;
            accepted <= !rst && frame_ok;
            have_ref <= 0;
            have_data <= 0;
            anchors <= 0;
            held_correct <= 0;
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
                    reference[capture_site] <= {bin_i,bin_q};
                    have_ref[capture_site] <= 1;
                end
                if (selected && bin_symbol == 2) begin
                    payload[capture_site] <= {bin_i,bin_q};
                    have_data[capture_site] <= 1;
                end
                if (bin_symbol == 2 && bin_index == 255)
                    state <= accepted ? RR : FINISH;
            end
            RR: state <= QQ;
            QQ: state <= QR;
            QR: begin partial <= wide_product; state <= RQ; end
            RQ: begin real_sum <= partial + wide_product; state <= PWAIT; end
            PWAIT: begin partial <= wide_product; state <= ROTATE; end
            ROTATE: begin
                if (!have_ref[site] || !have_data[site]) begin
                    rot_x <= 0; rot_y <= 0;
                end else case (turns)
                    0: begin rot_x<=real_sum; rot_y<=imag_diff; end
                    1: begin rot_x<=-imag_diff; rot_y<=real_sum; end
                    2: begin rot_x<=-real_sum; rot_y<=-imag_diff; end
                    3: begin rot_x<=imag_diff; rot_y<=-real_sum; end
                endcase
                state <= NORM;
            end
            NORM: if (fits) state <= STORE;
                  else begin rot_x <= rot_x >>> 1; rot_y <= rot_y >>> 1; end
            STORE: begin
                innovations[site] <= {nx,ny};
                if (valid_site && is_train) begin
                    anchors <= anchors + 1'b1;
                    anchor_x <= expected_one ? anchor_x - nx : anchor_x + nx;
                    anchor_y <= expected_one ? anchor_y - ny : anchor_y + ny;
                end
                if (site >= 11 && valid_site && abs_nx > abs_ny) begin
                    d24_mask[site-11] <= 1;
                    d24_value[site-11] <= nx > 0;
                end
                if (site == 26) begin site<=0; state<=AX; end
                else begin site<=site+1'b1; state<=RR; end
            end
            AX: state <= BY;
            BY: state <= AY;
            AY: begin partial <= wide_product; state <= BX; end
            BX: begin real_sum <= partial + wide_product; state <= DWAIT; end
            DWAIT: begin partial <= wide_product; state <= PROJECT; end
            PROJECT: begin
                projection_x <= real_sum[36:0];
                projection_y <= imag_diff[36:0];
                state <= WEIGH;
            end
            WEIGH: begin
                abs_re <= projection_x[36] ? -projection_x : projection_x;
                abs_im <= projection_y[36] ? -projection_y : projection_y;
                projection_negative <= projection_x[36];
                state <= DECIDE;
            end
            DECIDE: begin
                if (anchors_ok && strong_projection) begin
                    if (site < 11 && !is_train && projection_negative == expected_one)
                        held_correct <= held_correct + 1'b1;
                    if (site >= 11 && site <= 25) begin
                        code_mask[site-11] <= 1;
                        code_value[site-11] <= projection_negative;
                    end
                end
                if (site == 26) state <= FINISH;
                else begin site<=site+1'b1; state<=AX; end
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
