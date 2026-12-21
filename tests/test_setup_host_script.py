"""Smoke tests for setup-host.sh.

The script provisions a Distrobox container and installs system packages,
so it can't be run for real in CI. We verify shape and that --dry-run is a
true no-op (prints commands, changes nothing).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SETUP = REPO_ROOT / "setup-host.sh"


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SETUP), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_script_exists_and_is_executable() -> None:
    assert SETUP.is_file()
    assert os.access(SETUP, os.X_OK), "setup-host.sh is not executable"


def test_passes_bash_syntax_check() -> None:
    result = subprocess.run(
        ["bash", "-n", str(SETUP)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_help_exits_zero_and_shows_usage() -> None:
    result = _run(["--help"])
    assert result.returncode == 0
    assert "setup-host.sh" in result.stdout
    assert "--dry-run" in result.stdout
    assert "--no-gui" in result.stdout


def test_help_says_where_picard_is_offered() -> None:
    """TASKS R399: the help said the GUI offers Picard "on first run". The
    first-run offers (main_window_provision._make_first_run_offers) are the
    settings-reset notice, menu integration, host setup and drive setup, and
    the launch-time dependency check never offers an optional extra; Picard
    is offered by the menu item the app itself names."""
    from platterpus.ui.dependency_check_status import RERUN_PATH

    result = _run(["--help"])
    assert result.returncode == 0
    help_text = " ".join(result.stdout.split())
    assert "first run" not in help_text
    assert RERUN_PATH in help_text


def test_unknown_flag_exits_non_zero() -> None:
    result = _run(["--bogus"])
    assert result.returncode != 0
    assert "Unknown option" in result.stderr or "Unknown option" in result.stdout


def test_dry_run_prints_all_steps_without_executing() -> None:
    result = _run(["--dry-run", "--yes"])
    assert result.returncode == 0
    out = result.stdout
    assert "DRY RUN" in out
    # Every mutating command must be a DRY-RUN line, never executed. cyanrip is
    # the sole backend (KDD-18, the previous backend removed 2026-06-30); the
    # container gets
    # flac + cyanrip installed and exported.
    assert "DRY-RUN: distrobox create" in out
    assert "DRY-RUN: distrobox enter ripping -- sudo dnf install -y flac" in out
    assert "DRY-RUN: distrobox enter ripping -- sudo dnf install -y cyanrip" in out
    assert "distrobox-export --bin /usr/bin/cyanrip" in out
    # Run from this checkout → it must NOT try to clone.
    assert "git clone" not in out
    assert "Running from a checkout" in out


def test_dry_run_checks_for_a_container_backend() -> None:
    # Distrobox needs podman/docker; the script must verify a backend exists
    # before trying to create the container (the Ubuntu install gotcha).
    result = _run(["--dry-run", "--yes", "--no-gui"])
    assert result.returncode == 0
    assert "container backend" in result.stdout


def test_dry_run_no_gui_skips_install_step() -> None:
    result = _run(["--dry-run", "--yes", "--no-gui"])
    assert result.returncode == 0
    assert "skipped (--no-gui)" in result.stdout
    assert "dev-setup.sh" not in result.stdout


def test_custom_container_and_image_are_used() -> None:
    result = _run(
        ["--dry-run", "--yes", "--container", "myrip", "--image", "fedora:41"]
    )
    assert result.returncode == 0
    assert "--name myrip --image fedora:41" in result.stdout


def test_opensuse_uses_zypper_for_distrobox_and_backend(tmp_path: Path) -> None:
    """On openSUSE the script installs Distrobox + podman via zypper.

    Distro detection reads OS_RELEASE_FILE (defaults to /etc/os-release),
    so we point it at an openSUSE fixture and confirm the dry-run picks the
    zypper branch instead of the upstream-installer fallback.
    """
    os_release = tmp_path / "os-release"
    os_release.write_text('ID="opensuse-tumbleweed"\nID_LIKE="suse opensuse"\n')
    env = dict(os.environ)
    env["OS_RELEASE_FILE"] = str(os_release)
    result = subprocess.run(
        ["bash", str(SETUP), "--dry-run", "--yes", "--no-gui"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode == 0, result.stderr
    out = result.stdout
    # At least the Distrobox install path is exercised on a host without
    # distrobox; assert the zypper branch was taken, not the curl fallback.
    assert "zypper --non-interactive install distrobox" in out
    assert "upstream installer" not in out


@pytest.mark.skipif(
    shutil.which("distrobox") is not None,
    reason="the Distrobox step is skipped on a host that already has it",
)
def test_unknown_distro_stops_with_instructions_instead_of_a_root_script(
    tmp_path: Path,
) -> None:
    """Regression (external review 2026-10-27, item 1.2).

    On an unrecognised distro the script used to run
    `curl -s <distrobox main-branch installer> | sudo sh`: an unverified
    download, executed as root. It now says how to install Distrobox and stops,
    even in a dry run, and nothing it prints is a download.
    """
    os_release = tmp_path / "os-release"
    os_release.write_text("ID=tinycore\n", encoding="utf-8")
    env = dict(os.environ, OS_RELEASE_FILE=str(os_release))
    result = subprocess.run(
        ["bash", str(SETUP), "--dry-run", "--yes", "--no-gui"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    assert result.returncode != 0, result.stdout
    assert "will not install Distrobox itself" in result.stderr, result.stderr
    assert "package manager" in result.stderr
    assert "curl" not in result.stdout + result.stderr


def test_no_install_pipes_a_download_into_a_shell() -> None:
    """Static sweep: nothing in the script feeds a download to `sh`.

    The behavioural test above needs a host without Distrobox; this one holds
    everywhere, so the fix cannot silently return on a machine that has it.
    """
    text = SETUP.read_text(encoding="utf-8")
    code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    assert len(code) > 100, "the sweep is not reading setup-host.sh"
    offenders = [
        line
        for line in code
        if re.search(r"\|\s*(?:sudo\s+|pkexec\s+)?(?:ba)?sh\b", line)
    ]
    assert not offenders, offenders


def test_both_install_paths_offer_a_zypper_branch() -> None:
    """Static guard: both the Distrobox and backend installers handle suse."""
    text = SETUP.read_text()
    assert "*suse*)" in text
    assert text.count("zypper --non-interactive install") >= 2


def test_cyanrip_installs_and_exports_by_default(tmp_path: Path) -> None:
    """cyanrip is the sole backend (KDD-18) so it's always installed — the COPR
    repo file is added, cyanrip is installed, and it's exported to the host —
    mirroring the GUI wizard's cyanrip step (keep the two in sync)."""
    result = _run(["--dry-run", "--yes", "--no-gui"])
    assert result.returncode == 0
    out = result.stdout
    assert "copr-barsnick-non-fed.repo" in out
    assert "dnf install -y cyanrip" in out
    assert "distrobox-export --bin /usr/bin/cyanrip" in out
    # The stanza must stay version-generic and GPG-checked — $releasever
    # reaches dnf literally (never shell-expanded) and gpgcheck stays on.
    assert "fedora-$releasever-$basearch" in out
    assert "gpgcheck=1" in out


