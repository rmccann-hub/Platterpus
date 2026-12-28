"""The AppImage asks for no newer glibc than its lock promises (TASKS R450).

Until 2026-12-28 this rested on the build machine being an old one. The machine had to
change, so `scripts/check_bundle_glibc.py` reads the built files instead; these tests
hold that it reads them, and that it cannot pass by finding nothing.
"""

from __future__ import annotations

import importlib.util
import shutil
import sys
from pathlib import Path
from types import ModuleType

import pytest
from hypothesis import given
from hypothesis import strategies as st

_REPO = Path(__file__).resolve().parents[1]


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "check_bundle_glibc", _REPO / "scripts" / "check_bundle_glibc.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _script()


def _bundle(root: Path, copies: int) -> Path:
    """A folder of real programs: this Python's own binary, ``copies`` times."""
    root.mkdir()
    source = Path(sys.executable).resolve()
    for number in range(copies):
        (root / f"program{number:03d}").symlink_to(source)
    (root / "readme.txt").write_text("no program\n", encoding="utf-8")
    return root


def test_the_promise_is_read_from_the_lock_that_ships() -> None:
    text = (_REPO / "build/python-appimage/requirements.lock").read_text("utf-8")
    assert check.promised(text) == (2, 34)
    assert check.promised("# target-python: 3.14\n") is None


def test_the_newest_version_is_compared_as_numbers() -> None:
    text = "  0x01 0x00 03 GLIBC_2.9\n  0x02 0x00 02 GLIBC_2.34\n  GLIBC_2.2.5\n"
    assert check.newest_needed(text) == (2, 34), "2.34 is newer than 2.9"
    assert check.newest_needed("GLIBC_PRIVATE GLIBC_ABI_DT_RELR") is None


@given(st.text(max_size=400))
def test_the_readers_never_raise(text: str) -> None:
    check.newest_needed(text)
    check.promised(text)


def test_programs_are_found_by_content_and_links_are_not_counted(
    tmp_path: Path,
) -> None:
    (tmp_path / "plain").write_bytes(b"\x7fELF and more")
    (tmp_path / "text.so").write_text("not a library", encoding="utf-8")
    (tmp_path / "link").symlink_to(tmp_path / "plain")
    assert check.elf_files(tmp_path) == [tmp_path / "plain"]


@pytest.mark.skipif(shutil.which("objdump") is None, reason="no objdump here")
@pytest.mark.parametrize(
    ("limit", "code", "words"),
    [((99, 0), 0, "is promised"), ((2, 1), 1, "need a newer one")],
)
def test_a_real_program_is_held_to_the_promise(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    limit: tuple[int, int],
    code: int,
    words: str,
) -> None:
    program = tmp_path / "program"
    shutil.copyfile("/bin/sh", program)
    monkeypatch.setattr(check, "MIN_FILES", 1)
    monkeypatch.setattr(check, "promised", lambda _text: limit)
    assert check.main(["--bundle-root", str(tmp_path)]) == code
    assert words in capsys.readouterr().out


def test_an_almost_empty_folder_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _bundle(tmp_path / "bundle", 3)
    assert check.main(["--bundle-root", str(root)]) == 1
    assert "is this an extracted AppImage?" in capsys.readouterr().out


@pytest.mark.parametrize("workflow", ["release.yml", "appimage.yml"])
def test_every_appimage_build_runs_the_check(workflow: str) -> None:
    text = (_REPO / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
    call = "python3 scripts/check_bundle_glibc.py --bundle-root"
    assert text.count(call) == 1
    assert text.index("run: bash build/build_appimage.sh") < text.index(call)


def test_no_job_names_a_machine_github_is_retiring() -> None:
    """GitHub fails jobs on `ubuntu-22.04` from 2027-03-23 and removes it on 04-17."""
    named = 0
    for path in sorted((_REPO / ".github" / "workflows").glob("*.yml")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("runs-on:"):
                named += 1
                assert "ubuntu-22.04" not in line, path.name
    assert named >= 20, named
