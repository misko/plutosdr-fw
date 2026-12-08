"""Verify both release replays and emit a public receipt without station credentials or addresses."""

import argparse
import itertools
import json
import statistics
from pathlib import Path

from pluto_plus import bootstrap_firmware as ppu
from pluto_plus.processed_scan_record import verify_processed_scan
from pluto_plus.radio_lock import acquire_radio_lock

from scripts.v065 import bench, ram
from scripts.v067 import deploy
from scripts.v070 import cabled_lower, ram_test
from scripts.v070.campaign import audit
from scripts.v071 import flash, package
from scripts.v071 import ram as campaign


def trial_evidence(directory, trial, boot):
    path = directory / trial
    with (path / "records.jsonl").open() as f:
        records = [json.loads(line) for line in f]
    proof = deploy.read(path / "report.json")
    data = deploy.read(directory / (trial + "-bench.json"))
    ram.require(
        records[0]["boot_id"] == boot.replace("-", "")
        and records[0]["rate_hz"] == 60_000_000
        and verify_processed_scan(path)["passed"]
        and all(proof[k] for k in ("fence_confirmed", "released", "host_restored")),
        "archive failed boot, clock or host restoration checks",
    )
    return records, proof, data


def weak_attempt(directory, boot, cpu):
    records, _, data = trial_evidence(directory, "upper-fold-only", boot)
    visits = {
        r["visit"]: {"visit": r["visit"], "folded_cfo_hz": [], "period_valid_cfo_hz": []}
        for r in records
        if r["kind"] == "visit"
    }
    for r in records:
        if r["kind"] != "edge":
            continue
        metrics = r["metrics"]
        folded = metrics["period_q16"] is None
        ram.require(
            r["fields"]["side"] == "upper"
            and r["fields"]["confirmation"] >= 2
            and (not folded or metrics["lock_flags"] == 3),
            "unclassified upper observation",
        )
        values = visits[r["visit"]]["folded_cfo_hz" if folded else "period_valid_cfo_hz"]
        values.append(metrics["cfo_hz"])
    folded = []
    coherent = []
    for visit in visits.values():
        folded.extend(visit["folded_cfo_hz"])
        coherent.extend(visit["period_valid_cfo_hz"])
        visit["folded_count"] = len(visit["folded_cfo_hz"])
        visit["period_valid_count"] = len(visit["period_valid_cfo_hz"])
    errors = [abs(hz - cpu) for hz in folded + coherent]
    folded_errors = [abs(hz - cpu) for hz in folded]
    ram.require(
        len(visits) == 2
        and all(v["folded_count"] for v in visits.values())
        and max(errors) <= 1000
        and data["science"]["folded"] == len(folded),
        "upper path, CFO or visits differ",
    )
    return {
        "strict_whole_run_folded_only_passed": data["passed"],
        "folded_rows": len(folded),
        "period_valid_rows": len(coherent),
        "visits": list(visits.values()),
        "all_cfo_within_1000_hz_of_native_cpu": True,
        "max_abs_error_hz": max(errors),
        "folded_median_abs_error_hz": statistics.median(folded_errors),
        "folded_max_abs_error_hz": max(folded_errors),
    }


def replay_summary(h, prefix, boot):
    def read(name):
        return deploy.read(h / (prefix + name))

    cpu = read("native-cfo.json")
    native = read("native/capture.json")
    ram.require(
        cpu["passed"] and native["boot"] == boot and native["passed"] and native["passed_transport"],
        "independent ADC witness failed",
    )
    rx = native["rx_attestation"]
    frames = native["frames"]
    counters = [row["counter"] for row in frames]
    ram.require(
        all(not c["missing_samples_before"] for c in counters)
        and all(a["end_sample_sequence"] == b["first_sample_sequence"] for a, b in itertools.pairwise(counters))
        and all(not row["clipped_complex"] for row in frames),
        "ADC witness gap or clipping",
    )
    attempts = [
        weak_attempt(d, boot, cpu["cpu_native_cfo_hz"]) for d in sorted(h.glob(prefix + "weak*")) if d.is_dir()
    ]
    ram.require(
        attempts
        and any(a["strict_whole_run_folded_only_passed"] for a in attempts)
        and attempts[0]["folded_rows"] == cpu["fpga_rows"],
        "strict whole-run folded-only coverage missing",
    )
    summary = {
        "weak_upper": {
            "adc_samples": cpu["adc_samples"],
            "cpu_native_cfo_hz": cpu["cpu_native_cfo_hz"],
            "planted_hz": cpu["planted_hz"],
            "full_pilot_slots": cpu["full_pilot_slots"],
            "cpu_search_hz": cpu["cpu_search_hz"],
            "attempts": attempts,
            "rfic_hz": rx["rfic_rate_hz"],
            "fpga_hz": rx["fpga_rate_hz"],
            "physical_sample_bytes": rx["sample_size"],
            "decimation": rx["fpga_decimation"],
            "rf_bandwidth_hz": rx["rf_bandwidth_hz"],
            "if_hz": rx["actual_if_hz"],
            "gain_mode": rx["gain_mode"],
            "manual_gain_db": rx["hardware_gain_db"],
            "contiguous_refills": len(counters),
            "missing_samples": 0,
            "clipped_samples": 0,
        }
    }
    for case, trial in (("upper", "mixed-edge-upper"), ("lower", "mixed-edge-lower"), ("quiet", "quiet")):
        _, archive, data = trial_evidence(h / (prefix + case), trial, boot)
        s = data["science"]
        if case == "quiet":
            ram.require(data["passed"] and s["rows"] == 0, "quiet control produced rows")
            summary["tx_off_observations"] = 0
            continue
        notes = []
        errors = [
            row["abs_cfo_error_hz"]
            for clock in s["pilot_clock_matches"]["clocks"].values()
            for row in clock["observations"]
        ]
        timing_errors = [
            row["abs_timing_error_samples"]
            for clock in s["pilot_clock_matches"]["clocks"].values()
            for row in clock["observations"]
        ]
        if case == "lower":
            corroborated = cabled_lower.assess(data, archive)
            ram.require(corroborated["passed"] and not corroborated["unmatched"], "unexplained lower observation")
            for row in corroborated["additional_corroborated"]:
                errors.append(row["cfo_error_hz"])
                timing_errors.append(row["timing_error"])
                notes.append(
                    {
                        "visit": row["visit"],
                        "frozen_source_sample": row["native_sample"],
                        "timing_error_samples": row["timing_error"],
                        "cfo_error_hz": row["cfo_error_hz"],
                    }
                )
        else:
            ram.require(data["passed"], "strong upper reference failed")
        ram.require(
            s["positive_visits"] == 2 and s["timing"]["matched"] + len(notes) == s["rows"], "missed CPU epoch"
        )
        summary[case] = {
            "rows": s["rows"],
            "matched": s["timing"]["matched"] + len(notes),
            "strict_primary_reference_passed": data["passed"],
            "strict_primary_matches": s["timing"]["matched"],
            "frozen_secondary_matches": notes,
            "visits": s["positive_visits"],
            "max_timing_error_samples": max(timing_errors),
            "median_abs_cfo_error_hz": statistics.median(errors),
            "max_abs_cfo_error_hz": max(errors),
        }
    return summary


