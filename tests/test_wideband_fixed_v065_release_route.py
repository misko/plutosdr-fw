"""Bind v0.65 sources and reject generic 2R2T/qualified 1R1T mislabelling."""

from __future__ import annotations

import os
import re
import subprocess
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
NAME = "wideband-fixed-v065-source.yaml"
VERSION = "v0.65-plutoplus-spf-wideband-fixed"
BRANCH = "refs/heads/codex/wideband-fixed-v065"
WORKFLOW = ROOT / ".github/workflows/firmware-main.yml"
PACKAGE = ROOT / "scripts/ci/package_main_firmware.sh"


def manifest(name):
    return dict(
        line.split(": ", 1)
        for line in (ROOT / "manifests" / name).read_text().splitlines()
        if ": " in line and not line.startswith("#")
    )


def workflow_selection(key, ref):
    """Resolve the ordered branch/value pairs in the trusted route expression."""
    match = re.search(
        rf"^      {key}: >-\n(?P<expression>.*?)(?=^      \w|^    steps:)",
        WORKFLOW.read_text(),
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None
    pairs = re.findall(r"github.ref == '([^']+)'\s*&&\s*'([^']+)'", match["expression"])
    assert len([branch for branch, _ in pairs if branch == ref]) == 1
    return next(value for branch, value in pairs if branch == ref)


def shell(code, **variables):
    return subprocess.run(
        ["bash", "-euc", code],
        cwd=ROOT,
        env=os.environ | variables,
        text=True,
        capture_output=True,
        check=False,
    )


def test_v065_preserves_unchanged_sources_and_binds_published_components():
    current = manifest(NAME)
    previous = manifest("position-scan-v064-source.yaml")
    changed = {
        "release_state", "libiio_0_25_source", "libiio_0_25_ref",
        "libiio_0_25_archive_sha256", "submodule_buildroot",
        "submodule_buildroot_ref", "versions_buildroot",
    }
    for key, value in previous.items():
        if key not in changed:
            assert current[key] == value, key
    assert current["release_state"] in ("candidate", "final-release")
    assert current["generic_build_topology"] == "revc-2r2t"
    assert current["libiio_0_25_source"] == "927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca"
    assert current["libiio_0_25_ref"] == "refs/tags/wideband-fixed-v065-source/libiio-v1"
    assert re.fullmatch(r"[0-9a-f]{64}", current["libiio_0_25_archive_sha256"])
    assert current["submodule_buildroot"] != previous["submodule_buildroot"]
    assert re.fullmatch(r"[0-9a-f]{40}", current["submodule_buildroot"])
    assert current["submodule_buildroot_ref"] == "refs/tags/wideband-fixed-v065-source/buildroot-v1"
    assert current["versions_buildroot"] == "wideband-fixed-v065-source/buildroot-v1"


def test_v065_active_gitlinks_match_manifest():
    current = manifest(NAME)
    for component in ("buildroot", "linux", "hdl", "hdl-quantulum", "u-boot-xlnx"):
        entry = subprocess.check_output(
            ["git", "ls-files", "--stage", "--", component], cwd=ROOT, text=True,
        ).split()
        key = "submodule_" + component.replace("-", "_")
        assert entry[0] == "160000" and entry[1] == current[key]


@pytest.mark.skipif(not (ROOT / "buildroot/.git").exists(), reason="Buildroot is not initialized; source-graph CI checks its recipe")
def test_v065_pinned_buildroot_recipe_matches_manifest():
    current = manifest(NAME)
    recipe = subprocess.check_output(
        ["git", "show", current["submodule_buildroot"] + ":package/libiio/libiio.mk"],
        cwd=ROOT / "buildroot", text=True,
    )
    hashes = subprocess.check_output(
        ["git", "show", current["submodule_buildroot"] + ":package/libiio/libiio.hash"],
        cwd=ROOT / "buildroot", text=True,
    )
    assert f"LIBIIO_VERSION = {current['libiio_0_25_source']}" in recipe
    assert (
        f"sha256 {current['libiio_0_25_archive_sha256']}  "
        f"libiio-{current['libiio_0_25_source']}.tar.gz"
    ) in hashes.splitlines()


@pytest.mark.parametrize("ref", ["refs/heads/main", BRANCH])
def test_main_and_candidate_choose_generic_2r2t_source_and_distinct_asset_name(ref):
    assert workflow_selection("SPF_GAIN_SERIES_MANIFEST", ref) == NAME
    assert workflow_selection("SPF_PACKAGE_STEM_PREFIX", ref) == "plutoplus-spf-wideband-fixed-v065-2r2t"
    allowed = WORKFLOW.read_text().split("    runs-on:", 1)[0]
    assert ref in allowed
    historical = "refs/heads/codex/position-scan-v064"
    assert workflow_selection("SPF_GAIN_SERIES_MANIFEST", historical) == "position-scan-v064-source.yaml"
    assert workflow_selection("SPF_PACKAGE_STEM_PREFIX", historical) == "plutoplus-spf-position-scan-v064"


@pytest.mark.parametrize("title,ref", [("wideband fixed candidate", BRANCH), ("final release", "refs/heads/main")])
def test_dispatch_identity_executes_exact_version_guard(title, ref):
    match = re.search(
        r"- name: Require the exact " + title + r" identity\n(?P<body>.*?)(?=\n      - name:)",
        WORKFLOW.read_text(), re.DOTALL,
    )
    assert match is not None and f"github.ref == '{ref}'" in match["body"]
    assert "github.event_name == 'workflow_dispatch'" in match["body"]
    command = textwrap.dedent(match["body"].split("        run: |\n", 1)[1])
    assert shell(command, REQUESTED_RELEASE_VERSION=VERSION).returncode == 0
    for wrong in ("", "v0.64-plutoplus-spf-position-scan", VERSION + "-dirty"):
        assert shell(command, REQUESTED_RELEASE_VERSION=wrong).returncode != 0


@pytest.mark.parametrize("state", ["candidate", "final-release"])
def test_packager_enforces_v065_requested_and_embedded_version(state):
    text = PACKAGE.read_text()
    command = text[text.index("protected_version=''"):text.index('file "$rootfs_check/')]
    command = 'fail() { printf "%s\\n" "$*" >&2; exit 1; }\n' + command
    variables = {"MANIFEST": NAME, "RELEASE_STATE": state, "RELEASE_VERSION": VERSION, "packed_version": VERSION}
    assert shell(command, **variables).returncode == 0
    wrong_requested = variables | {"RELEASE_VERSION": "v0.64-plutoplus-spf-position-scan"}
    assert "protected route requires" in shell(command, **wrong_requested).stderr
    wrong_packed = variables | {"packed_version": "v0.64-plutoplus-spf-position-scan"}
    assert "packaged device-fw" in shell(command, **wrong_packed).stderr


def write_board_dtb(path, board, paired):
    dds = "ad9361" if paired else "ad9364"
    paired_property = "adi,2rx-2tx-mode-enable;" if paired else ""
    source = f'''/dts-v1/;
/ {{
    model = "Analog Devices PlutoSDR Rev.{board} (Z7010/AD9363)";
    amba {{ spi@e0006000 {{ ad9361-phy@0 {{
        compatible = "adi,ad9361"; {paired_property}
    }}; }}; }};
    fpga-axi@0 {{ cf-ad9361-dds-core-lpc@79024000 {{
        compatible = "adi,axi-{dds}-dds-6.00.a";
    }}; }};
}};
'''
    subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", str(path), "-"],
                   input=source, text=True, capture_output=True, check=True)


