"""S10: home-folder paths become ``~`` at export, counted, and never in signed bytes.

The cyanrip fork's round 32 lap 9 S10 (their data register's X9): their filing of
the 2026-10-13 bundle replaced home paths in nine files by hand. These tests hold
the export to three promises: every home path in a text member is replaced; the
replacement is COUNTED in the manifest, never silent; and a member whose bytes are
signed (a cyanrip log, our EAC-compatible log) is written byte for byte, because a
genuine log that fails its own check is worse evidence than one naming a folder.

The real data is the floor: our own filing of that run, under
``docs/handshake/artifactsround32/`` (read here through its fixtures in
``tests/fixtures/evidence/``). It carried the owner's home paths until the
owner's word of 2026-12-19 (TASKS R394) replaced them with ``~`` everywhere, on
``main`` and on the ``evidence`` branch. So the test puts a generic home back
where each ``~/`` stands and the redaction must find every one and return the
filed bytes exactly, and leave every signed log verifiable.

The same rule holds for the repository itself: no tracked file names a home
folder but a generic one (*the repository itself*, at the end).
"""

from __future__ import annotations

import hashlib
import re
import subprocess
import tarfile
from pathlib import Path
from typing import Final

from evidence_paths import evidence_dir
from hypothesis import given
from hypothesis import strategies as st

from platterpus import fun512
from platterpus.bundle_integrity import HOME_FOLDERS_HEADING
from platterpus.eac_log_export import verify_eac_style_log_checksum
from platterpus.evidence_bundle import build_bundle
from platterpus.export_redaction import (
    HOME_PATH,
    KEPT_CYANRIP_SIGNED,
    KEPT_PLATTERPUS_CHECKSUM,
    redact_member,
    redact_text,
)

#: Our filing of the run, through its fixtures (HR-2 moved `artifactsround32` off
#: `main`). Every one of its 76 files has one: logs, cues, the manifest and the
#: settings byte for byte, the reports as slim extracts without `debug.lines` and
#: the app logs without cyanrip's progress lines (`scripts/evidence_fixtures.py`).
#: The extracts still name home paths, just fewer of them (the reports' debug
#: lines held most), so the floors below are unchanged.
_FILED = evidence_dir("docs/handshake/artifactsround32")

# A synthetic signed cyanrip log: the banner, a path, and the signature line.
_SIGNED_LOG = (
    "cyanrip 0.9.4-rc2+platterpus.22 (platterpus-fork-g200530e)\n"
    "Invoked as:     /usr/local/bin/cyanrip -N -D /home/alice/Music/x\n"
    "Log FUN512: abcDEF012._\n"
)


def _eac_style(body: str) -> str:
    """A log ending in Platterpus's checksum footer, in the documented shape."""
    digest = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return (
        f"{body}==== Platterpus log checksum (SHA-256 of the text above; NOT an "
        f"EAC checksum): {digest} ====\n"
    )


# --- the replacement itself -----------------------------------------------------


def test_every_home_shape_becomes_a_tilde_and_is_counted() -> None:
    text = (
        "a /home/alice/Music/x.flac\n"
        "b /var/home/alice\n"
        'c "/Users/bob/Desktop"\n'
        "d C:\\Users\\carol\\Music\n"
        'e {"p": "C:\\\\Users\\\\dave\\\\x"}\n'
        "f ~/already/replaced and /tmp/elsewhere and x/home/notahome\n"
    )
    new, replaced, wire = redact_text(text)
    assert replaced == 5, new
    assert wire == 0
    assert "alice" not in new and "bob" not in new
    assert "carol" not in new and "dave" not in new
    assert "a ~/Music/x.flac\n" in new
    assert "b ~\n" in new
    # Untouched: an already-replaced path, a non-home path, an embedded word.
    assert "f ~/already/replaced and /tmp/elsewhere and x/home/notahome\n" in new


