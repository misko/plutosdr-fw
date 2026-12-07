// Shared BIT1/SCN1 receive engines. Each logical visit owns exactly one reader.
module processed_rx #(
    parameter HAS_ID=1, HAS_EDGE=1
) (
    input clk, rst, arm, gate, sample_valid, in_flight, finish_input, wraps,
    input [22:0] first_allowed, last_allowed, output drain_busy,
    input [2:0] mode, input signed [15:0] iq_i, iq_q,
    input [63:0] sample_counter, input [4:0] word_index,
    output candidate, accept, ready, output reg [31:0] word
);
    wire id = HAS_ID && mode == 2;
    wire edge_mode = HAS_EDGE && (mode == 3 || mode == 4);
    wire sync_arm = arm && !edge_mode;
    wire sync_event, extracting, out_valid, bin_valid, xyz_done, id_done;
    wire [63:0] sync_start;
    wire signed [31:0] sync_cfo;
    wire [31:0] info;
    wire [2:0] observed_slots;
    wire native_measured;
    wire [31:0] native_period_low;
    wire [1:0] native_missed;
    wire signed [9:0] native_slip;
    wire [9:0] out_index;
    wire signed [15:0] out_i, out_q;
    wire [1:0] bin_symbol;
    wire [7:0] bin_index;
    wire signed [23:0] bin_i, bin_q;
    wire [63:0] x, xm, y, ym, z, zm;
    wire [14:0] code, code_mask;
    wire [15:0] d24, d24_mask;
    wire marker;
    native_frame_sync detector(.clk(clk), .rst(rst), .arm(sync_arm), .valid(sample_valid),
        .id_mode(id), .iq_i(iq_i), .iq_q(iq_q), .sample_counter(sample_counter),
        .event_valid(sync_event), .event_start(sync_start), .event_cfo(sync_cfo), .event_info(info), .event_slots(observed_slots));
    native_interval intervals(.clk(clk), .reset(rst || !gate || edge_mode || mode==0),
        .event_valid(sync_event && info[31]), .new_lock(info[30]), .accept(accept && !edge_mode),
        .stamp(sync_start[18:0]), .slots(observed_slots), .measured(native_measured),
        .period_low(native_period_low), .missed(native_missed), .slip(native_slip));
    xyz_extract_native extract(.clk(clk), .rst(rst), .arm(sync_arm), .sample_valid(sample_valid),
        .sample_counter(sample_counter), .iq_i(iq_i), .iq_q(iq_q), .accept(accept && !edge_mode),
        .event_cfo(sync_cfo), .event_start(sync_start), .busy(extracting), .out_valid(out_valid),
        .out_index(out_index), .out_i(out_i), .out_q(out_q));
    xyz_fft_frontend fft(.clk(clk), .rst(rst || !gate || edge_mode), .id_mode(id),
        .sample_valid(out_valid && in_flight), .sample_index(out_index), .sample_i(out_i), .sample_q(out_q),
        .bin_valid(bin_valid), .bin_symbol(bin_symbol), .bin_index(bin_index), .bin_i(bin_i), .bin_q(bin_q));
    xyz_bit_decide decide(.clk(clk), .rst(rst || !gate || edge_mode || id), .start(accept && !id && !edge_mode),
        .cfo_hz(sync_cfo), .bin_valid(bin_valid), .bin_symbol(bin_symbol), .bin_index(bin_index),
        .bin_i(bin_i), .bin_q(bin_q), .done(xyz_done), .x_bits(x), .x_mask(xm), .y_bits(y),
        .y_mask(ym), .z_bits(z), .z_mask(zm));
    generate if (HAS_ID) begin : with_id
        id_d24_decode decode(.clk(clk), .rst(rst || !gate || !id), .frame_start(accept && id),
            .frame_ok(accept && id), .bin_valid(bin_valid), .bin_symbol(bin_symbol), .bin_index(bin_index),
            .bin_i(bin_i), .bin_q(bin_q), .result_valid(id_done), .code5_low15_value(code),
            .code5_low15_mask(code_mask), .fullsamp_d24_value(d24), .fullsamp_d24_mask(d24_mask),
            .marker_ok(marker));
    end else begin : no_id
        assign {id_done,code,code_mask,d24,d24_mask,marker} = 0;
    end endgenerate

    wire edge_event, edge_period_valid, edge_new_lock, edge_pending;
    wire [63:0] edge_start, edge_period, edge_phase;
    wire signed [31:0] edge_cfo;
    wire [15:0] edge_missed;
    wire signed [15:0] edge_slip;
    wire [8:0] exact_score, control_score;
    generate if (HAS_EDGE) begin : with_edge
        edge_receiver pilot(.clk(clk), .reset(rst || !gate || !edge_mode), .upper(mode==4),
            .finish_input(finish_input), .drain_busy(edge_pending),
            .sample_valid(sample_valid), .adc_i(iq_i[11:0]), .adc_q(iq_q[11:0]), .sample_count(sample_counter),
            .event_valid(edge_event), .event_start(edge_start), .cfo_hz(edge_cfo),
            .period_q16(edge_period), .missed_slots(edge_missed), .slip_samples(edge_slip),
            .period_valid(edge_period_valid), .new_lock(edge_new_lock), .exact_score(exact_score),
            .control_score(control_score), .phase_q16(edge_phase));
    end else begin : no_edge
        assign {edge_pending,edge_event,edge_period_valid,edge_new_lock,edge_start,edge_period,edge_phase,
                edge_cfo,edge_missed,edge_slip,exact_score,control_score} = 0;
    end endgenerate
    wire [22:0] event_tick=edge_mode ? edge_start[22:0] : sync_start[22:0];
    wire past_first=event_tick>=first_allowed, before_last=event_tick<=last_allowed;
    wire supported=wraps ? past_first || before_last : past_first && before_last;
    assign candidate = gate && (mode==0 || supported) && (edge_mode ? edge_event : sync_event && info[31]);
    assign drain_busy=edge_mode && edge_pending;
    assign accept = candidate && !in_flight && (edge_mode || !extracting);
    assign ready = edge_mode ? accept : in_flight && (id ? id_done : xyz_done);

    // FFT decisions stay frozen until the next accepted frame; edge outputs are strobes.
    reg [63:0] stamp, phase, period;
    reg [31:0] cfo, acquired;
    reg [8:0] exact, control;
    reg period_valid, first_lock;
    reg [15:0] missed;
    reg signed [15:0] slip;
    always @(posedge clk) if (accept) begin
        stamp <= edge_mode ? edge_start : sync_start;
        cfo <= edge_mode ? edge_cfo : sync_cfo;
        acquired <= edge_mode ? 0 : info;
        phase <= edge_phase;
        period <= edge_period;
        period_valid <= edge_period_valid;
        first_lock <= edge_new_lock;
        missed <= edge_missed;
        slip <= edge_slip;
        exact <= exact_score;
        control <= control_score;
    end
    wire [383:0] xyz_fields={zm,z,ym,y,xm,x};
    wire [1:0] lock_flags=edge_mode ? {first_lock,1'b1} : {acquired[30],acquired[31]};
    wire measured=edge_mode ? period_valid : native_measured;
    always @* begin
        word=0;
        case (word_index)
            0: word=stamp[31:0]; 1: word=stamp[63:32];
            2: word=cfo; 3: word=acquired;
            4,5,6,7,8,9,10,11,12,13,14,15: begin
                if (edge_mode) case (word_index)
                    4: word=phase[31:0]; 5: word=phase[63:32];
                    6: word=1; 7: word=2; 8: word=32'hffffffff;
                    default: word=0;
                endcase
                else if (id) case (word_index)
                    4: word={1'b0,code_mask,1'b0,code};
                    5: word={d24_mask,d24};
                    6: word=marker && |code_mask ? 32'h00010001 : 0;
                    7: word=marker && |d24_mask ? 32'h00010001 : 0;
                    default: word=0;
                endcase
                else word=xyz_fields[32*(word_index-4)+:32];
            end
            16: word=measured ? 32'hf9 : 32'hc1;
            17: word={30'd0,lock_flags};
            18: word=edge_mode ? {23'd0,exact} : {18'd0,acquired[29:16]};
            19: if (measured) word=edge_mode ? period[31:0] : native_period_low;
            20: if (measured) word=edge_mode ? period[63:32] : 32'd1;
            21: if (measured) word=edge_mode ? {16'd0,missed} : {30'd0,native_missed};
            22: if (measured) word=edge_mode ? {{16{slip[15]}},slip} : {{22{native_slip[9]}},native_slip};
            // The shared sync refinement searches around the corrected start.
            23: word=edge_mode ? 0 : -32'sd256;
            24: word=edge_mode ? 42240 : 792;
            27: word=edge_mode ? {23'd0,exact} : 0;
            28: word=edge_mode ? {23'd0,control} : 0;
        endcase
    end
endmodule