def test_actual_packaging_topology_gate_rejects_highrate_single_rx_as_generic(tmp_path):
    text = PACKAGE.read_text()
    begin = text.index("# The generic v0.65 build is Rev.C 2R2T.")
    command = text[begin:text.index("\nramdisk_index=", begin)]
    # Substitute only FIT extraction; execute the real package route and DTB checker.
    command = '''dumpimage() { cp "$FIXTURE/fdt-$4.dtb" "$6"; }
''' + command
    fixtures, output = tmp_path / "fixtures", tmp_path / "packed"
    fixtures.mkdir()
    output.mkdir()
    for index, board in enumerate("ABC"):
        write_board_dtb(fixtures / f"fdt-{index}.dtb", board, board == "C")
    variables = {"MANIFEST": NAME, "FIXTURE": str(fixtures), "ARTIFACT_ROOT": str(output), "dfu": "unused.dfu"}
    passed = shell(command, **variables)
    assert passed.returncode == 0, passed.stderr
    write_board_dtb(fixtures / "fdt-2.dtb", "C", False)
    rejected = shell(command, **variables)
    assert rejected.returncode != 0
    assert "2R2T property is missing" in rejected.stderr


def test_ci_keeps_historical_checks_and_protects_new_source_manifest():
    ci = (ROOT / ".github/workflows/firmware.yml").read_text()
    assert "python3-numpy" in ci and "device-tree-compiler" in ci
    for version in ("v062", "v063", "v064", "v065"):
        assert f"python3 -m unittest discover -s scripts/{version} -v" in ci
    checker = (ROOT / "scripts/check_tandem_release_offline.sh").read_text()
    assert "tests/test_wideband_fixed_v065_release_route.py" in checker
    assert f"    ./scripts/check_source_graph.sh manifests/{NAME}" in checker
    assert "SOURCE_GRAPH_CHECK_WORKTREE=0 ./scripts/check_source_graph.sh manifests/position-scan-v064-source.yaml" in checker
    for path in ("scripts/build_gain_series_candidate.sh", "scripts/ci/package_main_firmware.sh"):
        text = (ROOT / path).read_text()
        protected_inventory = text.split("case ", 1)[1] if path.endswith("package_main_firmware.sh") else text.split('case "$manifest_name" in', 1)[1]
        assert NAME in protected_inventory.split("esac", 1)[0]
        assert "protected manifest differs from its committed HEAD blob" in text


