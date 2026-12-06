/* Sliding sign-matched 32-sample PSS detector. All time offsets count
 * accepted RX samples. x==0 has positive sign, matching the integer model. */
module sync_pss_match #(
  parameter [31:0] RE_POS = 32'hc09cde19,
  parameter [31:0] IM_POS = 32'had238344
) (
  input clk, input ce, input ipos, input qpos,
  output signed [7:0] mr, output signed [7:0] mi
);
  reg [31:0] ih, qh;
  always @(posedge clk) if (ce) begin
    ih <= {ih[30:0], ipos};
    qh <= {qh[30:0], qpos};
  end
  wire [63:0] br, bi;
  genvar k;
  generate for (k=0;k<32;k=k+1) begin: taps
    assign br[2*k]   = ~(ih[31-k] ^ RE_POS[k]);
    assign br[2*k+1] = ~(qh[31-k] ^ IM_POS[k]);
    assign bi[2*k]   = ~(qh[31-k] ^ RE_POS[k]);
    assign bi[2*k+1] =   ih[31-k] ^ IM_POS[k];
  end endgenerate
  sync_match_pop ar(clk,ce,br,mr);
  sync_match_pop ai(clk,ce,bi,mi);
endmodule

module sync_match_pop(input clk, input ce, input [63:0] b, output signed [7:0] result);
  reg [2:0] s4 [0:15];
  reg [3:0] s8 [0:7];
  reg [4:0] s16 [0:3];
  reg [5:0] s32 [0:1];
  reg [6:0] s64;
  integer i;
  always @(posedge clk) if(ce) begin
    for(i=0;i<16;i=i+1) s4[i] <= b[i*4]+b[i*4+1]+b[i*4+2]+b[i*4+3];
    for(i=0;i<8;i=i+1) s8[i] <= s4[2*i]+s4[2*i+1];
    for(i=0;i<4;i=i+1) s16[i] <= s8[2*i]+s8[2*i+1];
    for(i=0;i<2;i=i+1) s32[i] <= s16[2*i]+s16[2*i+1];
    s64 <= s32[0]+s32[1];
  end
  assign result = {s64,1'b0} - 8'd64;
endmodule

// At output time t the 32nd previous CE value is q. No reset on
// delay memories; top-level admission waits for a complete fresh history.
module sync_delay32 #(parameter W=1)(input clk,input ce,input [W-1:0] d, output [W-1:0] q);
  genvar k;
  generate for(k=0;k<W;k=k+1) begin: bits
    (* shreg_extract="yes" *) reg [31:0] sr;
    always @(posedge clk) if(ce) sr <= {sr[30:0],d[k]};
    assign q[k] = sr[31];
  end endgenerate
endmodule

module sync_lag_product(input clk,input ce,input signed [7:0] ar,ai,br,bi,
                        output reg signed [14:0] re,im);
  // Keep these eight parallel multiplies in DSP48s on the small Zynq.
  (* use_dsp="yes" *) reg signed [15:0] rr,ii,ir,ri;
  always @(posedge clk) if (ce) begin
    rr <= ar*br;
    ii <= ai*bi;
    ir <= ai*br;
    ri <= ar*bi;
    re <= rr+ii;
    im <= ir-ri;
  end
endmodule

// Accumulate shared current-versus-delayed block products at symbol offsets.
// PSS block zero is sign-inverted. LAG=1 => six positive + one negative.
// LAG=4 => three positive + one negative.
module sync_lag_acc #(parameter LAG=1)(
 input clk,input ce,input signed [14:0] d,output reg signed [17:0] q);
  wire signed [14:0] h[0:6];
  assign h[0]=d;
  genvar j;
  generate for(j=1;j<8-LAG;j=j+1) begin: taps
    sync_delay32 #(.W(15)) del(clk,ce,h[j-1],h[j]);
  end endgenerate
  reg signed [15:0] a,b,c,e;
  reg signed [16:0] x,y;
  generate if(LAG==1) begin: l1
    always @(posedge clk) if(ce) begin
      a<=h[0]+h[1]; b<=h[2]+h[3]; c<=h[4]+h[5]; e<=-h[6];
      x<=a+b; y<=c+e; q<=x+y;
    end
  end else begin: l4
    always @(posedge clk) if(ce) begin
      a<=h[0]+h[1]; b<=h[2]-h[3]; x<=a+b; q<=x;
    end
  end endgenerate
endmodule

module sync_pss(
 input clk,input ce,input ipos,input qpos,
 output signed [17:0] r1,i1,r4,i4
);
  wire signed [7:0] mr,mi;
  sync_pss_match match(clk,ce,ipos,qpos,mr,mi);
  wire [15:0] mh[0:4];
  assign mh[0]={mr,mi};
  genvar j;
  generate for(j=1;j<=4;j=j+1) begin: delays
    sync_delay32 #(.W(16)) del(clk,ce,mh[j-1],mh[j]);
  end endgenerate
  wire signed [14:0] pr1,pi1,pr4,pi4;
  sync_lag_product p1(clk,ce,mr,mi,mh[1][15:8],mh[1][7:0],pr1,pi1);
  sync_lag_product p4(clk,ce,mr,mi,mh[4][15:8],mh[4][7:0],pr4,pi4);
  sync_lag_acc #(.LAG(1)) a1r(clk,ce,pr1,r1);
  sync_lag_acc #(.LAG(1)) a1i(clk,ce,pi1,i1);
  sync_lag_acc #(.LAG(4)) a4r(clk,ce,pr4,r4);
  sync_lag_acc #(.LAG(4)) a4i(clk,ce,pi4,i4);
endmodule
