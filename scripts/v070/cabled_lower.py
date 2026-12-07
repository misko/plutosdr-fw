"""Audit every lower-edge observation at the original frozen CPU replay alignment."""

import argparse
import hashlib
import json
import math
from pathlib import Path

REFERENCE = Path(__file__).with_name("lower-cabled-reference.json")
REFERENCE_SHA = "21ad0f14b1c64f5210e234e3c766164883fb2c358e34220e10f25a8fbe669267"


def assess(evidence, archive):
    data = REFERENCE.read_bytes()
    if hashlib.sha256(data).hexdigest() != REFERENCE_SHA:
        raise ValueError("cabled reference changed")
    reference = json.loads(data)
    science = evidence["science"]
    timing = science["timing"]
    report = science["pilot_clock_matches"]
    if (
        evidence["fixture"]["source_sha256"] != reference["native_fixture_sha256"]
        or science["pilot_reference"]["secondary_reference_sha256"] != reference["reference_sha256"]
    ):
        raise ValueError("reference does not belong to this cabled source")
    admitted = []
    unknown = []
    errors = []
    for clock in report["clocks"].values():
        errors.extend(obs["abs_cfo_error_hz"] for obs in clock["observations"])
    for row in report["unmatched"]:
        matches = []
        for epoch in reference["candidates"]:
            dt = abs(
                math.remainder(
                    row["source_phase"] - epoch["native_sample"], reference["period_native_samples"]
                )
            )
            df = abs(row["cfo_hz"] - epoch["cfo_hz"])
            if dt <= reference["max_timing_error_samples"] and df <= reference["max_cfo_error_hz"]:
                matches.append(
                    {"native_sample": epoch["native_sample"], "timing_error": dt, "cfo_error_hz": df}
                )
        if len(matches) == 1:
            admitted.append({"event_sample": row["event_sample"], "visit": row["visit"], **matches[0]})
            errors.append(matches[0]["cfo_error_hz"])
        else:
            unknown.append(row)
    counts_match = (
        timing["events"]
        == science["rows"]
        == science["independently_confirmed"]
        == timing["matched"] + len(admitted) + len(unknown)
    )
    quality = (
        bool(errors)
        and sorted(errors)[len(errors) // 2] <= 15_000
        and max(errors) <= 30_000
        and all(c["cfo_within_limits"] for c in report["clocks"].values() if c["matched"])
    )
    passed = (
        archive["passed"]
        and evidence["archive_verification"]["passed"]
        and not unknown
        and counts_match
        and quality
        and science["positive_visits"] == science["expected_positive_visits"] == 2
        and not science["far_off_target_rows"]
        and not science["intervals"]["inconsistent"]
        and report["distinct_observations"] >= 2
        and timing["matched"] >= 2
    )
    return {
        "passed": bool(passed),
        "strict_reference_passed": evidence["passed"],
        "strict_reference_matches": timing["matched"],
        "additional_corroborated": admitted,
        "unmatched": unknown,
        "reference_sha256": REFERENCE_SHA,
        "total": science["rows"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("grid", type=Path)
    args = parser.parse_args()
    evidence = json.loads((args.grid / "mixed-edge-lower-bench.json").read_bytes())
    archive = json.loads((args.grid / "mixed-edge-lower/report.json").read_bytes())
    verdict = assess(evidence, archive)
    print(json.dumps(verdict, indent=2))
    raise SystemExit(0 if verdict["passed"] else 1)
