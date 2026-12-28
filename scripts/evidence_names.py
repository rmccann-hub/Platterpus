"""Which name each member of an acceptance bundle is filed under (TASKS R16).

HR-2's evidence names are ASCII letters and digits, the run's prefix first
(``round34fullwholedisc.log``). These rules map a Full acceptance run's export to them, as
the 2026-10-14 and 2026-10-16 filings did by hand. A member they cannot name is
refused by the caller (``evidence_file.py``), never guessed.
"""

from __future__ import annotations

import re

#: Members kept under a fixed name, by their path inside the bundle.
FIXED: dict[str, str] = {
    "COMPONENTS.json": "components.json",
    "DIAGNOSTICS.txt": "diagnostics.txt",
    "MANIFEST.txt": "manifest.txt",
    "SETTINGS.json": "settings.json",
    "SOURCES.txt": "sources.txt",
    # 0.7.137's bundles (first filed 2026-12-16): the count of rip logs a run's
    # bundle carries against the rips it made (TASKS R355), and the windows that
    # came to the front while they must not (R346).
    "RIPLOGS.txt": "riplogs.txt",
    "WINDOWS-TO-FRONT.txt": "windowstofront.txt",
    # 0.7.138's (TASKS R363): what went wrong during the run that no step graded.
    "UNGRADED.txt": "ungraded.txt",
    # The drive report every bundle carries from 0.7.133 (first filed 2026-12-04).
    "drive-report.txt": "drivereport.txt",
    # A `--run-script` run's own bundle carries the settings file at its top
    # level from R270 (2026-12-05), as a session's does under its artifacts.
    "config.toml": "config.toml",
    "session/run/report.json": "scriptreport.json",
    "session/run/transcript.txt": "transcript.txt",
    "session/run/rig-check/MANIFEST.txt": "rigcheckmanifest.txt",
    "session/run/rig-check/argv-probe-output.txt": "rigcheckargvprobeoutput.txt",
    "session/run/rig-check/argv-probe.json": "rigcheckargvprobe.json",
    "session/run/rig-check/ripper-version.txt": "rigcheckripperversion.txt",
}

