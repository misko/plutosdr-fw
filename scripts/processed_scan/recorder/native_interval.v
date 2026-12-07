// Per-row mean period from real, consecutive corrected timestamps and the
// tracker’s measured slot count. History includes uncommitted detections so
// an occupied recorder cannot silently turn a two-slot interval into one.
module native_interval(input clk,reset,event_valid,new_lock,accept,
    input [18:0] stamp,input [2:0] slots,
    output reg measured, output reg [31:0] period_low, output reg [1:0] missed,
    output reg signed [9:0] slip);
    reg have_previous;
    reg [18:0] previous, interval, nominal;
    reg classify, load;
    wire signed [19:0] difference=$signed({1'b0,interval})-$signed({1'b0,nominal});
    // The observed gate size bounds signed slip to ±511. Store the exact
    // Q16 result in BRAM instead of instantiating a run-time divider.
    (* rom_style="block" *) reg [31:0] period_table[0:4095];
    integer slot, encoded;
    reg signed [63:0] signed_slip;
    initial for(slot=1;slot<=4;slot=slot+1)
        for(encoded=0;encoded<1024;encoded=encoded+1) begin
            signed_slip=encoded>=512 ? encoded-1024 : encoded;
            period_table[(slot-1)*1024+encoded]=64'sd5242880000+signed_slip*64'sd65536/slot;
        end
    always @(posedge clk) if(load) period_low<=period_table[{missed,slip}];
    always @(posedge clk) begin
        classify<=0; load<=0;
        if(reset) begin
            have_previous<=0; measured<=0;
        end else begin
            if(event_valid) begin
                previous<=stamp; have_previous<=1;
                if(accept) begin
                    measured<=0;
                    classify<=have_previous && !new_lock && slots!=0 && slots<=4;
                    interval<=stamp-previous;
                    case (slots)
                        1: nominal<=80000; 2: nominal<=160000;
                        3: nominal<=240000; default: nominal<=320000;
                    endcase
                    missed<=slots-1'b1;
                end
            end
            // Bound by the shared detector’s coarse gate and timing search.
            // A larger correction suppresses these metrics for this interval.
            if(classify && difference>=-511 && difference<=511) begin
                slip<=difference[9:0]; load<=1;
            end
            if(load) measured<=1;
        end
    end
endmodule
