"""Tests for scripts/evidence_file.py — filing a run, counted by the tool (R16).

HR-2 point 9: home folders, the hostname and the owner's name are replaced
"through its filing tool, counting each replacement", and signed logs are
verified first and kept as written. These build a small bundle in the shape a
Full run's export has and file it.
"""

from __future__ import annotations

import csv
import datetime
import hashlib
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import evidence_file

_GOLDEN = Path(__file__).parent / "fixtures" / "cyanrip_fork_golden_reference.log"


def _resigned(transform: Callable[[bytes], bytes]) -> bytes:
    """The golden log with ``transform`` applied to its body, signed again.

    cyanrip's ``Log FUN512:`` signature is computable (``platterpus.fun512``),
    so a test can make a genuine-looking signed log with the content it needs.
    """
    from platterpus import fun512

    data = _GOLDEN.read_bytes()
    at = data.rfind(fun512.MARK)
    body = transform(data[:at])
    sig = fun512.fun512(hashlib.sha512(body).digest(), 0)
    signed = body + fun512.MARK + sig.encode("ascii") + b"\n"
    assert fun512.verify(signed) == fun512.VALID
    return signed


#: A signed log that names nobody: the golden log was signed in the fork's own
#: cloud session, whose `Invoked as:` line names its build folder under /home/,
#: so the binary is moved to where the rig's container has it and re-signed.
#: Since R392 a signed log naming a home by shape is redacted after its check.
_SIGNED_BYTES: bytes = _resigned(
    lambda body: body.replace(
        b"/home/user/cyanrip/build/src/cyanrip", b"/usr/local/bin/cyanrip"
    )
)


def _bundle(root: Path) -> Path:
    raw = root / "bundle"
    album = raw / "album" / "full acceptance (2026)"
    album.mkdir(parents=True)
    (album / "Album.log").write_bytes(_SIGNED_BYTES)
    (raw / "DIAGNOSTICS.txt").write_text(
        "Linux rigbox 6.11.4-bazzite #1 SMP\nconfig in /var/home/someone/.config\n"
        "ripped by Ada Lovelace on rigbox\n",
        encoding="utf-8",
    )
    (raw / "session" / "run").mkdir(parents=True)
    (raw / "session" / "run" / "transcript.txt").write_text("ok\n", encoding="utf-8")
    (raw / "session" / "run" / "shot.png").write_bytes(b"\x89PNG")
    return raw


def _rows(out: Path) -> dict[str, dict[str, str]]:
    with (out.parent / f"{out.name}-FILING.tsv").open(encoding="utf-8") as fh:
        return {r["file"]: r for r in csv.DictReader(fh, delimiter="\t") if r["file"]}


def test_filing_replaces_and_counts_homes_hosts_and_names(tmp_path: Path) -> None:
    names = tmp_path / "names"
    names.write_text("Ada Lovelace\n", encoding="utf-8")
    out = tmp_path / "staged"

    code = evidence_file.main(
        [
            "stage",
            str(_bundle(tmp_path)),
            str(out),
            "--prefix",
            "round99full",
            "--names",
            str(names),
        ]
    )
    rows = _rows(out)

    assert code == 0
    diag = (out / "round99fulldiagnostics.txt").read_text(encoding="utf-8")
    assert (
        diag
        == "Linux host 6.11.4-bazzite #1 SMP\nconfig in ~/.config\nripped by the owner on host\n"
    )
    assert rows["round99fulldiagnostics.txt"]["homes"] == "1"
    assert rows["round99fulldiagnostics.txt"]["hosts"] == "2"
    assert rows["round99fulldiagnostics.txt"]["names"] == "1"
    assert (
        rows["round99fulldiagnostics.txt"]["sha256 before"]
        != rows["round99fulldiagnostics.txt"]["sha256 after"]
    )


def test_a_signed_log_is_verified_first_and_kept_byte_for_byte(tmp_path: Path) -> None:
    out = tmp_path / "staged"
    evidence_file.main(["stage", str(_bundle(tmp_path)), str(out), "--prefix", "r"])

    assert (out / "rwholedisc.log").read_bytes() == _SIGNED_BYTES
    assert _rows(out)["rwholedisc.log"]["verification"].startswith(
        "cyanrip FUN512 valid"
    )