def test_a_path_after_an_escaped_newline_is_replaced() -> None:
    """The 2026-10-20 Full run's reports held the setup log as one JSON string:
    ``...distrobox\\n/home/<name>/.local/bin/flac``. The ``n`` of the escape is a
    word character, so the boundary saw a path inside a word and kept the
    owner's username, in a bundle bound for the public evidence branch."""
    text = '"host-setup: exit 0 from distrobox\\n/home/alice/.local/bin/flac\\t/home/bob/x"\n'
    new, replaced, _ = redact_text(text)
    assert replaced == 2, new
    assert "alice" not in new and "bob" not in new
    assert "distrobox\\n~/.local/bin/flac" in new
    # This machine's exact home, and the identity patterns, share the boundary.
    exact, n, _ = redact_text("a\\n/root/rips\n", homes=["/root"])
    assert (exact, n) == ("a\\n~/rips\n", 1)
    # Still untouched: a path embedded in a longer word.
    assert redact_text("x/home/notahome\n") == ("x/home/notahome\n", 0, 0)


def test_this_machines_own_home_is_replaced_exactly_and_only_at_a_boundary() -> None:
    """A home outside ``/home`` (``/root``) is caught by name, not by shape."""
    new, replaced, _ = redact_text(
        "/root/rips/x and /rootfs/y and /root\n", homes=["/root"]
    )
    assert new == "~/rips/x and /rootfs/y and ~\n"
    assert replaced == 2
    # `/` is not a home anyone can hide: it would rewrite every absolute path.
    assert redact_text("/etc/x\n", homes=["/"]) == ("/etc/x\n", 0, 0)


def test_a_handshake_wire_line_is_left_as_it_is_and_counted() -> None:
    text = "HANDSHAKE-NOTE: /home/alice/x\nbody /home/alice/x\n"
    new, replaced, wire = redact_text(text)
    assert new == "HANDSHAKE-NOTE: /home/alice/x\nbody ~/x\n"
    assert (replaced, wire) == (1, 1)


def test_bytes_that_are_not_utf8_survive_exactly() -> None:
    """A log cut mid-character by the size cap: only the path changes."""
    data = b"\xff\xfe /home/alice/x \xc3"
    done = redact_member(data)
    assert done.data == b"\xff\xfe ~/x \xc3"
    assert done.replaced == 1


def test_a_signed_cyanrip_log_is_kept_byte_for_byte_with_its_paths_counted() -> None:
    data = _SIGNED_LOG.encode()
    done = redact_member(data)
    assert done.data == data
    assert done.replaced == 0
    assert done.left_in_place == 1
    assert done.kept_reason == KEPT_CYANRIP_SIGNED


def test_a_chase_record_is_redacted_around_its_embedded_logs() -> None:
    """The 2026-10-22 11:45 UTC Full run exported the verified-read chase's record
    (TASKS R7) with the rig's home folder on every argv line: the record holds
    signed cyanrip logs, so the whole file was kept as one. Our argv lines are
    redacted now, and each embedded log is kept exactly as written, its own
    path included, since replacing it would break its signature."""
    attempt = (
        "=== Platterpus verified-read chase: track 16, attempt {n} ===\n"
        "argv: /var/home/alice/.local/bin/cyanrip -l 16\n"
        "exit status: 0\n\n"
    )
    text = attempt.format(n=1) + _SIGNED_LOG + "\n" + attempt.format(n=2) + _SIGNED_LOG
    done = redact_member(text.encode())

    out = done.data.decode()
    assert "/var/home/alice" not in out
    assert out.count(_SIGNED_LOG) == 2, "an embedded log was altered"
    assert done.replaced == 2
    assert done.kept_reason == ""


def test_our_checksummed_eac_log_is_kept_byte_for_byte() -> None:
    text = _eac_style("Used drive  : x\nFilename /home/alice/Music/01.flac\n")
    # The stand-in is real: the module that writes the footer accepts it.
    assert verify_eac_style_log_checksum(text) is True
    done = redact_member(text.encode())
    assert done.data == text.encode()
    assert done.kept_reason == KEPT_PLATTERPUS_CHECKSUM
    assert done.left_in_place == 1


@given(st.binary(max_size=400))
def test_redaction_never_raises_and_changes_nothing_but_paths(data: bytes) -> None:
    """Any bytes at all: no exception, and with no replacement, identical bytes.

    Bundle members are external input (a ripper's log, a log cut mid-character by
    the size cap), so the rule for parsers of external output applies: never
    raises, property-tested.
    """
    done = redact_member(data, homes=["/root"])
    if done.replaced == 0:
        assert done.data == data
    else:
        assert len(done.data) < len(data)