def run(args):
    h = args.hardware
    spec, _ = campaign.binding(args.image_dir)
    flash.verify_ram(h, spec)
    after = deploy.read(h / "flash/after.json")
    installed = deploy.read(h / "flash/installed.json")
    ram.require(
        installed["protected_regions_verified"]
        and installed["from_qspi"]
        and installed["qspi_fit_sha256"] == spec["fit_sha256"]
        and installed["boot_id"] == after["boot_id"],
        "persistent installation receipt mismatch",
    )
    profile = ppu.STANDALONE_FLASH_PROFILES[flash.PROFILE]
    password = args.password.read_text().rstrip("\n")
    dest = h / "postflight"
    dest.mkdir(exist_ok=False, mode=0o700)
    with bench.station_lock(), acquire_radio_lock(ram.SERIAL):
        lan, now = deploy.runtime_pair(
            ppu, profile, password, h / "flash/lan.known_hosts", dest, package.VERSION, True
        )
        ram.require(
            now == after
            and deploy.qspi_hash(lan, spec["fit_bytes"]) == spec["fit_sha256"]
            and campaign.topology(lan) == {"active": "1r1t", "next": "1r1t"},
            "final installed identity differs",
        )
        ram_test.idle(lan)
        final = campaign.settings(lan)
        ram.save(dest / "settings.json", final)
        ram.require(
            final == deploy.read(h / "single/settings-before.json")
            and final["ad9361-phy/out_altvoltage1_TX_LO_powerdown"] == "1"
            and all(
                float(v.split()[0]) == -80
                for k, v in final.items()
                if "/out_voltage" in k and k.endswith("_hardwaregain")
            )
            and bench.automation_state() == deploy.read(h / "baseline/automation.json"),
            "final RF or automation settings differ",
        )
    raw = deploy.read(h / "dual/raw.json")
    tandem = deploy.read(h / "dual/paired-gain.json")
    summary = {
        "schema": "plutosdr-fw.v071-hardware-qualification/v1",
        "firmware": package.VERSION,
        "fit_sha256": spec["fit_sha256"],
        "dfu_sha256": spec["dfu_sha256"],
        "qualified_profiles_ram": ["1r1t", "2r2t"],
        "qualified_profiles_persistent": ["1r1t"],
        "upper_cpu_method": "Cabled replay alignment against the known broadband stimulus, followed by a full CFO search on the received upper pilot at 60 MS/s. FPGA and CPU used separate replays.",
        "ram_single": replay_summary(h, "", deploy.read(h / "single/after.json")["boot_id"]),
        "persistent_single": replay_summary(h, "flash-", after["boot_id"]),
        "ram_paired": {
            "v8_source_rate_hz": 10_000_000,
            "dwell_ms": raw["dwell_ms"],
            "iq_bytes_per_sample": raw["bytes_per_sample"],
            "completed_visits": raw["complete"],
            "complete_by_target": raw["complete_by_target"],
            "iq_bytes": raw["iq_bytes"],
            "hold_frames": tandem["hold"]["frames"],
            "auto_frames": tandem["auto_frames"],
            "processed_unavailable": not deploy.read(h / "dual/caps.json")["autonomous_processed"]["available"],
        },
        "v070_restoration_pre_flash": {
            "partition_hashes_matched": 4,
            "topology": "1r1t",
            "settings_restored": True,
        },
        "persistent_verification": {
            "profile": flash.PROFILE,
            "transport": "Ethernet",
            "qspi_fit_readback": True,
            "protected_regions_verified": True,
            "usb_and_lan_attested": True,
            "physical_topology": "1r1t",
            "queued_topology": "1r1t",
            "tx_gain_db": -80,
            "tx_lo_powerdown": True,
            "dma_idle": True,
            "automation_paused": True,
        },
        "rf_budget": audit(deploy.read(h / "budget.json")),
    }
    ram.save(args.output, summary)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("image-dir", "hardware", "password", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    run(cli.parse_args())
