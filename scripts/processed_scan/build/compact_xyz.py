"""Share the exact unsigned 20/40-to-11 confidence ratio check in the compact XYZ engine."""

from compact_rom import once


def serialize_confidence(text):
    text = once(text, "PROD_PRIME=39;", "PROD_PRIME=39, RATIO_LOAD=40, RATIO_RUN=41;")
    begin = text.index("  function [36:0] times20")
    end = text.index("  wire decision=", begin)
    text = (
        text[:begin]
        + """  wire [31:0] scaled_projection=project(project_in);
  reg ratio_output, ratio_short, ratio_double, ratio_both;
  reg [2:0] ratio_piece;
  reg signed [6:0] ratio_carry;
  reg [31:0] ratio_left,ratio_right;
  // Compute (20 or 40)*left - 11*right from least to most significant
  // nibble. The signed carry after bit 31 decides the exact unsigned ratio.
  wire [9:0] x20=({6'd0,ratio_left[3:0]}<<4)+({6'd0,ratio_left[3:0]}<<2);
  wire [7:0] y11=({4'd0,ratio_right[3:0]}<<3)+({4'd0,ratio_right[3:0]}<<1)+ratio_right[3:0];
  wire signed [10:0] ratio_sum=$signed({1'b0,(ratio_double ? x20<<1 : x20)})
                               -$signed({3'b0,y11})+ratio_carry;
  wire good_phase=(mag_j!=0)&&(mag_s!=0)&&(j_re[31]==s_re[31])&&ratio_both;
"""
        + text[end:]
    )
    begin = text.index("  reg [35:0] med11j")
    end = text.index("  always @*", begin)
    text = (
        text[:begin]
        + """  reg [31:0] frame_median_j,frame_median_s;
  wire qualified=covered_now && score[65] && ratio_both;

"""
        + text[end:]
    )
    text = once(
        text,
        "mag_j<=new_x;state<=MAG_SAVE;",
        "mag_j<=new_x; ratio_output<=0;ratio_short<=0;state<=RATIO_LOAD;",
    )
    text = once(
        text,
        "med11j<=times11(med_j);med11s<=times11(med_s);",
        "frame_median_j<=med_j;frame_median_s<=med_s;",
    )
    text = once(
        text,
        "OUT_WAIT: state<=OUT_BIT;",
        """OUT_WAIT: begin ratio_output<=1;ratio_short<=0;state<=RATIO_LOAD;end
      RATIO_LOAD: begin
        ratio_left<=ratio_output ? (ratio_short ? score[31:0] : score[63:32])
                                 : (ratio_short ? s_proj : j_proj);
        ratio_right<=ratio_output ? (ratio_short ? frame_median_s : frame_median_j)
                                  : (ratio_short ? mag_s : mag_j);
        ratio_double<=!ratio_output && (!ratio_short || site>128);
        ratio_piece<=0;ratio_carry<=0;
        state<=RATIO_RUN;
      end
      RATIO_RUN: begin
        ratio_left<=ratio_left>>4;ratio_right<=ratio_right>>4;
        ratio_carry<=ratio_sum>>>4;ratio_piece<=ratio_piece+1'b1;
        if(ratio_piece==7) begin
          if(!ratio_short && !ratio_sum[10] && (!ratio_output || site>128)) begin
            ratio_short<=1;state<=RATIO_LOAD;
          end else begin
            ratio_both<=!ratio_sum[10];state<=ratio_output ? OUT_BIT : MAG_SAVE;
          end
        end
      end""",
    )
    return text