#: Album folders by how their names begin, longest first (the Full acceptance run's folders).
ALBUMS: tuple[tuple[str, str], ...] = (
    # 0.7.137's Full acceptance run (filed 2026-12-16): the fork's I1 to I3 and
    # Q (three stops at new moments and a second reader beside a rip), the
    # cancelled securing pass, and Z10's unknown disc, which no run reached
    # before. "sigterm after read" before "sigterm", by how folders begin.
    ("sigterm after read", "sigtermafterread"),
    ("sigterm opening", "sigtermopening"),
    ("sigterm reread", "sigtermreread"),
    ("second reader", "secondreader"),
    ("securing cancel", "securingcancel"),
    ("unknown disc", "unknowndisc"),
    # The short test of round 48 (`docs/rig-scripts/round48short.txt`, filed
    # 2026-12-28): its four rips.
    ("short eject button", "shortejectbutton"),
    ("short after eject", "shortaftereject"),
    ("short unknown disc", "shortunknowndisc"),
    ("short securing cancel", "shortsecuringcancel"),
    # 0.7.141's Full acceptance run (filed 2026-12-26), the first to be given a
    # home-written disc and two discs of one set: a set's disc keeps the name of
    # its own folder, `Disc 3`, inside the album's (TASKS R330, R431).
    ("burned disc", "burneddisc"),
    # 0.7.138's one-disc run (filed 2026-12-19): AAC, the derived format
    # added in 0.7.137 (rule 4), whose rip folder no earlier bundle carried.
    ("derived aac", "derivedaac"),
    # 0.7.134's Full acceptance run (filed 2026-12-08): K5 to K8's four formats
    # (TASKS R217), X7's locked-eject rip (R265) and the ISRC pair. "without"
    # before "with", since folders are matched by how they begin.
    ("derived alac", "derivedalac"),
    ("derived aiff", "derivedaiff"),
    ("derived opus", "derivedopus"),
    ("derived vorbis", "derivedvorbis"),
    ("drivecap locked eject", "drivecaplockedeject"),
    # 0.7.135's one-disc run (filed 2026-12-10): the console-close rip, the
    # last section, closed by hand (TASKS R324).
    ("drivecap console close", "drivecapconsoleclose"),
    # 0.7.135's Full acceptance run (filed 2026-12-13), the first to reach Z4:
    # track 18 of the damaged disc, cancelled 60 s in.
    # The rerun of 2026-12-13 reached N3: the damaged disc's secure re-read.
    ("damaged secure reread", "damagedsecurereread"),
    # 0.7.138's Full acceptance run (filed 2026-12-20): Z18, Stop this track on
    # the damaged disc's track 18 (TASKS R49), a rip folder of its own.
    ("damaged stop track", "damagedstoptrack"),
    ("damaged sigterm", "damagedsigterm"),
    ("isrc without the option", "isrcwithout"),
    ("isrc with the option", "isrcwith"),
    ("derived wavpack", "derivedwavpack"),
    ("derived mp3", "derivedmp3"),
    ("derived wav", "derivedwav"),
    ("after cancel", "aftercancel"),
    ("cancel me", "cancelme"),
    ("permutations", "permutations"),
    # Section H2's overwrite prompt (0.7.118, `74c36cfe`): Cancel, then Replace,
    # over one album folder of its own.
    ("overwrite answers", "overwriteanswers"),
    ("secure reread", "securereread"),
    # `overreadprobe.txt`'s two bounded -O reads (round 41, filed 2026-11-17):
    # the last track at +667 into the lead-out, then track 1 at -667.
    ("overreadleadout", "overreadleadout"),
    ("overreadleadin", "overreadleadin"),
    ("r16deemphoff", "deemphoff"),
    ("r16deemphon", "deemphon"),
    # Section P5's timed rips (0.7.112): the approved build twice (A1, A2) and the
    # one under review twice (B1, B2), each its own album folder.
    ("timing A1", "timinga1"),
    ("timing A2", "timinga2"),
    ("timing B1", "timingb1"),
    ("timing B2", "timingb2"),
    # Section P6's paired rips of track 3 (2026-10-26): the approved build four
    # times (A1-A4) and the one under review four times (B1-B4), in ABBA order.
    ("accuracy A1", "accuracya1"),
    ("accuracy A2", "accuracya2"),
    ("accuracy A3", "accuracya3"),
    ("accuracy A4", "accuracya4"),
    ("accuracy B1", "accuracyb1"),
    ("accuracy B2", "accuracyb2"),
    ("accuracy B3", "accuracyb3"),
    ("accuracy B4", "accuracyb4"),
)

#: An album member by how its file name ends.
ALBUM_FILES: tuple[tuple[str, str], ...] = (
    (" (EAC-compatible).log", "eac.log"),
    (".platterpus-securing-pass.txt", "securingpass.txt"),
    # The verified-read chase's single reads (TASKS R7).
    (".platterpus-verified-read.txt", "verifiedread.txt"),
    (".platterpus-addendum.txt", "addendum.txt"),
    (".platterpus.json", "report.json"),
    (".log", ".log"),
    (".cue", ".cue"),
)


SAFE_NAME = re.compile(r"[A-Za-z0-9.]+")


def skip_reason(rel: str) -> str | None:
    """Why a member is left out on purpose, or ``None`` to file it."""
    if rel.endswith(".png"):
        return "a screenshot: not text evidence"
    # 0.7.138's bundles carry the drive's read-speed chart (TASKS R315), which
    # `drive_speed_chart` draws from drive-speed-history.jsonl, filed beside it:
    # filing the drawing too would file the same facts twice.
    if rel.endswith("drive-speed-history.svg"):
        return "a chart drawn from drive-speed-history.jsonl, which is filed"
    if rel == "session/transcript.txt":
        return "the same file as session/run/transcript.txt"
    return None