#: Text with no line break of any kind, so a generated line cannot begin
#: `HANDSHAKE-` (which is left alone by design) and the property stays about paths.
_ONE_LINE = st.text(
    alphabet=st.characters(blacklist_categories=("Cc", "Zl", "Zp")), max_size=80
)


@given(_ONE_LINE, st.text(alphabet="abcdefgh", min_size=1, max_size=8))
def test_a_home_path_is_never_left_behind_in_an_unsigned_line(
    noise: str, name: str
) -> None:
    """Whatever surrounds it on the line, a ``/home/<name>/`` path does not survive."""
    new, replaced, _ = redact_text(f"x {noise} /home/{name}/Music {noise}")
    assert f" /home/{name}/" not in new
    assert replaced >= 1


# --- the real filed run ---------------------------------------------------------

#: The suffix `scripts/evidence_fixtures.py` gives an extract's provenance record.
_SIDECAR = ".extract.json"


def test_the_filed_round_32_run_is_redacted_and_its_signed_logs_stay_verifiable() -> (
    None
):
    """Run over our own filing of the 2026-10-13 bundle, with a home put back.

    The filing named the owner's home folder until 2026-12-19, when the owner's
    word (TASKS R394) made every such path ``~``. A generic home is put back where
    each ``~/`` stands, and the export must find every one and give back the filed
    bytes exactly: a round trip over real material that cannot pass by finding
    nothing. Floors, so "nothing went wrong" cannot be satisfied by "nothing was
    looked at": eleven cyanrip logs recognised as signed and kept byte for byte,
    nine EAC-compatible logs recognised by their footer and STILL verifying after
    the export, and hundreds of home paths found in the unsigned members.
    """
    # An extract's sidecar records where the fixture came from; it was never part
    # of the filed run, so it is not a member.
    members = sorted(
        p for p in _FILED.iterdir() if p.is_file() and not p.name.endswith(_SIDECAR)
    )
    assert len(members) >= 70, f"the filed run shrank: {len(members)} files"
    signed_cyanrip = 0
    eac_still_verifies = 0
    replaced_total = 0
    changed_members = 0
    for path in members:
        data = path.read_bytes()
        assert not HOME_PATH.findall(data.decode("utf-8", errors="surrogateescape")), (
            f"{path.name} names a home folder again"
        )
        done = redact_member(data)
        if done.kept_reason == KEPT_CYANRIP_SIGNED:
            signed_cyanrip += 1
            assert done.data == data, path.name
            assert fun512.verify(data) == fun512.VALID, path.name
        elif done.kept_reason == KEPT_PLATTERPUS_CHECKSUM:
            assert done.data == data, path.name
            if verify_eac_style_log_checksum(done.data.decode("utf-8")) is True:
                eac_still_verifies += 1
        else:
            assert not done.kept_reason, (path.name, done.kept_reason)
            put_back = data.replace(b"~/", b"/home/someone/")
            again = redact_member(put_back)
            assert again.data == data, f"{path.name}: a home put back was not all found"
            if again.replaced:
                changed_members += 1
                replaced_total += again.replaced
    assert signed_cyanrip >= 11, signed_cyanrip
    assert eac_still_verifies >= 9, eac_still_verifies
    # Measured 2026-12-19: 684 paths in 23 members.
    assert changed_members >= 20 and replaced_total >= 600, (
        changed_members,
        replaced_total,
    )


# --- through the bundle ---------------------------------------------------------


