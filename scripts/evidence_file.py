#!/usr/bin/env python3
"""File an acceptance run's bundle as evidence: stage, verify, redact, count (R16).

**Why this exists.** HR-2 point 9 says each side replaces home folders, the
hostname and the owner's real name "through its filing tool, counting each
replacement", and verifies self-verifying logs first, recording the result and
both hashes. Filing the 2026-10-14 and 2026-10-16 runs did that with scripts
written in the session scratchpad, a search for the hostname, and counts typed
into a README. This is the committed tool. It never pushes.

    python3 scripts/evidence_file.py stage <unpacked bundle> <out dir> --prefix round35full
    python3 scripts/evidence_file.py commit <out dir> --clone <clone> \\
        --folder docs/handshake/artifactsround35 --parent <evidence tip> --date <ISO>

``stage`` copies every member it has a name for into ``<out dir>`` as
``<prefix><name>``: HR-2's ASCII-only names, a member it cannot name refused
rather than guessed. Then, per member:

* a **signed log** (cyanrip's ``Log FUN512:``, our EAC-compatible log's SHA-256
  footer) is verified **before** anything, and kept byte for byte when it names
  nobody: replacing a path in it would make a genuine log fail its own check.
  Its result and hash are recorded. **A signed log that names a home folder, a
  hostname or the owner is redacted all the same, after the check** (TASKS
  R392): the evidence branch is public, and HR-2 point 9 puts privacy first. Its
  row then says the check passed on the bytes as written (their sha256 is the
  row's "before"), what was replaced, and that this copy no longer passes the
  check. 0.7.138's ``--stop-track-file`` put the first home folder into a
  signed log, through cyanrip's ``Invoked as:`` line;
* any other text member has home folders, hostnames and the owner's names
  replaced (``export_redaction.redact_all``), each counted, with the hash before
  and after.

**A drive's serial number** (TASKS R407, the owner's word of 2026-12-21: *"Hide
it from now on"*) is masked with ``*`` in every member, signed or not, and
counted in the row's ``serials`` column: each serial any member's GET
CONFIGURATION reply declares (``drive_serial``), wherever it appears.

``FILING.tsv`` in ``<out dir>`` is the record: one row per member. ``commit``
builds the evidence commit in an existing clone with git's plumbing (identity
``evidence <evidence@invalid>``, the given date in all six variables), prints
its ID, and writes ``manifest-rows.tsv`` for ``docs/evidence-manifest.tsv``.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from evidence_names import SAFE_NAME, skip_reason, staged_name
from laplang.commit_map import load as load_commit_map

from platterpus import fun512
from platterpus.drive_serial import declared_serials
from platterpus.eac_log_export import verify_eac_style_log_checksum
from platterpus.export_identity import (
    local_names,
    names_status,
    this_machines_hostnames,
)
from platterpus.export_redaction import (
    CHASE_RECORD,
    KEPT_CYANRIP_SIGNED,
    KEPT_PLATTERPUS_CHECKSUM,
    redact_all,
    redact_chase_record,
    signed_reason,
    this_machines_homes,
)


@dataclass(frozen=True)
class Filed:
    """One staged member and what was done to it."""

    name: str
    source: str
    sha256_before: str
    sha256_after: str
    verification: str
    homes: int = 0
    hosts: int = 0
    names: int = 0
    serials: int = 0


def verification(data: bytes) -> str:
    """A signed log's verdict, or ``""`` for a member that is not one.

    Whether a member IS a signed log is the export's own question, asked of it
    (``export_redaction.signed_reason``, by content: a ``Log FUN512:`` LINE, not
    the mark quoted inside a report's JSON), so filing and export cannot disagree.
    """
    text = data.decode("utf-8", "surrogateescape")
    reason = signed_reason(text)
    if reason == KEPT_CYANRIP_SIGNED:
        return f"cyanrip FUN512 {fun512.verify(data)}"
    if reason == KEPT_PLATTERPUS_CHECKSUM:
        footer = verify_eac_style_log_checksum(text)
        return f"platterpus SHA-256 footer {'valid' if footer else 'mismatch'}"
    return ""


def stage(
    raw: Path,
    out: Path,
    prefix: str,
    *,
    homes: Sequence[str],
    hosts: Sequence[str],
    names: Sequence[str] | None,
) -> tuple[list[Filed], list[tuple[str, str]]]:
    """Copy, verify and redact every member. Refuses an unnamed member."""
    out.mkdir(parents=True, exist_ok=False)
    filed: list[Filed] = []
    skipped: list[tuple[str, str]] = []
    paths = sorted(p for p in raw.rglob("*") if p.is_file())
    # Every serial any member declares, so a member naming one is masked too.
    serials = sorted(
        {s for p in paths for s in declared_serials(p.read_text("utf-8", "replace"))}
    )
    for path in paths:
        rel = path.relative_to(raw).as_posix()
        reason = skip_reason(rel)
        if reason:
            skipped.append((rel, reason))
            continue
        name = staged_name(rel)
        if name is None:
            raise SystemExit(
                f"no filed name for {rel!r}: add it, or skip it on purpose"
            )
        dest = out / f"{prefix}{name}"
        if not SAFE_NAME.fullmatch(dest.name) or dest.exists():
            raise SystemExit(f"{rel!r} maps to {dest.name!r}, unsafe or already taken")
        data = path.read_bytes()
        filed.append(
            file_member(
                data, dest, rel, homes=homes, hosts=hosts, names=names, serials=serials
            )
        )
    return filed, skipped


def _file_chase_wrapper(
    data: bytes,
    text: str,
    dest: Path,
    rel: str,
    *,
    homes: Sequence[str],
    hosts: Sequence[str],
    names: Sequence[str] | None,
    serials: Sequence[bytes] = (),
) -> Filed:
    """Verify each embedded log, keep it as written, and redact what is around it.

    The chase's record (TASKS R7) holds several signed cyanrip logs with our argv
    lines between them, so it verifies as no single log. The redaction is the
    export's own (``export_redaction.redact_chase_record``), so filing and export
    cannot disagree; the verification of each embedded log is this tool's.
    """
    before = hashlib.sha256(data).hexdigest()
    done, logs = redact_chase_record(
        text, homes=homes, hosts=hosts, names=names, serials=serials
    )
    verdicts = [fun512.verify(log.encode("utf-8", "surrogateescape")) for log in logs]
    valid = sum(1 for v in verdicts if v == "valid")
    verdict = (
        f"verified-read wrapper: {len(verdicts)} embedded cyanrip log(s), "
        f"{valid} FUN512 valid"
    )
    if valid != len(verdicts) or not verdicts:
        verdict += f", mismatch in {len(verdicts) - valid}"
    # The embedded logs were verified as written; any person they still name is
    # replaced now (R392), and the row says so.
    inner = redact_all(
        done.text, homes=homes, hosts=hosts, names=names, serials=serials
    )
    new = inner.text.encode("utf-8", "surrogateescape")
    dest.write_bytes(new)
    counts = (inner.homes, inner.hosts, inner.names, inner.serials)
    verdict += _redacted_after_check(*counts, "theirs")
    return Filed(
        dest.name,
        rel,
        before,
        hashlib.sha256(new).hexdigest(),
        verdict,
        done.homes + inner.homes,
        done.hosts + inner.hosts,
        done.names + inner.names,
        done.serials + inner.serials,
    )


def _redacted_after_check(
    homes: int, hosts: int, names: int, serials: int, whose: str
) -> str:
    """The words a row adds when a signed log was redacted after its check.

    ``""`` when nothing was replaced, so a log that names nobody keeps the plain
    verdict. ``whose`` is "its" for one log and "theirs" for a chase record's
    embedded logs. Pure; never raises.
    """
    if not (homes or hosts or names or serials):
        return ""
    return (
        f"; then {homes} home, {hosts} host, {names} name and {serials} drive "
        f"serial replaced after the check (R392, R407: the branch is public), so "
        f"this copy no longer passes {whose}; as written it is the row's sha256 "
        "before"
    )


def file_member(
    data: bytes,
    dest: Path,
    rel: str,
    *,
    homes: Sequence[str],
    hosts: Sequence[str],
    names: Sequence[str] | None,
    serials: Sequence[bytes] = (),
) -> Filed:
    """Verify first; keep a signed log that names nobody as written; else redact."""
    text = data.decode("utf-8", "surrogateescape")
    if CHASE_RECORD.match(text):
        return _file_chase_wrapper(
            data,
            text,
            dest,
            rel,
            homes=homes,
            hosts=hosts,
            names=names,
            serials=serials,
        )
    before = hashlib.sha256(data).hexdigest()
    verdict = verification(data)
    done = redact_all(text, homes=homes, hosts=hosts, names=names, serials=serials)
    counts = (done.homes, done.hosts, done.names, done.serials)
    if verdict and not any(counts):
        dest.write_bytes(data)
        return Filed(dest.name, rel, before, before, verdict)
    if verdict:
        # Verified as written above; privacy wins over the signature (R392).
        new = done.text.encode("utf-8", "surrogateescape")
        dest.write_bytes(new)
        return Filed(
            dest.name,
            rel,
            before,
            hashlib.sha256(new).hexdigest(),
            verdict + _redacted_after_check(*counts, "it"),
            *counts,
        )
    new = done.text.encode("utf-8", "surrogateescape")
    dest.write_bytes(new)
    return Filed(
        dest.name, rel, before, hashlib.sha256(new).hexdigest(), "unsigned", *counts
    )


def write_record(
    out: Path,
    filed: Sequence[Filed],
    skipped: Sequence[tuple[str, str]],
    names_checked: bool,
) -> str:
    """``FILING.tsv`` beside the staged files, and a one-line summary."""
    with (out.parent / f"{out.name}-FILING.tsv").open(
        "w", newline="", encoding="utf-8"
    ) as fh:
        rows = csv.writer(fh, delimiter="\t", lineterminator="\n")
        rows.writerow(
            [
                "file",
                "source",
                "sha256 before",
                "sha256 after",
                "verification",
                "homes",
                "hosts",
                "names",
                "serials",
            ]
        )
        for f in filed:
            rows.writerow(
                [
                    f.name,
                    f.source,
                    f.sha256_before,
                    f.sha256_after,
                    f.verification,
                    f.homes,
                    f.hosts,
                    f.names,
                    f.serials,
                ]
            )
        for rel, why in skipped:
            rows.writerow(["", rel, "", "", f"skipped: {why}", "", "", "", ""])
    names = sum(f.names for f in filed)
    return (
        f"filed {len(filed)}, skipped {len(skipped)}; replaced "
        f"{sum(f.homes for f in filed)} home path(s), {sum(f.hosts for f in filed)} "
        f"hostname(s), {sum(f.serials for f in filed)} drive serial(s), "
        f"{names_status(None if not names_checked else [], names)}"
    )


def commit(clone: Path, out: Path, folder: str, parent: str, date: str) -> str:
    """Build the evidence commit with plumbing in a temporary index; never pushes.

    Refuses a parent that a history rewrite replaced. On the owner's word of
    2026-12-19 (TASKS R394) the evidence branch was rewritten once, every commit
    getting a new ID (``docs/handshake/commit-map-2026-12-19.txt``), and the new
    branch waits under ``evidence-purged`` until the owner swaps it in. A filing
    onto an old ID in that window would grow the branch that is about to be
    replaced, and the manifest rows it writes would name a commit the swap drops.
    """
    replaced_by = load_commit_map(Path(__file__).resolve().parents[1])[0].current(
        parent
    )
    if replaced_by is not None:
        raise SystemExit(
            f"--parent {parent[:12]} was replaced by {replaced_by[:12]} in a history "
            "rewrite (docs/handshake/commit-map-*.txt). File onto the rewritten "
            "`evidence` branch's tip, once the owner has swapped it in."
        )
    env = dict(os.environ, GIT_INDEX_FILE=str(clone / ".git" / "evidence-file-index"))
    for role in ("AUTHOR", "COMMITTER"):
        env[f"GIT_{role}_NAME"] = "evidence"
        env[f"GIT_{role}_EMAIL"] = "evidence@invalid"
        env[f"GIT_{role}_DATE"] = date

    def git(*args: str, data: bytes | None = None) -> str:
        done = subprocess.run(
            ["git", "-C", str(clone), *args],
            env=env,
            input=data,
            capture_output=True,
            check=True,
        )
        return done.stdout.decode().strip()

    git("read-tree", parent)
    for path in sorted(out.iterdir()):
        blob = git("hash-object", "-w", "--stdin", data=path.read_bytes())
        git(
            "update-index",
            "--add",
            "--cacheinfo",
            f"100644,{blob},{folder}/{path.name}",
        )
    tree = git("write-tree")
    message = f"Evidence: {folder}, {len(list(out.iterdir()))} files\n".encode()
    sha = git("commit-tree", tree, "-p", parent, "-F", "-", data=message)
    rows = [
        # Six fields (HR-2.2 a, from 2026-12-08): last_default_commit and
        # correcting_commit are both empty for a file filed, never moved.
        f"{folder}/{p.name}\t{p.stat().st_size}\t{hashlib.sha256(p.read_bytes()).hexdigest()}\t{sha}\t\t"
        for p in sorted(out.iterdir())
    ]
    (out.parent / f"{out.name}-manifest-rows.tsv").write_text(
        "\n".join(rows) + "\n", encoding="utf-8"
    )
    return sha


def filing_hosts(
    this_machine: Sequence[str], extra: Sequence[str], skip: Sequence[str]
) -> list[str]:
    """The hostnames a filing replaces: this machine's and ``extra``, less ``skip``.

    **Why ``skip`` exists (2026-11-17).** The bundle is exported on the owner's
    rig, which replaces its own hostname then; the filing tool adds the FILING
    machine's name in case the two are one machine. In the cloud session that
    files our evidence, the machine is called ``vm``, which is also the prefix
    the app writes on every drive-profile key (``drive_profiles.py``, the
    ``vm:`` vendor-and-model fingerprint), so ``vm:PIONEER …`` was rewritten to
    ``host:PIONEER …`` in a filed app log. A name the operator names here is
    left alone, and the filing says so on its last line.
    """
    skipped = {h.lower() for h in skip}
    return [h for h in (*this_machine, *extra) if h.lower() not in skipped]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    sub = parser.add_subparsers(dest="mode", required=True)
    s = sub.add_parser("stage")
    s.add_argument("raw", type=Path)
    s.add_argument("out", type=Path)
    s.add_argument("--prefix", required=True)
    s.add_argument(
        "--host", action="append", default=[], help="a hostname to replace too"
    )
    s.add_argument(
        "--names", type=Path, help="the owner's names, kept outside the repository"
    )
    s.add_argument(
        "--skip-host",
        action="append",
        default=[],
        help=(
            "a hostname NOT to replace: the filing machine's own name when it is "
            "also a word the app writes, such as `vm`, the drive-profile prefix"
        ),
    )
    c = sub.add_parser("commit")
    c.add_argument("out", type=Path)
    c.add_argument("--clone", type=Path, required=True)
    c.add_argument("--folder", required=True)
    c.add_argument("--parent", required=True)
    c.add_argument("--date", required=True)
    args = parser.parse_args(argv)
    if args.mode == "stage":
        if not SAFE_NAME.fullmatch(args.prefix):
            parser.error("--prefix must be ASCII letters and digits")
        names = local_names(args.names)
        filed, skipped = stage(
            args.raw,
            args.out,
            args.prefix,
            homes=this_machines_homes(),
            hosts=filing_hosts(this_machines_hostnames(), args.host, args.skip_host),
            names=names,
        )
        print(write_record(args.out, filed, skipped, names is not None))
        for host in args.skip_host:
            print(f"not replaced, on purpose: {host!r} (--skip-host)")
        bad = [
            f
            for f in filed
            if "mismatch" in f.verification or "trailing" in f.verification
        ]
        for f in bad:
            print(f"SIGNATURE FAILS: {f.name}: {f.verification}", file=sys.stderr)
        return 1 if bad else 0
    print(commit(args.clone, args.out, args.folder.rstrip("/"), args.parent, args.date))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
