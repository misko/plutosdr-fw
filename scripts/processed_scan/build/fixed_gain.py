"""Remove the paired gain actuator on a physical one-receiver prototype."""

import hashlib

BASE = "1644e78d4124a17e79f2a7bb9e07930691dd5532d9913970a8e1020439353984"


def modify(project):
    path = project / "hdl-tandem/tandem_agc_axi.v"
    source = path.read_bytes()
    if hashlib.sha256(source).hexdigest() != BASE:
        raise ValueError("unexpected TAG2 baseline")
    text = source.decode()
    first = text.index("  tandem_agc_core #(")
    end = text.index("    .evt_push_o(), .evt_wdata_o());", first) + len(
        "    .evt_push_o(), .evt_wdata_o());"
    )
    text = (
        text[:first]
        + """  // One physical receiver cannot run the paired actuator. Keep the
  // TAG2 control aperture and the same registered PS control-pin path.
  reg [3:0] ps_o, ps_t;
  always @(posedge l_clk) begin
    if (!l_resetn) begin ps_o<=0; ps_t<=4'hf; end
    else begin ps_o<=ps_ctl_o; ps_t<=ps_ctl_t; end
  end
  assign ctl_o=ps_o; assign ctl_t=ps_t;
  assign {state,epoch,epoch_tomb,expected_index,fault,detect}=0;
  assign {pulse_busy,cooldown_active,fpga_owns}=0;
  assign {cnt_trans,cnt_inhib,cnt_clamp,cnt_stale}=0;
  assign {evt_rdata,evt_valid,evt_level,evt_ovf}=0;
"""
        + text[end:]
    )
    # The v0.69 kernel requires nonzero low16 depth at device probe, even
    # when RFIC topology always rejects a paired acquisition before arming.
    text = text.replace("rdata_q <= {16'h0007, 16'd64};", "rdata_q <= 32'd1;")
    text = text.replace(
        "r_mode <= !wdata_q[0] ? 2'd0 :\n                      wdata_q[1] ? 2'd2 : 2'd1;",
        "r_mode <= 2'd0;",
    )
    path.write_text(text)