def _signed_with_home(home: str) -> bytes:
    """A signed log with ``home`` in its ``Invoked as:`` line.

    The shape 0.7.138 brought (TASKS R392): ``--stop-track-file`` takes an
    absolute path in the rips folder, and cyanrip copies its argv into the log
    it signs, so the home folder sits inside the signature.
    """
    stop = f" --stop-track-file {home}/Music/stop.txt".encode()
    return _resigned(
        lambda body: body.replace(
            b"/home/user/cyanrip/build/src/cyanrip", b"/usr/local/bin/cyanrip"
        ).replace(b" -d pregap.cue", b" -d pregap.cue" + stop, 1)
    )


def test_a_signed_log_naming_a_home_is_checked_then_redacted(tmp_path: Path) -> None:
    """R392: a signed log that names a home folder is verified as written, then
    the home is replaced anyway, since the evidence branch is public. The row
    keeps the check's result, the hash as written, and says the copy no longer
    passes; a signed log naming nobody is still kept byte for byte (above)."""
    raw = _bundle(tmp_path)
    signed = _signed_with_home("/var/home/someone")
    next((raw / "album").rglob("*.log")).write_bytes(signed)
    out = tmp_path / "staged"

    assert evidence_file.main(["stage", str(raw), str(out), "--prefix", "r"]) == 0

    filed = (out / "rwholedisc.log").read_bytes()
    assert b"/var/home/someone" not in filed
    row = _rows(out)["rwholedisc.log"]
    assert row["verification"].startswith("cyanrip FUN512 valid; then 1 home")
    assert "no longer passes it" in row["verification"]
    assert row["sha256 before"] == hashlib.sha256(signed).hexdigest()
    assert row["sha256 after"] == hashlib.sha256(filed).hexdigest()
    assert row["homes"] == "1"


def test_a_tampered_signed_log_fails_the_filing(tmp_path: Path) -> None:
    raw = _bundle(tmp_path)
    log = next((raw / "album").rglob("*.log"))
    data = bytearray(log.read_bytes())
    data[100] ^= 1
    log.write_bytes(bytes(data))

    assert (
        evidence_file.main(["stage", str(raw), str(tmp_path / "s"), "--prefix", "r"])
        == 1
    )


def test_without_a_name_list_the_record_says_names_were_not_checked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    evidence_file.main(
        [
            "stage",
            str(_bundle(tmp_path)),
            str(tmp_path / "s"),
            "--prefix",
            "r",
            "--names",
            str(tmp_path / "absent"),
        ]
    )
    assert "names not checked" in capsys.readouterr().out


def test_a_member_with_no_filed_name_is_refused_not_guessed(tmp_path: Path) -> None:
    raw = _bundle(tmp_path)
    (raw / "surprise.txt").write_text("x", encoding="utf-8")
    with pytest.raises(SystemExit, match="no filed name"):
        evidence_file.main(["stage", str(raw), str(tmp_path / "s"), "--prefix", "r"])


def test_commit_builds_an_evidence_commit_and_its_rows(tmp_path: Path) -> None:
    out = tmp_path / "staged"
    evidence_file.main(["stage", str(_bundle(tmp_path)), str(out), "--prefix", "r"])
    clone = tmp_path / "clone"
    subprocess.run(["git", "init", "-q", str(clone)], check=True)
    env = ["-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run(
        ["git", *env, "-C", str(clone), "commit", "-q", "--allow-empty", "-m", "base"],
        check=True,
    )
    parent = subprocess.run(
        ["git", "-C", str(clone), "rev-parse", "HEAD"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    sha = evidence_file.commit(
        clone, out, "docs/handshake/artifactsround99", parent, "2026-10-16T00:00:00Z"
    )

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(clone), *args], capture_output=True, text=True, check=True
        ).stdout

    assert (
        git("log", "-1", "--format=%an <%ae> %P", sha).strip()
        == f"evidence <evidence@invalid> {parent}"
    )
    filed = git("ls-tree", "-r", "--name-only", sha).split()
    assert sorted(filed) == sorted(
        f"docs/handshake/artifactsround99/{p.name}" for p in out.iterdir()
    )
    rows = (
        (tmp_path / "staged-manifest-rows.tsv").read_text(encoding="utf-8").splitlines()
    )
    assert len(rows) == len(filed) and all(r.split("\t")[3] == sha for r in rows)


