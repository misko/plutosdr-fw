// Scan-mode receiver. Every output is one measured Qin-edge observation.
module edge_receiver(input clk,reset,upper,sample_valid,finish_input,input signed [11:0] adc_i,adc_q,
    input [63:0] sample_count,output reg event_valid,output reg [63:0] event_start,
    output signed [31:0] cfo_hz,output reg [63:0] period_q16, output reg [15:0] missed_slots,
    output reg signed [15:0] slip_samples,output reg period_valid,new_lock,
    output reg [8:0] exact_score,control_score,output [63:0] phase_q16,output drain_busy);
    wire dv,sv,ev,done,busy;
    wire [63:0] cn,start,accepted,period;
    wire signed [23:0] di,dq;
    wire [8:0] exact,control,chosen_exact,chosen_ctrl;
    wire [13:0] latest,first;
    wire [15:0] missed;
    wire signed [15:0] slip;
    wire lock_first,clock_busy;
    reg input_ended,finish_pending;
    // The decimator and score pipeline are empty by the time the recorder
    // pulses finish_input. Freeze history; inspect the final measured bucket
    // once the preceding candidate has released the fine CFO engine.
    wire flush=finish_pending && !busy && !clock_busy && !event_valid && !done;
    assign drain_busy=finish_input || finish_pending || clock_busy || busy || done || event_valid;
    always @(posedge clk) begin
        if(reset) begin input_ended<=0; finish_pending<=0; end
        else if(finish_input) begin input_ended<=1; finish_pending<=1; end
        else if(flush) finish_pending<=0;
    end
    edge_frontend front(.clk(clk),.reset(reset),.upper(upper),.sample_valid(sample_valid),
        .adc_i(adc_i),.adc_q(adc_q),.sample_count(sample_count),.score_valid(sv),.frame_start(start),
        .exact_score(exact),.control_score(control),.dec_valid(dv),.dec_count(cn),.dec_i(di),.dec_q(dq));
    edge_clock_tracker clock_track(.clk(clk),.reset(reset),.finish(flush),.search_busy(clock_busy),.score_valid(sv),.frame_start(start),
        .sample_index(latest-14'd1580),.exact_score(exact),.control_score(control),.candidate(ev),
        .start(accepted),.address(first),.exact(chosen_exact),.ctrl(chosen_ctrl),.missed(missed),
        .slip(slip),.period_q16(period),.new_lock(lock_first));
    edge_cfo frequency(.clk(clk),.reset(reset),.input_ended(input_ended),.upper(upper),.dec_valid(dv),.dec_i(di),.dec_q(dq),
        .request(ev),.first_index(first),.latest_index(latest),.busy(busy),.done(done),.cfo_hz(cfo_hz));
    // A 64-bit native timestamp need only be reduced modulo 80,000 once per event.
    reg [6:0] bits_left;
    reg [63:0] dividend;
    reg [16:0] remainder;
    wire [17:0] next_rem={remainder,dividend[63]};
    assign phase_q16={31'd0,remainder,16'd0};
    always @(posedge clk) begin
        event_valid<=0;
        if(reset) begin bits_left<=0; period_valid<=0; end
        else begin
            if(ev && !busy) begin
                event_start<=accepted; period_q16<=period; missed_slots<=missed; slip_samples<=slip;
                period_valid<=1; new_lock<=lock_first; exact_score<=chosen_exact; control_score<=chosen_ctrl;
                bits_left<=64; dividend<=accepted; remainder<=0;
            end else if(bits_left!=0) begin
                bits_left<=bits_left-1'b1; dividend<={dividend[62:0],1'b0};
                remainder<=next_rem>=80000 ? next_rem-80000 : next_rem;
            end
            if(done && cfo_hz>=-800000 && cfo_hz<=800000) event_valid<=1;
        end
    end
endmodule