#: A ``--run-script`` launch's own bundle (``uiscript/runner.py``) lays its
#: members out differently from an acceptance session's: the run folder at
#: ``scriptrun/``, the script's own rip folders at ``scriptrips/`` and the app's
#: log at ``applog/``. Round 42's Full acceptance runs were filed from such a bundle
#: (2026-11-25), so each prefix is read as the session member it stands for.
RUN_SCRIPT_LAYOUT: tuple[tuple[str, str], ...] = (
    ("scriptrun/", "session/run/"),
    ("scriptrips/", "album/"),
)


def _as_session_member(rel: str) -> str:
    """``rel`` from a ``--run-script`` bundle, as the session member it stands for."""
    if rel in ("applog/log.txt", "applog/problems.txt"):
        return f"session/artifacts/0logs/{rel.removeprefix('applog/')}"
    if m := re.fullmatch(r"applog/((?:log|problems)\.txt\.\d)", rel):
        return f"session/zz-applog-rotations/0logs/{m[1]}"
    if rel == "applog/drive-speed-history.jsonl":
        return "session/artifacts/0logs/drive-speed-history.jsonl"
    if rel == "applog/run-section-times.jsonl":
        return "session/artifacts/0logs/run-section-times.jsonl"
    if m := re.fullmatch(r"applog/(drivesetup[a-z0-9]{1,80}\.json)", rel):
        return f"session/artifacts/0logs/{m[1]}"
    for prefix, session in RUN_SCRIPT_LAYOUT:
        if rel.startswith(prefix):
            return session + rel[len(prefix) :]
    return rel


#: `drivetest.sh probe`'s upload (`docs/rig-scripts/drivetest.sh`): its log, its
#: error record, the kernel's drive messages and its records note, first filed
#: by us for round 42's C2 probe (2026-11-25).
DRIVETEST_FIXED: dict[str, str] = {
    "drivetest.log": "drivetest.log",
    "errors.txt": "errors.txt",
    "kernel.txt": "kernel.txt",
    "records/RECORDS.txt": "records.txt",
}


#: The folder of a session's ``artifacts/`` that holds the app log and what is kept
#: beside it. A bundle names each such folder after the one its file came from, so
#: 0.7.143's move of the logs from ``~/.local/share/platterpus`` to ``logs`` (TASKS
#: R442) renamed it, and this tool stopped at the first bundle filed since (2026-12-28).
#: Both are read as ``applog`` below; the settings file's folder is not one of them.
_BESIDE_LOG = re.compile(
    r"^(session/(?:artifacts|zz-applog-rotations)/\d+)(?:platterpus|logs)"
    r"(/(?!config\.toml$))"
)


#: The fork's two-state test's upload (`cyanrip@9e00a688:tools/speed-state-test.py`),
#: first filed 2026-12-26 (TASKS R441): its own log, its table and its hashes.
SPEED_STATES_FIXED: dict[str, str] = {
    "speed-state-test.txt": "testlog.txt",
    "results.tsv": "results.tsv",
    "SHA256SUMS": "sha256sums.txt",
}


def _speed_states_name(rel: str) -> str | None:
    """A rip of the two-state test: which round, which mode, which read.

    The test's "round 1 of 3" files as `set1`, since the filing's own prefix is
    already a handshake round's number.
    """
    m = re.fullmatch(
        r"rips/speed-states-\d{8}t\d{6}z-round(\d+)-([a-z-]{1,30})-(\d+)"
        r"(\.json|\.txt|/[^/]+\.log|/[^/]+\.cue)",
        rel,
    )
    if m is None:
        return None
    kind = {".json": "record.json", ".txt": "console.txt"}.get(m[4], m[4][-4:])
    return f"set{m[1]}{m[2].replace('-', '')}read{m[3]}{kind}"