def test_native_ci_tests_current_counter_provider_and_preserves_legacy_suites():
    current = manifest(NAME)
    ci = (ROOT / ".github/workflows/firmware.yml").read_text()
    job = ci.split("  continuous-scanner-native:", 1)[1]
    for pin in ("libiio_0_25_source", "metadata_source", "submodule_linux"):
        assert f"ref: {current[pin]}" in job
    for step in ("Build and run scanner protocol, scheduling and lifecycle suites", "Check scanner and public command parsing under sanitizers"):
        body = job.split(f"      - name: {step}\n", 1)[1].split("      - name:", 1)[0]
        assert '-DIIOD_BUFFER_METADATA_PROVIDER="$PWD/scanner/iiod/spf-buffer-metadata.c"' in body
        assert '-DIIOD_BUFFER_METADATA_INCLUDE_DIRS="$PWD/metadata;$PWD/counter-uapi"' in body
        assert "counter-kernel/include/uapi" not in body
        assert "spf_radio_frame_v3.c" in body and "spf_thread_join.c" in body
        suites = re.search(r"suites=\((.*?)\)", body, re.DOTALL)
        assert suites is not None
        for suite in ("test_spf_scan_policy", "test_spf_scan_protocol", "test_spf_scan_session", "test_spf_scan_radio", "test_spf_visit_queue", "test_spf_visit_capacity", "test_spf_position_scan", "test_spf_counter_metadata", "test_spf_ddr_burst_request"):
            assert suite in suites[1].split()
        assert 'for suite in "${suites[@]}"' in body
        assert "test_metadata_drain_server" in body
        if "sanitizers" in step:
            assert "-fsanitize=address,undefined" in body
            assert "-DCMAKE_C_FLAGS_DEBUG='-g -fvisibility=default'" in body


def test_native_ci_stages_device_uapi_without_shadowing_system_linux_headers(tmp_path):
    ci = (ROOT / ".github/workflows/firmware.yml").read_text()
    stage = ci.split("      - name: Stage only the device UAPI for userspace tests\n", 1)[1]
    stage = stage.split("      - name:", 1)[0].split("        run: |\n", 1)[1]
    command = textwrap.dedent(stage)
    raw = tmp_path / "counter-kernel/include/uapi/linux"
    raw.mkdir(parents=True)
    header = b"#include <linux/types.h>\nstruct device_request { __u64 counter; };\n"
    (raw / "adi_tandem_agc.h").write_bytes(header)
    (raw / "types.h").write_text('#error "Raw kernel headers must not shadow exported system headers"\n')
    probe = "#include <linux/adi_tandem_agc.h>\nint main(void) { return sizeof(struct device_request) != 8; }\n"
    wrong = subprocess.run(
        ["cc", "-x", "c", "-fsyntax-only", "-I", str(raw.parent), "-"],
        input=probe, text=True, capture_output=True, check=False,
    )
    assert wrong.returncode != 0 and "Raw kernel headers" in wrong.stderr
    subprocess.run(["bash", "-euc", command], cwd=tmp_path, check=True)
    staged = tmp_path / "counter-uapi"
    assert (staged / "linux/adi_tandem_agc.h").read_bytes() == header
    assert not (staged / "linux/types.h").exists()
    subprocess.run(
        ["cc", "-x", "c", "-fsyntax-only", "-I", str(staged), "-"],
        input=probe, text=True, capture_output=True, check=True,
    )
