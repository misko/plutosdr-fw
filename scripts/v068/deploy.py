"""Serial-bound RAM boot and qualified persistent promotion of the variable-dwell scanner."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v067 import deploy as scanner
from scripts.v068 import package


def verify_plans(plans):
    for count in (4, 48):
        dwell = [20, 100] * (count // 2)
        rows = [p for p in plans if p.get("target_count") == count and p.get("dwell_ms") == dwell]
        scanner.require(len(rows) == 1 and rows[0].get("complete_sweeps", 0) >= 2
                        and rows[0].get("iq_counter_verified") is True and rows[0].get("restored") is True,
                        f"missing verified alternating {count}-entry dwell plan")
        if count == 4:
            scanner.require(rows[0].get("all_targets_verified") is True,
                            "each cabled target at both dwell lengths must pass")


RELEASE = scanner.Release(
    package=package, artifact_schema="plutosdr-fw.variable-dwell-artifact/v1", wire_version=8,
    qualification_schema="plutosdr-fw.variable-dwell-qualification/v1", profile_prefix="variable-dwell-v068",
    baseline=scanner.pack.VERSION, baseline_fit_bytes=12_819_187,
    baseline_fit_sha256="42c04f5404b6971eeac005b15d6f1b64c7278d7e8bd9a976692e0de51b2e1026",
    baseline_single=False, verify_plans=verify_plans,
    extra_artifact_fields=(("minimum_dwell_ms", 20), ("maximum_dwell_ms", 100), ("guard_ms", 20)),
)


if __name__ == "__main__":
    scanner.main(RELEASE)