@pytest.mark.parametrize(
    "parent",
    [
        "c5548474f9e76565eaca0b0baf1a4fdb7c1fd993",  # the rewrite's own tip
        "d79118534b859bedd7cf50b38f379820c385bd48",  # the run filed on it
        "d7911853",  # as a person types it
    ],
)
def test_commit_refuses_a_parent_only_the_withdrawn_branch_holds(
    tmp_path: Path, parent: str
) -> None:
    """`evidence-purged` was never swapped in (the owner's word of 2026-12-21),
    so a filing onto it would rest on a branch no citation may (HR-2 §6a)."""
    with pytest.raises(SystemExit, match="is on evidence-purged"):
        evidence_file.commit(
            tmp_path, tmp_path, "docs/handshake/artifactsround99", parent, "x"
        )


def test_commit_files_onto_the_evidence_branchs_tip(tmp_path: Path) -> None:
    """`evidence`'s tip, which R394's map named as replaced, is where a filing
    goes: the guard passes it, and only git, given no repository here, stops."""
    tip = "b2b68bd29000f28513a96e7c14dba7ec07956eb5"
    with pytest.raises(subprocess.CalledProcessError):
        evidence_file.commit(
            tmp_path, tmp_path, "docs/handshake/artifactsround99", tip, "x"
        )


def _chase_wrapper(signed: bytes, attempts: int = 2) -> bytes:
    """The verified-read chase's record, as `verified_read_chase.py` writes it."""
    out = b""
    for n in range(1, attempts + 1):
        out += (
            f"=== Platterpus verified-read chase: track 16, attempt {n} ===\n"
            "argv: /var/home/someone/.local/bin/cyanrip -d /dev/sr0 -l 16\n"
            "exit status: 0\n"
        ).encode()
        out += signed + b"\n"
    return out


def test_a_chase_wrapper_keeps_each_log_and_redacts_around_them(
    tmp_path: Path,
) -> None:
    """The 2026-10-22 11:45 UTC run: the chase's record named the rig's home
    folder on each argv line, and its five embedded logs, read as ONE signed log,
    failed the check and were kept unredacted. Each embedded log now verifies on
    its own and stays byte for byte; the lines between them are redacted."""
    raw = _bundle(tmp_path)
    folder = next((raw / "album").iterdir())
    (folder / "Album.platterpus-verified-read.txt").write_bytes(
        _chase_wrapper(_SIGNED_BYTES)
    )
    out = tmp_path / "staged"

    code = evidence_file.main(["stage", str(raw), str(out), "--prefix", "r"])

    filed = (out / "rwholediscverifiedread.txt").read_bytes()
    row = _rows(out)["rwholediscverifiedread.txt"]
    assert code == 0
    assert b"/var/home/someone" not in filed
    assert filed.count(_SIGNED_BYTES) == 2, "an embedded log was altered"
    assert row["verification"] == (
        "verified-read wrapper: 2 embedded cyanrip log(s), 2 FUN512 valid"
    )
    assert row["homes"] == "2"


def test_a_tampered_log_inside_a_chase_wrapper_fails_the_filing(
    tmp_path: Path,
) -> None:
    raw = _bundle(tmp_path)
    folder = next((raw / "album").iterdir())
    data = bytearray(_SIGNED_BYTES)
    data[100] ^= 1
    (folder / "Album.platterpus-verified-read.txt").write_bytes(
        _chase_wrapper(bytes(data), attempts=1)
    )

    assert (
        evidence_file.main(["stage", str(raw), str(tmp_path / "s"), "--prefix", "r"])
        == 1
    )


