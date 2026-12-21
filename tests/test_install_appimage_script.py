"""Smoke tests for install-appimage.sh.

The script integrates a downloaded AppImage into the desktop (menu entry +
icon). We can't run a real AppImage in CI, so we verify shape, help, syntax,
and that --uninstall is safe to run when nothing is installed.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "install-appimage.sh"


def _run(
    args: list[str], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def test_script_exists_and_executable() -> None:
    assert SCRIPT.is_file()
    assert os.access(SCRIPT, os.X_OK), "install-appimage.sh is not executable"


def test_passes_bash_syntax_check() -> None:
    result = subprocess.run(
        ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


def test_help_shows_usage() -> None:
    result = _run(["--help"])
    assert result.returncode == 0
    assert "install-appimage.sh" in result.stdout
    assert "--uninstall" in result.stdout


def test_help_is_the_header_comment_and_no_code() -> None:
    """TASKS R399: `--help` printed lines 2 to 20 of the file, which ran past
    the header into `set -euo pipefail`. It now prints the header comment, from
    line 2 to the first line that is not a comment, and nothing else."""
    result = _run(["--help"])
    assert result.returncode == 0
    lines = SCRIPT.read_text(encoding="utf-8").splitlines()
    end = next(i for i, line in enumerate(lines[1:], 1) if not line.startswith("#"))
    header = [re.sub(r"^# ?", "", line) for line in lines[1:end]]
    assert len(header) >= 10, "the header the help prints is missing"
    assert result.stdout.splitlines() == header
    assert "set -euo pipefail" not in result.stdout


def test_uninstall_is_safe_with_nothing_installed(tmp_path: Path) -> None:
    # Point XDG/HOME at a temp dir so we don't touch the real desktop.
    env = dict(os.environ)
    env["HOME"] = str(tmp_path)
    env["XDG_DATA_HOME"] = str(tmp_path / ".local" / "share")
    result = _run(["--uninstall"], env=env)
    assert result.returncode == 0
    assert "Removed" in result.stdout


def test_install_without_appimage_errors_clearly(tmp_path: Path) -> None:
    # Empty HOME and cwd → no AppImage to find → a helpful non-zero exit.
    env = dict(os.environ)
    env["HOME"] = str(tmp_path)
    env["XDG_DATA_HOME"] = str(tmp_path / ".local" / "share")
    result = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(tmp_path),
        env=env,
    )
    assert result.returncode != 0
    assert "Couldn't find" in result.stderr or "find a" in result.stderr


def test_search_skips_a_folder_named_like_an_appimage(tmp_path: Path) -> None:
    """Regression (review 2026-10-27, item 3.6): the search no longer parses `ls`.

    `ls -1 "$dir"/platterpus*.AppImage | head -1` listed a FOLDER's contents when
    the glob matched a folder, so the search returned a bare file name from
    inside it, which is not a path, and the install failed or copied the wrong
    thing. A glob with a regular-file test skips the folder and goes on to the
    real AppImage in ~/Downloads.
    """
    env = dict(os.environ)
    env["HOME"] = str(tmp_path)
    env["XDG_DATA_HOME"] = str(tmp_path / ".local" / "share")
    work = tmp_path / "work"
    decoy = work / "platterpus-old.AppImage"
    decoy.mkdir(parents=True)
    (decoy / "readme.txt").write_text("a folder, not an AppImage\n")
    real = tmp_path / "Downloads" / "platterpus-x86_64.AppImage"
    real.parent.mkdir()
    real.write_text("#!/bin/sh\necho fake\n")
    real.chmod(0o755)

    result = subprocess.run(
        ["bash", str(SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(work),
        env=env,
    )

    assert result.returncode == 0, result.stderr
    installed = tmp_path / "Applications" / "platterpus-x86_64.AppImage"
    assert installed.read_text() == real.read_text(), result.stdout


def test_no_shell_script_here_parses_ls_output() -> None:
    """Static sweep for item 3.6: `$(ls …)` is not used to find a file.

    Covers the two scripts the review named. The floor proves both were read.
    """
    scripts = [SCRIPT, REPO_ROOT / "build" / "build_appimage.sh"]
    texts = [p.read_text(encoding="utf-8") for p in scripts]
    assert all(len(t) > 1000 for t in texts), "the sweep is not reading the scripts"
    offenders = [
        f"{p.name}: {line.strip()}"
        for p, t in zip(scripts, texts, strict=True)
        for line in t.splitlines()
        if "$(ls " in line and not line.lstrip().startswith("#")
    ]
    assert not offenders, offenders


def test_install_creates_then_removes_uninstall_shortcut(tmp_path: Path) -> None:
    """A full install drops the AppImage, an app launcher, AND an 'Uninstall
    Platterpus' shortcut + a staged copy of uninstall.sh; --uninstall removes
    the integration again."""
    env = dict(os.environ)
    env["HOME"] = str(tmp_path)
    env["XDG_DATA_HOME"] = str(tmp_path / ".local" / "share")

    # A stand-in AppImage (icon extraction fails → stock-icon fallback, fine).
    appimage = tmp_path / "platterpus-x86_64.AppImage"
    appimage.write_text("#!/bin/sh\necho fake\n")
    appimage.chmod(0o755)

    apps = tmp_path / "Applications"
    desktop_dir = tmp_path / ".local" / "share" / "applications"
    uninstall_desktop = desktop_dir / "platterpus-uninstall.desktop"
    staged_uninstaller = apps / "platterpus-uninstall.sh"

    install = _run([str(appimage)], env=env)
    assert install.returncode == 0, install.stderr
    assert uninstall_desktop.is_file()
    assert staged_uninstaller.is_file()
    # The shortcut runs the staged uninstaller.
    assert "platterpus-uninstall.sh" in uninstall_desktop.read_text()

    remove = _run(["--uninstall"], env=env)
    assert remove.returncode == 0, remove.stderr
    assert not uninstall_desktop.exists()
    assert not staged_uninstaller.exists()