def test_the_bundle_replaces_records_and_hashes_after_replacement(
    tmp_path: Path,
) -> None:
    """End to end: the member, the manifest's record of it, and its S8 hash.

    The machine's home is given as ``tmp_path`` so the test never depends on
    where the machine running it keeps its own, and so the album folder's path in
    the manifest is a home path the manifest must replace in itself.
    """
    album = tmp_path / "album"
    album.mkdir()
    config = "output_dir = '/home/alice/Music'\nother = '/home/alice/x'\n"
    (album / "config.toml").write_text(config)
    (album / "rip.log").write_text(_SIGNED_LOG)
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "log.txt").write_text(f"started in {tmp_path}/logs\n")

    result = build_bundle(
        dest_dir=tmp_path / "out",
        stamp="20261014T000000Z",
        app_version="0.7.104",
        outcome="success",
        album_dir=album,
        log_dir=logs,
        extra_text={"SETTINGS.json": '{"output_dir": "/home/alice/Music"}'},
        homes=[str(tmp_path)],
    )

    assert result.path is not None, result.error
    with tarfile.open(result.path, "r:gz") as tar:

        def member(name: str) -> bytes:
            handle = tar.extractfile(name)
            assert handle is not None, name
            return handle.read()

        toml = member("album/config.toml")
        signed = member("album/rip.log")
        settings = member("SETTINGS.json")
        applog = member("applog/log.txt")
        manifest = member("MANIFEST.txt").decode("utf-8")

    assert toml == b"output_dir = '~/Music'\nother = '~/x'\n"
    assert settings == b'{"output_dir": "~/Music"}'
    assert applog == b"started in ~/logs\n"
    assert signed == _SIGNED_LOG.encode(), "a signed log was changed"
    # The manifest replaced its own paths — and said how many.
    assert str(tmp_path) not in manifest
    assert HOME_FOLDERS_HEADING in manifest
    own = next(
        line for line in manifest.splitlines() if "in this manifest's own text" in line
    )
    assert "and 0 in" not in own, own
    # Each changed member is named with its count and its hash BEFORE the change,
    # which is the original file's — so the rig's copy can still be matched.
    toml_row = next(
        line
        for line in manifest.splitlines()
        if line.startswith("  album/config.toml") and "replaced" in line
    )
    assert " 2 replaced" in toml_row, toml_row
    assert hashlib.sha256(config.encode()).hexdigest() in toml_row
    # The signed log is named as kept, with the paths it still carries.
    kept = next(
        line
        for line in manifest.splitlines()
        if line.startswith("  album/rip.log") and "left" in line
    )
    assert "1 left" in kept and "signed by cyanrip" in kept, kept
    # S8's hash is of the REPLACED bytes, the ones a receiver extracts.
    assert f"{hashlib.sha256(toml).hexdigest()}  album/config.toml" in manifest
    entry = next(e for e in result.included if e.name == "album/config.toml")
    assert entry.home_paths_replaced == 2


def test_home_path_starts_each_unix_arm_with_the_shared_prefix() -> None:
    """HOME_PATH is a literal so the regex sweep can time it; this keeps its two
    Unix arms on the one escape-aware start the identity patterns use."""
    from platterpus.export_redaction import ESCAPE_AWARE_START, HOME_PATH

    assert HOME_PATH.pattern.count(ESCAPE_AWARE_START) == 2


# --- the repository itself ------------------------------------------------------
#
# The owner's word of 2026-12-19 (TASKS R394): the owner's home folder came out of
# every tracked file on `main`, and out of the `evidence` branch's whole history,
# each one becoming `~`. `main`'s older history keeps it, because its releases are
# immutable and pull requests hold its commits. This guard keeps it from coming
# back, and keeps every other real home out too: a home folder may be named in a
# tracked file only with one of the generic names below.

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]

#: A home folder in a tracked file's bytes, anywhere: ``/home/<name>``, which
#: ``/var/home/<name>`` contains. The name is what a user name is made of, so a
#: placeholder by its shape (``<name>``, ``{name}``, ``$USER``) is not one.
_TRACKED_HOME: Final[re.Pattern[bytes]] = re.compile(rb"/home/([A-Za-z0-9._-]+)")

