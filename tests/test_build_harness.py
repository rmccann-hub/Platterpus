"""Tests for the AppImage build harness.

The actual AppImage build needs Linux + python-appimage and is the
domain of T32's smoke test. Here we just verify the recipe directory
has the structure python-appimage expects and that the build script
references the right files.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
BUILD_DIR = REPO_ROOT / "build"
RECIPE_DIR = BUILD_DIR / "python-appimage"


def _declared_floor(dist: str) -> str:
    """The `>=` floor `pyproject.toml` declares for ``dist``.

    Read out of the file rather than restated, so this test file cannot become one
    more place a version number has to be kept in step by hand — see
    `test_requirements_pins_match_dependencies_md` for the drift that prompted it.
    Deliberately a small text scan and not a TOML parse: `tomllib` would give the
    resolved list but the surrounding comments are what a reader needs, and a
    dependency line here is always `"Name>=x.y.z,<a.b"`.
    """
    text = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(rf'^\s*"{re.escape(dist)}>=([0-9][^,"]*)', text, re.MULTILINE)
    assert match is not None, (
        f"pyproject.toml declares no `{dist}>=` floor — this test derives the "
        f"expected recipe pin from it, so it cannot proceed without one"
    )
    return match.group(1)


def _recipe_spec(text: str, dist: str) -> str:
    """The recipe's whole requirement line for ``dist``, for a useful failure message.

    A bare "not in text" assertion says nothing about what the file *does* say, which
    is the first thing anyone reading the failure wants.
    """
    for line in text.splitlines():
        if line.strip().lower().startswith(dist.lower()):
            return line.strip()
    return "<no line at all>"


def test_build_script_exists_and_is_executable() -> None:
    script = BUILD_DIR / "build_appimage.sh"
    assert script.is_file()
    # On POSIX, the executable bit must be set for `bash build/...` to
    # work without an explicit interpreter prefix.
    import os

    assert os.access(script, os.X_OK), f"{script} is not executable; run chmod +x"


# python-appimage globs the entrypoint as `entrypoint.*`, so it MUST carry
# an extension or it is silently ignored (the default AppRun then runs the
# bare interpreter — `--version` prints Python's version, not ours).
ENTRYPOINT = RECIPE_DIR / "entrypoint.sh"


def test_recipe_dir_has_required_files() -> None:
    expected = {
        "requirements.txt",
        "entrypoint.sh",
        "io.github.rmccann_hub.Platterpus.desktop",
        "io.github.rmccann_hub.Platterpus.appdata.xml",
    }
    actual = {p.name for p in RECIPE_DIR.iterdir() if p.is_file()}
    missing = expected - actual
    assert not missing, f"recipe missing: {missing}"


def test_entrypoint_has_extension_for_glob() -> None:
    """python-appimage matches `entrypoint.*`; a bare `entrypoint` is ignored."""
    assert ENTRYPOINT.is_file()
    # Guard against re-introducing an extensionless entrypoint.
    assert not (RECIPE_DIR / "entrypoint").exists()


def test_entrypoint_is_executable() -> None:
    import os

    assert os.access(ENTRYPOINT, os.X_OK)


def test_entrypoint_invokes_platterpus_module() -> None:
    """The entrypoint must run `python -m platterpus`."""
    text = ENTRYPOINT.read_text()
    assert "platterpus" in text
    assert "-m" in text  # invoking as a module


@pytest.mark.parametrize("args", [[], ["--version"]])
def test_entrypoint_launches_under_nounset_with_a_bare_environment(
    tmp_path: Path, args: list[str]
) -> None:
    """The entrypoint runs `set -eu` (review 2026-10-27, item 3.6) and still launches.

    `-u` stops on any variable read unset, so this runs the real file with an
    environment holding only PATH: no APPIMAGE, no SSL_CERT_FILE or SSL_CERT_DIR,
    the variables a careless read would trip on. A stand-in bundled interpreter
    prints what it was handed, so the test sees the exact `-m platterpus` call,
    with no arguments as well as with some (`"$@"` empty under `-u`).
    """
    import os
    import subprocess

    text = ENTRYPOINT.read_text(encoding="utf-8")
    assert re.search(r"^set -eu(o pipefail)?$", text, re.MULTILINE), (
        "the entrypoint lost set -u"
    )
    appdir = tmp_path / "AppDir"
    python = appdir / "opt" / "python3.12" / "bin" / "python3.12"
    python.parent.mkdir(parents=True)
    python.write_text('#!/bin/sh\necho "launched: $*"\n', encoding="utf-8")
    python.chmod(0o755)

    result = subprocess.run(
        ["bash", str(ENTRYPOINT), *args],
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "APPDIR": str(appdir)},
        timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == " ".join(["launched: -m platterpus", *args]), (
        result.stdout
    )


def test_entrypoint_points_openssl_at_host_ca_bundle() -> None:
    """The bundled CPython has no CA certs, so the entrypoint must set
    SSL_CERT_FILE from the host bundle or MusicBrainz HTTPS lookups fail
    with CERTIFICATE_VERIFY_FAILED (real bug found in the first AppImage rip)."""
    text = ENTRYPOINT.read_text()
    assert "SSL_CERT_FILE" in text
    # Must reference at least the two mainstream layouts.
    assert "/etc/pki/tls/certs/ca-bundle.crt" in text  # Fedora/Bazzite
    assert "/etc/ssl/certs/ca-certificates.crt" in text  # Debian/Ubuntu


def test_desktop_file_has_correct_app_id() -> None:
    """The .desktop Exec/Icon fields must match the AppImage name."""
    text = (RECIPE_DIR / "io.github.rmccann_hub.Platterpus.desktop").read_text()
    assert "[Desktop Entry]" in text
    assert "Exec=platterpus" in text
    assert "Icon=io.github.rmccann_hub.Platterpus" in text
    assert "Type=Application" in text


def test_desktop_name_has_no_space() -> None:
    """python-appimage derives the (unquoted) output filename from Name=; a
    space splits the appimagetool command and the AppImage is never built."""
    for line in (
        (RECIPE_DIR / "io.github.rmccann_hub.Platterpus.desktop")
        .read_text()
        .splitlines()
    ):
        if line.startswith("Name="):
            assert " " not in line[len("Name=") :], (
                "desktop Name must not contain spaces"
            )
            break
    else:
        pytest.fail("no Name= line in .desktop")


def _requirement_lines() -> list[str]:
    lines = (RECIPE_DIR / "requirements.txt").read_text().splitlines()
    non_comment = [line.strip() for line in lines if not line.strip().startswith("#")]
    return [line for line in non_comment if line]


def test_requirements_request_local_platterpus_package() -> None:
    """The bare `platterpus` line is resolved to the local wheel via the
    PIP_FIND_LINKS the build script exports (a global `--find-links .` line
    cannot work: python-appimage installs each line from a temp dir)."""
    assert "platterpus" in _requirement_lines()
    script = (BUILD_DIR / "build_appimage.sh").read_text()
    assert "PIP_FIND_LINKS" in script


def _pin_snippet() -> str:
    """The Python the build script runs to rewrite the `platterpus` line, verbatim."""
    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    match = re.search(r"<<'PIN'\n(.*?)\nPIN\n", script, re.DOTALL)
    assert match, "the build script's PIN snippet was not found"
    return match.group(1)


def test_the_bundled_platterpus_is_the_wheel_file_not_a_version(tmp_path: Path) -> None:
    """Regression, 2026-09-25: `platterpus==<tree version>` let pip take PyPI's copy.

    Between releases the tree carries the version just published, so PyPI's wheel
    satisfies the same `==`, and every non-release AppImage bundled the last
    release's code while `--version` read the same number. Found when the bundled
    verifier check asked a branch build for a module the branch had added. The line
    must become the built wheel's absolute path, which only that file satisfies.
    """
    import subprocess
    import sys

    wheel = tmp_path / "recipe" / "platterpus-0.6.60-py3-none-any.whl"
    wheel.parent.mkdir()
    wheel.write_bytes(b"not really a wheel")
    requirements = tmp_path / "requirements.txt"
    requirements.write_text(
        "PySide6_Essentials~=6.12.1\nplatterpus\n", encoding="utf-8"
    )
    subprocess.run(
        [sys.executable, "-", str(requirements), str(wheel)],
        input=_pin_snippet(),
        text=True,
        errors="replace",
        check=True,
        capture_output=True,
        timeout=60,
    )
    lines = requirements.read_text(encoding="utf-8").splitlines()
    assert lines == ["PySide6_Essentials~=6.12.1", str(wheel.resolve())]
    code = [
        line
        for line in (BUILD_DIR / "build_appimage.sh").read_text().splitlines()
        if not line.lstrip().startswith("#")
    ]
    assert not [line for line in code if "platterpus==" in line]


def test_the_pin_refuses_a_missing_wheel(tmp_path: Path) -> None:
    import subprocess
    import sys

    requirements = tmp_path / "requirements.txt"
    requirements.write_text("platterpus\n", encoding="utf-8")
    completed = subprocess.run(
        [sys.executable, "-", str(requirements), str(tmp_path / "absent.whl")],
        input=_pin_snippet(),
        text=True,
        errors="replace",
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode != 0 and "missing" in completed.stderr
    assert requirements.read_text(encoding="utf-8") == "platterpus\n"


def test_requirements_have_no_shell_redirection_chars() -> None:
    """python-appimage runs each `pip install` through a shell, so `<`/`>` in
    a version specifier is read as a redirection and crashes the build."""
    for line in _requirement_lines():
        assert "<" not in line and ">" not in line, (
            f"requirement {line!r} uses < or > (use ~= instead)"
        )


def test_requirements_pins_match_dependencies_md() -> None:
    """Runtime dep pins in the recipe must match the source-of-truth.

    Expressed with `~=` (no shell-special chars) but equivalent to the
    pyproject.toml / DEPENDENCIES.md bounds:
      PySide6_Essentials ~=6.12.1  ==  >=6.12.1,<6.13    tomli-w ~=1.0  ==  >=1.0,<2.0

    **PySide6's floor is DERIVED from `pyproject.toml`, not written out here.** It was
    the literal `PySide6~=6.7` until 2026-08-18, when the pin moved to
    `>=6.11.1,<6.12` — and this assertion turned out to be a *third* place holding a
    copy of that number, so a correct pin change failed a test whose name says it
    checks agreement. That is Critical rule #11 one layer down: a test that restates a
    spec cannot detect drift in it, it can only object to being out of date. The full
    equivalence check between the two files (bounds, not just the floor) lives in
    `tests/test_gating_tools_are_pinned.py`; this one asserts the recipe names the
    same floor, using the `~=` spelling the file is required to use.
    """
    text = (RECIPE_DIR / "requirements.txt").read_text()
    pyside_floor = _declared_floor("PySide6_Essentials")
    assert f"PySide6_Essentials~={pyside_floor}" in text, (
        f"the AppImage recipe must pin PySide6_Essentials~={pyside_floor} to match "
        f"pyproject.toml; it says {_recipe_spec(text, 'PySide6_Essentials')!r}"
    )
    assert "musicbrainzngs==0.7.1" in text
    assert "tomli-w~=1.0" in text


# --- Self-update: zsync update-information (KDD-17b) -----------------------


def test_build_script_embeds_zsync_update_information() -> None:
    """The build re-packs with appimagetool -u so AppImageUpdate-compatible
    tools can delta-update from GitHub releases. The transport string must
    name this repo and the exact artifact the release uploads."""
    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    assert "gh-releases-zsync|rmccann-hub|Platterpus|" in script
    assert ".AppImage.zsync" in script
    assert '-u "$UPDATE_INFO"' in script
    # Falls back to python-appimage's cached appimagetool (no new host dep).
    # REGRESSION (v0.2.0): the cache dir is DOT-prefixed
    # (.appimagetool-<ver>.appdir/AppRun); a plain * glob missed it and the
    # embed silently skipped. The script must glob the dot-form explicitly.
    assert ".cache/python-appimage/bin" in script
    assert "/.appimagetool*/AppRun" in script


def test_build_script_pins_the_bundled_python_version() -> None:
    """REGRESSION (v0.5.7 release attempt, 2026-07-24): without an explicit
    --python-version, python-appimage grabbed the newest CPython base image,
    which had become a 3.15 *beta* that no PySide6 wheel supports — the release
    build aborted with "No matching distribution found for PySide6". The build
    must pin a stable interpreter version so a new upstream beta can't break it.
    """
    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    # A concrete default pin is set…
    assert "PLATTERPUS_PYTHON_VERSION" in script
    # A concrete MAJOR.MINOR, read rather than restated, so moving the pin (3.12
    # to 3.14 on 2026-11-02, TASKS R100) does not need this line edited;
    # tests/test_dependency_locks.py holds it equal to the lock's target.
    import re

    assert re.search(r'PLATTERPUS_PYTHON_VERSION:-3\.\d{2}\}"', script), (
        "build_appimage.sh has no concrete default for PLATTERPUS_PYTHON_VERSION"
    )
    # …and it is what the image is asked for by (build/base_image.py, since
    # 2026-12-28; tests/test_lock_install_hardening.py runs the whole script).
    assert re.search(
        r'/base_image\.py" \\\n\s+"\$PLATTERPUS_PYTHON_VERSION"', script
    ), "the base image is not asked for by the pinned Python version"


def test_release_workflow_ships_the_zsync_file() -> None:
    """release.yml installs zsyncmake (so the .zsync is produced) and uploads
    it in BOTH the create and re-upload branches, and the checksum step runs
    AFTER the build so the .sha256 covers the update-info-embedded file."""
    workflow = (REPO_ROOT / ".github" / "workflows" / "release.yml").read_text(
        encoding="utf-8"
    )
    assert "apt-get install -y -q zsync" in workflow
    assert workflow.count("platterpus-x86_64.AppImage.zsync") >= 2
    # REGRESSION (v0.2.0): a missing .zsync must fail at a dedicated verify
    # step with a clear message, not as a cryptic `gh release upload` error
    # after which the release ends up with no assets at all.
    assert "Verify update artifacts" in workflow
    assert workflow.index("Verify update artifacts") < workflow.index("sha256sum")
    # Build (which embeds update info) must precede the checksum generation.
    assert workflow.index("build_appimage.sh") < workflow.index("sha256sum")


def test_gitignore_keeps_the_lock_committable_and_secrets_out() -> None:
    """`.gitignore` against what it promises (review 2026-10-27, items 2.4 and 4.1).

    Asked of git itself (`check-ignore --no-index`), so the answer is the one a
    `git add` would get, not a reading of the patterns. requirements.lock must
    stay committable, since the build verifies hashes from it; local secrets and
    scratch work must be ignored, matching what .claude/settings.json denies.
    """
    import shutil
    import subprocess

    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not on PATH")

    def ignored(path: str) -> bool:
        result = subprocess.run(
            [git, "check-ignore", "-q", "--no-index", path],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        # 0: ignored; 1: not ignored; anything else is git failing, not an answer.
        assert result.returncode in (0, 1), result.stderr
        return result.returncode == 0

    # Every hashed lock build/lock-requirements.sh writes (2026-10-27).
    for lock in (
        "build/python-appimage/requirements.lock",
        "build/locks/release.lock",
        "build/locks/publish.lock",
        "build/locks/audit.lock",
        "build/locks/ci.lock",
    ):
        assert not ignored(lock), f"{lock} would not be committable"
    for path in (".env", ".env.local", "secrets/token", "scratch/notes.txt"):
        assert ignored(path), f"{path} would be committable"
    # Floor: the same probe does report an ignored path it should, so a broken
    # probe cannot pass the not-ignored assertion by never matching anything.
    assert ignored("track.flac")


def test_appimagetool_is_pinned_where_python_appimage_reads_it() -> None:
    """2026-11-02: python-appimage fetched appimagetool's floating "continuous"
    release, whose build of 2026-11-01 refused our AppDir, and every AppImage
    build from the #420 merge on failed. The build now fetches a fixed release,
    checks its sha256, and installs it at the path python-appimage uses when it
    exists, so the floating copy is never downloaded (Critical rule #11)."""
    import re

    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    tag = re.search(r'^APPIMAGETOOL_TAG="(?P<v>[^"]+)"$', script, re.MULTILINE)
    digest = re.search(r'^APPIMAGETOOL_SHA256="(?P<v>[^"]+)"$', script, re.MULTILINE)
    assert tag is not None and digest is not None, "the pin is not stated"
    assert re.fullmatch(r"\d+\.\d+\.\d+", tag.group("v")), tag.group("v")
    assert re.fullmatch(r"[0-9a-f]{64}", digest.group("v")), digest.group("v")
    # The path python-appimage 1.4.x reads: `.appimagetool-<version>.appdir.<arch>`
    # with APPIMAGETOOL_VERSION = 'continuous' (python_appimage/utils/deps.py).
    assert (
        'APPIMAGETOOL_DIR="$HOME/.cache/python-appimage/bin/'
        '.appimagetool-continuous.appdir.$(uname -m)"' in script
    )
    # The download is checked, and the install runs BEFORE python-appimage does.
    assert "sha256sum -c --quiet -" in script
    install = script.index("\ninstall_pinned_appimagetool\n")
    assert install < script.index("python3 -m python_appimage build app")
    # And the zsync pass uses the same copy before anything else it could find.
    finder = script[script.index("find_appimagetool() {") :]
    assert finder.index('"$APPIMAGETOOL_DIR/AppRun"') < finder.index(
        "command -v appimagetool"
    )


def _appdir_mode_wrapper(script: str) -> str:
    """The wrapper body `build_appimage.sh` writes over appimagetool's AppRun."""
    marker = "<<'APPDIR_MODES'\n"
    start = script.index(marker) + len(marker)
    return script[start : script.index("\nAPPDIR_MODES\n", start) + 1]


def test_appdir_is_made_readable_by_everyone_before_appimagetool_packs_it(
    tmp_path: Path,
) -> None:
    """TASKS R98 (2026-11-02): python-appimage 1.4.6 makes its AppDir mode 0700,
    so every folder in the AppImage was owner-only, and appimagetool from b082d2e
    on refuses to pack it, which is why the pin is held at 1.9.1. The build moves
    the real AppRun aside and puts a wrapper in its place that runs
    `chmod -R a+rX` on every directory argument first. This runs the wrapper's
    own text against a fake tool that records the modes it was handed."""
    import os
    import stat
    import subprocess

    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    # Installed by the step that installs the pinned tool, which runs before
    # python-appimage does, and the real tool keeps its folder.
    installer = script[script.index("install_appdir_mode_wrapper() {") :]
    assert (
        'mv "$APPIMAGETOOL_DIR/AppRun" "$APPIMAGETOOL_DIR/AppRun.pinned"' in installer
    )
    pinned = script[script.index("install_pinned_appimagetool() {") :]
    assert "\n    install_appdir_mode_wrapper\n" in pinned[: pinned.index("\n}\n")]

    tool = tmp_path / "tool"
    tool.mkdir()
    wrapper = tool / "AppRun"
    wrapper.write_text(_appdir_mode_wrapper(script), encoding="utf-8")
    wrapper.chmod(0o755)
    # The fake real tool: records its own arguments and the octal mode of
    # everything under the directory it is given, then exits 3.
    real = tool / "AppRun.pinned"
    real.write_text(
        "#!/usr/bin/env bash\n"
        'printf "%s\\n" "$@" > "$RECORD.args"\n'
        '(cd "$2" && find . -exec stat -c "%a %n" {} + | sort) > "$RECORD.modes"\n'
        "exit 3\n",
        encoding="utf-8",
    )
    real.chmod(0o755)

    work = tmp_path / "work"
    appdir = work / "AppDir"
    (appdir / "usr" / "lib").mkdir(parents=True)
    data = appdir / "usr" / "lib" / "data.txt"
    data.write_text("x")
    data.chmod(0o600)
    (appdir / "AppRun").write_text("#!/bin/sh\n")
    (appdir / "AppRun").chmod(0o700)
    outside = tmp_path / "outside.txt"
    outside.write_text("x")
    outside.chmod(0o600)
    (appdir / "link").symlink_to(outside)
    for folder in (appdir / "usr" / "lib", appdir / "usr", appdir):
        folder.chmod(0o700)

    record = tmp_path / "record"
    result = subprocess.run(
        [str(wrapper), "--no-appstream", "AppDir", "out.AppImage"],
        cwd=work,
        env={**os.environ, "RECORD": str(record)},
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 3, result.stdout + result.stderr  # the tool's own
    assert (tmp_path / "record.args").read_text().split() == [
        "--no-appstream",
        "AppDir",
        "out.AppImage",
    ]
    modes: dict[str, str] = {}
    for line in (tmp_path / "record.modes").read_text().splitlines():
        mode, name = line.split(" ", 1)
        modes[name] = mode
    assert modes["."] == "755"
    assert modes["./usr"] == "755"
    assert modes["./usr/lib"] == "755"
    assert modes["./usr/lib/data.txt"] == "644"  # readable, not made executable
    assert modes["./AppRun"] == "755"
    # A symlink inside the AppDir is not followed out of it.
    assert stat.S_IMODE(outside.stat().st_mode) == 0o600
    # Floor: the fake saw the whole tree, so the checks above examined something.
    assert len(modes) >= 5, modes


# --- AppStream metainfo: what software centres show (TASKS R240, R395) -----
#
# python-appimage 1.4.7 bundles the FIRST `*.appdata.xml` beside the recipe's
# .desktop file into `usr/share/metainfo/`, removing the base Python's own entry
# there, and recognises no other ending (python_appimage/commands/build/app.py:
# 228-240). Until 2026-12-19 the file sat in `data/` as `*.metainfo.xml`, which no
# build read, so the AppImage shipped Python's entry instead of ours (gap G41).

APPSTREAM = RECIPE_DIR / "io.github.rmccann_hub.Platterpus.appdata.xml"
DESKTOP = RECIPE_DIR / "io.github.rmccann_hub.Platterpus.desktop"


def _desktop_field(key: str) -> str:
    """One ``Key=value`` field of the recipe's .desktop file."""
    for line in DESKTOP.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"{key}="):
            return line[len(key) + 1 :].strip()
    pytest.fail(f"no {key}= line in {DESKTOP.name}")


def _appstream_root() -> ET.Element:
    """The AppStream file, parsed. Raises if it is not well-formed XML."""
    return ET.fromstring(APPSTREAM.read_bytes())  # noqa: S314 — our own committed file, not untrusted input


def test_the_appstream_file_is_the_one_python_appimage_bundles() -> None:
    """One file, under the one ending python-appimage reads, and nothing its
    template step would rewrite. A second `*.appdata.xml` would be a coin toss
    (it takes `glob(...)[0]`); a `*.metainfo.xml` would be left out in silence."""
    assert sorted(p.name for p in RECIPE_DIR.glob("*.appdata.xml")) == [APPSTREAM.name]
    assert not list(RECIPE_DIR.glob("*.metainfo.xml")), (
        "python-appimage ignores *.metainfo.xml; name it *.appdata.xml"
    )
    # Its template step replaces `{{ word }}` with a value, or with the bare word
    # (python_appimage/utils/template.py:12-28), so braces would not survive.
    assert "{{" not in APPSTREAM.read_text(encoding="utf-8")
    # The old home holds no copy, so nothing can edit a file the build never reads.
    assert not list((REPO_ROOT / "data").glob("*.xml"))


def test_the_appstream_file_names_the_desktop_file_it_describes() -> None:
    """Its id is the freedesktop app-id, which is the .desktop file's name and
    the icon's, and its launchable is that file. A software centre that cannot
    tie the two together shows the entry without a way to start it."""
    from platterpus.paths import APP_ID

    root = _appstream_root()
    assert root.tag == "component"
    assert root.get("type") == "desktop-application"
    assert root.findtext("id") == APP_ID == DESKTOP.stem == _desktop_field("Icon")
    launchable = root.find("launchable")
    assert launchable is not None
    assert launchable.get("type") == "desktop-id"
    assert launchable.text == DESKTOP.name
    # Two surfaces answer "what is this app called and what is it": one answer.
    assert root.findtext("name") == _desktop_field("Name")
    assert root.findtext("summary") == _desktop_field("Comment")


def test_the_appstream_file_carries_what_the_spec_asks_of_an_app() -> None:
    """The fields the AppStream specification asks of a desktop application,
    with the project licence read from `pyproject.toml`, not restated here."""
    root = _appstream_root()
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    licence = re.search(r'^license = "(?P<spdx>[^"]+)"$', pyproject, re.MULTILINE)
    assert licence is not None, "pyproject.toml states no SPDX `license`"
    assert root.findtext("project_license") == licence.group("spdx")
    assert root.findtext("metadata_license") == "CC0-1.0"
    description = root.find("description")
    assert description is not None and len(description.findall("p")) >= 1
    rating = root.find("content_rating")
    assert rating is not None and rating.get("type") == "oars-1.1"
    urls = {u.get("type"): u.text for u in root.findall("url")}
    assert (urls.get("homepage") or "").startswith("https://github.com/"), urls
    releases = root.findall("releases/release")
    assert releases, "no <release>: software centres show no version"
    for release in releases:
        assert re.fullmatch(r"\d+\.\d+\.\d+", release.get("version", "")), (
            release.attrib
        )
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", release.get("date", "")), (
            release.attrib
        )


