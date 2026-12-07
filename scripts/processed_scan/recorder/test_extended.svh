   readw('h38,v); if(v!==32'h53434e31) $fatal(1,"SCN1");
   readw('h3c,v); if(v!==15) $fatal(1,"readers");
   readw('h48,v); if(v!==96) $fatal(1,"capacity");
   readw('h4c,v); if(v!==32) $fatal(1,"stride");
   write_reg('h40,7); readw('h40,v); if(v!==0) $fatal(1,"invalid mode");
   write_reg('h44,6000001); readw('h44,v); if(v!==1200000) $fatal(1,"invalid dwell");
   write_reg('h40,2); write_reg('h44,6000000); write_reg(4,1);
   write_reg('h40,3); write_reg('h44,1200000); readw('h40,v); if(v!=2) $fatal(1,"active mode changed");
   readw('h44,v); if(v!=6000000) $fatal(1,"active dwell changed");
   repeat(102000)@(posedge rclk);
   readw(8,v); if(v!=6) $fatal(1,"96 rows did not auto seal");
   readw(12,v); if(v!=96) $fatal(1,"extended count");
   readw('h1000,v); if(v!=0) $fatal(1,"extended rows leaked via legacy aperture");
   for(j=0;j<96;j=j+1) begin
     readw('h4000+128*j+16,v); if(v!==32'h44550000) $fatal(1,"code5 zero value and mask row %d",j);
     readw('h4000+128*j+20,v); if(v!==32'hffff9abc) $fatal(1,"D24 row %d",j);
     readw('h4000+128*j+24,v); if(v!==32'h00010001) $fatal(1,"code5 checks");
     readw('h4000+128*j+28,v); if(v!==32'h00010001) $fatal(1,"D24 checks");
     readw('h4000+128*j+64,v); if(v!==32'hc1) $fatal(1,"ID metrics");
   end
   readw('h7000,v); if(v!==0) $fatal(1,"extended table range");
   write_reg(4,0); repeat(12)@(negedge rclk);
   // Exercise wraparound of the 23-bit deadline adder and sample-valid holes.
   @(negedge rclk);ctr=64'h1ff0000;valid=1;
   write_reg('h44,1200000);write_reg('h40,4);write_reg(4,1);
   repeat(500)@(posedge rclk);@(negedge rclk);valid=0;
   repeat(400)@(posedge rclk);@(negedge rclk);valid=1;
   repeat(1200300)@(posedge rclk);readw(8,v);if(v!==2) $fatal(1,"window did not seal");
   readw('h20,lo);readw('h24,hi);first={hi,lo};
   readw('h28,lo);readw('h2c,hi);last={hi,lo};
   if(last-first!=1200000) $fatal(1,"wrong native window %h/%h",first,last);
   readw(12,v); if(v<8 || v>10) $fatal(1,"missing edge rows");
   readw('h4000+2*4,v);if($signed(v)!=-32500) $fatal(1,"edge CFO");
   readw('h4000+4*4,v);if(v!==32'h23456789) $fatal(1,"phase low");
   readw('h4000+5*4,v);if(v!==1) $fatal(1,"phase high");
   readw('h4000+6*4,v);if(v!==1) $fatal(1,"rank");
   readw('h4000+7*4,v);if(v!==2) $fatal(1,"confirm");
   readw('h4000+8*4,v);if(v!==32'hffffffff) $fatal(1,"margin sentinel");
   readw('h4000+16*4,v);if(v!==32'hf9) $fatal(1,"edge metrics");
   readw('h4000+20*4,v);if(v!==1) $fatal(1,"period high");
   readw('h4000+22*4,v);if($signed(v)!=-3) $fatal(1,"slip");
   readw('h4000+24*4,v);if(v!==42240) $fatal(1,"support");
   readw('h4000+27*4,v);if(v!==192) $fatal(1,"exact");
   readw('h4000+28*4,v);if(v!==18) $fatal(1,"control");
   write_reg(4,0);repeat(12)@(negedge rclk);
   deadline_case(0); // fully supported event whose FFT finishes after deadline
   deadline_case(1); // support ends one native sample too late
   deadline_case(2); // explicit early stop
   deadline_case(3); // in-window computation stalls beyond the finite drain
   write_reg('h40,0);write_reg(4,1);repeat(2500)@(posedge rclk);write_reg(4,0);repeat(40)@(negedge aclk);
   readw('h50,v); if(v!==0) $fatal(1,"legacy frozen identity");
   readw('h1008,v); if($signed(v)!=-45000) $fatal(1,"legacy rearm");
   readw('h4000,v); if(v!==0) $fatal(1,"stale extended table");
   $display("SCN1 AXI test passed: exact native dwell across CE gaps and wrap, 96 rows, ID/edge fields, legacy restoration.");