@pytest.mark.parametrize(
    ("rel", "name"),
    [
        # Section P5's timed rips, one album folder each (0.7.112).
        (
            "album/timing A1 20261022t215702 platterpus-fork-g5f1d036/x CD4.log",
            "timinga1.log",
        ),
        (
            "album/timing B2 20261022t215702 platterpus-fork-gca0f097/x CD4.platterpus.json",
            "timingb2report.json",
        ),
        ("session/run/installripper1628.txt", "installripper1628.txt"),
        # The drive report and the kernel's drive messages, first in a bundle
        # filed 2026-12-04 (0.7.133).
        ("drive-report.txt", "drivereport.txt"),
        ("session/run/kernelfullrun.txt", "kernelfullrun.txt"),
        # The CTDB submission dry run's record, never sent (TASKS R43, 0.7.138).
        ("session/run/ctdbsubmission0912.json", "ctdbsubmission0912.json"),
        # Section P6's paired rips of track 3, one album folder each (2026-10-26).
        (
            "album/accuracy B3 20261026t215702 platterpus-fork-gca0f097/x CD4.log",
            "accuracyb3.log",
        ),
        (
            "album/accuracy A4 20261026t215702 platterpus-fork-g5f1d036/x CD4.platterpus.json",
            "accuracya4report.json",
        ),
        # A rip that never finished leaves its files loose under album/.
        (
            "album/full acceptance x 20261021t214510 CD1 (EAC-compatible).log",
            "wholedisceac.log",
        ),
        ("album/full acceptance x 20261021t214510 CD1.log", "wholedisc.log"),
    ],
)
def test_the_round_36_bundles_members_have_filed_names(rel: str, name: str) -> None:
    """Every member of the four 2026-10-21/22 bundles needed a name before any
    could be filed: the timed rips' folders, the install records, and the loose
    files of the run that stopped after 21,600 s."""
    from evidence_names import staged_name

    assert staged_name(rel) == name


def test_the_cache_probes_own_log_has_a_filed_name() -> None:
    """`cache-probe` keeps cd-paranoia's `cdparanoia.log` beside its output since
    0.7.116 (TASKS R97), and the filing tool refused the 2026-11-03 bundle for
    want of a name for it. The name is built here as the producer builds it, so
    a change to one side fails here rather than at the next filing."""
    from evidence_names import staged_name

    line_no = 1364
    producer = f"cacheprobe{line_no:04d}log.txt"  # uiscript/probe_verbs.py
    source = (
        Path(__file__).resolve().parents[1] / "src/platterpus/uiscript/probe_verbs.py"
    )
    assert 'f"cacheprobe{step.line_no:04d}log.txt"' in source.read_text(
        encoding="utf-8"
    )
    # From 2026-12-08 the step's line stays in the name: 0.7.134's Full acceptance
    # run probes twice, and two files cannot share one filed name. Filings before
    # that date carry `cacheprobe.txt` and `cacheprobelog.txt`.
    assert staged_name(f"session/run/{producer}") == "cacheprobe1364log.txt"
    assert staged_name("session/run/cacheprobe1364.txt") == "cacheprobe1364.txt"
    assert staged_name("session/run/cacheprobe2549.txt") == "cacheprobe2549.txt"


def test_the_overread_probes_folders_have_filed_names() -> None:
    """`overreadprobe.txt` writes its two reads to `overreadleadout` and
    `overreadleadin` (`-D` in the script); round 41's filing named them by hand
    until these rows existed. The folder names are read from the script itself,
    so renaming one side fails here rather than at the next filing."""
    from evidence_names import staged_name

    script = (
        Path(__file__).resolve().parents[1]
        / "src/platterpus/rig_scripts/overreadprobe.txt"
    ).read_text(encoding="utf-8")
    for folder in ("overreadleadout", "overreadleadin"):
        assert f"-D {folder} " in script
        assert staged_name(f"album/{folder}/Unknown disc (PNTI).log") == (
            f"{folder}.log"
        )
        assert staged_name(f"album/{folder}/Unknown disc (PNTI).cue") == (
            f"{folder}.cue"
        )


