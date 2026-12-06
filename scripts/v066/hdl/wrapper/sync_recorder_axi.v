`timescale 1ns/1ps
// BIT1. Acquisition, transform, decisions and record commits share the native clock.
module sync_recorder_axi (
 input wire s_axi_aclk, s_axi_aresetn,
 input wire [15:0] s_axi_awaddr, input wire s_axi_awvalid, output wire s_axi_awready,
 input wire [31:0] s_axi_wdata, input wire [3:0] s_axi_wstrb,
 input wire s_axi_wvalid, output wire s_axi_wready,
 output wire [1:0] s_axi_bresp, output reg s_axi_bvalid, input wire s_axi_bready,
 input wire [15:0] s_axi_araddr, input wire s_axi_arvalid, output wire s_axi_arready,
 output reg [31:0] s_axi_rdata, output reg s_axi_rvalid, output wire [1:0] s_axi_rresp, input wire s_axi_rready,
 input wire l_clk, input wire l_rst, input wire sample_valid,
 input wire signed [15:0] iq_i, iq_q, input wire [63:0] sample_counter
);
 localparam [5:0] CAPACITY = 6'd40;
 reg arm_level, aw_saved, w_saved, aw_is_control, data_lowbyte;
 reg write_value;
 assign s_axi_bresp = 0;
 assign s_axi_rresp = 0;
 assign s_axi_awready = !aw_saved && !s_axi_bvalid;
 assign s_axi_wready = !w_saved && !s_axi_bvalid;
 wire write_control = aw_saved && w_saved && aw_is_control && data_lowbyte;
 always @(posedge s_axi_aclk) begin
   if (!s_axi_aresetn) begin
     arm_level<=0; aw_saved<=0; w_saved<=0; s_axi_bvalid<=0;
     aw_is_control<=0; write_value<=0; data_lowbyte<=0;
   end else begin
     if (s_axi_awvalid && s_axi_awready) begin
       aw_saved<=1; aw_is_control<=s_axi_awaddr==16'h0004;
     end
     if (s_axi_wvalid && s_axi_wready) begin
       w_saved<=1; write_value<=s_axi_wdata[0]; data_lowbyte<=s_axi_wstrb[0];
     end
     if (aw_saved && w_saved) begin
       if (write_control) arm_level<=write_value;
       aw_saved<=0; w_saved<=0; s_axi_bvalid<=1;
     end
     if (s_axi_bvalid && s_axi_bready) s_axi_bvalid<=0;
   end
 end
 (* ASYNC_REG="TRUE" *) reg [2:0] arm_sync=0;
 always @(posedge l_clk)
   if (l_rst) arm_sync<=0; else arm_sync<={arm_sync[1:0],arm_level};
 localparam [2:0] IDLE=0, CAPTURE=1, SEAL=2, PUBLISH=3, HOLD=4;
 reg [2:0] state=IDLE;
 reg active_rx=0;
 reg [63:0] started_at, ended_at;
 reg [5:0] event_count;
 reg [31:0] dropped;
 reg partial, full, in_flight;
 reg writing;
 reg [3:0] write_word;
 reg [2:0] seal_word;
 wire armed_detector=arm_sync[2] && (state==IDLE || state==CAPTURE);
 wire detector_event;
 wire [63:0] detector_start;
 wire signed [31:0] detector_cfo;
 wire [31:0] detector_info;
 native_frame_sync detector(
   .clk(l_clk),.rst(l_rst),.arm(armed_detector),.valid(sample_valid),.iq_i(iq_i),.iq_q(iq_q),
   .sample_counter(sample_counter),.event_valid(detector_event),.event_start(detector_start),
   .event_cfo(detector_cfo),.event_info(detector_info));
 wire busy, out_valid, out_last;
 wire [9:0] out_index;
 wire signed [15:0] out_i, out_q;
 wire gate=state==CAPTURE && arm_sync[2];
 wire candidate=gate && detector_event && detector_info[31];
 wire accept=candidate && !busy && !in_flight;
 xyz_extract_native extract(
   .clk(l_clk),.rst(l_rst),.arm(armed_detector),.sample_valid(sample_valid),
   .sample_counter(sample_counter),.iq_i(iq_i),.iq_q(iq_q),.accept(accept),
   .event_cfo(detector_cfo),.event_start(detector_start),.busy(busy),.out_valid(out_valid),
   .out_last(out_last),.out_index(out_index),.out_i(out_i),.out_q(out_q));
 wire bin_valid, decision_done;
 wire [1:0] bin_symbol;
 wire [7:0] bin_index;
 wire signed [23:0] bin_i, bin_q;
 wire [63:0] x_bits,x_mask,y_bits,y_mask,z_bits,z_mask;
 wire engine_rst=l_rst || !gate;
 xyz_fft_frontend fft(.clk(l_clk),.rst(engine_rst),.sample_valid(out_valid && in_flight),.sample_index(out_index),
    .sample_i(out_i),.sample_q(out_q),.bin_valid(bin_valid),.bin_symbol(bin_symbol),
    .bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q));
 xyz_bit_decide decide(.clk(l_clk),.rst(engine_rst),.start(accept),.cfo_hz(detector_cfo),
    .bin_valid(bin_valid),.bin_symbol(bin_symbol),.bin_index(bin_index),.bin_i(bin_i),.bin_q(bin_q),
    .done(decision_done),.x_bits(x_bits),.x_mask(x_mask),.y_bits(y_bits),.y_mask(y_mask),.z_bits(z_bits),.z_mask(z_mask));
 // A complete result is serialized to BRAM. Retire the record only on its last write.
 reg [127:0] pending_meta;
 wire result_valid=gate && in_flight && decision_done && !writing;
 wire commit=gate && writing && (&write_word);
 // The engine holds its completed masks/values until the next start.
 // The collector keeps the job busy through serialization.
 wire [511:0] record={z_mask,z_bits,y_mask,y_bits,x_mask,x_bits,pending_meta};
 // Words 0..639 hold 40 records, words 640..647 form the frozen header.
 reg [31:0] seal_data;
 always @* case (seal_word)
   0: seal_data=event_count; 1: seal_data=dropped; 2: seal_data=partial; 3: seal_data=full;
   4: seal_data=started_at[31:0]; 5: seal_data=started_at[63:32];
   6: seal_data=ended_at[31:0]; default: seal_data=ended_at[63:32];
 endcase
 wire sealing=(state==SEAL);
 wire [9:0] wr_addr=sealing ? {7'd80,seal_word} : {event_count,write_word};
 wire [31:0] wr_data=sealing ? seal_data : record[32*write_word+:32];
 (* ram_style="block" *) reg [31:0] record_mem[0:647];
 always @(posedge l_clk) begin
   if ((gate && writing) || sealing) record_mem[wr_addr]<=wr_data;
 end
 always @(posedge l_clk) begin
   if (l_rst) begin state<=IDLE; active_rx<=0; event_count<=0; dropped<=0; in_flight<=0; writing<=0; end
   else case (state)
     IDLE: if (arm_sync[2]) begin
       active_rx<=1; in_flight<=0; full<=0; partial<=0; event_count<=0; dropped<=0; writing<=0;
       started_at<=sample_counter; state<=CAPTURE;
     end
     CAPTURE: if (!arm_sync[2]) begin
       partial<=in_flight; in_flight<=0; writing<=0; ended_at<=sample_counter; seal_word<=0; state<=SEAL;
     end else begin
       if (accept) begin pending_meta<={detector_info,detector_cfo,detector_start}; in_flight<=1; end
       if (candidate && !accept && !(&dropped)) dropped<=dropped+1'b1;
       if (result_valid) begin writing<=1; write_word<=0; end
       if (writing) write_word<=write_word+1'b1;
       if (commit) begin
         event_count<=event_count+1'b1; in_flight<=0; writing<=0;
         if (event_count==CAPACITY-1'b1) begin full<=1; ended_at<=sample_counter; seal_word<=0; state<=SEAL; end
       end
     end
     SEAL: begin seal_word<=seal_word+1'b1; if (&seal_word) state<=PUBLISH; end
     PUBLISH: begin active_rx<=0; state<=HOLD; end
     HOLD: if (!arm_sync[2]) state<=IDLE;
     default: state<=IDLE;
   endcase
 end

 // The active/frozen handshake transfers ownership of a single dual-clock BRAM.
 // Fetch its count after the synchronized end of publication and before exposing rows.
 (* ASYNC_REG="TRUE" *) reg [2:0] active_sync=0;
 reg previously_active=0, completed=0, load_count=0;
 reg [5:0] frozen_count;
 reg [31:0] ram_data;
 wire publish=previously_active && !active_sync[2];
 always @(posedge s_axi_aclk) begin
   if (!s_axi_aresetn) begin
     active_sync<=0; previously_active<=0; completed<=0; load_count<=0; frozen_count<=0;
   end else begin
     active_sync<={active_sync[1:0],active_rx}; previously_active<=active_sync[2];
     load_count<=publish;
     if (load_count) begin completed<=1; frozen_count<=ram_data[5:0]; end
     if (write_control && write_value && !arm_level) completed<=0;
   end
 end
 reg rd_wait;
 assign s_axi_arready=!rd_wait && !s_axi_rvalid && !publish && !load_count;
 wire reading=s_axi_arready && s_axi_arvalid;
 wire is_record=(s_axi_araddr>=16'h1000 && s_axi_araddr<16'h1a00);
 wire is_date=(s_axi_araddr>=16'h0020 && s_axi_araddr<=16'h002c);
 reg [9:0] rd_addr;
 always @* begin
   if (publish) rd_addr=10'd640;
   else if (is_record) rd_addr=s_axi_araddr[11:2];
   else if (is_date) rd_addr={8'd161,s_axi_araddr[3:2]};
   else case (s_axi_araddr)
     16'h08: rd_addr=10'd643;
     16'h10: rd_addr=10'd641;
     16'h34: rd_addr=10'd642;
     default: rd_addr=10'd640;
   endcase
 end
 always @(posedge s_axi_aclk)
   if (publish || (reading && completed)) ram_data<=record_mem[rd_addr];
 localparam [1:0] DIRECT=0, WORD=1, STATUS=2;
 reg [1:0] rd_source;
 reg [31:0] direct;
 always @(posedge s_axi_aclk) begin
   if (!s_axi_aresetn) begin
     rd_wait<=0; s_axi_rvalid<=0; s_axi_rdata<=0; direct<=0; rd_source<=DIRECT;
   end else begin
     if (s_axi_rvalid && s_axi_rready) s_axi_rvalid<=0;
     if (reading) begin
       rd_wait<=1; rd_source<=DIRECT; direct<=0;
       if (is_date || (is_record && s_axi_araddr[11:6]<frozen_count)) begin
         if (completed) rd_source<=WORD;
       end else case (s_axi_araddr)
         16'h00: direct<=32'h42495431;
         16'h04: direct<={31'b0,arm_level};
         16'h08: begin direct<={30'b0,completed,active_sync[2]}; if (completed) rd_source<=STATUS; end
         16'h0c: if (completed) direct<=frozen_count;
         16'h10,16'h34: if (completed) rd_source<=WORD;
         16'h14: direct<=CAPACITY;
         16'h1c: direct<=16;
         16'h30: direct<=32'h00010001;
         default: direct<=0;
       endcase
     end
     if (rd_wait) begin
       rd_wait<=0; s_axi_rvalid<=1;
       case(rd_source)
         WORD: s_axi_rdata<=ram_data;
         STATUS: s_axi_rdata<={29'b0,ram_data[0],direct[1:0]};
         default: s_axi_rdata<=direct;
       endcase
     end
   end
 end
endmodule
