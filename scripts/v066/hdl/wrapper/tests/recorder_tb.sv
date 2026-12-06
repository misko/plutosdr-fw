`timescale 1ns/1ps
// Exercise the bus/storage component with an event per native sample.
module native_frame_sync(input clk,rst,arm,valid,input signed [15:0] iq_i,iq_q,input [63:0] sample_counter,
                         output wire event_valid,output [63:0] event_start,output signed [31:0] event_cfo,output [31:0] event_info);
 assign event_valid=arm && valid && (sample_counter[9:0]==100 || sample_counter[9:0]==170 || sample_counter[9:0]==80);
 assign event_start=sample_counter;
 assign event_cfo=-32'sd45000;
 assign event_info=(sample_counter[9:0]==80)?32'h2d001234:32'habcd1234;
endmodule
// Deterministic 768-word extraction model for the memory/CDC/AXI test.
module xyz_extract_native(input clk,rst,arm,sample_valid,input [63:0] sample_counter,
  input signed [15:0] iq_i,iq_q,input accept,input signed [31:0] event_cfo,
  input [63:0] event_start,output reg busy,output reg out_valid,output reg out_last,
  output reg [9:0] out_index,output reg signed [15:0] out_i,out_q);
  reg [9:0] ix; reg [15:0] row;
  always @(posedge clk) begin
    out_valid<=0;out_last<=0;
    if(rst || !arm) busy<=0;
    else if(accept) begin busy<=1; ix<=0;row<=event_start[25:10];end
    else if(busy) begin
      out_valid<=1;out_index<=ix;out_i<=ix;out_q<=row;
      if(ix==767)begin out_last<=1;busy<=0;end else ix<=ix+1'b1;
    end
  end
endmodule
// The arithmetic has its own bit-exact test. These substitutes issue deterministic
// decisions based on the originating row, including asymmetric masks and words.
module xyz_fft_frontend(input clk,rst,sample_valid,input [9:0] sample_index,
 input signed [15:0] sample_i,sample_q,output reg bin_valid,output reg [1:0] bin_symbol,
 output reg [7:0] bin_index,output reg signed [23:0] bin_i,bin_q);
 always @(posedge clk) begin
   bin_valid<=!rst && sample_valid;bin_symbol<=sample_index[9:8];
   bin_index<=sample_index[7:0];bin_i<=sample_i;bin_q<=sample_q;
 end
endmodule
module xyz_bit_decide(input clk,rst,start,input signed [31:0] cfo_hz,input bin_valid,
 input [7:0] bin_index,input [1:0] bin_symbol,input signed [23:0] bin_i,bin_q,output reg done,
 output reg [63:0] x_bits,x_mask,y_bits,y_mask,z_bits,z_mask);
 reg [31:0] row;
 always @(posedge clk) begin
   done<=0;
   if(!rst && start && $signed(cfo_hz)!=-45000) $fatal(1,"invalid CFO passed to bit engine");
   if(!rst && bin_valid && bin_symbol==2 && bin_index==255) begin
     row={16'b0,bin_q[15:0]};
     {z_mask,z_bits,y_mask,y_bits,x_mask,x_bits}<={row+32'd11,row+32'd10,row+32'd9,row+32'd8,
       row+32'd7,row+32'd6,row+32'd5,row+32'd4,row+32'd3,row+32'd2,row+32'd1,row};
     done<=1;
   end
 end
endmodule
module recorder_tb;
 reg aclk=0, rclk=0, aresetn=0, rst=1;
 always #5 aclk=~aclk;
 always #8 rclk=~rclk;
 reg [15:0] aw=0,addr=0;
 reg [31:0] w=0,v;
 reg av=0,wv=0,bready=0,arv=0,rready=0;
 wire acr,wcr,bv,arr,rv; wire [31:0] res;
 reg [63:0] ctr=64'h00000000fffffc00;
 reg valid=0;
 always @(posedge rclk) if(valid) ctr<=ctr+1;
 sync_recorder_axi dut(.s_axi_aclk(aclk),.s_axi_aresetn(aresetn),.s_axi_awaddr(aw),.s_axi_awvalid(av),.s_axi_awready(acr),
   .s_axi_wdata(w),.s_axi_wstrb(4'hf),.s_axi_wvalid(wv),.s_axi_wready(wcr),.s_axi_bvalid(bv),.s_axi_bready(bready),
   .s_axi_araddr(addr),.s_axi_arvalid(arv),.s_axi_arready(arr),.s_axi_rdata(res),.s_axi_rvalid(rv),.s_axi_rready(rready),
   .l_clk(rclk),.l_rst(rst),.sample_valid(valid),.iq_i(16'sd0),.iq_q(16'sd0),.sample_counter(ctr));
 task write_reg(input [15:0] reg_addr,input [31:0] value);
 begin
   @(negedge aclk);w=value;wv=1;while(!wcr)@(negedge aclk);@(negedge aclk);wv=0;
   @(negedge aclk);aw=reg_addr;av=1;while(!acr)@(negedge aclk);@(negedge aclk);av=0;
   while(!bv) @(negedge aclk);repeat(2)@(negedge aclk);bready=1;@(negedge aclk);bready=0;
 end endtask
 task readw(input [15:0] address,output [31:0] value);
 begin
   @(negedge aclk);addr=address;arv=1;while(!arr)@(negedge aclk);@(negedge aclk);arv=0;
   while(!rv)@(negedge aclk);value=res;
   repeat(3) begin @(negedge aclk);if(!rv || res!==value) $fatal(1,"unstable AXI response");end
   rready=1;@(negedge aclk);rready=0;
 end endtask
 integer j,k,ix,pg;
 reg [31:0] lo,hi;
 reg [63:0] first,last,stamp;
 initial begin
   repeat(5)@(negedge aclk);aresetn=1;rst=0;
   readw(0,v);if(v!==32'h42495431) $fatal(1,"bad ID");
   readw('h14,v);if(v!==40) $fatal(1,"capacity");
   readw('h1c,v);if(v!==16) $fatal(1,"words per record");
   readw('h30,v);if(v!==32'h00010001) $fatal(1,"format");
   readw(8,v);if(v!==0) $fatal(1,"status before arm");
   valid=1;write_reg(4,1);
   repeat(1100)@(posedge rclk);
   readw('h1000,v);if(v!==0) $fatal(1,"metadata exposed while live");
   readw('h8000,v);if(v!==0) $fatal(1,"samples exposed while live");
   repeat(40800)@(posedge rclk);
   readw(8,v);if(v!==6) $fatal(1,"full did not seal autonomously");
   readw(4,v);if(v!==1) $fatal(1,"unexpected automatic control mutation");
   readw('hc,v);if(v!==40) $fatal(1,"wrong final count %d",v);
   readw('h10,v);if(v!==40) $fatal(1,"busy drop count %d",v);
   readw('h34,v);if(v!==0) $fatal(1,"unexpected partial");
   readw('h20,lo);readw('h24,hi);first={hi,lo};
   readw('h28,lo);readw('h2c,hi);last={hi,lo};
   if(first>=64'h100000000 || last<=64'h100000000 || last-first<40000 || last-first>41000)
     $fatal(1,"native clock timestamps %h %h",first,last);
   pg=-1;
   for(j=0;j<40;j=j+1) begin
     readw('h1000+64*j,lo);readw('h1004+64*j,hi);stamp={hi,lo};
     if(stamp!==(64'hfffffc64+1024*j)) $fatal(1,"wrong event %d %h",j,stamp);
     readw('h1008+64*j,v);if($signed(v)!=-45000) $fatal(1,"CFO word");
     readw('h100c+64*j,v);if(v!==32'habcd1234) $fatal(1,"INFO word");
     for(k=0;k<12;k=k+1) begin
       readw('h1010+64*j+4*k,v);
       if(v!==({16'b0,stamp[25:10]}+k)) $fatal(1,"field word mismatch row %d word %d got %h",j,k,v);
     end
   end
   readw('h1a00,v); if(v!==0) $fatal(1,"out of record aperture");
   readw('h8000,v); if(v!==0) $fatal(1,"unexpected old IQ aperture");
   write_reg(4,0);repeat(12)@(posedge rclk);
   // Disarm midway through a second acquisition. A partial row cannot add a completed record.
   write_reg(4,1);wait(dut.in_flight);repeat(50)@(posedge rclk);write_reg(4,0);
   repeat(32)@(negedge aclk);
   readw(8,v); if(v!==2) $fatal(1,"manual stop status");
   readw('hc,v); if(v!=0) $fatal(1,"partial row committed");
   readw('h34,v); if(v!=1) $fatal(1,"partial stop unreported");
   readw('h1000,v);if(v!==0) $fatal(1,"old row exposed past count");
   // Interrupt serialization after the engine finished but before the final BRAM write.
   write_reg(4,1); wait(dut.writing && dut.write_word==2); write_reg(4,0);
   repeat(32)@(negedge aclk); readw('hc,v);if(v!==0) $fatal(1,"torn record committed");
   readw('h34,v);if(v!==1) $fatal(1,"torn record unreported");
   write_reg(4,1);repeat(8)@(posedge rclk);write_reg(4,0);repeat(32)@(negedge aclk);
   readw(8,v);if(v!==2) $fatal(1,"third arm failed");
   readw('hc,v);if(v!==0) $fatal(1,"old capture retained");
   readw('h34,v);if(v!==0) $fatal(1,"old partial retained");
   $display("BIT1 AXI test passed: 40 x 16-word records, complete masks, counter rollover, busy drops, abort during extraction and serialization, auto-freeze, stale-row gating, backpressure, re-arm.");
   $finish;
 end
 initial #6000000 $fatal(1,"timeout");
endmodule