def test_chase_records_and_repeat_rips_have_filed_names() -> None:
    """0.7.122 keeps each verified-read chase read's own ``-j`` record
    (``chase_record_keep.py``) and adds round 39's five repeat rips, each in an
    album folder of its own; the filing tool refused the 2026-11-11 bundle for
    want of names for both. The chase name is built here by the producer, so a
    change to one side fails here rather than at the next filing."""
    from evidence_names import staged_name

    from platterpus.chase_record_keep import chase_record_destination

    source = Path("cyanrip-diagnostics-20261111T125902Z.json")
    first = chase_record_destination(source, Path("ripperdiagnostics"), 5)
    again = chase_record_destination(source, Path("ripperdiagnostics"), 5, attempt=2)
    assert staged_name(first.as_posix()) == "jrecord20261111t125902zchaset05.json"
    assert staged_name(again.as_posix()) == "jrecord20261111t125902zchaset05n2.json"
    # The album pass's records keep the names they had.
    assert (
        staged_name(
            "ripperdiagnostics/cyanrip-diagnostics-20261111T125249Z-securingpass.json"
        )
        == "jrecord20261111t125249zsecuringpass.json"
    )
    script = (
        Path(__file__).resolve().parents[1]
        / "src/platterpus/rig_scripts/fullacceptance.txt"
    ).read_text(encoding="utf-8")
    # The script names the five without a round number (2026-11-14), and no
    # line of it names a round in a rip's album title.
    assert "album repeat rip 5 (run) (ripper)" in script
    assert not re.search(r"^album round \d+", script, re.M)
    folder = "album/repeat rip 5 20261115t000000 platterpus-fork-gedb73dd"
    assert staged_name(f"{folder}/x CD4.platterpus.json") == "repeatrip5report.json"
    # The name 0.7.123 to 0.7.125 wrote, as filed at `ac0a5133` and `7faf1b9f`.
    folder = "album/round 39 repeat rip 5 20261112t000000 platterpus-fork-ge531a33"
    assert staged_name(f"{folder}/x CD4.platterpus.json") == "repeatrip5report.json"
    # 0.7.122's folder name, as filed at `ac0a5133`, still files as it was filed.
    folder = "album/round 39 burn rip 5 20261111t123447 platterpus-fork-ge531a33"
    assert staged_name(f"{folder}/x CD4 (EAC-compatible).log") == "burnrip5eac.log"
    assert staged_name(f"{folder}/x CD4.platterpus.json") == "burnrip5report.json"
    assert (
        staged_name(f"{folder}/x CD4.platterpus-verified-read.txt")
        == "burnrip5verifiedread.txt"
    )


def test_a_skipped_host_is_not_replaced_and_the_rest_still_are() -> None:
    """2026-11-17: the filing machine is called ``vm``, the app's drive-profile prefix.

    Filing round 41's run rewrote ``vm:PIONEER …`` to ``host:PIONEER …`` in an
    app log, because the tool replaces the FILING machine's hostname too. A name
    the operator passes with ``--skip-host`` is left alone; every other one is
    still replaced, compared case-blind as hostnames are.
    """
    assert evidence_file.filing_hosts(["vm"], ["rig1"], ["VM"]) == ["rig1"]
    assert evidence_file.filing_hosts(["vm"], [], []) == ["vm"]
    assert evidence_file.filing_hosts([], ["rig1", "vm"], ["vm"]) == ["rig1"]


def test_stage_leaves_a_skipped_host_in_place(tmp_path: Path) -> None:
    """End to end: ``vm:PIONEER`` survives a filing that skips ``vm``."""
    raw = tmp_path / "raw"
    (raw / "session" / "run").mkdir(parents=True)
    (raw / "session" / "run" / "transcript.txt").write_text(
        "selected drive vm:PIONEER BD-RW BDR-209D on rig1\n", encoding="utf-8"
    )
    out = tmp_path / "out"
    evidence_file.stage(
        raw,
        out,
        "t",
        homes=[],
        hosts=evidence_file.filing_hosts(["vm"], ["rig1"], ["vm"]),
        names=[],
    )
    (staged,) = out.iterdir()
    text = staged.read_text(encoding="utf-8")
    assert "vm:PIONEER" in text
    assert "rig1" not in text


