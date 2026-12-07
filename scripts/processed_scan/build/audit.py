"""Verify routed connectivity, readout aperture, timing coverage and known clock crossings."""

import re
from xml.etree import ElementTree
from zipfile import ZipFile


def inspect(project, proof):
    route = (project / "route.rpt").read_text()
    counts = {
        name: int(re.search(re.escape(name) + r"\.+\s*:\s*(\d+)", route)[1])
        for name in (
            "# of routable nets",
            "# of fully routed nets",
            "# of nets with routing errors",
        )
    }
    if (
        not counts["# of routable nets"]
        or counts["# of routable nets"] != counts["# of fully routed nets"]
        or counts["# of nets with routing errors"]
    ):
        raise ValueError(f"not fully routed: {counts}")
    with ZipFile(project / "processed.xsa") as archive:
        hwh = ElementTree.fromstring(archive.read("system.hwh"))
    modules = {m.attrib["INSTANCE"]: m for m in hwh.iter("MODULE")}
    mandatory = {
        "axi_ad9361",
        "axi_ad9361_adc_dma",
        "axi_ad9361_dac_dma",
        "counter_timestamp",
        "cpack_timestamp",
        "upack_timestamp",
        "tx_upack",
        "axi_tdd_0_tdd_core",
        "i_tandem_agc",
        "i_frame_sync",
    }
    if mandatory - modules.keys():
        raise ValueError(f"missing native radio hardware: {mandatory - modules.keys()}")
    regs = {
        p.attrib["NAME"]: p.attrib.get("VALUE")
        for p in modules["axi_ad9361"].iter("PARAMETER")
    }
    for name, value in [
        ("MODE_1R1T", proof["adi_single"]),
        ("TDD_DISABLE", proof["native_fdd_only"]),
        ("DAC_DDS_DISABLE", True),
    ]:
        if regs[name] != str(int(value)):
            raise ValueError(f"wrong ADI parameter {name}")
    ranges = [r for r in hwh.iter("MEMRANGE") if r.get("INSTANCE") == "i_frame_sync"]
    if (
        len(ranges) != 1
        or ranges[0].get("BASEVALUE") != "0x7C460000"
        or ranges[0].get("HIGHVALUE") != "0x7C46FFFF"
    ):
        raise ValueError("SCN1 MMIO region mismatch")
    # Both historical exceptions are closed-loop CDC handshakes in unchanged capture IP.
    expect = {("CDC-4", "timestamp_cpu_sync", "31:0"), ("CDC-1", "overflow_sync", "0")}
    seen = set()
    sync = []
    for line in (project / "cdc.rpt").read_text().splitlines():
        m = re.match(
            r"\s*\d+\s+(CDC-\d+)\s+(\S+)\s+.*?\s{2,}(i_system_wrapper/\S+)\s+(i_system_wrapper/\S+)\s*$",
            line,
        )
        if not m:
            continue
        rule, sev, src, dst = m.groups()
        if sev == "Critical":
            allowed = False
            for entry in expect:
                code, block, width = entry
                prefix = "i_system_wrapper/system_i/cpack_timestamp/inst/" + block + "/"
                if (
                    code == rule
                    and src == prefix + f"input_reg_reg[{width}]/C"
                    and dst == prefix + f"output_reg_reg[{width}]/D"
                    and entry not in seen
                ):
                    allowed = True
                    seen.add(entry)
                    break
            if not allowed:
                raise ValueError(f"unexpected critical crossing: {line}")
        if "/i_frame_sync/" in src or "/i_frame_sync/" in dst:
            sync.append((rule, sev, src, dst))
    for token in ("active_sync", "arm_sync", "config_meta"):
        if not any(token in dst for _, _, _, dst in sync):
            raise ValueError("missing synchronization evidence for " + token)
    timing = (project / "timing.rpt").read_text()
    if "rx_clk" not in timing:
        raise ValueError("missing native clock coverage")
    return {
        "route": counts,
        "cdc_critical": sorted(seen),
        "native_clock_crossings": sync,
        "scn1_mmio": ["0x7c460000", "0x7c46ffff"],
        "board_tdd": True,
        "internal_adi_tdd": not proof["native_fdd_only"],
    }
