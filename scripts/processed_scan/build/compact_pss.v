
module pss_taps_sum #(parameter LAG=1) (
    input clk, ce, input signed [11:0] value, input [71:0] h,
    output signed [17:0] result);
    wire signed [11:0] t1=h[11:0], t2=h[23:12], t3=h[35:24], t4=h[47:36], t5=h[59:48], t6=h[71:60];
    reg signed [12:0] a,b,c,e;
    reg signed [13:0] x,y;
    reg signed [15:0] q;
    generate if(LAG==1) begin
        always @(posedge clk) if(ce) begin
            a<=value+t1; b<=t2+t3; c<=t4+t5; e<=-t6;
            x<=a+b; y<=c+e; q<=x+y;
        end
    end else begin
        always @(posedge clk) if(ce) begin
            a<=value+t1; b<=t2-t3; x<=a+b; q<=x;
        end
    end endgenerate
    assign result={q,2'b0};
endmodule

module sync_pss(input clk,ce,id_mode,ipos,qpos,output signed [17:0] r1,i1,r4,i4);
    wire signed [7:0] mr,mi;
    sync_pss_match match(clk,ce,id_mode,ipos,qpos,mr,mi);
    // All four products are exact multiples of four. A matched complex
    // sign pair satisfies |mr/2|+|mi/2| <= 32, hence each divided
    // lag product fits twelve signed bits, including the +1024 endpoint.
    // Every row holds the 32-sample residue's previous 1..6 lag taps.
    (* ram_style="block" *) reg [271:0] taps[0:31];
    reg [271:0] old;
    reg [4:0] row=0;
    wire [55:0] m=old[55:0];
    wire [71:0] r1h=old[127:56], i1h=old[199:128];
    wire [35:0] r4h=old[235:200], i4h=old[271:236];
    wire signed [14:0] pr1,pi1,pr4,pi4;
    sync_lag_product p1(clk,ce,mr,mi,{m[13:7],1'b0},{m[6:0],1'b0},pr1,pi1);
    sync_lag_product p4(clk,ce,mr,mi,{m[55:49],1'b0},{m[48:42],1'b0},pr4,pi4);
    always @(posedge clk) if(ce) begin
        old<=taps[row+5'd1];
        taps[row]<={i4h[23:0],pi4[13:2],r4h[23:0],pr4[13:2],
                    i1h[59:0],pi1[13:2],r1h[59:0],pr1[13:2],
                    m[41:0],mr[7:1],mi[7:1]};
        row<=row+1'b1;
    end
    pss_taps_sum #(1) a1r(clk,ce,pr1[13:2],r1h,r1);
    pss_taps_sum #(1) a1i(clk,ce,pi1[13:2],i1h,i1);
    pss_taps_sum #(4) a4r(clk,ce,pr4[13:2],{36'b0,r4h},r4);
    pss_taps_sum #(4) a4i(clk,ce,pi4[13:2],{36'b0,i4h},i4);
endmodule
