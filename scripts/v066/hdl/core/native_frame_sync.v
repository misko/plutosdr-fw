// One autonomous 60 MS/s single-clock PSS receiver for the fixed channel-2
// XYZ tuning. CE counts native complex ADC samples, irrespective of idle clocks.
// Input counter names the very sample entering the sign correlator this cycle.
module native_frame_sync(
  input clk,input rst,input arm,input valid,
  input signed [15:0] iq_i,input signed [15:0] iq_q,input [63:0] sample_counter,
  output event_valid,output [63:0] event_start,output signed [31:0] event_cfo,
  output [31:0] event_info
);
  localparam [18:0] COLD_THRESHOLD=6500, TRACK_THRESHOLD=3350;
  localparam integer PERIOD=80000, GATE=4, SEARCH_PEAK=95;
  // At input sample n, q_lag represents the last PSS input at n-11.
  // Four registered metric stages add four, and that input ends at start+263.
  localparam integer START_DELAY=278;
  wire signed [17:0] r1,i1,r4,i4;
  sync_pss detector(clk,valid,~iq_i[15],~iq_q[15],r1,i1,r4,i4);
  reg [17:0] ar1,ai1,ar4,ai4,max1,min1,max4,min4;
  reg [18:0] norm1,norm4;
  reg [19:0] score;
  reg [71:0] lag_pipe[0:3];
  integer j;
  always @(posedge clk) if(valid) begin
    ar1<=r1[17]?-r1:r1; ai1<=i1[17]?-i1:i1;
    ar4<=r4[17]?-r4:r4; ai4<=i4[17]?-i4:i4;
    max1<=ar1>ai1?ar1:ai1; min1<=ar1>ai1?ai1:ar1;
    max4<=ar4>ai4?ar4:ai4; min4<=ar4>ai4?ai4:ar4;
    norm1<=max1+(min1>>1); norm4<=max4+(min4>>1);
    score<=norm1+{norm4,1'b0};
    lag_pipe[0]<={r1,i1,r4,i4};
    for(j=1;j<=3;j=j+1) lag_pipe[j]<=lag_pipe[j-1];
  end
  // Compare absolute sample-counter phases. The signed 18-bit difference
  // spans ±131072 samples and each search gate is only 80000 samples away.
  // Compensate the detector latency once at publication using one 16-bit adder.
  reg [9:0] warm;
  reg [1:0] state;
  localparam SEARCH=0, COLD_PEAK=1, TRACK=2;
  reg [6:0] left;
  reg [2:0] misses, observed_slots;
  // Latch the distinct slot spacing while the tracking gate still has its
  // missed-frame count. CORDIC publication follows many clocks later.
  reg [17:0] next_frame;
  reg locked, have_peak;
  reg [63:0] peak_time;
  reg [19:0] peak_score;
  reg [71:0] peak_lag;
  reg fire, observed_locked, first_confirmation;
  wire signed [17:0] from_expected=$signed(sample_counter[17:0]-next_frame);
  wire inside_gate=(from_expected>=-GATE && from_expected<=GATE);
  always @(posedge clk) begin
    fire<=0;
    if(rst || !arm) begin
      state<=SEARCH; warm<=0; have_peak<=0; locked<=0; misses<=0;
      observed_locked<=0; first_confirmation<=0; observed_slots<=0;
    end else if(valid) begin
      if(!warm[9]) warm<=warm+1'b1;
      case(state)
       SEARCH: if(warm[9] && score>=COLD_THRESHOLD) begin
         peak_score<=score; peak_time<=sample_counter; peak_lag<=lag_pipe[3];
         left<=SEARCH_PEAK; state<=COLD_PEAK;
       end
       COLD_PEAK: if(left!=0) begin
         if(score>peak_score) begin
           peak_score<=score; peak_time<=sample_counter; peak_lag<=lag_pipe[3];
         end
         left<=left-1'b1;
       end else begin
         fire<=1; observed_locked<=0; first_confirmation<=0; observed_slots<=0;
         next_frame<=peak_time[17:0]+PERIOD; have_peak<=0; misses<=0; state<=TRACK;
       end
       TRACK: begin
         if(inside_gate && score>=TRACK_THRESHOLD && (!have_peak || score>peak_score)) begin
           peak_score<=score; peak_time<=sample_counter; peak_lag<=lag_pipe[3]; have_peak<=1;
         end
         if(from_expected>GATE) begin
           if(have_peak) begin
             fire<=1; observed_slots<=misses+1'b1; observed_locked<=1; first_confirmation<=!locked;
             locked<=1; misses<=0; next_frame<=peak_time[17:0]+PERIOD;
             have_peak<=0;
           end else if(misses==3) begin
             state<=SEARCH; locked<=0; misses<=0;
           end else begin
             next_frame<=next_frame+PERIOD; misses<=misses+1'b1;
           end
         end
       end
       default:state<=SEARCH;
      endcase
    end
  end
  // The cold/tracking gate runs from the original integer PSS peaks. Register
  // a corrected product timestamp and CFO before the native symbol extractor.
  wire raw_valid; wire [63:0] raw_start; wire [31:0] raw_info;
  wire signed [31:0] coarse_cfo,selected_cfo; wire signed [8:0] adjust;
  reg published; reg [63:0] corrected_start; reg signed [31:0] corrected_cfo;
  reg [31:0] corrected_info;
  assign event_valid=published; assign event_start=corrected_start;
  assign event_cfo=corrected_cfo; assign event_info=corrected_info;
  // One shared 16-bit add corrects all four counter words. This finishes
  // three clocks after the raw event, before the earliest retained symbol.
  reg [1:0] word_index;
  reg carry;
  wire [15:0] raw_word=raw_start[16*word_index +: 16];
  // Every admissible adjustment is smaller than START_DELAY, so every
  // upper signed correction word is all ones. 10 bits cover -388..-168.
  wire signed [9:0] metric_adjust=$signed(adjust)-10'sd278;
  wire [15:0] addend=word_index==0 ? {{6{metric_adjust[9]}},metric_adjust} : 16'hffff;
  wire [16:0] word_sum={1'b0,raw_word}+{1'b0,addend}+(word_index!=0 && carry);
  always @(posedge clk) begin
    published<=0;
    if(rst || !arm) word_index<=0;
    else if(raw_valid || word_index!=0) begin
      corrected_start<={word_sum[15:0],corrected_start[63:16]};
      carry<=word_sum[16]; word_index<=word_index+1'b1;
      if(word_index==0) begin
        corrected_cfo<=selected_cfo; corrected_info<=raw_info;
      end
      published<=word_index==3;
    end
  end
  sync_refine_cfo refine(.clk(clk),.reset(rst || !arm),.sample_valid(valid),
    .iq_i(iq_i[11:0]),.iq_q(iq_q[11:0]),.counter(sample_counter[31:0]),
    .observation(raw_valid),.frame_start(raw_start[31:0]-32'd278),.locked(raw_info[31]),.frame_slots(observed_slots),
    .coarse_cfo(coarse_cfo),.cfo(selected_cfo),.time_adjust(adjust));
  sync_cfo cfo(.clk(clk),.rst(rst || !arm),.fire(fire),.start(peak_time),
    .lags(peak_lag),.quality(peak_score),.locked(observed_locked),.new_lock(first_confirmation),
    .event_valid(raw_valid),.event_start(raw_start),.event_cfo(coarse_cfo),.event_info(raw_info));
endmodule

// Lag-32 supplies the coarse phase, lag-128 supplies finer precision with
// fourfold ambiguity. The known subband template supplies the nominal phase.
// One unit of fine phase is 60,000,000 / (128*65536) = 234375/32768 Hz.
module sync_cfo(
  input clk,input rst,input fire,input [63:0] start,input [71:0] lags,
  input [19:0] quality,input locked,input new_lock,
  output reg event_valid,output [63:0] event_start,output reg signed [31:0] event_cfo,
  output reg [31:0] event_info
);
  reg [3:0] state;
  reg launch;
  reg signed [17:0] xr,xi,x4,i4;
  wire done; wire signed [15:0] ang;
  sync_angle cordic(clk,rst,launch,xr,xi,done,ang);
  reg signed [15:0] coarse, fine_mod, correction;
  reg signed [18:0] coarse4, fine;
  reg signed [38:0] product;
  reg signed [22:0] raw_hz, filtered, delta, tracking_delta;
  reg [1:0] large_innovations;
  reg last_direction, reseed;
  // Each accepted peak remains held at least until the next slot search.
  // Angle conversion and the four word timestamp correction finish well
  // before that. Use the frozen input directly instead of two 64-bit copies.
  assign event_start=start;
  reg [13:0] pending_quality;
  reg pending_lock, pending_new;
  always @(posedge clk) begin
    launch<=0; event_valid<=0;
    if(rst) begin state<=0; filtered<=0; large_innovations<=0; last_direction<=0; end
    else case(state)
     0: if(fire) begin
       {xr,xi,x4,i4}<=lags;
       pending_quality<=|quality[19:14]?14'h3fff:quality[13:0];
       pending_lock<=locked; pending_new<=new_lock;
       launch<=1; state<=1;
     end
     1: if(done) begin
       coarse<=ang-16'sd6355;
       xr<=x4; xi<=i4; launch<=1; state<=2;
     end
     2: begin coarse4<=$signed({coarse,2'b00}); state<=3; end
     3: if(done) begin fine_mod<=ang-16'sd25419; state<=4; end
     4: begin correction<=fine_mod-$signed(coarse4[15:0]); state<=5; end
     5: begin fine<=coarse4+correction; state<=6; end
     6: begin product<=fine*19'sd234375; state<=7; end
     7: begin raw_hz<=product>>>15; state<=8; end
     8: begin delta<=raw_hz-filtered; state<=9; end
     // Coarse-lag noise can jump the 468750-Hz fine-phase ambiguity. Guard
     // only large innovations and re-seed on the third consecutive one in
     // the same direction, so a true sustained transition can be followed.
     9: begin
       reseed<=!pending_lock;
       tracking_delta<=delta;
       if(pending_lock && (delta>23'sd312500 || delta< -23'sd312500)) begin
         if(delta[22]) tracking_delta<=delta+23'sd468750;
         else tracking_delta<=delta-23'sd468750;
         last_direction<=delta[22];
         if(large_innovations==2 && last_direction==delta[22]) begin
           reseed<=1; large_innovations<=0;
         end else if(large_innovations!=0 && last_direction==delta[22])
           large_innovations<=2;
         else large_innovations<=1;
       end else large_innovations<=0;
       state<=10;
     end
    10: begin filtered<=reseed ? raw_hz : (filtered+(tracking_delta>>>2)); state<=11; end
    11: begin
      event_valid<=1; event_cfo<=filtered;
      event_info<={pending_lock,pending_new,pending_quality,raw_hz[21:6]};
      state<=0;
    end
    endcase
  end
endmodule
