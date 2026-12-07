`timescale 1ns/1ps
`include "processed_features.vh"
// AXI-lite frozen-table reader with a native ADC-clock sample gate.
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
 localparam HAS_ID=`SCN_HAS_ID, HAS_EDGE=`SCN_HAS_EDGE;
 localparam [31:0] READERS=1+(HAS_ID ? 6 : 0)+(HAS_EDGE ? 8 : 0);
 localparam [11:0] HEADER=3072;
 reg arm_level;
 reg [2:0] cfg_mode;
 reg [22:0] cfg_dwell;
 reg aw_saved, w_saved;
 reg [2:0] wr_reg;
 reg [31:0] data;
 reg [3:0] strobes;
 (* ASYNC_REG="TRUE" *) reg [2:0] active_sync=0;
 assign s_axi_bresp=0;
 assign s_axi_rresp=0;
 assign s_axi_awready=!aw_saved && !s_axi_bvalid;
 assign s_axi_wready=!w_saved && !s_axi_bvalid;
 wire write_control=aw_saved && w_saved && wr_reg==1 && strobes[0];
 wire cfg_writable=!arm_level && !active_sync[2];
 always @(posedge s_axi_aclk) begin
   if (!s_axi_aresetn) begin
     arm_level<=0; cfg_mode<=0; cfg_dwell<=1200000;
     aw_saved<=0; w_saved<=0; s_axi_bvalid<=0; wr_reg<=0; data<=0; strobes<=0;
   end else begin
     if (s_axi_awvalid && s_axi_awready) begin
       aw_saved<=1;
       case (s_axi_awaddr)
         16'h04: wr_reg<=1; 16'h40: wr_reg<=2; 16'h44: wr_reg<=3; default: wr_reg<=0;
       endcase
     end
     if (s_axi_wvalid && s_axi_wready) begin w_saved<=1; data<=s_axi_wdata; strobes<=s_axi_wstrb; end
     if (aw_saved && w_saved) begin
       if (write_control) arm_level<=data[0];
       if (cfg_writable && wr_reg==2 && &strobes &&
           (data<=1 || (HAS_ID && data==2) || (HAS_EDGE && (data==3 || data==4)))) cfg_mode<=data[2:0];
       if (cfg_writable && wr_reg==3 && &strobes && data>=1200000 && data<=6000000) cfg_dwell<=data[22:0];
       aw_saved<=0; w_saved<=0; s_axi_bvalid<=1;
     end
     if (s_axi_bvalid && s_axi_bready) s_axi_bvalid<=0;
   end
 end
 // Config is stable throughout capture. The arm level travels one stage
 // further than its data and the native domain snapshots the tuple in IDLE.
 (* ASYNC_REG="TRUE" *) reg [2:0] arm_sync=0;
 (* ASYNC_REG="TRUE" *) reg [25:0] config_meta, config_sync;
 always @(posedge l_clk) begin
   config_meta<={cfg_mode,cfg_dwell}; config_sync<=config_meta;
   if (l_rst) arm_sync<=0; else arm_sync<={arm_sync[1:0],arm_level};
 end
 localparam [2:0] IDLE=0,CAPTURE=1,SEAL=2,PUBLISH=3,HOLD=4,DRAIN=5;
 reg [2:0] state=IDLE, mode;
 reg active_rx=0, in_flight, writing, full, partial;
 reg [63:0] started_at, ended_at;
 reg [22:0] deadline;
 reg [6:0] event_count;
 reg [31:0] dropped;
 reg [4:0] write_word;
 reg [2:0] seal_word;
 // 2^23 > longest supported dwell. The external counter increments once for
 // every native valid sample. It may pause across arbitrary l_clk cycles.
 wire expired=(mode!=0 && sample_counter[22:0]==deadline);
 // The sample window closes at its native deadline. Arithmetic may still
 // read the stopped history or serialize an in-window result afterwards.
 wire window_open=state==CAPTURE && !expired;
 wire processing=arm_sync[2] && (state==CAPTURE || state==DRAIN);
 wire armed_detector=arm_sync[2] && (state==IDLE || processing);
 wire edge_mode=mode==3 || mode==4;
 reg [16:0] drain_ticks;
 wire finish_input=state==DRAIN && drain_ticks==17'd63;
 wire drain_settled=|drain_ticks[16:7];
 wire engine_busy;
 // Modulo-2^23 endpoints are unambiguous for an individual 20–100 ms
 // dwell. Each event is derived from current-generation native samples.
 reg [22:0] first_allowed, last_allowed;
 reg wraps;
 always @(posedge l_clk) begin
   first_allowed<=started_at[22:0]+(edge_mode ? 23'd0 : 23'd256);
   last_allowed<=deadline-(edge_mode ? 23'd42240 : 23'd792);
   wraps<=first_allowed>last_allowed;
 end
 wire accept, candidate, ready;
 wire [31:0] result_word;
 processed_rx #(.HAS_ID(HAS_ID),.HAS_EDGE(HAS_EDGE)) engines(
   .clk(l_clk), .rst(l_rst), .arm(armed_detector), .gate(processing), .mode(mode),
   .first_allowed(first_allowed), .last_allowed(last_allowed), .wraps(wraps),
   .finish_input(finish_input), .drain_busy(engine_busy),
   .in_flight(in_flight), .sample_valid(sample_valid && (state==IDLE || window_open)), .sample_counter(sample_counter),
   .iq_i(iq_i), .iq_q(iq_q), .word_index(write_word),
   .candidate(candidate), .accept(accept), .ready(ready), .word(result_word));
 wire commit=writing && write_word==(mode==0 ? 5'd15 : 5'd31);
 reg [31:0] seal_data;
 always @* case (seal_word)
   0: seal_data=event_count; 1: seal_data=dropped; 2: seal_data=partial; 3: seal_data=full;
   4: seal_data=started_at[31:0]; 5: seal_data=started_at[63:32];
   6: seal_data=ended_at[31:0]; default: seal_data=ended_at[63:32];
 endcase
 wire sealing=(state==SEAL);
 wire [11:0] wr_addr=sealing ? HEADER+seal_word : {event_count,write_word};
 (* ram_style="block" *) reg [31:0] record_mem[0:3079];
 always @(posedge l_clk) if ((processing && writing) || sealing)
   record_mem[wr_addr]<=sealing ? seal_data : result_word;
 always @(posedge l_clk) begin
   if (l_rst) begin state<=IDLE; mode<=0; active_rx<=0; event_count<=0; dropped<=0; in_flight<=0; writing<=0; end
   else case (state)
     IDLE: if (arm_sync[2]) begin
       mode<=config_sync[25:23]; deadline<=sample_counter[22:0]+config_sync[22:0];
       active_rx<=1; in_flight<=0; full<=0; partial<=0; event_count<=0; dropped<=0; writing<=0;
       started_at<=sample_counter; state<=CAPTURE;
     end
     CAPTURE,DRAIN: if (!arm_sync[2]) begin
       partial<=mode!=0 || in_flight; in_flight<=0; writing<=0;
       if (state==CAPTURE) ended_at<=sample_counter;
       seal_word<=0; state<=SEAL;
     end else begin
       if (accept) in_flight<=1;
       if (candidate && !accept && !(&dropped)) dropped<=dropped+1'b1;
       if (ready && !writing) begin writing<=1; write_word<=0; end
       if (writing) write_word<=write_word+1'b1;
       if (state==CAPTURE && expired) begin
         ended_at<=sample_counter; drain_ticks<=0; state<=DRAIN;
       end
       if (state==DRAIN) begin
         drain_ticks<=drain_ticks+1'b1;
         if ((drain_settled && !engine_busy && !in_flight && !accept) || &drain_ticks) begin
           if (&drain_ticks && (engine_busy || (in_flight && !commit) || accept)) begin
             partial<=1;
             if (!(&dropped)) dropped<=dropped+1'b1;
           end
           in_flight<=0; writing<=0; seal_word<=0; state<=SEAL;
         end
       end
       if (commit) begin
         event_count<=event_count+1'b1; in_flight<=0; writing<=0;
         if (event_count==(mode==0 ? 7'd39 : 7'd95)) begin
           full<=1; if (state==CAPTURE) ended_at<=sample_counter;
           seal_word<=0; state<=SEAL;
         end
       end
     end
     SEAL: begin seal_word<=seal_word+1'b1; if (&seal_word) state<=PUBLISH; end
     PUBLISH: begin active_rx<=0; state<=HOLD; end
     HOLD: if (!arm_sync[2]) state<=IDLE;
     default: state<=IDLE;
   endcase
 end

 reg previously_active=0, completed=0, load_count=0;
 reg [2:0] frozen_mode;
 wire frozen_extended=frozen_mode!=0;
 reg [6:0] frozen_count;
 reg [31:0] ram_data;
 wire publish=previously_active && !active_sync[2];
 always @(posedge s_axi_aclk) begin
   if (!s_axi_aresetn) begin
     active_sync<=0; previously_active<=0; completed<=0; load_count<=0; frozen_count<=0; frozen_mode<=0;
   end else begin
     active_sync<={active_sync[1:0],active_rx}; previously_active<=active_sync[2];
     load_count<=publish;
     if (load_count) begin completed<=1; frozen_count<=ram_data[6:0]; end
     if (write_control && data[0] && !arm_level) begin completed<=0; frozen_mode<=cfg_mode; end
   end
 end
 reg rd_wait;
 assign s_axi_arready=!rd_wait && !s_axi_rvalid && !publish && !load_count;
 wire reading=s_axi_arready && s_axi_arvalid;
 wire legacy_row=!frozen_extended && s_axi_araddr>=16'h1000 && s_axi_araddr<16'h1a00;
 wire extended_row=frozen_extended && s_axi_araddr>=16'h4000 && s_axi_araddr<16'h7000;
 wire is_date=s_axi_araddr>=16'h0020 && s_axi_araddr<=16'h002c;
 reg [11:0] rd_addr;
 always @* begin
   if (publish) rd_addr=HEADER;
   else if (legacy_row) rd_addr={1'b0,s_axi_araddr[11:6],1'b0,s_axi_araddr[5:2]};
   else if (extended_row) rd_addr=s_axi_araddr[13:2];
   else if (is_date) rd_addr=HEADER+4+s_axi_araddr[3:2];
   else case (s_axi_araddr)
     16'h08: rd_addr=HEADER+3;
     16'h10: rd_addr=HEADER+1;
     16'h34: rd_addr=HEADER+2;
     default: rd_addr=HEADER;
   endcase
 end
 always @(posedge s_axi_aclk) if (publish || (reading && completed)) ram_data<=record_mem[rd_addr];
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
       if (is_date || (legacy_row && s_axi_araddr[11:6]<frozen_count) ||
                     (extended_row && s_axi_araddr[13:7]<frozen_count)) begin
         if (completed) rd_source<=WORD;
       end else case (s_axi_araddr)
         16'h00: direct<=32'h42495431;
         16'h04: direct<={31'b0,arm_level};
         16'h08: begin direct<={30'b0,completed,active_sync[2]}; if (completed) rd_source<=STATUS; end
         16'h0c: if (completed) direct<=frozen_count;
         16'h10,16'h34: if (completed) rd_source<=WORD;
         16'h14: direct<=40;
         16'h1c: direct<=16;
         16'h30: direct<=32'h00010001;
         16'h38: direct<=32'h53434e31;
         16'h3c: direct<=READERS;
         16'h40: direct<=cfg_mode;
         16'h44: direct<=cfg_dwell;
         16'h48: direct<=96;
         16'h4c: direct<=32;
         16'h50: direct<=frozen_mode;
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
