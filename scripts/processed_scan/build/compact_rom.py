"""Map fixed lookup tables to registered block RAM without changing coefficients."""

import re


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"unexpected upstream around {old!r}")
    return text.replace(old, new)


def modify(root):
    core = root / "core"
    fp = core / "xyz_fft_frontend.v"
    text = fp.read_text()
    old = "rot <= id_mode ? id_d24_fft_rotation(sample_index) : rotation(sample_index);"
    if old not in text:
        raise ValueError("unexpected FFT rotation")
    # Only indices 0:767 occur in the three-symbol interface. Keep the entire
    # 10-bit map for both modes, including unused codes, via a second bank.
    add = """ (* rom_style="block" *) reg [35:0] rotation_rom [0:2047];
 (* rom_style="block" *) reg [35:0] twiddle_rom [0:127];
 integer coeff_index;
 initial begin
   for(coeff_index=0;coeff_index<1024;coeff_index=coeff_index+1) begin
     rotation_rom[coeff_index]=rotation(coeff_index);
     rotation_rom[1024+coeff_index]=id_d24_fft_rotation(coeff_index);
   end
   for(coeff_index=0;coeff_index<128;coeff_index=coeff_index+1) twiddle_rom[coeff_index]=twiddle(coeff_index);
 end
 """
    text = once(
        text, " function [7:0] reverse_bits;", add + "function [7:0] reverse_bits;"
    )
    text = once(text, old, "rot <= rotation_rom[{id_mode,sample_index}];")
    text = once(
        text, "phase <= twiddle(phase_index);", "phase <= twiddle_rom[phase_index];"
    )
    fp.write_text(text)
    geom = core / "xyz_bit_geometry.v"
    entries = re.findall(r"8'd(\d+): data = (56'h[0-9a-f]+);", geom.read_text())
    if [int(k) for k, v in entries] != list(range(256)):
        raise ValueError("invalid baseline geometry")
    geom.write_text(
        """module xyz_bit_geometry(input clk, input [7:0] index, output reg [55:0] data);
 (* rom_style="block" *) reg [55:0] table_data[0:255];
 initial begin
"""
        + "".join(f"   table_data[{k}]={v};\n" for k, v in entries)
        + " end\n always @(posedge clk) data<=table_data[index];\nendmodule\n"
    )
    # Geometry is consumed after PRE_ADDR and OUT_WAIT, so its extra clock
    # is already present. In the product walk, add one address-preload cycle.
    dec = core / "xyz_bit_decide.v"
    s = once(
        dec.read_text(),
        "xyz_bit_geometry geometry(k,geom);",
        "xyz_bit_geometry geometry(clk,k,geom);",
    )
    s = once(s, "DIV_COMPONENT=38;", "DIV_COMPONENT=38, PROD_PRIME=39;")
    if s.count("state<=PROD_ADDR;") != 2:
        raise ValueError("product state changed")
    s = s.replace("state<=PROD_ADDR;", "state<=PROD_PRIME;")
    s = once(
        s,
        "      PROD_ADDR: begin",
        "      PROD_PRIME: state<=PROD_ADDR;\n      PROD_ADDR: begin",
    )
    # Reciprocals consume window bounds at the end of WIN_ADD. Even a
    # one-tap window has one prime cycle before its products are issued.
    recip = core / "xyz_bit_recip.v"
    values = {
        int(k): int(v)
        for k, v in re.findall(r"8'd(\d+): q = 17'd(\d+);", recip.read_text())
    }
    if not values or set(values) != set(range(1, max(values) + 1)):
        raise ValueError("reciprocal inventory")
    recip.write_text(
        """module xyz_bit_recip(input clk,input [7:0] n,output reg [16:0] q);
 (* rom_style="block" *) reg [16:0] table_data[0:255];
 initial begin
"""
        + "".join(f"   table_data[{i}]=17'd{values.get(i, 0)};\n" for i in range(256))
        + " end\n always @(posedge clk) q<=table_data[n];\nendmodule\n"
    )
    dec.write_text(
        once(
            s,
            "rlong(long_n,recip_l), rshort(short_n,recip_s);",
            "rlong(clk,long_n,recip_l), rshort(clk,short_n,recip_s);",
        )
    )
