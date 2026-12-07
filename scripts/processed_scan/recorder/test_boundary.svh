 // Exercise the visit boundaries with the real AXI master and a deterministic
 // detector event. Only the event source is forced, retaining admission,
 // estimation, decision processing and the entire write/freeze path.
 task deadline_case(input integer kind);
 reg [31:0] word;
 integer n;
 begin
   @(negedge rclk); valid=0; ctr=0;
   write_reg('h44,1200000); write_reg('h40,1); write_reg(4,1);
   repeat(12) @(negedge rclk);
   force dut.engines.sync_event=1'b0;
   force dut.engines.info=32'habcd1234;
   if (kind==1) force dut.engines.sync_start=64'd1199209;
   else force dut.engines.sync_start=64'd1199208;
   if (kind==3) force dut.engines.xyz_done=1'b0;
   ctr=1199990; valid=1;
   force dut.engines.sync_event=1'b1; @(negedge rclk);
   force dut.engines.sync_event=1'b0;
   if(kind==2) begin
     valid=0; write_reg(4,0);
   end else begin
     wait(dut.state==5);
     repeat(8) begin
       @(negedge rclk);
       if(dut.engines.sample_valid) $fatal(1,"postdeadline IQ entered DSP");
     end
   end
   if(kind==3) repeat(131200) @(negedge rclk);
   else repeat(900) @(negedge rclk);
   readw(8,word); if(word!==2) $fatal(1,"boundary case %d not frozen",kind);
   readw(12,word); if(word!==(kind==0 ? 1 : 0)) $fatal(1,"boundary case %d rows %d",kind,word);
   readw('h10,word); if(word!==(kind==3 ? 1 : 0)) $fatal(1,"boundary case %d drops %d",kind,word);
   readw('h34,word); if(word!==(kind>=2 ? 1 : 0)) $fatal(1,"boundary case %d partial %d",kind,word);
   readw('h28,word);
   if(kind==2 ? word>=1200000 : word!==1200000) $fatal(1,"boundary case %d wrong end %d",kind,word);
   if(kind==0) begin
      readw('h4000,word); if(word!==1199208) $fatal(1,"lost exact boundary event");
   end
   release dut.engines.sync_event; release dut.engines.sync_start; release dut.engines.info;
   if(kind==3) release dut.engines.xyz_done;
   write_reg(4,0); repeat(12) @(negedge rclk);
   valid=1;
 end endtask
