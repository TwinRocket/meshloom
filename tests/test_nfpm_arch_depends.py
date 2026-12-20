"""Per-architecture deb dependencies of the nFPM template.

armhf is assembled on Debian trixie and compiles some extensions there (cffi among
them), so its tree needs glibc 2.38 and the system libffi; the amd64 and arm64 wheels
bundle what they need. These tests render the real template through the real
filter of build_nfpm_packages.sh, and check that the smoke stage of
Dockerfile.nfpm-armhf installs exactly the armhf-only packages.
"""

import re
import subprocess
from pathlib import Path

import pytest
import yaml

from tests.platform_support import LINUX_SCRIPTS, not_on_windows

pytestmark = not_on_windows(LINUX_SCRIPTS)

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "pkg/nfpm/nfpm.yaml.tmpl"
SCRIPT = ROOT / "scripts/build/build_nfpm_packages.sh"


ARCHES = ("amd64", "arm64", "armhf")
MARKER = re.compile(r" # ARCH:(!?)([a-z0-9]+)[ \t]*$")


def _filter(text: str, arch: str) -> str:
    script = SCRIPT.read_text(encoding="utf-8")
    match = re.search(r"^filter_arch_lines\(\) \{\n.*?^\}\n", script, re.S | re.M)
    assert match, "build_nfpm_packages.sh must define filter_arch_lines"
    result = subprocess.run(
        ["bash", "-c", f'{match.group(0)}filter_arch_lines "$1"', "_", arch],
        input=text,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _render(arch: str) -> str:
    return _filter(TEMPLATE.read_text(encoding="utf-8"), arch)


def test_every_marker_is_one_the_filter_recognises() -> None:
    # A marker the filter does not match would ship verbatim, or silently on every arch.
    for line in TEMPLATE.read_text(encoding="utf-8").splitlines():
        if not re.search(r"#\s*ARCH\s*:", line, re.I) or line.lstrip().startswith("#"):
            continue
        match = MARKER.search(line)
        assert match, f"unrecognised arch marker: {line!r}"
        assert match.group(2) in ARCHES, line


def test_filter_accepts_trailing_blanks_after_a_marker() -> None:
    text = "a: 1 # ARCH:armhf  \nb: 2 # ARCH:!armhf\t\nc: 3 # ARCH:amd64 \n"
    assert _filter(text, "armhf") == "a: 1\n"
    assert _filter(text, "amd64") == "b: 2\nc: 3\n"
    assert _filter(text, "arm64") == "b: 2\n"


def _overrides(arch: str) -> dict:
    return yaml.safe_load(_render(arch))["overrides"]


@pytest.mark.parametrize("arch", ["amd64", "arm64"])
def test_wheel_arches_depend_on_libc6_only(arch: str) -> None:
    assert _overrides(arch)["deb"]["depends"] == ["libc6"]


def test_armhf_declares_what_its_compiled_extensions_need() -> None:
    assert _overrides("armhf")["deb"]["depends"] == ["libc6 (>= 2.38)", "libffi8"]


@pytest.mark.parametrize("arch", ARCHES)
def test_rpm_side_and_markers(arch: str) -> None:
    rendered = _render(arch)
    assert not re.search(r" # ARCH:!?[a-z0-9]+$", rendered, re.M)
    overrides = yaml.safe_load(rendered)["overrides"]
    assert overrides["rpm"]["depends"] == ["glibc"]
    for target in ("deb", "rpm"):
        assert overrides[target]["recommends"] == ["bubblewrap"]
        assert overrides[target]["suggests"] == ["fail2ban"]


def test_armhf_smoke_stage_installs_exactly_the_armhf_depends() -> None:
    names = {d.split()[0] for d in _overrides("armhf")["deb"]["depends"]} - {"libc6"}
    dockerfile = (ROOT / "Dockerfile.nfpm-armhf").read_text(encoding="utf-8")
    smoke = dockerfile.split(" AS smoke", 1)[1].split("\nFROM ", 1)[0]
    install = re.search(r"apt-get install -y --no-install-recommends ([^\\\n]+)", smoke)
    assert install, "the smoke stage must install the armhf Depends"
    assert set(install.group(1).split()) == names
    assert "from=tree,source=/opt/meshloom,target=/opt/meshloom" in smoke
    final = dockerfile.rsplit("\nFROM ", 1)[1]
    assert "COPY --from=smoke " in final
    assert "COPY --from=tree /opt/meshloom /opt/meshloom" in final
