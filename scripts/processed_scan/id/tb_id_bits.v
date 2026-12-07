`timescale 1ns/1ps
module tb_id_bits;
    reg clk=0,rst=1,start=0,ok=1,valid=0;
    reg [1:0] symbol=0;
    reg [7:0] index=0;
    reg signed [23:0] i=0,q=0;
    wire done,marker,ca,fa,cc,fc;
    wire [14:0] cv,cm;
    wire [15:0] fv,fm;
    always #4 clk=~clk;
    id_d24_decode dut(.clk(clk),.rst(rst),.frame_start(start),.frame_ok(ok),
        .bin_valid(valid),.bin_symbol(symbol),.bin_index(index),.bin_i(i),.bin_q(q),
        .result_valid(done),.code5_low15_value(cv),.code5_low15_mask(cm),
        .fullsamp_d24_value(fv),.fullsamp_d24_mask(fm),.marker_ok(marker),
        .code5_abstain(ca),.fullsamp_abstain(fa),.code5_conditional(cc),.fullsamp_conditional(fc));
    `include "id_d24_geometry.vh"
    localparam [10:0] MARK=11'h600;
    localparam [15:0] WORD=16'h9231;
    integer n,s,k,site,polarity,qr,qi,rotation;
    task run_case;
        input integer test;
        input [14:0] exp_cv,exp_cm;
        input [15:0] exp_fv,exp_fm;
        input exp_marker;
        begin
            @(negedge clk); start=1; ok=(test!=5); valid=0;
            @(negedge clk); start=0;
            for(s=1;s<=2;s=s+1) for(n=0;n<256;n=n+1) begin
                k=(n<128 ? n : n-256)-71;
                site=k+84; symbol=s; index=n; valid=1; i=0; q=0;
                if(site>=0 && site<27) begin
                    if(s==1) i=1000;
                    else begin
                        // At absolute polarity 0, fullsamp favors one for positive Re.
                        // Marker signs run in the opposite direction to decoded bits.
                        if(site<11) polarity=MARK[site] ? 1 : -1;
                        else polarity=WORD[site-11] ? 1 : -1;
                        if(test==2 && site==1) polarity=-polarity;
                        if(test==3 && site==26) valid=0;
                        if(test==4 && site==14) polarity=0;
                        if(test==6 && site==10) valid=0;
                        qr=(test==1 ? 0 : polarity*500);
                        qi=(test==1 ? polarity*500 : 0);
                        rotation=QUARTER_TURNS[2*site+:2];
                        case(rotation)
                            0: begin i=qr; q=qi; end
                            1: begin i=qi; q=-qr; end
                            2: begin i=-qr; q=-qi; end
                            3: begin i=-qi; q=qr; end
                        endcase
                    end
                end
                @(negedge clk);
            end
            valid=0;
            wait(done); @(negedge clk);
            if ({cv,cm,fv,fm,marker,ca,fa,cc,fc} !==
                {exp_cv,exp_cm,exp_fv,exp_fm,exp_marker,(exp_cm==0),(exp_fm==0),
                 (exp_cm!=0),(exp_fm!=0)})
                $fatal(1,"case %d got cv=%h cm=%h fv=%h fm=%h marker=%b",test,cv,cm,fv,fm,marker);
        end
    endtask
    initial begin
        repeat(3) @(negedge clk); rst=0;
        run_case(0,WORD[14:0],15'h7fff,WORD,16'hffff,1);
        run_case(1,WORD[14:0],15'h7fff,0,0,1);
        run_case(2,0,0,WORD,16'hffff,0);
        run_case(3,WORD[14:0],15'h7fff,WORD & 16'h7fff,16'h7fff,1);
        run_case(4,WORD[14:0] & 15'h7ff7,15'h7ff7,WORD & 16'hfff7,16'hfff7,1);
        run_case(5,0,0,0,0,0);
        run_case(6,0,0,WORD,16'hffff,0);
        $display("PASS 7 D24 bit, confidence and abstention controls");
        $finish;
    end
    initial begin #500000; $fatal(1,"timeout"); end
endmodule
