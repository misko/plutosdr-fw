// Per-frame medians of two lists of up to 256 unsigned magnitudes. Both lists
// are captured at full rate; their rank searches share the same read datapath.
module xyz_bit_median(
 input clk, input rst, input start,
 input push, input [31:0] j_mag, input [31:0] s_mag, input finish,
 output reg done, output reg [31:0] median_j, output reg [31:0] median_s
);
 localparam COLLECT=0, SEARCH=1, DECIDE=2, PREDECESSOR=3, RESULT=4;
 reg [2:0] state;
 reg channel, valid;
 reg [8:0] count, issued, below;
 reg [31:0] best, bit_select, predecessor;
 wire [8:0] rank = count >> 1;
 wire accept = (state==COLLECT) && push && (count<256);
 wire [8:0] final_count = count + {8'b0,accept};
 wire reading = (state==SEARCH || state==PREDECESSOR) && issued<count;

 // The two write addresses always differ. In the search pass port A changes
 // to read mode and addresses one channel at a time on this same BRAM.
 (* ram_style="block" *) reg [31:0] ram [0:511];
 wire [8:0] addr_a = state==COLLECT ? {count[7:0],1'b0} : {issued[7:0],channel};
 reg [31:0] data;
 always @(posedge clk) begin
  if (accept && !rst && !start) ram[addr_a] <= j_mag;
  if (reading) data <= ram[addr_a];
 end
 always @(posedge clk) begin
  if (accept && !rst && !start) ram[{count[7:0],1'b1}] <= s_mag;
 end

 wire [31:0] candidate = best | bit_select;
 wire less = data < candidate;
 // In the predecessor pass bit_select is zero, so candidate is the exact upper
 // median. If fewer than rank samples are smaller, the central values tie.
 wire [31:0] lower = (!count[0] && below==rank) ? predecessor : best;
 wire [32:0] central_sum = {1'b0,best} + {1'b0,lower};

 always @(posedge clk) begin
  done <= 0;
  valid <= reading;
  if (rst || start) begin
   state<=COLLECT;count<=0;valid<=0;issued<=0;
   channel<=0;median_j<=0;median_s<=0;
  end else case(state)
   COLLECT: begin
    count<=final_count;
    if (finish) begin
     if (final_count==0) begin median_j<=0;median_s<=0;done<=1;end
     else begin
      channel<=0;issued<=0;below<=0;best<=0;bit_select<=32'h80000000;
      state<=SEARCH;
     end
    end
   end
   SEARCH,PREDECESSOR: begin
    if (reading) issued<=issued+1'b1;
    if (valid) begin
     below<=below+less;
     if(state==PREDECESSOR && less && data>predecessor) predecessor<=data;
     if(!reading) state<=state==SEARCH ? DECIDE : RESULT;
    end
   end
   DECIDE: begin
    if(below<=rank) best<=candidate;
    issued<=0;below<=0;
    bit_select<=bit_select>>1;
    if(bit_select!=1) state<=SEARCH;
    else if(count[0]) state<=RESULT;
    else begin predecessor<=0;state<=PREDECESSOR;end
   end
   RESULT: begin
    if(channel) begin median_s<=central_sum[32:1];done<=1;state<=COLLECT;end
    else begin
     median_j<=central_sum[32:1];
     channel<=1;issued<=0;below<=0;best<=0;bit_select<=32'h80000000;
     state<=SEARCH;
    end
   end
   default: state<=COLLECT;
  endcase
 end
endmodule