def test_a_run_script_bundles_members_have_filed_names() -> None:
    """A `--run-script` launch writes its own bundle, with the run folder at
    `scriptrun/`, its rip folders at `scriptrips/` and the app log at `applog/`;
    round 42's Full run of 2026-11-24 was filed from one. Each member is named as
    the session member it stands for, so the filed names do not depend on which
    route made the bundle."""
    from evidence_names import staged_name

    assert staged_name("applog/log.txt") == "platterpusapplog.txt"
    assert staged_name("applog/log.txt.1") == "platterpusapplog1.txt"
    assert staged_name("scriptrun/report.json") == "scriptreport.json"
    assert staged_name("scriptrun/transcript.txt") == "transcript.txt"
    assert staged_name("scriptrun/tags0791.txt") == "tags0791.txt"
    assert staged_name("scriptrun/ctdbsubmission0912.json") == "ctdbsubmission0912.json"
    assert (
        staged_name("scriptrun/rig-check/argv-probe.json") == "rigcheckargvprobe.json"
    )
    assert staged_name("scriptrips/r16deemphon/Unknown disc (PNTI).log") == (
        "deemphon.log"
    )
    assert staged_name("MANIFEST.txt") == "manifest.txt"
    # A session bundle's names are unchanged.
    assert staged_name("session/run/report.json") == "scriptreport.json"


def test_the_drive_tests_probe_upload_has_filed_names() -> None:
    """`drivetest.sh probe`'s upload, filed for round 42's C2 probe: each C2 read
    keeps track, second, LBA and read number in its name."""
    from evidence_names import staged_name

    assert staged_name("probe/t3s251-46892-c2-1.bin.txt") == (
        "probet3s251lba46892read1.bin.txt"
    )
    assert staged_name("probe/t5s144-83422-c2-3.bin.noaudio") == (
        "probet5s144lba83422read3.bin.noaudio"
    )
    assert staged_name("probe/control-5000-c2-2.bin.txt") == (
        "probecontrollba5000read2.bin.txt"
    )
    assert staged_name("probe/pairA-strace.txt") == "probepairastrace.txt"
    assert staged_name("probe/summary.txt") == "probesummary.txt"
    assert staged_name("drivetest.log") == "drivetest.log"
    assert staged_name("records/RECORDS.txt") == "records.txt"


def test_the_two_state_tests_upload_has_filed_names() -> None:
    """The fork's `speed-state-test.py`, first filed 2026-12-26 (TASKS R441): each
    rip's name keeps which round of the test, which mode and which read it was."""
    from evidence_names import staged_name

    rip = "rips/speed-states-20261226t163320z-round2-persistent-quiet-3"
    assert staged_name(f"{rip}.json") == "set2persistentquietread3record.json"
    assert staged_name(f"{rip}.txt") == "set2persistentquietread3console.txt"
    assert staged_name(f"{rip}/An Album.log") == "set2persistentquietread3.log"
    assert staged_name(f"{rip}/An Album.cue") == "set2persistentquietread3.cue"
    assert staged_name("speed-state-test.txt") == "testlog.txt"
    assert staged_name("results.tsv") == "results.tsv"
    assert staged_name("SHA256SUMS") == "sha256sums.txt"
    assert staged_name(f"{rip}/An Album.flac") is None, "never audio"


def test_a_sets_discs_and_a_home_written_disc_have_filed_names() -> None:
    """0.7.141's Full acceptance run was the first given both (filed 2026-12-26)."""
    from evidence_names import staged_name

    stamp = "20261225t153622 platterpus-fork-g9559c6f"
    assert staged_name("album/Disc 3/An Album CD3.cue") == "setdisc3.cue"
    assert staged_name("album/Disc 12/An Album CD12.log") == "setdisc12.log"
    assert (
        staged_name(f"album/burned disc {stamp}/burned disc {stamp}.log")
        == "burneddisc.log"
    )
    assert staged_name("album/Disc x/An Album.log") is None, "a guess, not a name"


def test_the_four_rips_of_the_short_test_have_filed_names() -> None:
    """Round 48's short test (filed 2026-12-28) was refused until these had names."""
    from evidence_names import staged_name

    stamp = "20261228T032020 platterpus-fork-g178ed48"
    for album, name in (
        ("short eject button", "shortejectbutton"),
        ("short after eject", "shortaftereject"),
        ("short unknown disc", "shortunknowndisc"),
        ("short securing cancel", "shortsecuringcancel"),
    ):
        member = f"album/{album} {stamp}/{album} {stamp}.log"
        assert staged_name(member) == f"{name}.log"


