"""Tests for uninstall.sh and the command-line uninstaller it launches (TASKS R190).

``uninstall.sh`` is a thin launcher for ``platterpus.deps.uninstall_cli``, which
reads the same footprint and engine as the in-app dialog. The launcher is run
only with ``--help`` and ``--dry-run`` here (a real run from a checkout would
also remove that checkout's ``.venv``); real removals run the CLI module
directly, in a fake home, with stand-ins for distrobox, podman and flatpak.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
UNINSTALL = REPO_ROOT / "uninstall.sh"


def _env(home: Path, shims: Path | None = None) -> dict[str, str]:
    env = {
        **os.environ,
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local" / "share"),
        "XDG_STATE_HOME": str(home / ".local" / "state"),
    }
    if shims is not None:
        env["PATH"] = f"{shims}:{os.environ.get('PATH', '')}"
    return env


def _launcher(
    args: list[str], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(UNINSTALL), *args],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )


def _cli(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "platterpus.deps.uninstall_cli", *args],
        capture_output=True,
        text=True,
        check=False,
        env={**env, "PYTHONPATH": str(REPO_ROOT / "src")},
        stdin=subprocess.DEVNULL,
    )


def _shims(tmp_path: Path, mode: str = "ok") -> Path:
    """distrobox, podman and flatpak stand-ins that log each call.

    ``ok``: a container named ``ripping-old`` (NOT ours), no image, no Picard.
    ``fail``: every listing fails, as a broken podman socket would make it.
    """
    folder = tmp_path / f"shims-{mode}"
    folder.mkdir()
    calls = tmp_path / "calls.log"
    bodies = {
        "distrobox": 'echo "ID | NAME | STATUS"; echo "1 | ripping-old | Up"',
        "podman": 'echo "Error: image not known" >&2; exit 125',
        "flatpak": "exit 0",
    }
    for tool, body in bodies.items():
        if mode == "fail":
            body = 'echo "simulated listing failure" >&2; exit 1'
        shim = folder / tool
        shim.write_text(
            f'#!/bin/bash\necho "{tool} $*" >> "{calls}"\n{body}\n', encoding="utf-8"
        )
        shim.chmod(0o755)
    # The desktop's own menu refreshers do nothing here. The uninstaller starts them
    # and does not wait (`appimage_integration._default_refresh`), so a real one, on a
    # KDE machine, writes KDE's cache into this test's home at a moment of its own.
    # `/bin/true` by link, so none of them is one of the calls a test counts.
    for refresher in ("update-desktop-database", "kbuildsycoca6", "kbuildsycoca5"):
        (folder / refresher).symlink_to("/bin/true")
    return folder


#: What an uninstall leaves in :func:`_home`: the person's own files.
_THEIRS = ["Downloads/another-program.txt", "Music/rips/Album/01.txt"]


def _home(tmp_path: Path, output_dir: str | None = None) -> Path:
    home = tmp_path / "home"
    files = [
        ".config/platterpus/config.toml",
        ".local/share/platterpus/log.txt",
        "Downloads/output-platterpus/logs/log.txt",
        "Downloads/another-program.txt",
        ".cache/platterpus/cyanrip-fork/meson.build",
        "platterpus-rig/rigsession1/log.txt",
        "Applications/platterpus-x86_64.AppImage",
        "Applications/.platterpus-install.part",
        "Music/rips/Album/01.txt",
    ]
    for rel in files:
        (home / rel).parent.mkdir(parents=True, exist_ok=True)
        (home / rel).write_text("x", encoding="utf-8")
    if output_dir is not None:
        (home / ".config/platterpus/config.toml").write_text(
            f'output_dir = "{output_dir}"\n', encoding="utf-8"
        )
    return home


def test_script_exists_and_is_executable() -> None:
    assert UNINSTALL.is_file()
    assert os.access(UNINSTALL, os.X_OK), "uninstall.sh is not executable"


def test_help_exits_zero_and_shows_usage() -> None:
    result = _launcher(["--help"])
    assert result.returncode == 0, result.stderr
    for flag in (
        "Uninstall Platterpus",
        "--full",
        "--dry-run",
        "--keep-settings",
    ):
        assert flag in result.stdout, flag


def test_unknown_flag_exits_non_zero() -> None:
    result = _launcher(["--bogus-flag"])
    assert result.returncode != 0
    assert "unrecognized arguments" in result.stderr


def test_the_launcher_dry_run_lists_and_touches_nothing(tmp_path: Path) -> None:
    home = _home(tmp_path)
    before = sorted(home.rglob("*"))
    result = _launcher(["--dry-run", "--yes"], env=_env(home, _shims(tmp_path)))
    assert result.returncode == 0, result.stderr
    out = result.stdout
    assert "DRY RUN" in out
    assert "Will remove:" in out
    for expected in (".cache/platterpus", "platterpus-rig", ".platterpus-install.part"):
        assert expected in out, expected
    assert sorted(home.rglob("*")) == before
    assert f"the clone at {REPO_ROOT}" in out
    assert "Music/rips" not in out.split("Not touched:")[0], "music planned"
    assert f"your music in {home}/Music/rips" in out.split("Not touched:")[1]


def test_the_cli_removes_everything_but_rips_and_the_clone(tmp_path: Path) -> None:
    home = _home(tmp_path)
    result = _cli(["--yes"], _env(home, _shims(tmp_path)))
    assert result.returncode == 0, result.stdout + result.stderr
    left = sorted(str(p.relative_to(home)) for p in home.rglob("*") if p.is_file())
    assert left == _THEIRS, left
    assert "✓ Uninstalled, and a check afterwards found nothing" in result.stdout


def test_a_container_that_only_contains_the_name_is_not_removed(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _cli(["--yes"], _env(home, _shims(tmp_path)))
    calls = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "distrobox list" in calls
    assert "distrobox rm" not in calls, "ripping-old is not the 'ripping' container"


def test_there_is_no_way_to_ask_for_the_music_to_go(tmp_path: Path) -> None:
    """``--remove-rips`` deleted the music folder until 2026-12-26 (TASKS R445).
    A script that still passes it is refused, and nothing at all is removed."""
    home = _home(tmp_path)
    before = sorted(home.rglob("*"))
    result = _cli(["--yes", "--remove-rips"], _env(home, _shims(tmp_path)))
    assert result.returncode != 0
    assert "unrecognized arguments: --remove-rips" in result.stderr
    assert sorted(home.rglob("*")) == before


def test_music_kept_inside_our_folder_keeps_that_folder(tmp_path: Path) -> None:
    ours = tmp_path / "home" / "Downloads" / "output-platterpus"
    home = _home(tmp_path, output_dir=str(ours / "rips"))
    (ours / "rips/Album").mkdir(parents=True)
    (ours / "rips/Album/01.txt").write_text("x")
    result = _cli(["--yes"], _env(home, _shims(tmp_path)))
    assert result.returncode == 0, result.stdout + result.stderr
    assert (ours / "rips/Album/01.txt").exists()
    assert "your music is in" in result.stdout
    assert not (home / ".config/platterpus").exists()


def test_keep_flags_keep_their_groups(tmp_path: Path) -> None:
    home = _home(tmp_path)
    _cli(["--yes", "--keep-settings", "--keep-logs"], _env(home, _shims(tmp_path)))
    assert (home / ".config/platterpus/config.toml").exists()
    assert (home / ".local/share/platterpus/log.txt").exists()
    assert (home / "platterpus-rig/rigsession1/log.txt").exists()
    assert (home / "Downloads/output-platterpus/logs/log.txt").exists()
    assert not (home / ".cache/platterpus").exists()


def test_a_probe_that_cannot_tell_is_never_reported_as_not_present(
    tmp_path: Path,
) -> None:
    """Regression (2026-10-12): a failed listing read as "not installed".

    With a failing ``distrobox list`` or ``flatpak list``, the old script said
    the container and Picard were "not present" and left them installed. Now the
    plan says it could not check, quotes the tool, and leaves them in place.
    """
    home = _home(tmp_path)
    result = _cli(["--dry-run"], _env(home, _shims(tmp_path, "fail")))
    out = result.stdout
    assert result.returncode == 0, result.stderr
    assert "Could not check (left in place):" in out
    assert "simulated listing failure" in out, "the tool's own words were dropped"
    unchecked = out.split("Could not check (left in place):")[1]
    assert "'ripping' container" in unchecked and "Picard" in unchecked


# --- In process: the same CLI, measured by coverage --------------------------


class _QuietRunner:
    """No container tool, no Flatpak: only the files in the fake home count."""

    def which(self, name: str) -> bool:
        return False

    def run(self, argv: list[str], timeout: float = 60.0) -> tuple[int, str]:
        raise AssertionError(f"no command expected: {argv}")

    def cancel(self) -> None:
        pass


@pytest.fixture()
def cli_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    from platterpus.deps import uninstall_cli

    home = _home(tmp_path, output_dir=str(tmp_path / "home" / "Music" / "rips"))
    for key, value in _env(home).items():
        if key in ("HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            monkeypatch.setenv(key, value)
    monkeypatch.setattr(uninstall_cli, "UninstallRunner", _QuietRunner)
    monkeypatch.setattr(
        uninstall_cli, "CONFIG_PATH", home / ".config/platterpus/config.toml"
    )
    # Patched where the work is, not at `host_teardown._default_refresh_menu`: the
    # engine took that function as a field default when its class was made, so
    # replacing the name reached nothing. The real `kbuildsycoca5` ran, unwaited
    # for, and now and then its lock file was in this home when it was counted.
    refreshed: list[int] = []
    monkeypatch.setattr(
        "platterpus.appimage_integration._default_refresh", lambda: refreshed.append(1)
    )
    return home


def test_cli_dry_run_in_process_changes_nothing(
    cli_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from platterpus.deps import uninstall_cli

    before = sorted(cli_home.rglob("*"))
    assert uninstall_cli.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "Will remove:" in out
    planned = out.split("Will remove:")[1].split("Not touched:")[0]
    assert f"{cli_home}/Downloads/output-platterpus" in planned
    assert "Music/rips" not in planned
    assert sorted(cli_home.rglob("*")) == before


def test_cli_declined_question_removes_nothing(
    cli_home: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from platterpus.deps import uninstall_cli

    monkeypatch.setattr("builtins.input", lambda _prompt: "n")
    assert uninstall_cli.main([]) == 0
    assert "Nothing was removed." in capsys.readouterr().out
    assert (cli_home / ".cache/platterpus").exists()


def test_cli_yes_removes_and_reports_from_the_rescan(
    cli_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    from platterpus.deps import uninstall_cli

    assert uninstall_cli.main(["--yes", "--keep-picard", "--full"]) == 0
    out = capsys.readouterr().out
    assert "✓ Uninstalled, and a check afterwards found nothing" in out
    assert f"your music in {cli_home}/Music/rips" in out.split("Not touched:")[1]
    left = sorted(
        str(p.relative_to(cli_home)) for p in (cli_home).rglob("*") if p.is_file()
    )
    assert left == _THEIRS, left


def test_the_cli_does_not_remove_under_an_open_copy(
    cli_home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """TASKS R482: it said that nothing was left, and the open window made three of the
    folders again as it closed."""
    from platterpus import crash_trace
    from platterpus.deps import uninstall_cli

    before = sorted(str(p) for p in cli_home.rglob("*"))
    state = cli_home / ".local" / "state" / "platterpus"
    window = crash_trace._ThisRun(state, "Platterpus 9.9.9 (an open window)")
    try:
        assert uninstall_cli.main(["--yes"]) == 1
        out = capsys.readouterr().out
        # "Another": the uninstaller also runs inside a Platterpus window, which read
        # "Platterpus is open. Close it" as itself (TASKS R491).
        assert "Another Platterpus is open. Close that one, then uninstall again" in out
        assert "nothing was removed." in out
        assert "an open window" in out, "which one"
        assert set(before) <= {str(p) for p in cli_home.rglob("*")}
    finally:
        window.file.close()
    assert uninstall_cli.main(["--yes"]) == 0
    assert not state.exists()