def _probe_member_name(name: str) -> str | None:
    """A file of the probe's `probe/` folder, in letters, digits and dots.

    A C2 read `t3s251-46892-c2-1.bin.txt` (track 3, second 251, from LBA 46892,
    read 1) files as `t3s251lba46892read1.bin.txt`, so the name still says what
    was read; anything else keeps its own name with the other characters dropped.
    """
    if m := re.fullmatch(r"(t\d+s\d+|control)-(\d+)-c2-(\d+)(\..+)", name):
        return f"{m[1]}lba{m[2]}read{m[3]}{m[4]}"
    cleaned = re.sub(r"[^A-Za-z0-9.]", "", name).lower()
    return cleaned or None


def staged_name(rel: str) -> str | None:
    """The filed name of a bundle member (without prefix), or ``None``."""
    if rel in DRIVETEST_FIXED:
        return DRIVETEST_FIXED[rel]
    if rel in SPEED_STATES_FIXED:
        return SPEED_STATES_FIXED[rel]
    if (speed_states := _speed_states_name(rel)) is not None:
        return speed_states
    if rel.startswith("probe/") and rel.count("/") == 1:
        inner = _probe_member_name(rel.removeprefix("probe/"))
        return f"probe{inner}" if inner else None
    rel = _BESIDE_LOG.sub(r"\1applog\2", _as_session_member(rel), count=1)
    if rel in FIXED:
        return FIXED[rel]
    if re.fullmatch(r"session/artifacts/\d+applog/log\.txt", rel):
        return "platterpusapplog.txt"
    if m := re.fullmatch(r"session/zz-applog-rotations/\d+applog/log\.txt\.(\d)", rel):
        return f"platterpusapplog{m[1]}.txt"
    # The log of problems and crashes alone, beside it from 0.7.144 (TASKS R462).
    if re.fullmatch(r"session/artifacts/\d+applog/problems\.txt", rel):
        return "platterpusproblems.txt"
    if m := re.fullmatch(
        r"session/zz-applog-rotations/\d+applog/problems\.txt\.(\d)", rel
    ):
        return f"platterpusproblems{m[1]}.txt"
    if m := re.fullmatch(r"session/artifacts/\d+platterpus/config\.toml", rel):
        return "config.toml"
    # The drive-speed history beside the app log, in every bundle from R270
    # (2026-12-05); the owner uploaded it by hand until then.
    if re.fullmatch(r"session/artifacts/\d+applog/drive-speed-history\.jsonl", rel):
        return "drivespeedhistory.jsonl"
    # Each section's real time against its estimate, which the Run tests estimate
    # learns from (TASKS R355, 0.7.137; first filed 2026-12-16).
    if re.fullmatch(r"session/artifacts/\d+applog/run-section-times\.jsonl", rel):
        return "runsectiontimes.jsonl"
    # Set up drive's own record of the drive's raw answers, kept beside the app
    # log from 0.7.139 (TASKS R404); its name is already letters and digits only.
    if m := re.fullmatch(
        r"session/artifacts/\d+applog/(drivesetup[a-z0-9]{1,80}\.json)", rel
    ):
        return m[1]
    # The number is the step's script line; 0.7.134's Full acceptance run probes
    # twice, so two files need two names (filed 2026-12-08). Filings before
    # then carry `cacheprobe.txt` and `cacheprobelog.txt`.
    if m := re.fullmatch(r"session/run/cacheprobe(\d*)\.txt", rel):
        return f"cacheprobe{m[1]}.txt" if m[1] else "cacheprobe.txt"
    # cd-paranoia's own `cdparanoia.log` from the same step, kept since 0.7.116
    # (`uiscript/probe_verbs.py`, TASKS R97); unnamed until the 2026-11-03 filing.
    if m := re.fullmatch(r"session/run/cacheprobe(\d*)log\.txt", rel):
        return f"cacheprobe{m[1]}log.txt" if m[1] else "cacheprobelog.txt"
    # `record-kernel-log <label>`'s capture of the kernel's drive messages
    # (R255, 0.7.131); first filed 2026-12-04 (`kernelfullrun.txt`).
    if m := re.fullmatch(r"session/run/kernel([a-z0-9]{1,40})\.txt", rel):
        return f"kernel{m[1]}.txt"
    if m := re.fullmatch(r"session/run/tags(\d{4})\.txt", rel):
        return f"tags{m[1]}.txt"
    # `ctdb-submission-dry-run`'s record of the CTDB submission the rip would
    # send, never sent (TASKS R43, 0.7.138); the number is the step's line.
    if m := re.fullmatch(r"session/run/ctdbsubmission(\d{4})\.json", rel):
        return f"ctdbsubmission{m[1]}.json"
    # `install-ripper`'s record of each build it installed (section P5).
    if m := re.fullmatch(r"session/run/installripper(\d{4})\.txt", rel):
        return f"installripper{m[1]}.txt"
    if m := re.fullmatch(
        r"ripperdiagnostics/cyanrip-diagnostics-(\w{1,40}?)(-securingpass)?\.json", rel
    ):
        return f"jrecord{m[1].lower()}{'securingpass' if m[2] else ''}.json"
    # A verified-read chase read's own record (0.7.122, `chase_record_keep.py`):
    # `-chase-t05`, and `-chase-t05-2` when that name was taken.
    if m := re.fullmatch(
        r"ripperdiagnostics/cyanrip-diagnostics-(\w{1,40}?)-chase-t(\d{2})(?:-(\d+))?"
        r"\.json",
        rel,
    ):
        again = f"n{m[3]}" if m[3] else ""
        return f"jrecord{m[1].lower()}chaset{m[2]}{again}.json"
    parts = rel.split("/")
    if len(parts) == 2 and parts[0] == "album":
        # A rip that never finished leaves its files loose under `album/`, with
        # no album folder (the 2026-10-21 21:45 UTC run, stopped after 21,600 s):
        # the file's own name then says which section it belongs to.
        parts = ["album", parts[1], parts[1]]
    if len(parts) == 3 and parts[0] == "album":
        key = album_key(parts[1])
        for ending, suffix in ALBUM_FILES:
            if key and parts[2].endswith(ending):
                return f"{key}{suffix}"
    return None