def test_the_overwrite_steps_second_folder_is_named_either_way() -> None:
    """The rips folder names the overwrite step's second album ` (2)`; an older
    bundle wrote it `_2_`. Both file as `overwrite`, never over `wholedisc`."""
    from evidence_names import album_key

    base = "full acceptance\u2236 angle\u2039bracket 20261124t093825 platterpus-fork-g1280aa4"
    assert album_key(base) == "wholedisc"
    assert album_key(base + " (2)") == "overwrite"
    assert album_key(base + "_2_") == "overwrite"


def test_every_member_r270_added_to_a_bundle_has_a_filed_name() -> None:
    """TASKS R270 (2026-12-05): every bundle carries the drive-speed history, and
    a ``--run-script`` run's bundle the settings file, which the owner had to
    send by hand. Each, in both bundle layouts, files under one name, so the
    filing tool does not refuse the first bundle that carries them."""
    from evidence_names import staged_name

    from platterpus.drive_speed_compare import HISTORY_FILE_NAME

    session = f"session/artifacts/04platterpus/{HISTORY_FILE_NAME}"
    assert staged_name(session) == "drivespeedhistory.jsonl"
    assert staged_name(f"applog/{HISTORY_FILE_NAME}") == "drivespeedhistory.jsonl"
    assert staged_name("config.toml") == "config.toml"
    assert staged_name("session/artifacts/05platterpus/config.toml") == "config.toml"


def test_the_folders_of_0_7_134s_full_acceptance_run_have_filed_names() -> None:
    """The owner's Full acceptance run of 2026-12-08 (0.7.134) was refused for a
    bare `cyanrip` step's own folder (`-D dcfive`), the four formats K5 to K8
    added, X7's locked-eject rip and the ISRC pair. A bare step's folder is
    already letters and digits, so it files under itself."""
    from evidence_names import staged_name

    tag = " 20261208t011204 platterpus-fork-ga815ed3"
    assert staged_name("album/dcfive/Unknown disc (PNTI).cue") == "dcfive.cue"
    assert staged_name("album/dsspeedfour1/Unknown disc (PNTI).log") == (
        "dsspeedfour1.log"
    )
    assert staged_name(f"album/isrc without the option{tag}/x.platterpus.json") == (
        "isrcwithoutreport.json"
    )
    assert staged_name(f"album/isrc with the option{tag}/x.platterpus.json") == (
        "isrcwithreport.json"
    )
    assert staged_name(f"album/drivecap locked eject{tag}/x.cue") == (
        "drivecaplockedeject.cue"
    )
    # 0.7.135's one-disc run (2026-12-10): the console-close rip has a name too.
    assert staged_name(f"album/drivecap console close{tag}/x (EAC-compatible).log") == (
        "drivecapconsolecloseeac.log"
    )
    # 0.7.135's Full run (2026-12-13) reached Z4: its rip folder has a name too.
    assert staged_name(f"album/damaged sigterm{tag}/x CD1 (EAC-compatible).log") == (
        "damagedsigtermeac.log"
    )
    assert staged_name(f"album/damaged secure reread{tag}/x CD1.log") == (
        "damagedsecurereread.log"
    )
    assert staged_name(f"album/derived opus{tag}/x.log") == "derivedopus.log"
    # 0.7.138's Full run (2026-12-19): Z18's stop-track rip has a name too.
    assert staged_name(f"album/damaged stop track{tag}/x CD1 (EAC-compatible).log") == (
        "damagedstoptrackeac.log"
    )
    # 0.7.138's one-disc run (2026-12-18): the speed chart is left out on
    # purpose, since the history it is drawn from is filed.
    from evidence_names import skip_reason

    assert skip_reason("drive-speed-history.svg") is not None
    # 0.7.138's one-disc run (2026-12-18): AAC's rip folder has a name too.
    assert staged_name(f"album/derived aac{tag}/x (EAC-compatible).log") == (
        "derivedaaceac.log"
    )
    # A folder with anything but lowercase letters and digits is not guessed at.
    assert staged_name("album/Some Album/x.log") is None