#: The names a tracked file may put in a home folder, each with why it names
#: nobody. **May shrink; grows only with a name that names nobody**, and
#: `test_every_generic_home_name_is_still_used` drops a name nothing uses.
GENERIC_HOME_NAMES: Final[dict[str, str]] = {
    "user": "the cloud session container's home, in docs, hooks and test fixtures, "
    "and in the golden-reference logs the fork made in its own container",
    "u": "a one-letter stand-in in tests and in settings_validation's examples",
    "x": "a one-letter stand-in in tests and in bommap's docstring",
    "me": "a stand-in in a test of cyanrip's disc-image refusal",
    "rig": "the test rig, as tests set HOME for it",
    "someone": "a stand-in in tests, the redaction round trip's among them",
    "someuser": "a stand-in in a test of a dialog's size",
    "alice": "the conventional stand-in in the redaction tests",
    "bob": "the conventional second stand-in in the redaction tests",
    "ann": "a stand-in HOME in the Stop this track tests",
    "notahome": "a redaction test's path that must NOT be read as a home",
    "maximilian-schwarzenegger-lindqvist": "a made-up long name that tests a "
    "message box's width",
}

#: Floors, so the scan cannot pass by reading nothing: tracked files read, and
#: generic home names found in them. Measured 2026-12-19: 2,521 tracked files,
#: 99 of them naming a generic home.
_MIN_TRACKED_FILES: Final[int] = 2000
_MIN_FILES_NAMING_A_GENERIC_HOME: Final[int] = 60


def _homes_in_tracked_files() -> tuple[dict[str, set[str]], int]:
    """Every home-folder name in a tracked file -> the files naming it, and how
    many tracked files were read. Binary files are read too: a name in one is
    as public as a name in a text file."""
    listed = subprocess.run(
        ["git", "-C", str(_REPO_ROOT), "ls-files", "-z"],
        capture_output=True,
        check=True,
        timeout=60,
    ).stdout.split(b"\0")
    found: dict[str, set[str]] = {}
    read = 0
    for raw in listed:
        if not raw:
            continue
        name = raw.decode("utf-8", errors="surrogateescape")
        try:
            data = (_REPO_ROOT / name).read_bytes()
        except OSError:
            continue  # listed but absent from the working tree
        read += 1
        for match in _TRACKED_HOME.finditer(data):
            home = match.group(1).decode("ascii")
            found.setdefault(home, set()).add(name)
    return found, read


def test_no_tracked_file_names_a_home_folder_but_a_generic_one() -> None:
    found, read = _homes_in_tracked_files()
    assert read >= _MIN_TRACKED_FILES, f"read only {read} tracked files"
    named = sum(
        len(files) for home, files in found.items() if home in GENERIC_HOME_NAMES
    )
    assert named >= _MIN_FILES_NAMING_A_GENERIC_HOME, named
    real = {
        home: files for home, files in found.items() if home not in GENERIC_HOME_NAMES
    }
    assert not real, (
        "a tracked file names a home folder that is not a generic one. Replace "
        "`/var/home/<name>` and `/home/<name>` with `~` (the owner's rule of "
        "2026-12-19, TASKS R394); add a name to GENERIC_HOME_NAMES only if it "
        "names nobody: "
        + "; ".join(
            f"{home!r} in {sorted(files)[:3]}" for home, files in sorted(real.items())
        )
    )


def test_every_generic_home_name_is_still_used() -> None:
    """A name nothing uses is dead weight that would let a real home with that
    name in later unnoticed; the list shrinks when its last use goes."""
    found, _ = _homes_in_tracked_files()
    unused = sorted(set(GENERIC_HOME_NAMES) - set(found))
    assert not unused, f"generic home names no tracked file uses: {unused}"


def test_the_home_guard_finds_a_home_in_any_spelling() -> None:
    """The guard's pattern against the shapes the 2026-12-19 rule replaced, and
    against placeholders it must not read as names. Each text is put together
    here, so that this file never holds a home the guard above would refuse."""
    home = b"/home/"
    for text, name in (
        (b"cwd=/var" + home + b"somebody\n", b"somebody"),
        (b"argv: " + home + b"some.body/.local/bin/cyanrip -N", b"some.body"),
        (b'"path": "' + home + b'some-body/Music/rips/x.flac"', b"some-body"),
        (b"Source dir: " + home + b"somebody/$HOME/.cache", b"somebody"),
        (b"prompt somebody@host:/var" + home + b"somebody$ ls", b"somebody"),
    ):
        assert [m.group(1) for m in _TRACKED_HOME.finditer(text)] == [name], text
    for tail in (b"<name>/x", b"{name}/x", b"$USER/x", b" x"):
        assert _TRACKED_HOME.search(home + tail) is None, tail
