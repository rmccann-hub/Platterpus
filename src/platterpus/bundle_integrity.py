"""What an evidence bundle's manifest says about each member's BYTES.

`evidence_bundle` decides what goes into a bundle and writes it. This module
renders the part of its ``MANIFEST.txt`` that lets a receiver check the bytes
they extracted against the bytes we wrote: one SHA-256 per member, in
``sha256sum``'s own format (the cyanrip fork's round 32 lap 9 S8), and the record
of what the export changed in them: every home-folder path replaced with ``~``,
and every member kept byte for byte although it names one (their S10), and every
drive serial number masked with ``*`` (TASKS R407). And the
one-line summary a person reads when the bundle is written (:func:`bundle_summary`),
so the signed members that keep a home folder are counted there too (TASKS R405).

**Why it is its own module.** `evidence_bundle` is far past the ~300-line
cohesion heuristic and is held there by a ratchet
(``tests/test_critical_rules_are_enforced.py::test_no_oversize_module_grows``).
These blocks are a self-contained concern — given the finished list of included
members, say what can be checked about them — and need nothing of the bundle's
walking, filtering or budget, so they live here and `evidence_bundle` calls them.

Pure and Qt-free: it renders text from values it is handed.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    # Type-only: `evidence_bundle` imports this module, so a runtime import back
    # would be a cycle. Only the attributes are read here.
    from platterpus.evidence_bundle import BundleEntry

#: The heading of the manifest's hash section. A constant because a test and a
#: receiver both look for it, and a heading reworded in one place only is a
#: section that quietly stops being found.
SHA256_HEADING: Final[str] = "SHA-256 OF EVERY INCLUDED MEMBER"


def sha256sum_line(digest: str, name: str) -> str:
    r"""One line in exactly the format ``sha256sum`` writes and ``sha256sum -c`` reads.

    ``<64 hex>`` + TWO spaces + the name. GNU coreutils has one escape rule and we
    follow it rather than invent a second: a name containing a backslash or a
    newline is written with each one escaped (``\\`` and ``\n``) and the whole
    line prefixed with a single backslash, which is how ``sha256sum -c`` knows to
    unescape it. Without that, a member name with a newline in it would split
    into two lines and the second would read as a hash row of its own.
    """
    if "\\" in name or "\n" in name:
        escaped = name.replace("\\", "\\\\").replace("\n", "\\n")
        return f"\\{digest}  {escaped}"
    return f"{digest}  {name}"


def sha256_section(included: Sequence[BundleEntry]) -> list[str]:
    r"""The manifest's hash block: one ``sha256sum`` line per included member.

    **Why this exists** (the cyanrip fork's round 32 lap 9 S8, their data
    register's X7). The manifest gave every member's SIZE and no hash, so a
    receiver could check a filing only against the archive as it reached them —
    a member changed by an exporter, or in transit before the archive was hashed,
    was invisible. A hash computed by the SENDER, from the bytes it wrote, is the
    second witness.

    **Which bytes.** The bytes written into the archive: after the per-file cap
    (a bounded file is hashed WITH its inline elision marker, because that is
    what a receiver extracts) and after any export-time rewriting. So these
    check the members *as extracted*, never the files on the rig.

    **The format is ``sha256sum``'s own, at column 0**, so a receiver needs no
    parser of ours: extract the archive, then
    ``grep -E '^\\?[0-9a-f]{64}  ' MANIFEST.txt | sha256sum -c``. The block is
    NEW and comes after every block that existed before it; nothing above it
    changed shape, so a reader of the older manifest reads this one unchanged.

    ``MANIFEST.txt`` is not in the list and cannot be: a file cannot carry its own
    hash. The archive's hash, which the reader quotes, covers it.
    """
    lines = [
        "",
        f"{SHA256_HEADING} ({len(included)}), of the bytes written into this archive",
        "-" * 40,
        "  Each line is in sha256sum's format, so after extracting the archive:",
        "    grep -E '^\\\\?[0-9a-f]{64}  ' MANIFEST.txt | sha256sum -c",
        "  Computed from the bytes written, so a file kept head+tail is hashed",
        "  with its elision marker. MANIFEST.txt cannot hash itself; the",
        "  archive's own hash covers it.",
    ]
    hashed = [entry for entry in included if entry.sha256]
    lines += [sha256sum_line(entry.sha256, entry.name) for entry in hashed]
    unhashed = len(included) - len(hashed)
    if not included:
        lines.append("  (no member was included, so there is nothing to hash)")
    elif unhashed:
        # Every path that includes a member hashes it, so this is unreachable
        # today. It is here because "every member is hashed" is a completeness
        # claim, and a claim with no branch for being false cannot be caught
        # being false.
        lines.append(
            f"  {unhashed} included member(s) carry NO hash — this list is "
            "incomplete, and that is itself a finding"
        )
    return lines


#: The heading of the manifest's home-folder block. A constant for the same
#: reason as :data:`SHA256_HEADING`.
HOME_FOLDERS_HEADING: Final[str] = "HOME FOLDERS REPLACED WITH ~"


def home_folders_section(
    included: Sequence[BundleEntry],
    *,
    manifest_replacements: int,
    names_checked: bool = False,
) -> list[str]:
    """The manifest's record of every home path replaced, and every one kept.

    **Why it exists** (the cyanrip fork's round 32 lap 9 S10, their data
    register's X9): their filing of the 2026-10-13 bundle replaced home paths in
    nine files by hand. The export now does it (`export_redaction`), and a change
    made to evidence is never a silent one: each member that changed is named
    with its count and its hash BEFORE the change, so the rig's copy (or the
    report's own ``artifacts.<x>.sha256``) can still be matched, and each member
    NOT changed although it names a home folder is named with the reason. Zero is
    printed as zero, so "nothing replaced" is a statement, not a missing block.
    """
    changed = [
        e
        for e in included
        if e.home_paths_replaced or e.hostnames_replaced or e.names_replaced
    ]
    kept = [e for e in included if e.kept_as_written]
    wire = sum(e.wire_lines_kept for e in included)
    total = sum(e.home_paths_replaced for e in changed)
    hosts = sum(e.hostnames_replaced for e in changed)
    names = sum(e.names_replaced for e in changed)
    lines = [
        "",
        HOME_FOLDERS_HEADING,
        "-" * 40,
        "  Home-folder paths (/home/<name>, /var/home/<name>, /Users/<name>,",
        "  C:\\Users\\<name>, and this machine's own home) in every text member",
        "  were replaced with ~ as it was written, so the hashes above are of the",
        "  replaced bytes. Hostnames (this machine's, and any a uname line or a",
        "  host: field names) became `host`; the owner's names, from a list kept",
        "  outside the repository, became `the owner` (TASKS R16).",
        f"  replaced: {total} home path(s), {hosts} hostname(s), "
        + (f"{names} name(s)" if names_checked else "names not checked (no list)")
        + f" in {len(changed)} member(s), and {manifest_replacements} in this"
        " manifest's own text",
    ]
    lines += [
        f"  {e.name:<52} {e.home_paths_replaced} replaced, "
        f"{e.hostnames_replaced} hostname(s), {e.names_replaced} name(s); sha256 before "
        f"replacement {e.sha256_before_replacement}"
        for e in changed
    ]
    lines.append(
        f"  kept as written: {len(kept)} member(s), "
        f"{sum(e.home_paths_left for e in kept)} home path(s) left in them"
    )
    lines += [
        f"  {e.name:<52} {e.home_paths_left} left; {e.kept_as_written}" for e in kept
    ]
    if wire:
        lines.append(
            f"  {wire} HANDSHAKE- line(s) named a home folder and were left as they "
            "are (wire values of the shared protocol)"
        )
    return lines


#: The heading of the manifest's drive-serial block (TASKS R407).
DRIVE_SERIALS_HEADING: Final[str] = "DRIVE SERIAL NUMBERS MASKED WITH *"


def drive_serials_section(included: Sequence[BundleEntry]) -> list[str]:
    """The manifest's record of every drive serial number masked, by member.

    **Why** (TASKS R407, the owner's word of 2026-12-21: *"Hide it from now
    on"*): a drive's GET CONFIGURATION reply holds its serial (feature 0108h),
    and every rip's record and report carries the reply raw. Only the serial's
    bytes are changed (``drive_serial``), so every other byte of the drive's
    answers reaches the receiver as the drive gave it. Each member changed is
    named with its count and its hash before the change, and a signed log the
    mask broke is said to be one. Zero is printed as zero.
    """
    changed = [e for e in included if e.drive_serials_masked]
    lines = [
        "",
        DRIVE_SERIALS_HEADING,
        "-" * 40,
        "  A drive's serial number (GET CONFIGURATION feature 0108h, and the same",
        "  value wherever else a member carries it, as hex or as text) became * of",
        "  the same length as each member was written; every other byte of the",
        "  drive's answers is as the drive gave it. The files on the machine that",
        "  wrote this bundle keep the serial; only this copy hides it.",
        f"  drive serial: {sum(e.drive_serials_masked for e in changed)} masked "
        f"in {len(changed)} member(s)",
    ]
    lines += [
        f"  {e.name:<52} {e.drive_serials_masked} masked; sha256 before "
        f"replacement {e.sha256_before_replacement}"
        + (
            "; a signed log in it no longer passes its own check"
            if e.serial_broke_signature
            else ""
        )
        for e in changed
    ]
    return lines


def kept_signed_with_home(included: Sequence[BundleEntry]) -> int:
    """How many included members still name a home folder because they are signed.

    The export keeps a signed member byte for byte (``export_redaction``: cyanrip's
    signed log, our checksummed EAC-compatible log), so the home paths in it stay,
    and ``redact_member`` counted them as the member was written
    (``BundleEntry.home_paths_left``). This is that count, by member.
    """
    return sum(
        1
        for e in included
        if getattr(e, "kept_as_written", "") and getattr(e, "home_paths_left", 0)
    )


def bundle_summary(result: object) -> str:
    """The bundle's counts for the line a person reads when it is written.

    ``"12 file(s) included, 0 excluded; no audio"``, and, when a signed log kept a
    home folder (TASKS R405, the audit of 2026-12-21), how many, before the person
    sends the file: the line said only "no audio" while every bundle of a rip
    carried the person's home folder, and so their user name, in its signed logs.
    Read off a :class:`~platterpus.evidence_bundle.BundleResult` by attribute, so a
    partial result reads as zero rather than raising. Never raises.
    """
    included = list(getattr(result, "included", None) or [])
    excluded = len(getattr(result, "skipped", None) or [])
    text = f"{len(included)} file(s) included, {excluded} excluded; no audio"
    signed = kept_signed_with_home(included)
    if signed:
        text += (
            f"; {signed} signed log(s) in it still show your home folder, and so "
            "your user name, because changing a signed log makes its own check "
            "fail (MANIFEST.txt names them)"
        )
    return text
