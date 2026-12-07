"""Fit the native and edge readers together in the mixed SCN1 compact profile."""

from hashlib import sha256
from pathlib import Path

from compact_rom import once
from compact_xyz import serialize_confidence

HERE = Path(__file__).resolve().parent

# A client drives the vector and launch; selected mode routes the shared result.
ANGLE_CLIENT_PORTS = "output angle_start,output signed [17:0] angle_re,angle_im,input angle_done,input signed [15:0] angle_result,"
ANGLE_CONNECTIONS = ".angle_start(angle_start),.angle_re(angle_re),.angle_im(angle_im),.angle_done(angle_done),.angle_result(angle_result),"


def native_angle_ports(text):
    text = once(
        text,
        "module native_frame_sync(",
        "module native_frame_sync(\n  " + ANGLE_CLIENT_PORTS,
    )
    text = once(text, "module sync_cfo(", "module sync_cfo(\n  " + ANGLE_CLIENT_PORTS)
    text = once(
        text, "sync_cfo cfo(.id_mode", "sync_cfo cfo(" + ANGLE_CONNECTIONS + ".id_mode"
    )
    text = once(
        text,
        "wire done; wire signed [15:0] ang;\n  sync_angle cordic(clk,rst,launch,xr,xi,done,ang);",
        """wire done=angle_done; wire signed [15:0] ang=angle_result;
  assign angle_start=launch; assign angle_re=xr; assign angle_im=xi;""",
    )
    return text


def edge_angle_ports(text):
    text = once(
        text,
        "module edge_receiver(input clk",
        "module edge_receiver(" + ANGLE_CLIENT_PORTS + "input clk",
    )
    text = once(
        text,
        "module edge_cfo(input clk",
        "module edge_cfo(" + ANGLE_CLIENT_PORTS + "input clk",
    )
    text = once(
        text,
        "edge_cfo frequency(.clk",
        "edge_cfo frequency(" + ANGLE_CONNECTIONS + ".clk",
    )
    text = once(
        text,
        """wire cordic_done;
    wire signed [15:0] angle;
    edge_phase phase(.clk(clk),.rst(reset),.start(state==ANGLE_START),
        .re(acc_i[17:0]),.im(acc_q[17:0]),.done(cordic_done),.angle(angle));""",
        """wire signed [15:0] angle=angle_result;
    assign angle_start=state==ANGLE_START;
    assign angle_re=acc_i[17:0]; assign angle_im=acc_q[17:0];
    // The shared CORDIC computes exactly the native 15 rotations. Preserve
    // the previous edge engine's completion cycle for legacy arbitration.
    reg [7:0] angle_delay;
    reg ready_angle;
    wire cordic_done=angle_delay==1 && ready_angle;
    always @(posedge clk) begin
        if(reset) begin angle_delay<=0; ready_angle<=0; end
        else begin
            if(angle_start) begin angle_delay<=136; ready_angle<=0; end
            else if(angle_delay!=0) angle_delay<=angle_delay-1'b1;
            if(angle_done) ready_angle<=1;
        end
    end""",
    )
    return text


def share_angle_engine(text):
    native_instance = "    native_frame_sync detector(.clk"
    block = """    wire native_angle_start,edge_angle_start,shared_angle_done;
    wire signed [17:0] native_angle_re,native_angle_im,edge_angle_re,edge_angle_im;
    wire signed [15:0] shared_angle_result;
    sync_angle shared_cordic(.clk(clk),.rst(rst || (edge_mode ? !gate : !sync_arm)),
        .start(edge_mode ? edge_angle_start : native_angle_start),
        .re(edge_mode ? edge_angle_re : native_angle_re),.im(edge_mode ? edge_angle_im : native_angle_im),
        .done(shared_angle_done),.angle(shared_angle_result));
"""

    def pins(prefix):
        return f".angle_start({prefix}_angle_start),.angle_re({prefix}_angle_re),.angle_im({prefix}_angle_im),.angle_done(shared_angle_done),.angle_result(shared_angle_result),"

    text = once(
        text,
        native_instance,
        block + "    native_frame_sync detector(" + pins("native") + ".clk",
    )
    text = once(
        text, "edge_receiver pilot(.clk", "edge_receiver pilot(" + pins("edge") + ".clk"
    )
    text = once(
        text,
        "end else begin : no_edge",
        """end else begin : no_edge
        assign {edge_angle_start,edge_angle_re,edge_angle_im}=0;""",
    )
    return text


def replace_qualified_block(text, start, end, digest, source):
    """Keep upstream-generated coefficients and verify the exact block replaced."""
    begin = text.index(start)
    finish = text.index(end, begin) if end is not None else len(text)
    block = text[begin:finish]
    if sha256(block.encode()).hexdigest() != digest:
        raise ValueError(f"unexpected upstream block for {source}")
    return once(text, block, (HERE / source).read_text())


def modify(root):
    core = root / "core"
    sync = core / "native_frame_sync.v"
    sync.write_text(native_angle_ports(sync.read_text()))
    pilot = core / "sync_pss.v"
    pilot.write_text(
        replace_qualified_block(
            pilot.read_text(),
            "module sync_pss(\n",
            None,
            "1edbe8dd31efe35b5c2cf1e5bd9bcf05575d2e5048483430edc2c9f45b3a5f3e",
            "compact_pss.v",
        )
    )
    decoder = core / "xyz_bit_decide.v"
    decoder.write_text(serialize_confidence(decoder.read_text()))
    wrapper = root / "wrapper/sync_recorder_axi.v"
    text = replace_qualified_block(
        wrapper.read_text(),
        "    // The observed gate size bounds signed slip",
        "    always @(posedge clk) begin\n",
        "baa571ff868678a4aac5bd05fe52cff231756495dc04880c6430fba5e0bec3b5",
        "compact_period.vh",
    )
    wrapper.write_text(share_angle_engine(edge_angle_ports(text)))