def test_the_appstream_file_passes_appstreamcli_where_it_is_installed() -> None:
    """The validator software centres use, run where it exists (it is not in CI's
    image). Pedantic notes pass; a warning or an error fails. Measured
    2026-12-19 with appstreamcli 1.0.2: one pedantic note, that the id has a
    capital letter, which the app-id has had since 0.1 and every user's menu
    entry carries."""
    tool = shutil.which("appstreamcli")
    if tool is None:
        pytest.skip("appstreamcli is not installed here")
    result = subprocess.run(
        [tool, "validate", "--no-net", str(APPSTREAM)],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# --- One summary of what Platterpus is (TASKS R399) ------------------------
#
# Until 2026-12-21 six places said "A secure, EAC-style CD ripper for Linux
# (FLAC, WAV, WavPack, MP3)", four of the nine output formats, and two more
# menu entries said two other things. The sentence now lives once, in
# `platterpus.paths.APP_SUMMARY`; Python reads it, and every copy Python cannot
# read is held equal to it here.


def _shell_desktop_comment(script: str) -> str:
    """The ``Comment=`` line of the desktop entry a shell script writes."""
    text = (REPO_ROOT / script).read_text(encoding="utf-8")
    comments = re.findall(r"^Comment=(?P<text>.*)$", text, re.MULTILINE)
    # install-appimage.sh also writes the "Uninstall Platterpus" entry, which
    # says what IT does; the app's own entry is the one named Platterpus.
    entries = [c for c in comments if not c.startswith("Remove Platterpus")]
    assert len(entries) == 1, (script, comments)
    return entries[0]


def test_every_copy_of_the_one_line_summary_is_the_same_sentence(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The AppStream summary, the four menu entries' Comment, the package
    description and ``platterpus --help`` say one sentence, the app's own."""
    from platterpus import app
    from platterpus.appimage_integration import _desktop_contents
    from platterpus.paths import APP_ID, APP_SUMMARY

    # AppStream asks for a summary under about 35 characters; Flathub's
    # quality guidelines add no full stop at the end.
    assert 10 <= len(APP_SUMMARY) <= 35, APP_SUMMARY
    assert not APP_SUMMARY.endswith(".")
    assert _appstream_root().findtext("summary") == APP_SUMMARY
    assert _desktop_field("Comment") == APP_SUMMARY
    assert _shell_desktop_comment("dev-setup.sh") == APP_SUMMARY
    assert _shell_desktop_comment("install-appimage.sh") == APP_SUMMARY
    assert f"\nComment={APP_SUMMARY}\n" in _desktop_contents(
        Path("/opt/Platterpus.AppImage"), APP_ID
    )
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    description = re.search(r'^description = "(?P<text>[^"]*)"$', pyproject, re.M)
    assert description is not None, "pyproject.toml states no `description`"
    assert description.group("text") == APP_SUMMARY
    with pytest.raises(SystemExit) as exited:
        app.main(["--help"])
    assert exited.value.code == 0
    assert APP_SUMMARY in capsys.readouterr().out


def test_the_python_classifiers_start_at_the_supported_floor() -> None:
    """TASKS R399: `pyproject.toml` still listed "Python :: 3.11" seven weeks
    after 3.12 became the floor (PLANNING KDD-46, 2026-11-02), so the package's
    own metadata claimed a version `requires-python` refuses. The classifiers
    start at the floor and name no version below it."""
    import tomllib

    project = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text("utf-8"))
    floor = re.fullmatch(r">=3\.(?P<minor>\d+)", project["project"]["requires-python"])
    assert floor is not None, project["project"]["requires-python"]
    minors = [
        int(m.group("minor"))
        for c in project["project"]["classifiers"]
        if (
            m := re.fullmatch(r"Programming Language :: Python :: 3\.(?P<minor>\d+)", c)
        )
    ]
    assert minors, "no `Programming Language :: Python :: 3.N` classifier"
    assert min(minors) == int(floor.group("minor")), minors


# --- The icon sizes, in the folders desktops read (TASKS R395) -------------
#
# python-appimage 1.4.7 installs ONE icon on its own: the first `<Icon=>.png` or
# `.svg` in the recipe, at `usr/share/icons/hicolor/<W>x<H>/apps/`, its size read
# from the PNG header (commands/build/app.py:193-225). The smaller sizes live in
# the recipe's `usr/` tree, laid out as they land, and the build hands that tree to
# python-appimage as `--extra-data`, which copies it into the AppDir's `usr/`
# (app.py:293-301). Until 2026-12-19 they sat in `assets/icons/` as `-<N>.png`,
# with a copy of the 512 px icon and a `favicon.png` equal to the 32 px one, and
# no build read any of them (the R366 sweep).

APP_ID_NAME = "io.github.rmccann_hub.Platterpus"
ICON_TREE = RECIPE_DIR / "usr"
_HICOLOR_ICON = re.compile(
    rf"usr/share/icons/hicolor/(?P<w>\d+)x(?P<h>\d+)/apps/{re.escape(APP_ID_NAME)}\.png"
)


def _png_size(path: Path) -> tuple[int, int]:
    """Width and height from a PNG's IHDR, which is how python-appimage reads it."""
    head = path.read_bytes()[:24]
    assert head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR", path
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def _tree_icons() -> list[Path]:
    return sorted(p for p in ICON_TREE.rglob("*") if p.is_file())


def _load_make_icon() -> ModuleType:
    """`build/make_icon.py` by path: `build/` is not a package."""
    spec = importlib.util.spec_from_file_location(
        "make_icon", BUILD_DIR / "make_icon.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_each_icon_in_the_tree_is_the_size_its_folder_names() -> None:
    """A desktop picks the icon by its folder; a 32 px file in `48x48/` would be
    scaled, blurred, where a sharp one was promised. Nothing but icons is in the
    tree, since everything under it is copied into the AppImage."""
    icons = _tree_icons()
    assert len(icons) >= 6, f"only {len(icons)} files in the icon tree"
    for icon in icons:
        rel = icon.relative_to(RECIPE_DIR).as_posix()
        match = _HICOLOR_ICON.fullmatch(rel)
        assert match is not None, f"{rel} is not an icon at a hicolor path"
        size = (int(match.group("w")), int(match.group("h")))
        assert size[0] == size[1], rel
        assert _png_size(icon) == size, f"{rel} is {_png_size(icon)}"


def test_one_icon_per_size_and_the_recipe_icon_is_the_512() -> None:
    """python-appimage takes `glob(<Icon=>.*)` and the first .png or .svg in it,
    so a second one would be a coin toss. Its 512 px icon fills `512x512/`, so the
    tree does not repeat it, and no two icons anywhere are the same bytes."""
    recipe_icons = [
        p
        for p in RECIPE_DIR.glob(f"{_desktop_field('Icon')}.*")
        if p.suffix in (".png", ".svg")
    ]
    assert [p.name for p in recipe_icons] == [f"{APP_ID_NAME}.png"]
    assert _png_size(recipe_icons[0]) == (512, 512)
    assert not (ICON_TREE / "share" / "icons" / "hicolor" / "512x512").exists()
    every = [recipe_icons[0], *_tree_icons()]
    digests = [hashlib.sha256(p.read_bytes()).hexdigest() for p in every]
    assert len(set(digests)) == len(digests), "two icons are the same file"
    # The old folder is gone, so no copy waits there to be edited instead.
    assert not list((REPO_ROOT / "assets" / "icons").glob("*.png"))


def test_make_icon_writes_exactly_the_icons_that_are_committed() -> None:
    """The script's outputs and the committed icons are one set, each at the size
    the script draws it. Otherwise the next `make_icon.py` run brings back a
    deleted file, or leaves a committed size behind un-redrawn."""
    make_icon = _load_make_icon()
    outputs: list[tuple[Path, int]] = make_icon.outputs()
    written = {path: size for path, size in outputs}
    committed = {RECIPE_DIR / f"{APP_ID_NAME}.png", *_tree_icons()}
    assert set(written) == committed
    for path, size in written.items():
        assert _png_size(path) == (size, size), path


def test_the_readme_logo_is_a_committed_icon() -> None:
    """The README's logo was the one `assets/icons/` file anything read; it now
    points into the tree, and must keep pointing at a file that exists."""
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    src = re.search(r'<img src="(?P<src>[^"]+)"', readme)
    assert src is not None, "the README shows no logo"
    assert (REPO_ROOT / src.group("src")).is_file(), src.group("src")
    assert src.group("src").startswith("build/python-appimage/usr/share/icons/")


def test_the_build_hands_python_appimage_the_icon_tree() -> None:
    """Every way the build runs python-appimage passes the tree, so none ships
    without it. One since 2026-12-28 (TASKS R91): the image is fetched first, or is
    the one PLATTERPUS_BASE_IMAGE names, and the same call packs on either."""
    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    assert 'EXTRA_DATA=(--extra-data "$RECIPE_DIR/usr")' in script
    calls = re.findall(
        r'python3 -m python_appimage build app "\$RECIPE_DIR" \\\n([^\n]*)', script
    )
    ran = [ln for ln in script.splitlines() if "-m python_appimage build app" in ln]
    ran = [ln for ln in ran if not ln.lstrip().startswith("#")]
    assert len(calls) == len(ran) == 1, ran
    assert all(call.rstrip().endswith('"${EXTRA_DATA[@]}"') for call in calls), calls


def _desktop_files_check(script: str) -> str:
    """The `check_desktop_files` function, exactly as the build defines it."""
    start = script.index("# >>> DESKTOP_FILES\n")
    return script[start : script.index("# <<< DESKTOP_FILES\n", start)]


def test_the_build_refuses_an_appimage_missing_a_desktop_file(tmp_path: Path) -> None:
    """The build unpacks the finished AppImage and checks it carries the
    .desktop file, the AppStream file and every icon, and not the base Python's
    AppStream entry, before it repacks it. This runs that function's own text
    against a tree laid out from the recipe: whole, then one icon short, then
    with Python's entry left in."""
    script = (BUILD_DIR / "build_appimage.sh").read_text(encoding="utf-8")
    zsync = script[script.index('echo "[4/4]') :]
    assert zsync.index("check_desktop_files squashfs-root") < zsync.index(
        '"$tool" --no-appstream'
    ), "the check must run on the unpacked AppImage before it is repacked"

    root = tmp_path / "squashfs-root"
    wanted = [
        f"usr/share/applications/{APP_ID_NAME}.desktop",
        f"usr/share/metainfo/{APP_ID_NAME}.appdata.xml",
        f"usr/share/icons/hicolor/512x512/apps/{APP_ID_NAME}.png",
        *(p.relative_to(RECIPE_DIR).as_posix() for p in _tree_icons()),
    ]
    for rel in wanted:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"x")
    program = _desktop_files_check(script) + 'check_desktop_files "$1" "$2"\n'

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", "-c", program, "check", str(root), str(RECIPE_DIR)],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    whole = run()
    assert whole.returncode == 0, whole.stdout + whole.stderr
    assert f"carries all {len(wanted)} desktop files" in whole.stdout

    missing = f"usr/share/icons/hicolor/48x48/apps/{APP_ID_NAME}.png"
    (root / missing).unlink()
    short = run()
    assert short.returncode == 1
    assert f"the AppImage has no {missing}" in short.stderr
    (root / missing).write_bytes(b"x")

    (root / "usr/share/metainfo/python3.14.9.appdata.xml").write_text("x")
    stray = run()
    assert stray.returncode == 1
    assert "base Python's AppStream entry" in stray.stderr
