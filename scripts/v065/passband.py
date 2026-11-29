"""Offline tone-sweep analysis; this module never opens a radio.

Measurement JSON (absolute RF frequencies, one fixed RX configuration)::

  {"rx_lo_hz": 1342343750, "sample_rate_hz": 50000000,
   "gain_mode": "manual", "manual_gain_db": 40,
   "noise_bandwidth_hz": 100000,
   "points": [{"frequency_hz": 1342843750, "rx_power_dbfs": -30,
               "snr_db": 35, "clipped_samples": 0,
               "uncertainty_db": 0.1}]}

Repeated frequencies are allowed. Source characterization JSON::

  {"characterized": true, "reference_plane": "rx_connector",
   "points": [{"frequency_hz": 1342843750, "input_power_dbm": -70,
               "uncertainty_db": 0.2}]}

The source power must describe the actual tone at the RX connector through the
same TX settings, cable, attenuator and splitter leg. A nominal TX setting or a
center-frequency measurement alone is insufficient. Calibration CSV uses the
four point columns above plus characterized and reference_plane on each row.
Both measurements and source calibration use bounded linear interpolation in
dB, never extrapolation. A missing source file produces a loopback response,
not a calibrated receiver response. AGC sweeps never qualify linear RX width.

An optional relative method uses calibration_mode="centered-reference",
centered_reference_assumption=true and reference_offset_hz=1000000. Every tone
row then includes reference_tone_power_dbfs, reference_frequency_hz,
reference_rx_lo_hz, reference_sample_rate_hz, reference_gain_mode,
reference_manual_gain_db, reference_snr_db, reference_clipped_samples,
iq_sha256, reference_iq_sha256, tx_settings_sha256 and
reference_tx_settings_sha256. Same-RF TX settings must match. The ratio cancels
the source and fixture but assumes a stable central RX response as reference
LO changes; its decisions are conditional, not absolute source calibration.
Optional reference_uncertainty_db and reference_lo_variation_bound_db add
conservative power bounds; repeatability alone does not establish the latter.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
import statistics
from bisect import bisect_left
from pathlib import Path
from typing import Any


def number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a finite number")  # noqa: TRY004 - uniform invalid-wire-value API
    try:
        result = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{name} must be a finite number") from error
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number")
    return result


def nonnegative(value: Any, name: str) -> float:
    result = number(value, name)
    if result < 0:
        raise ValueError(f"{name} must be nonnegative")
    return result


def load_source(path: Path) -> dict[str, Any]:
    if path.suffix.lower() != ".csv":
        document = json.loads(path.read_text())
        if not isinstance(document, dict):
            raise ValueError("source JSON must be an object")
        return document
    with path.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows or any(
        row.get("characterized", "").strip().lower() != "true"
        or row.get("reference_plane") != "rx_connector"
        for row in rows
    ):
        raise ValueError("source CSV must explicitly characterize the RX connector")
    return {"characterized": True, "reference_plane": "rx_connector", "points": rows}


def interpolate(
    rows: list[dict[str, Any]], frequency: float, key: str, max_gap_hz: float
) -> tuple[float, float]:
    """Return a value and a conservative interpolated uncertainty bound."""
    frequencies = [row["frequency_hz"] for row in rows]
    index = bisect_left(frequencies, frequency)
    if index < len(rows) and frequencies[index] == frequency:
        return rows[index][key], rows[index]["uncertainty_db"]
    if index == 0 or index == len(rows):
        raise ValueError(
            f"no measured coverage at {frequency:g} Hz; extrapolation forbidden"
        )
    left, right = rows[index - 1], rows[index]
    gap = right["frequency_hz"] - left["frequency_hz"]
    if gap > max_gap_hz:
        raise ValueError(f"measurement gap {gap:g} Hz exceeds {max_gap_hz:g} Hz")
    fraction = (frequency - left["frequency_hz"]) / gap
    return (
        left[key] * (1 - fraction) + right[key] * fraction,
        left["uncertainty_db"] * (1 - fraction) + right["uncertainty_db"] * fraction,
    )


def source_points(document: dict[str, Any]) -> list[dict[str, Any]]:
    if (
        document.get("characterized") is not True
        or document.get("reference_plane") != "rx_connector"
    ):
        raise ValueError("source must be characterized at the RX connector")
    points = []
    for row in document.get("points", []):
        points.append(
            {
                "frequency_hz": number(row["frequency_hz"], "source frequency_hz"),
                "input_power_dbm": number(row["input_power_dbm"], "input_power_dbm"),
                "uncertainty_db": nonnegative(
                    row["uncertainty_db"], "source uncertainty_db"
                ),
            }
        )
    points.sort(key=lambda row: row["frequency_hz"])
    if len(points) < 2 or len({row["frequency_hz"] for row in points}) != len(points):
        raise ValueError("source needs at least two distinct characterized frequencies")
    return points


def matched_reference(row: dict[str, Any], document: dict[str, Any]) -> dict[str, Any]:
    """Validate the identity of a same-RF, same-source centered reference."""
    if document.get("centered_reference_assumption") is not True:
        raise ValueError(
            "centered reference requires an explicit central-response stability assumption"
        )
    offset = number(document["reference_offset_hz"], "reference_offset_hz")
    rate = number(document["sample_rate_hz"], "sample_rate_hz")
    frequency = number(row["frequency_hz"], "frequency_hz")
    reference_frequency = number(
        row["reference_frequency_hz"], "reference_frequency_hz"
    )
    reference_lo = number(row["reference_rx_lo_hz"], "reference_rx_lo_hz")
    gain = number(
        row.get("manual_gain_db", document.get("manual_gain_db")), "manual_gain_db"
    )
    if (
        not 0 < abs(offset) <= rate / 10
        or abs(reference_frequency - frequency) > 4
        or abs(reference_lo + offset - frequency) > 4
        or number(row["reference_sample_rate_hz"], "reference_sample_rate_hz") != rate
        or row["reference_gain_mode"] != "manual"
        or document["gain_mode"] != "manual"
        or number(row["reference_manual_gain_db"], "reference_manual_gain_db") != gain
    ):
        raise ValueError(
            "centered reference must match RF frequency, sample rate and fixed manual gain"
        )
    hashes = {}
    for key in (
        "iq_sha256",
        "reference_iq_sha256",
        "tx_settings_sha256",
        "reference_tx_settings_sha256",
    ):
        digest = str(row.get(key, "")).lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"centered reference requires a valid {key}")
        hashes[key] = digest
    if hashes["tx_settings_sha256"] != hashes["reference_tx_settings_sha256"]:
        raise ValueError(
            "centered reference TX settings differ from the fixed-LO measurement"
        )
    return {
        "power_dbfs": number(
            row["reference_tone_power_dbfs"], "reference_tone_power_dbfs"
        ),
        "snr_db": number(row["reference_snr_db"], "reference_snr_db"),
        "clipped_samples": nonnegative(
            row["reference_clipped_samples"], "reference_clipped_samples"
        ),
        "uncertainty_db": nonnegative(
            row.get("reference_uncertainty_db", 0), "reference_uncertainty_db"
        ),
        "provenance": hashes
        | {
            "reference_frequency_hz": reference_frequency,
            "reference_rx_lo_hz": reference_lo,
            "reference_sample_rate_hz": rate,
            "reference_offset_hz": offset,
            "reference_manual_gain_db": gain,
        },
    }


def crossing(
    points: list[dict[str, Any]],
    reference_hz: float,
    *,
    left: bool,
    threshold_db: float,
    max_gap_hz: float,
) -> dict[str, Any]:
    """First outward crossing bounds the contiguous passband around reference."""
    value, uncertainty = interpolate(points, reference_hz, "response_db", max_gap_hz)
    inside = {
        "frequency_hz": reference_hz,
        "response_db": value,
        "uncertainty_db": uncertainty,
    }
    outward = [
        row
        for row in points
        if (
            row["frequency_hz"] < reference_hz
            if left
            else row["frequency_hz"] > reference_hz
        )
    ]
    if left:
        outward.reverse()
    for outside in outward:
        gap = abs(outside["frequency_hz"] - inside["frequency_hz"])
        if gap > max_gap_hz:
            return {
                "status": "coverage_gap",
                "frequency_hz": None,
                "bracket_hz": sorted([inside["frequency_hz"], outside["frequency_hz"]]),
            }
        if outside["response_db"] <= threshold_db:
            slope = outside["response_db"] - inside["response_db"]
            fraction = (threshold_db - inside["response_db"]) / slope
            frequency = inside["frequency_hz"] + fraction * (
                outside["frequency_hz"] - inside["frequency_hz"]
            )
            bracket = sorted([inside["frequency_hz"], outside["frequency_hz"]])
            # This is a sampling-resolution bound, not a statistical confidence
            # interval or a promise about unobserved ripple between samples.
            return {
                "status": "bracketed",
                "frequency_hz": frequency,
                "bracket_hz": bracket,
                "bracket_width_hz": gap,
                "interpolation_uncertainty_hz": max(
                    frequency - bracket[0], bracket[1] - frequency
                ),
                "threshold_bracket_confident": (
                    inside["response_db"] - inside["uncertainty_db"] > threshold_db
                    and outside["response_db"] + outside["uncertainty_db"]
                    <= threshold_db
                ),
            }
        inside = outside
    return {
        "status": "not_observed_within_coverage",
        "frequency_hz": None,
        "last_observed_frequency_hz": inside["frequency_hz"],
    }


def analyze(
    measurements: dict[str, Any],
    source: dict[str, Any] | None = None,
    *,
    goal_width_hz: float = 48_000_000,
    reference_offset_hz: float = 500_000,
    max_gap_hz: float = 1_000_000,
    minimum_snr_db: float = 20,
    threshold_db: float = -3,
) -> dict[str, Any]:
    lo = number(measurements["rx_lo_hz"], "rx_lo_hz")
    rate = number(measurements["sample_rate_hz"], "sample_rate_hz")
    goal_width_hz = number(goal_width_hz, "goal_width_hz")
    reference_offset_hz = number(reference_offset_hz, "reference_offset_hz")
    max_gap_hz = number(max_gap_hz, "max_gap_hz")
    minimum_snr_db = number(minimum_snr_db, "minimum_snr_db")
    threshold_db = number(threshold_db, "threshold_db")
    if (
        lo <= 0
        or rate <= 0
        or not 0 < goal_width_hz < rate
        or max_gap_hz <= 0
        or not abs(reference_offset_hz) < goal_width_hz / 2
        or threshold_db >= 0
    ):
        raise ValueError("invalid sampling, goal, reference, gap or threshold")
    mode = measurements.get("gain_mode")
    if mode not in ("manual", "slow_attack", "fast_attack", "hybrid"):
        raise ValueError("an explicit supported gain_mode is required")
    groups: dict[float, list[dict[str, Any]]] = {}
    gains = set()
    relative = measurements.get("calibration_mode") == "centered-reference"
    if relative and source is not None:
        raise ValueError(
            "choose RX-connector source calibration or centered reference, not both"
        )
    lo_variation = nonnegative(
        measurements.get("reference_lo_variation_bound_db", 0),
        "reference_lo_variation_bound_db",
    )
    for row in measurements.get("points", []):
        frequency = number(row["frequency_hz"], "frequency_hz")
        if not abs(frequency - lo) < rate / 2:
            raise ValueError("tone is outside the open complex Nyquist interval")
        if row.get("gain_mode", mode) != mode:
            raise ValueError("a sweep cannot mix gain modes")
        if "manual_gain_db" in row or "manual_gain_db" in measurements:
            gains.add(
                number(
                    row.get("manual_gain_db", measurements.get("manual_gain_db")),
                    "manual_gain_db",
                )
            )
        observation = {
            "rx_power_dbfs": number(row["rx_power_dbfs"], "rx_power_dbfs"),
            "snr_db": number(row["snr_db"], "snr_db"),
            "clipped_samples": nonnegative(row["clipped_samples"], "clipped_samples"),
            "uncertainty_db": nonnegative(
                row.get("uncertainty_db", 0), "uncertainty_db"
            ),
        }
        if relative:
            observation["reference"] = matched_reference(row, measurements)
            observation["snr_db"] = min(
                observation["snr_db"], observation["reference"]["snr_db"]
            )
            observation["clipped_samples"] += observation["reference"][
                "clipped_samples"
            ]
        groups.setdefault(frequency, []).append(observation)
    if len(groups) < 3 or (mode == "manual" and len(gains) > 1):
        raise ValueError("need at least three frequencies at one fixed manual gain")
    calibration = source_points(source) if source is not None else None
    points = []
    for frequency, repetitions in sorted(groups.items()):
        # Median dB values resist individual transient captures; retained range
        # is included as a conservative reproducibility uncertainty bound.
        powers = [row["rx_power_dbfs"] for row in repetitions]
        power = statistics.median(powers)
        uncertainty = max(row["uncertainty_db"] for row in repetitions) + max(
            abs(value - power) for value in powers
        )
        row = {
            "frequency_hz": frequency,
            "offset_hz": frequency - lo,
            "rx_power_dbfs": power,
            "snr_db": min(row["snr_db"] for row in repetitions),
            "clipped_samples": sum(row["clipped_samples"] for row in repetitions),
            "repetitions": len(repetitions),
            "uncertainty_db": uncertainty,
        }
        if relative:
            paired = [
                item["rx_power_dbfs"] - item["reference"]["power_dbfs"]
                for item in repetitions
            ]
            response = statistics.median(paired)
            row["response_db"] = response
            row["reference_tone_power_dbfs"] = statistics.median(
                item["reference"]["power_dbfs"] for item in repetitions
            )
            row["uncertainty_db"] = (
                max(
                    item["uncertainty_db"] + item["reference"]["uncertainty_db"]
                    for item in repetitions
                )
                + lo_variation
                + max(abs(value - response) for value in paired)
            )
            row["paired_reference_provenance"] = [
                item["reference"]["provenance"] for item in repetitions
            ]
        elif calibration is not None:
            input_power, source_uncertainty = interpolate(
                calibration, frequency, "input_power_dbm", max_gap_hz
            )
            row.update(
                input_power_dbm=input_power, source_uncertainty_db=source_uncertainty
            )
            row["response_db"] = power - input_power
            row["uncertainty_db"] += source_uncertainty
        else:
            row["response_db"] = power
        points.append(row)
    reference = lo + reference_offset_hz
    reference_value, reference_uncertainty = interpolate(
        points, reference, "response_db", max_gap_hz
    )
    raw_reference, _ = interpolate(points, reference, "rx_power_dbfs", max_gap_hz)
    for row in points:
        row["response_db"] -= reference_value
        row["loopback_response_db"] = row["rx_power_dbfs"] - raw_reference
        row["uncertainty_db"] += reference_uncertainty
    left = crossing(
        points, reference, left=True, threshold_db=threshold_db, max_gap_hz=max_gap_hz
    )
    right = crossing(
        points, reference, left=False, threshold_db=threshold_db, max_gap_hz=max_gap_hz
    )
    both = left["frequency_hz"] is not None and right["frequency_hz"] is not None
    width = right["frequency_hz"] - left["frequency_hz"] if both else None
    width_bracket = (
        [
            right["bracket_hz"][0] - left["bracket_hz"][1],
            right["bracket_hz"][1] - left["bracket_hz"][0],
        ]
        if both
        else None
    )
    lower, upper = lo - goal_width_hz / 2, lo + goal_width_hz / 2
    reasons = []
    if calibration is None and not relative:
        reasons.append("source_not_characterized_at_rx_connector")
    if mode != "manual":
        reasons.append("agc_output_does_not_measure_linear_receiver_response")
    noise_bandwidth = measurements.get("noise_bandwidth_hz")
    if noise_bandwidth is None:
        reasons.append("snr_noise_bandwidth_not_documented")
    else:
        noise_bandwidth = number(noise_bandwidth, "noise_bandwidth_hz")
        if not 0 < noise_bandwidth <= rate:
            raise ValueError(
                "noise bandwidth must be positive and no greater than sample rate"
            )
    coverage_error = None
    edge_attenuation = {}
    selected = []
    try:
        for name, frequency in (("left", lower), ("right", upper)):
            response, uncertainty = interpolate(
                points, frequency, "response_db", max_gap_hz
            )
            edge_attenuation[name] = {
                "frequency_hz": frequency,
                "attenuation_db": -response,
                "uncertainty_db": uncertainty,
            }
            selected.append(
                {
                    "frequency_hz": frequency,
                    "response_db": response,
                    "uncertainty_db": uncertainty,
                }
            )
        selected.extend(row for row in points if lower < row["frequency_hz"] < upper)
        selected.sort(key=lambda row: row["frequency_hz"])
        if any(
            b["frequency_hz"] - a["frequency_hz"] > max_gap_hz
            for a, b in itertools.pairwise(selected)
        ):
            raise ValueError("gap inside the requested usable band")
    except ValueError as error:
        coverage_error = str(error)
        reasons.append("insufficient_measured_band_coverage")
    relevant = [row for row in points if lower <= row["frequency_hz"] <= upper]
    # Include bracketing observations for edge quality checks too.
    for boundary in (lower, upper):
        index = bisect_left([row["frequency_hz"] for row in points], boundary)
        relevant.extend(points[max(0, index - 1) : min(len(points), index + 1)])
    minimum_snr = min(row["snr_db"] for row in relevant) if relevant else None
    clipped = sum(row["clipped_samples"] for row in points)
    quality_failures = []
    if clipped:
        quality_failures.append("clipped_samples")
    if minimum_snr is not None and minimum_snr < minimum_snr_db:
        quality_failures.append("snr_below_required_minimum")
    response_pass = (
        None
        if coverage_error
        else all(
            row["response_db"] - row["uncertainty_db"] >= threshold_db
            for row in selected
        )
    )
    response_fail = (
        None
        if coverage_error
        else any(
            row["response_db"] + row["uncertainty_db"] < threshold_db
            for row in selected
        )
    )
    if response_pass is False and response_fail is False:
        reasons.append("response_uncertainty_crosses_threshold")
    # Lack of characterization/coverage yields an unqualified result, never a
    # receiver-bandwidth pass inferred from the combined loopback curve.
    status = (
        "unqualified"
        if reasons
        else ("pass" if response_pass and not quality_failures else "fail")
    )
    if relative and status != "unqualified":
        status = "conditional_" + status
    return {
        "schema": "spf.passband-analysis/v1",
        "rx_lo_hz": lo,
        "sample_rate_hz": rate,
        "gain_mode": mode,
        "source_characterized": calibration is not None,
        "calibrated_rx_response": calibration is not None and mode == "manual",
        "matched_tone_relative_rx_response": relative,
        "calibration_mode": "centered-reference"
        if relative
        else ("rx-connector-power" if calibration is not None else "none"),
        "assumptions": (
            [
                "RX central reference-offset response is stable across the reference RX LO sweep; LO-dependent gain, calibration and matching changes are not independently removed"
            ]
            if relative
            else []
        ),
        "reference_lo_variation_bound_db": (
            measurements.get("reference_lo_variation_bound_db") if relative else None
        ),
        "response_kind": "agc_output"
        if mode != "manual"
        else (
            "matched-tone-relative-receiver"
            if relative
            else ("receiver" if calibration is not None else "loopback")
        ),
        "reference_frequency_hz": reference,
        "threshold_db": threshold_db,
        "maximum_interpolation_gap_hz": max_gap_hz,
        "interpolation_assumption": "linear in dB within observed brackets; no extrapolation",
        "uncertainty_note": "worst-case power bounds include reference and repeat spread; frequency brackets are sampling-resolution bounds, not confidence intervals",
        "minus_3db_edges": {"left": left, "right": right},
        "minus_3db_width_hz": width,
        "width_sampling_bracket_hz": width_bracket,
        "goal": {
            "status": status,
            "width_hz": goal_width_hz,
            "reasons": reasons + quality_failures,
            "coverage_error": coverage_error,
            "edge_attenuation": edge_attenuation,
            "response_with_uncertainty_pass": response_pass,
            "minimum_snr_db": minimum_snr,
            "required_snr_db": minimum_snr_db,
            "noise_bandwidth_hz": noise_bandwidth,
            "clipped_samples": clipped,
        },
        "measurement_provenance": {
            key: value for key, value in measurements.items() if key != "points"
        },
        "source_provenance": (
            {key: value for key, value in source.items() if key != "points"}
            if source is not None
            else None
        ),
        "points": points,
    }


def plot(report: dict[str, Any], output: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    points = report["points"]
    x = [row["offset_hz"] / 1e6 for row in points]
    y = [row["response_db"] for row in points]
    uncertainty = [row["uncertainty_db"] for row in points]
    corrected = (
        report["calibrated_rx_response"] or report["matched_tone_relative_rx_response"]
    )
    title = {
        "receiver": "Source-corrected receiver response",
        "matched-tone-relative-receiver": "Matched-tone relative RX response — conditional central-response assumption",
        "loopback": "TX + fixture + RX response — source uncharacterized",
        "agc_output": "AGC output response — linear RX width unqualified",
    }[report["response_kind"]]
    fig, axes = plt.subplots(
        2, 1, figsize=(10, 7), sharex=True, constrained_layout=True
    )
    ax, noise = axes
    # Break lines at unmeasured gaps so the graphic cannot imply coverage that
    # the numerical gate refuses to interpolate.
    segments = [[]]
    for index, value in enumerate(x):
        if (
            index
            and (value - x[index - 1]) * 1e6 > report["maximum_interpolation_gap_hz"]
        ):
            segments.append([])
        segments[-1].append(index)
    for segment_index, segment in enumerate(segments):
        xx = [x[i] for i in segment]
        ax.plot(
            xx,
            [y[i] for i in segment],
            "o-",
            markersize=3,
            color="C0",
            label=("Source-corrected" if corrected else "Measured")
            if segment_index == 0
            else None,
        )
        ax.fill_between(
            xx,
            [y[i] - uncertainty[i] for i in segment],
            [y[i] + uncertainty[i] for i in segment],
            alpha=0.15,
            color="C0",
        )
        noise.plot(
            xx, [points[i]["snr_db"] for i in segment], "o-", markersize=3, color="C2"
        )
        if corrected:
            ax.plot(
                xx,
                [points[i]["loopback_response_db"] for i in segment],
                "--",
                alpha=0.6,
                color="0.5",
                label="Before source correction" if segment_index == 0 else None,
            )
    half = report["goal"]["width_hz"] / 2e6
    for panel in axes:
        panel.axvspan(-half, half, alpha=0.06, color="C0")
        panel.axvline(-half, linestyle=":", color="0.4")
        panel.axvline(half, linestyle=":", color="0.4")
        panel.grid(True, alpha=0.25)
    ax.axhline(
        report["threshold_db"], color="C3", linestyle="--", label="−3 dB threshold"
    )
    for edge in report["minus_3db_edges"].values():
        if edge["frequency_hz"] is not None:
            ax.axvline(
                (edge["frequency_hz"] - report["rx_lo_hz"]) / 1e6,
                linestyle="--",
                color="C3",
                alpha=0.6,
            )
    ax.set_ylabel("Relative power response (dB)")
    ax.set_title(
        title + "\n" + f"{report['sample_rate_hz'] / 1e6:g} MS/s; "
        f"LO {report['rx_lo_hz'] / 1e6:g} MHz; {report['gain_mode']}; "
        f"{report['goal']['width_hz'] / 1e6:g} MHz goal: {report['goal']['status']}"
    )
    ax.legend(loc="best")
    noise.axhline(report["goal"]["required_snr_db"], color="C3", linestyle="--")
    noise_bandwidth = report["goal"]["noise_bandwidth_hz"]
    noise.set_ylabel(
        "Tone/noise ratio (dB)"
        + (
            f"\nNoise BW {noise_bandwidth:g} Hz"
            if noise_bandwidth is not None
            else "\nNoise BW unspecified"
        )
    )
    noise.set_xlabel("Frequency relative to fixed RX LO (MHz)")
    for suffix in ("png", "svg"):
        fig.savefig(output / f"passband.{suffix}", dpi=180)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("measurements", type=Path)
    parser.add_argument("--source-calibration", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--goal-width-hz", type=float, default=48_000_000)
    parser.add_argument("--reference-offset-hz", type=float, default=500_000)
    parser.add_argument("--max-gap-hz", type=float, default=1_000_000)
    parser.add_argument("--minimum-snr-db", type=float, default=20)
    args = parser.parse_args()
    report = analyze(
        json.loads(args.measurements.read_text()),
        load_source(args.source_calibration) if args.source_calibration else None,
        goal_width_hz=args.goal_width_hz,
        reference_offset_hz=args.reference_offset_hz,
        max_gap_hz=args.max_gap_hz,
        minimum_snr_db=args.minimum_snr_db,
    )
    report["input_files"] = {
        "measurements": {
            "path": str(args.measurements.resolve()),
            "sha256": hashlib.sha256(args.measurements.read_bytes()).hexdigest(),
        }
    }
    if args.source_calibration is not None:
        report["input_files"]["source_calibration"] = {
            "path": str(args.source_calibration.resolve()),
            "sha256": hashlib.sha256(args.source_calibration.read_bytes()).hexdigest(),
        }
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "passband.json").write_text(
        json.dumps(report, indent=2, allow_nan=False) + "\n"
    )
    plot(report, args.output)
    print(
        json.dumps(
            {
                key: report[key]
                for key in (
                    "calibrated_rx_response",
                    "response_kind",
                    "minus_3db_width_hz",
                    "goal",
                )
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