def test_flac_installed_and_exported_alongside_cyanrip(tmp_path: Path) -> None:
    """flac (flac + metaflac) ships in the container too: flac powers the
    encode-verify + CTDB decode, metaflac is the post-rip tag editor."""
    result = _run(["--dry-run", "--yes", "--no-gui"])
    assert result.returncode == 0
    out = result.stdout
    assert "dnf install -y flac" in out
    assert "distrobox-export --bin /usr/bin/metaflac" in out
    assert "distrobox-export --bin /usr/bin/flac" in out


@pytest.mark.parametrize("mode", ["fail", "big"])
def test_a_failed_container_listing_is_not_read_as_no_container(
    tmp_path: Path, mode: str
) -> None:
    """Regression (2026-10-12): a failed `distrobox list` read as "no container".

    `container_exists` piped the listing into `grep -q`, so a listing that failed,
    or one long enough for the SIGPIPE race under `set -o pipefail`, said "absent"
    and the script went on to create a container that might already exist. It
    now stops and says the listing failed.
    """
    shims = tmp_path / "shims"
    shims.mkdir()
    shim = shims / "distrobox"
    if mode == "fail":
        body = 'echo "simulated listing failure" >&2\nexit 1\n'
    else:
        body = 'echo "ripping"\nhead -c 2000000 /dev/zero | tr "\\0" "x" | fold -w 80\n'
    shim.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    shim.chmod(0o755)
    env = dict(os.environ, PATH=f"{shims}:{os.environ.get('PATH', '')}")
    result = subprocess.run(
        ["bash", str(SETUP), "--dry-run", "--yes", "--no-gui"],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    if mode == "fail":
        assert result.returncode != 0, result.stdout
        assert "Could not list Distrobox containers" in result.stderr, result.stderr
        assert "simulated listing failure" in result.stderr
        assert "distrobox create" not in result.stdout
    else:
        assert result.returncode == 0, result.stderr
        assert "Container 'ripping' already exists" in result.stdout, result.stdout
        assert "distrobox create" not in result.stdout
