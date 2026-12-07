// Every valid 5 MS/s epoch launches eight cycles of 32 quadrant correlations.
// The idle read supplies the old history for the next write. This schedules
// both the score and update through one synchronous-read block-memory port.
module edge_fingerprint(
    input clk, reset, upper, sample_valid, input [1:0] quadrant,
    input [63:0] sample_count, output reg score_valid, output reg [63:0] frame_start,
    output reg [8:0] exact_score, control_score
);
    `include "edge_coeff.vh"
    reg [4:0] phase, launch_phase;
    (* ram_style="block" *) reg [127:0] history[0:31];
    reg [127:0] line;
    reg [1:0] previous[0:21];
    reg [10:0] warm;
    reg [2:0] cycle;
    reg running, eligible;
    reg [63:0] start_hold;
    wire [1:0] difference=quadrant-previous[phase];
    wire [4:0] delay_phase={3'b0,cycle[2:1]}*5;
    wire [4:0] address=launch_phase>=delay_phase ? launch_phase-delay_phase :
                                                launch_phase+5'd22-delay_phase;
    always @(posedge clk) begin
        line<=history[running ? address : phase];
        if(sample_valid) history[phase]<={line[125:0],difference};
    end
    reg [2:0] fetched_cycle, counted_cycle;
    reg fetched, counted, emit;
    wire [63:0] samples=fetched_cycle[0] ? line[127:64] : line[63:0];
    wire [63:0] exact_ref=pilot_coeff({upper,1'b0,fetched_cycle});
    wire [63:0] roll_ref=pilot_coeff({upper,1'b1,fetched_cycle});

    // For differential quadrant d, real+imag and real-imag are each ±1.
    // Count the negative terms for each rotated template: nplus, nminus.
    // At 256 taps this gives real=256-nplus-nminus, imag=nminus-nplus.
    wire [31:0] minus_bit[0:3];
    genvar k,g,dir;
    generate for(k=0;k<32;k=k+1) begin : sign_bits
        wire [1:0] a=samples[2*k+:2]-exact_ref[2*k+:2];
        wire [1:0] b=samples[2*k+:2]-roll_ref[2*k+:2];
        assign minus_bit[0][k]=a[1];
        assign minus_bit[1][k]=a[1]^a[0];
        assign minus_bit[2][k]=b[1];
        assign minus_bit[3][k]=b[1]^b[0];
    end endgenerate
    function [2:0] pop6;
        input [5:0] x;
        integer i;
        begin
            pop6=0;
            for(i=0;i<6;i=i+1) pop6=pop6+x[i];
        end
    endfunction
    reg [8:0] total[0:3];
    generate for(dir=0;dir<4;dir=dir+1) begin : count_dir
        wire [35:0] padded={4'b0000,minus_bit[dir]};
        wire [2:0] group[0:5];
        reg [4:0] a,b;
        for(g=0;g<6;g=g+1) begin : pop
            assign group[g]=pop6(padded[g*6+:6]);
        end
        always @(posedge clk) begin
            a<=group[0]+group[1]+group[2];
            b<=group[3]+group[4]+group[5];
            if(counted)
                total[dir]<=(counted_cycle==0 ? 9'd0 : total[dir])+a+b;
        end
    end endgenerate
    function [8:0] norm;
        input [8:0] p,m;
        reg signed [9:0] re,im;
        reg [8:0] x,y;
        begin
            re=10'sd256-$signed({1'b0,p})-$signed({1'b0,m});
            im=$signed({1'b0,m})-$signed({1'b0,p});
            x=re[9] ? -re : re; y=im[9] ? -im : im;
            norm=x>y ? x+(y>>1) : y+(x>>1);
        end
    endfunction
    always @(posedge clk) begin
        score_valid<=0;
        fetched<=running; fetched_cycle<=cycle;
        counted<=fetched; counted_cycle<=fetched_cycle;
        emit<=counted && counted_cycle==7;
        if(reset) begin
            phase<=0; warm<=0; running<=0; cycle<=0; fetched<=0; counted<=0; emit<=0; eligible<=0;
        end else begin
            if(sample_valid) begin
                previous[phase]<=quadrant;
                launch_phase<=phase;
                phase<=phase==21 ? 0 : phase+1'b1;
                running<=1; cycle<=0;
                if(warm<1600) warm<=warm+1'b1;
                eligible<=warm>=1580;
                start_hold<=sample_count-64'd18960;
            end else if(running) begin
                cycle<=cycle+1'b1;
                if(cycle==7) running<=0;
            end
            if(emit && eligible) begin
                frame_start<=start_hold;
                exact_score<=norm(total[0],total[1]); control_score<=norm(total[2],total[3]);
                score_valid<=1;
            end
        end
    end
endmodule
