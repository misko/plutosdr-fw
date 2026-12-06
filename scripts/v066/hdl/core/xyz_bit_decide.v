// FULLSAMP07 D24 receiver. One transaction consists of the three geometrically
// corrected, unnormalised 256-point FFTs at the qualified 60 MS/s tuning.
// All state, including the preamble fit and the two medians, is per frame.
module xyz_bit_decide (
  input clk, rst, start, input signed [31:0] cfo_hz,
  input bin_valid, input [1:0] bin_symbol, input [7:0] bin_index,
  input signed [23:0] bin_i, bin_q,
  output reg done, output [63:0] x_bits,x_mask,y_bits,y_mask,z_bits,z_mask
);
  localparam IDLE=0, LOAD=1, PRE_ADDR=2, PRE_CALC=3, PRE_SAVE=4,
    WIN_INIT=5, WIN_START=6, WIN_PRIME=7, WIN_ADD=8, AVG_A=9, AVG_B=10,
    LS_A=11, LS_B=12, LS_C=13, LS_END=14, DIV_SETUP=15, DIV_RUN=16,
    GAIN_SQ=17, GAIN_SAVE=18, PROD_ADDR=19, PROD_WAIT=20, JOINT_C=21,
    JOINT_DEN=22, JOINT_DIV_SETUP=23, JOINT_DIV=24, JOINT_SCALE=25,
    PRODUCT_S=26, PRODUCT_J=27, MAG_INIT=28, MAG_ROT=29, MAG_SAVE=30,
    NEXT_PROD=31, MEDIAN_WAIT=32, OUT_ADDR=33, OUT_WAIT=34, OUT_BIT=35,
    EMIT=36, PRE_NORM=37, DIV_COMPONENT=38;
  reg [5:0] state;
  reg [7:0] k, tap, lo, hi, narrow_lo, narrow_hi;
  reg [4:0] iter;
  reg signed [33:0] offset;
  reg [7:0] band_lo,band_hi;
  reg [2:0] component;
  reg [23:0] peak;
  reg [4:0] normal_shift;
  wire [23:0] abs_bin_i = bin_i[23] ? -bin_i : bin_i;
  wire [23:0] abs_bin_q = bin_q[23] ? -bin_q : bin_q;

  // Shift right only when necessary. Preserves one LSB on quiet bins.
  function [4:0] block_shift(input [23:0] mask);
    integer n;
    begin
      block_shift = 0;
      for (n=13; n<24; n=n+1)
        if (mask[n]) block_shift = n-12;
    end
  endfunction
  (* ram_style="block" *) reg [47:0] fft_p[0:255],fft_s[0:255],fft_d[0:255];
  reg [47:0] fp,fs,fd;
  wire [7:0] write_addr=bin_index^8'h80;
  always @(posedge clk) begin
    if (bin_valid && state==LOAD) begin
      case (bin_symbol)
        0: fft_p[write_addr] <= {bin_i,bin_q};
        1: fft_s[write_addr] <= {bin_i,bin_q};
        2: fft_d[write_addr] <= {bin_i,bin_q};
      endcase
    end
    fp<=fft_p[k]; fs<=fft_s[k]; fd<=fft_d[k];
  end
  wire [55:0] geom;
  xyz_bit_geometry geometry(k,geom);
  wire signed [13:0] ps_i=geom[55:42], ps_q=geom[41:28];
  wire [13:0] ps_energy=geom[27:14];
  wire [1:0] s_phase=geom[13:12],d_phase=geom[10:9];
  wire is_data=geom[11], descr=geom[0];
  wire [7:0] site=geom[8:1];  // zero = no XYZ, else axis*64+bit+1
  function signed [15:0] norm16(input signed [23:0] v);
    norm16=v >>> normal_shift;
  endfunction
  function signed [15:0] quadrant_i(input signed [15:0] i,q,input [1:0] quadrant);
    begin case(quadrant)
      0:quadrant_i=i; 1:quadrant_i=-q; 2:quadrant_i=-i; 3:quadrant_i=q;
    endcase end
  endfunction
  function signed [15:0] quadrant_q(input signed [15:0] i,q,input [1:0] quadrant);
    begin case(quadrant)
      0:quadrant_q=q; 1:quadrant_q=i; 2:quadrant_q=-q; 3:quadrant_q=-i;
    endcase end
  endfunction
  reg signed [15:0] pi,pq,si,sq,di,dq;
  reg signed [23:0] selected_sample;
  always @* case(component)
    0:selected_sample=fp[47:24]; 1:selected_sample=fp[23:0];
    2:selected_sample=fs[47:24]; 3:selected_sample=fs[23:0];
    4:selected_sample=fd[47:24]; default:selected_sample=fd[23:0];
  endcase
  wire signed [15:0] normalized=norm16(selected_sample);
  // Twice the carrier offset (half-Hz units). The coverage bounds include
  // the pinned 400 kHz guard and half one 234375 Hz carrier cell.
  wire available = offset >= -34'sd47887753 && offset <= 34'sd49406129;
  // k=55..58 are the four SSS DC nulls separating contiguous smoothing runs.
  wire s_valid = k<55 || k>58;
  wire covered_now=band_lo<=k && k<=band_hi && s_valid;

  // Precomputed per-tone inputs for window sums (SSS channel, PSS matched
  // term, PSS power, phase-corrected data); one synchronous BRAM read per tap.
  (* ram_style="block" *) reg [113:0] wave_mem[0:255];
  reg [113:0] wave;
  reg [7:0] wave_addr;
  wire signed [15:0] ws_i=wave[113:98],ws_q=wave[97:82];
  wire signed [17:0] wc_i=wave[81:64],wc_q=wave[63:46];
  wire [13:0] we=wave[45:32];
  wire signed [15:0] wd_i=wave[31:16],wd_q=wave[15:0];
  always @(posedge clk) wave<=wave_mem[wave_addr];

  reg signed [24:0] hs_i,hs_q,cs_i,cs_q,short_i,short_q;
  reg [23:0] esum;
  reg signed [17:0] center_ci,center_cq;
  reg [13:0] center_e;
  reg signed [15:0] center_di,center_dq;
  wire [7:0] long_n=hi-lo+1'b1, short_n=narrow_hi-narrow_lo+1'b1;
  wire [16:0] recip_l,recip_s;
  xyz_bit_recip rlong(long_n,recip_l), rshort(short_n,recip_s);
  reg signed [17:0] hl_i,hl_q,cl_i,cl_q,ht_i,ht_q;
  reg [14:0] el;
  reg signed [48:0] n_i,n_q,den;
  reg signed [24:0] h2;
  reg signed [36:0] nterm_i,nterm_q;
  reg signed [17:0] gain_i,gain_q;
  reg [21:0] gain2;
  reg divide_imag, negative;
  reg [49:0] remainder,div_d;
  reg [15:0] quotient;
  wire signed [48:0] fit_component=divide_imag?n_q:n_i;
  wire [49:0] abs_fit=fit_component[48]?-fit_component:fit_component;
  wire [50:0] global_diff={1'b0,remainder}-{1'b0,div_d};
  wire [15:0] qnext={quotient[14:0],~global_diff[50]};
  wire signed [17:0] signed_qnext=negative ? -$signed({1'b0,qnext}):$signed({1'b0,qnext});

  // The same four pipelined multipliers serve all complex rotations, window
  // normalization, the global fit, channel combining and matched filtering.
  reg signed [24:0] a0,a1,a2,a3;
  reg signed [17:0] b0,b1,b2,b3;
  reg signed [42:0] m0,m1,m2,m3;
  always @(posedge clk) begin
    m0<=a0*b0; m1<=a1*b1; m2<=a2*b2; m3<=a3*b3;
  end
  function signed [17:0] avg(input signed [42:0] prod);
    avg=(prod+43'sd32768)>>>16;
  endfunction

  // Cached long/short channel references, local PSS term/energy and data for
  // the second pass. Inactive rows are skipped with the frame coverage map.
  (* ram_style="block" *) reg [154:0] chan_mem[0:255];
  reg [154:0] channel;
  always @(posedge clk) channel<=chan_mem[k];
  wire signed [17:0] l_i=channel[154:137],l_q=channel[136:119];
  wire signed [17:0] c_i=channel[118:101],c_q=channel[100:83];
  wire signed [17:0] t_i=channel[82:65],t_q=channel[64:47];
  wire [14:0] e_avg=channel[46:32];
  wire signed [15:0] data_i=channel[31:16],data_q=channel[15:0];

  reg signed [24:0] joint_num_i,joint_num_q;
  reg [24:0] joint_den,joint_rem;
  reg [16:0] rq;
  wire [16:0] recip_next = {rq[15:0],joint_rem>=joint_den};
  reg signed [17:0] j_i,j_q;
  // Product projection and magnitude must use identical CORDIC gain units.
  reg signed [31:0] s_re,s_im,j_re,j_im;
  // Both readers and both coordinates use a single barrel shifter and adder.
  // The second half of a rotation still consumes the old x and y.
  reg signed [33:0] cx,cy,new_x;
  reg second_reader,second_half;
  reg [31:0] mag_s,mag_j,project_in;
  wire signed [33:0] shift_input=second_half?cx:cy;
  wire signed [33:0] add_base=second_half?cy:cx;
  wire signed [33:0] shift_value=shift_input>>>iter;
  wire subtract=second_half^cy[33];
  wire signed [33:0] add_result=add_base+(shift_value^{34{subtract}})+subtract;
  function [31:0] abs32(input signed [31:0] x);
    abs32=x[31]?-x:x;
  endfunction
  reg [31:0] s_proj,j_proj;
  // 1686/1024 approximates the 14-stage CORDIC magnitude gain (1.646760254).
  function [31:0] project(input [31:0] m);
    reg [42:0] scaled;
    begin scaled=m*11'd1686; project=(scaled+512)>>10; end
  endfunction
  function [36:0] times20(input [31:0] a);
    times20=({5'b0,a}<<4)+({5'b0,a}<<2);
  endfunction
  function [35:0] times11(input [31:0] a);
    times11=({4'b0,a}<<3)+({4'b0,a}<<1)+a;
  endfunction
  wire [31:0] scaled_projection=project(project_in);
  wire [36:0] je20=times20(j_proj),se20=times20(s_proj);
  wire [35:0] jr11=times11(mag_j),sr11=times11(mag_s);
  wire good_phase=(mag_j!=0)&&(mag_s!=0)&&(j_re[31]==s_re[31])
      &&(({1'b0,je20}<<1)>=jr11)
      &&((site<=128)?(se20>=sr11):(({1'b0,se20}<<1)>=sr11));
  wire decision=(~j_re[31])^descr;
  reg med_finish;
  wire med_done;
  wire [31:0] med_j,med_s;
  wire med_push=state==MAG_SAVE;
  xyz_bit_median med(.clk(clk),.rst(rst),.start(start),.push(med_push),
    .j_mag(mag_j),.s_mag(mag_s),.finish(med_finish),
    .done(med_done),.median_j(med_j),.median_s(med_s));
  (* ram_style="block" *) reg [65:0] score_mem[0:255];
  reg [65:0] score;
  always @(posedge clk) score<=score_mem[k];
  reg [191:0] values, masks;
  assign {z_bits,y_bits,x_bits}=values;
  assign {z_mask,y_mask,x_mask}=masks;
  reg [35:0] med11j,med11s;
  wire qualified=covered_now&&score[65]&&times20(score[63:32])>=med11j
       && (site<=128||times20(score[31:0])>=med11s);

  always @* begin
    a0=0;a1=0;a2=0;a3=0;b0=0;b1=0;b2=0;b3=0;
    case(state)
      PRE_CALC: begin a0=pi;b0=ps_i; a1=pq;b1=ps_q;
        a2=pq;b2=ps_i; a3=pi;b3=ps_q; end
      AVG_A: begin a0=hs_i;a1=hs_q;a2=cs_i;a3=cs_q;
        b0=$signed({1'b0,recip_l});b1=b0;b2=b0;b3=b0;end
      AVG_B: begin a0=short_i;a1=short_q;a2=$signed({1'b0,esum});
        b0=$signed({1'b0,recip_s});b1=b0;b2=$signed({1'b0,recip_l});end
      LS_A: begin a0=hl_i;b0=center_ci;a1=hl_q;b1=center_cq;
        a2=hl_i;b2=center_cq;a3=hl_q;b3=center_ci; end
      LS_B: begin a0=hl_i;b0=hl_i; a1=hl_q;b1=hl_q;end
      LS_C: begin a0=(m0+m1+8)>>>4; b0=$signed({1'b0,center_e});end
      GAIN_SQ: begin a0=gain_i;b0=gain_i;a1=gain_q;b1=gain_q;end
      JOINT_C: begin a0=c_i;b0=gain_i;a1=c_q;b1=gain_q;
        a2=c_q;b2=gain_i;a3=c_i;b3=gain_q;end
      JOINT_DEN: begin a0=$signed({1'b0,gain2});b0=$signed({1'b0,e_avg});end
      JOINT_SCALE: begin a0=joint_num_i;a1=joint_num_q;
        b0=$signed({1'b0,rq});b1=b0;end
      PRODUCT_S: begin a0=data_i;b0=t_i;a1=data_q;b1=t_q;
        a2=data_q;b2=t_i;a3=data_i;b3=t_q;end
      PRODUCT_J: begin a0=data_i;b0=j_i;a1=data_q;b1=j_q;
        a2=data_q;b2=j_i;a3=data_i;b3=j_q;end
    endcase
  end

  function [7:0] max8(input [7:0] a,b); max8=a>b?a:b; endfunction
  function [7:0] min8(input [7:0] a,b); min8=a<b?a:b; endfunction
  wire [7:0] run_lo = k>58 ? max8(8'd59,band_lo) : band_lo;
  wire [7:0] run_hi = k<55 ? min8(8'd54,band_hi) : band_hi;
  wire [7:0] clip_lo=max8(run_lo,k<64?8'd0:k-8'd64);
  wire [7:0] clip_hi=min8(run_hi,k>191?8'd255:k+8'd64);
  // Memory writes use their own clocked block so a reset does not inhibit BRAM
  // inference. Access is governed by the FSM; reads after start see fresh rows.
  wire signed [17:0] p_ci=(m0+m1+1024)>>>11, p_cq=(m2-m3+1024)>>>11;
  always @(posedge clk) begin
    if(state==PRE_SAVE) wave_mem[k]<={quadrant_i(si,sq,s_phase),quadrant_q(si,sq,s_phase),
        p_ci,p_cq,ps_energy,quadrant_i(di,dq,d_phase),quadrant_q(di,dq,d_phase)};
    if(state==LS_C) chan_mem[k]<={hl_i,hl_q,cl_i,cl_q,ht_i,ht_q,el,center_di,center_dq};
    if(state==MAG_SAVE) score_mem[k]<={good_phase,decision,j_proj,s_proj};
  end
  always @(posedge clk) begin
    done<=0; med_finish<=0;
    if(rst) begin state<=IDLE;values<=0;masks<=0;end
    else if(start) begin
      state<=LOAD;peak<=0;values<=0;masks<=0;
      // k=0 is physical carrier -57 at -30,052,563.5 Hz relative to this IF.
      offset<=($signed({{2{cfo_hz[31]}},cfo_hz})<<<1)-34'sd60105127;
      band_lo<=255;band_hi<=0;n_i<=0;n_q<=0;den<=0;
    end else case(state)
      IDLE: ;
      LOAD: if(bin_valid) begin
        peak<=peak|abs_bin_i|abs_bin_q;
        if(bin_symbol==2 && bin_index==255) begin
          normal_shift<=block_shift(peak|abs_bin_i|abs_bin_q);
          k<=0;state<=PRE_ADDR;
        end
      end
      PRE_ADDR: begin component<=0;state<=PRE_NORM;end
      PRE_NORM: begin
        case(component)
          0:pi<=normalized; 1:pq<=normalized; 2:si<=normalized;
          3:sq<=normalized; 4:di<=normalized; 5:dq<=normalized;
        endcase
        component<=component+1'b1;
        if(component==5) state<=PRE_CALC;
      end
      PRE_CALC: state<=PRE_SAVE;
      PRE_SAVE: begin
        if(available) begin
          if(k<band_lo) band_lo<=k;
          band_hi<=k;
        end
        offset<=offset+34'sd468750;
        k<=k+1'b1;
        state<=k==255?WIN_INIT:PRE_ADDR;
      end
      WIN_INIT: begin
        if(covered_now) begin
          lo<=clip_lo;hi<=clip_hi;
          narrow_lo<=max8(run_lo,k<8?8'd0:k-8'd8);
          narrow_hi<=min8(run_hi,k>247?8'd255:k+8'd8);
          wave_addr<=clip_lo;tap<=clip_lo;
          hs_i<=0;hs_q<=0;cs_i<=0;cs_q<=0;short_i<=0;short_q<=0;esum<=0;
          state<=WIN_PRIME;
        end else if(k==255) state<=DIV_SETUP;
        else k<=k+1'b1;
      end
      WIN_PRIME: begin wave_addr<=wave_addr+1'b1;state<=WIN_ADD;end
      WIN_ADD: begin
        hs_i<=hs_i+ws_i;hs_q<=hs_q+ws_q;cs_i<=cs_i+wc_i;cs_q<=cs_q+wc_q;esum<=esum+we;
        if(tap>=narrow_lo && tap<=narrow_hi) begin short_i<=short_i+ws_i;short_q<=short_q+ws_q;end
        if(tap==k) begin center_ci<=wc_i;center_cq<=wc_q;center_e<=we;center_di<=wd_i;center_dq<=wd_q;end
        tap<=tap+1'b1;wave_addr<=wave_addr+1'b1;
        if(tap==hi) state<=AVG_A;
      end
      AVG_A: state<=AVG_B;
      AVG_B: begin hl_i<=avg(m0);hl_q<=avg(m1);cl_i<=avg(m2);cl_q<=avg(m3);state<=LS_A;end
      LS_A: begin ht_i<=avg(m0);ht_q<=avg(m1);el<=avg(m2);state<=LS_B;end
      LS_B: begin nterm_i<=m0+m1;nterm_q<=m2-m3;state<=LS_C;end
      LS_C: state<=LS_END;
      LS_END: begin
        n_i<=n_i+nterm_i;n_q<=n_q+nterm_q;den<=den+m0;
        if(k==255) state<=DIV_SETUP;
        else begin k<=k+1'b1;state<=WIN_INIT;end
      end
      DIV_SETUP: begin
        // Numerator is sum H*P; den accumulates round(|H|^2/16)*PSS_power_Q10.
        // Thus the estimator is 64*N/den. Fit each signed Q12 component over
        // [-16,16). Out-of-range numerical fits conservatively erase this frame.
        if(den<=0) state<=EMIT;
        else begin divide_imag<=0;div_d<=den<<3;state<=DIV_COMPONENT;end
      end
      DIV_COMPONENT: begin
        if((abs_fit<<6)>=(div_d<<1)) state<=EMIT;
        else begin
          remainder<=abs_fit<<6;negative<=fit_component[48];quotient<=0;iter<=0;state<=DIV_RUN;
        end
      end
      DIV_RUN: begin
        remainder<=(global_diff[50]?remainder:global_diff[49:0])<<1;
        quotient<=qnext;iter<=iter+1'b1;
        if(iter==15 && !divide_imag) begin
          gain_i<=signed_qnext;divide_imag<=1;state<=DIV_COMPONENT;
        end else if(iter==15) begin gain_q<=signed_qnext;state<=GAIN_SQ;end
      end
      GAIN_SQ: state<=GAIN_SAVE;
      GAIN_SAVE: begin gain2<=(m0+m1+2048)>>>12; k<=0;state<=PROD_ADDR;end
      PROD_ADDR: begin
        if(covered_now&&is_data) state<=PROD_WAIT;else state<=NEXT_PROD;
      end
      PROD_WAIT: state<=JOINT_C;
      JOINT_C: state<=JOINT_DEN;
      JOINT_DEN: begin joint_num_i<=l_i+((m0+m1+2048)>>>12);
        joint_num_q<=l_q+((m2-m3+2048)>>>12);state<=JOINT_DIV_SETUP;end
      JOINT_DIV_SETUP: begin joint_den<=4096+((m0+512)>>>10);joint_rem<=4096;rq<=0;iter<=0;state<=JOINT_DIV;end
      JOINT_DIV: begin
        joint_rem<=(joint_rem>=joint_den?joint_rem-joint_den:joint_rem)<<1;
        rq<=recip_next;iter<=iter+1'b1;if(iter==16) state<=JOINT_SCALE;
      end
      JOINT_SCALE: state<=PRODUCT_S;
      PRODUCT_S: begin j_i<=avg(m0);j_q<=avg(m1);state<=PRODUCT_J;end
      PRODUCT_J: begin s_re<=m0+m1;s_im<=m2-m3;state<=MAG_INIT;end
      MAG_INIT: begin
        j_re<=m0+m1;j_im<=m2-m3;
        cx<=$signed({1'b0,abs32(s_re)});cy<=$signed({1'b0,abs32(s_im)});
        project_in<=abs32(s_re);
        iter<=0;second_half<=0;second_reader<=0;state<=MAG_ROT;
      end
      MAG_ROT: begin
        if(!second_half) begin
          new_x<=add_result;second_half<=1;
          if(!second_reader) s_proj<=scaled_projection;else j_proj<=scaled_projection;
        end else begin
          second_half<=0;iter<=iter+1'b1;cx<=new_x;cy<=add_result;
          if(iter==13 && !second_reader) begin
            mag_s<=new_x;second_reader<=1;iter<=0;
            cx<=$signed({1'b0,abs32(j_re)});cy<=$signed({1'b0,abs32(j_im)});
            project_in<=abs32(j_re);
          end else if(iter==13) begin mag_j<=new_x;state<=MAG_SAVE;end
        end
      end
      MAG_SAVE: state<=NEXT_PROD;
      NEXT_PROD: begin
        if(k==255) begin med_finish<=1;state<=MEDIAN_WAIT;end
        else begin k<=k+1'b1;state<=PROD_ADDR;end
      end
      MEDIAN_WAIT: if(med_done) begin med11j<=times11(med_j);med11s<=times11(med_s);k<=0;state<=OUT_ADDR;end
      OUT_ADDR: state<=OUT_WAIT;
      OUT_WAIT: state<=OUT_BIT;
      OUT_BIT: begin
        if(site!=0) begin masks<={qualified,masks[191:1]};values<={qualified&&score[64],values[191:1]};end
        if(k==255) state<=EMIT;else begin k<=k+1'b1;state<=OUT_ADDR;end
      end
      EMIT: begin done<=1;state<=IDLE;end
      default:state<=IDLE;
    endcase
  end
endmodule