def test_the_members_0_7_137s_full_acceptance_run_added_have_filed_names() -> None:
    """0.7.137's Full acceptance run (2026-12-14, filed 2026-12-16) brought six
    new rip folders (the fork's I1 to I3 and Q, the cancelled securing pass and
    Z10's unknown disc), the bundle's rip-log count and the section times the
    estimate learns from. Each files under one name, so the filing tool does
    not refuse the first bundle that carries them, and the console's
    windows-to-front record has one too."""
    from evidence_names import staged_name

    stamp = "20261214t225352 platterpus-fork-g6366c07"
    for folder, filed in (
        ("sigterm after read", "sigtermafterread"),
        ("sigterm opening", "sigtermopening"),
        ("sigterm reread", "sigtermreread"),
        ("second reader", "secondreader"),
        ("securing cancel", "securingcancel"),
        ("unknown disc", "unknowndisc"),
    ):
        rel = f"album/{folder} {stamp}/{folder} {stamp}.log"
        assert staged_name(rel) == f"{filed}.log", rel
    assert staged_name("RIPLOGS.txt") == "riplogs.txt"
    assert staged_name("WINDOWS-TO-FRONT.txt") == "windowstofront.txt"
    times = "session/artifacts/06platterpus/run-section-times.jsonl"
    assert staged_name(times) == "runsectiontimes.jsonl"
    assert staged_name("applog/run-section-times.jsonl") == "runsectiontimes.jsonl"


def test_set_up_drive_s_kept_record_has_a_filed_name() -> None:
    """TASKS R404 keeps Set up drive's record of the drive's raw answers beside the
    app log, so a 0.7.139 bundle carries it, and the filing tool must name it
    rather than stop on it (found 2026-12-21 by the R407 work). The name is the
    module's own, read from it, not typed."""
    from evidence_names import staged_name

    from platterpus import drive_setup_record

    when = datetime.datetime(2026, 12, 21, 20, 0, 0, tzinfo=datetime.UTC)
    name = drive_setup_record.record_name("pioneerbdrw", when)
    assert staged_name(f"applog/{name}") == name
    assert staged_name(f"session/artifacts/07platterpus/{name}") == name


def test_the_log_folder_the_app_uses_now_has_filed_names() -> None:
    """0.7.143 moved the logs to a folder called `logs` (TASKS R442). A bundle names
    each folder of its `artifacts/` after the one a file came from, so the first
    bundle filed since (2026-12-28) stopped this tool at its own app log. Every
    file kept beside the log is asked for here, in a member path built as the app
    builds it: the real folder's name, through the app's own `_member_slug`."""
    from evidence_names import staged_name

    from platterpus import paths, test_session

    folder = f"02{test_session._member_slug(paths.LOG_PATH.parent.name)}"
    rotated = f"session/{test_session._ROTATION_STAGE_DIR}/{folder}"
    beside = f"session/artifacts/{folder}"
    record = "drivesetuppioneerbdrw20261227t132824z.json"
    for rel, filed in (
        (f"{beside}/{paths.LOG_PATH.name}", "platterpusapplog.txt"),
        (f"{rotated}/{paths.LOG_PATH.name}.1", "platterpusapplog1.txt"),
        (f"{beside}/{paths.PROBLEM_LOG_NAME}", "platterpusproblems.txt"),
        (f"{rotated}/{paths.PROBLEM_LOG_NAME}.2", "platterpusproblems2.txt"),
        (f"{beside}/drive-speed-history.jsonl", "drivespeedhistory.jsonl"),
        (f"{beside}/run-section-times.jsonl", "runsectiontimes.jsonl"),
        (f"{beside}/{record}", record),
        (f"applog/{paths.LOG_PATH.name}", "platterpusapplog.txt"),
        (f"applog/{paths.PROBLEM_LOG_NAME}", "platterpusproblems.txt"),
        (f"applog/{paths.PROBLEM_LOG_NAME}.1", "platterpusproblems1.txt"),
        # A bundle made before the move still files as it did.
        ("session/artifacts/02platterpus/log.txt", "platterpusapplog.txt"),
    ):
        assert staged_name(rel) == filed, rel


def test_the_record_of_what_no_step_graded_has_a_filed_name() -> None:
    """TASKS R363: every run's bundle carries UNGRADED.txt from 0.7.138, so the
    filing tool names it and does not refuse the first bundle that carries it.
    Its name is the one the bundle writes, read from the module, not typed."""
    from evidence_names import staged_name

    from platterpus.ungraded_record import RECORD_NAME

    assert RECORD_NAME == "UNGRADED.txt"
    assert staged_name(RECORD_NAME) == "ungraded.txt"
