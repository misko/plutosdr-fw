// Signed 16-bit full-turn angle of a retained complex lag product.
// Vectoring uses a range-reduced upper/lower half plane and enough guard
// bits for the CORDIC gain. The extra fractional bits preserve small vectors.
module sync_angle(input clk,input rst,input start,input signed [17:0] re,im,
                  output reg done,output reg signed [15:0] angle);
  reg [4:0] iter;
  reg busy;
  reg signed [24:0] x,y;
  reg signed [15:0] z;
  wire signed [24:0] rx={{2{re[17]}},re,5'b0};
  wire signed [24:0] ry={{2{im[17]}},im,5'b0};
  reg [15:0] az;
  always @* begin
   case(iter)
    0:az=8192;1:az=4836;2:az=2555;3:az=1297;
    4:az=651;5:az=326;6:az=163;7:az=81;
    8:az=41;9:az=20;10:az=10;11:az=5;
    12:az=3;13:az=1;14:az=1;default:az=0;
   endcase
  end
  always @(posedge clk) begin
    done<=0;
    if(rst) busy<=0;
    else if(start) begin
      x<=re[17]?-rx:rx; y<=re[17]?-ry:ry;
      z<=re[17]?16'h8000:0; iter<=0; busy<=1;
    end else if(busy) begin
      if(y[24]) begin x<=x-(y>>>iter); y<=y+(x>>>iter); z<=z-az; end
      else begin x<=x+(y>>>iter); y<=y-(x>>>iter); z<=z+az; end
      if(iter==15) begin done<=1; busy<=0; angle<=z; end
      else iter<=iter+1'b1;
    end
  end
endmodule
