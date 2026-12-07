module test_interval;
  reg clk=0,reset=1,evt=0,newlock=0,accept=0;
  reg [18:0] time0=500000; reg [2:0] slots=0;
  wire measured; wire [31:0] low; wire [1:0] missed; wire signed [9:0] slip;
  always #1 clk=~clk;
  native_interval dut(clk,reset,evt,newlock,accept,time0,slots,measured,low,missed,slip);
  task observe(input [2:0] n,input integer move,input cold,input chosen,input valid0);
  reg [63:0] target;
  begin
    @(negedge clk);time0=time0+n*80000+move;slots=n;newlock=cold;accept=chosen;evt=1;
    @(negedge clk);evt=0;accept=0;repeat(35)@(negedge clk);
    target=64'sd5242880000+($signed(move)*64'sd65536/$signed({1'b0,n}));
    if(chosen && (measured!==valid0 || (valid0 &&
       (low!==target[31:0] || missed!=n-1 || $signed(slip)!=move)))) $fatal(1,"bad interval n=%d move=%d, got=%d want=%d",n,move,low,target[31:0]);
  end endtask
  initial begin
    repeat(4)@(negedge clk);reset=0;
    observe(1, 0, 1,1,0); observe(1,3,0,1,1); observe(3,-5,0,1,1);
    observe(4,511,0,1,1); observe(3,8,0,1,1); observe(1,-512,0,1,0);
    observe(2,0,0,0,0); observe(2,-3,0,1,1); observe(1,0,1,1,0);
    $display("native mean period, gap count, slip, reacquire and wrap passed");$finish;
  end
endmodule