def album_key(folder: str) -> str | None:
    if folder.startswith("full acceptance"):
        # The overwrite step's second folder: `_2_` as an older bundle wrote
        # it, ` (2)` as the rips folder itself names it (filed 2026-11-25).
        second = folder.endswith("_2_") or folder.endswith(" (2)")
        return "overwrite" if second else "wholedisc"
    # Round 39's five-rip run (section R): five default whole-disc rips, each its
    # own album folder, `round 39 repeat rip 1` to `5` from 0.7.123. 0.7.122 named
    # them with a word the owner retired on 2026-11-11 (it means writing a disc,
    # and these are reads); the bundle filed at `ac0a5133` carries that name, so
    # it is still read, and still files under the name it was filed with.
    # From 2026-11-14 the folder is `repeat rip N`, with no round number; the
    # 2026-11-14 bundle, filed at `7faf1b9f`, still says `round 39 repeat rip N`.
    if m := re.match(r"(?:round \d+ )?repeat rip (\d+)(?: |$)", folder):
        return f"repeatrip{m[1]}"
    if m := re.match(r"round \d+ burn rip (\d+)(?: |$)", folder):  # 0.7.122's name
        return f"burnrip{m[1]}"
    if m := re.fullmatch(r"Disc (\d{1,3})", folder):
        return f"setdisc{m[1]}"
    for start, key in ALBUMS:
        if folder.startswith(start):
            return key
    # A bare `cyanrip` step's own folder (`-D dsspeedfour1`, `-D thheatfive`):
    # the script names it in lowercase letters and digits, which is already a
    # filed name, so it files under itself (0.7.134's cut-ins, filed 2026-12-08).
    if re.fullmatch(r"[a-z0-9]{1,40}", folder):
        return folder
    return None
