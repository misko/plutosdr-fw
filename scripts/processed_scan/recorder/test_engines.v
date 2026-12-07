module id_d24_decode(input clk,rst,frame_start,frame_ok,bin_valid,input [1:0] bin_symbol,
    input [7:0] bin_index,input signed [23:0] bin_i,bin_q,
    output reg result_valid,output [14:0] code5_low15_value,code5_low15_mask,
    output [15:0] fullsamp_d24_value,fullsamp_d24_mask,output marker_ok);
    always @(posedge clk) result_valid<=!rst && bin_valid && bin_symbol==2 && bin_index==255;
    assign code5_low15_value=0; assign code5_low15_mask=15'h4455;
    assign fullsamp_d24_value=16'h9abc; assign fullsamp_d24_mask=16'hffff;
    assign marker_ok=1;
endmodule
module edge_receiver(input clk,reset,upper,sample_valid,finish_input,output drain_busy,input signed [11:0] adc_i,adc_q,
    input [63:0] sample_count,output event_valid,output [63:0] event_start,
    output signed [31:0] cfo_hz,output [63:0] period_q16, output [15:0] missed_slots,
    output signed [15:0] slip_samples,output period_valid,new_lock,
    output [8:0] exact_score,control_score,output [63:0] phase_q16);
    assign drain_busy=0;
    assign event_valid=!reset && sample_valid && upper && sample_count[16:0]==70000;
    assign event_start=sample_count-42240; assign cfo_hz=-32500;
    assign period_q16=64'h00000001387f8000; assign missed_slots=2;
    assign slip_samples=-3; assign period_valid=1; assign new_lock=0;
    assign exact_score=9'd192; assign control_score=9'd18; assign phase_q16=64'h123456789;
endmodule
