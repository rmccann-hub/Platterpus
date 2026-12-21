"""Home-folder paths become ``~`` when evidence is exported — counted, never silent.

**Why this exists.** The fork's round 32 lap 9 S10: filing our 2026-10-13 bundle,
they replaced home paths in nine files by hand, because the owner's rule of
2026-10-12 keeps personal details out of anything newly committed. The export is
the right place: once, by the program that wrote the files.

**What is replaced, and how it is known rather than guessed.** A home folder is
recognised by its SHAPE, with the fork's own helper's pattern
(``cyanrip@aa45b975:tools/redact.py:55-58``) plus an escape-aware start (see
``ESCAPE_AWARE_START``): ``/home/<name>``, ``/var/home/<name>`` (the real home on an
rpm-ostree system such as Bazzite, the rig's), ``/Users/<name>`` and
``C:\\Users\\<name>`` all become ``~``, with whatever follows kept. No list of
user names is needed, so none is written anywhere. On top of the shape, this
machine's own home is replaced exactly, which catches a home that is not under
``/home`` (``/root``, a custom ``$HOME``).

**What is NOT replaced, and why each exclusion is a property of the bytes.**

* **A member whose bytes are signed.** A cyanrip log ends in a ``Log FUN512:``
  line, and ``cyanrip --verify-log`` (``-Y``) checks that every byte above it is
  the byte cyanrip wrote; the fork says so in their own helper (*"A cyanrip log
  also stops verifying with -Y once a path inside it changes"*,
  ``cyanrip@aa45b975:tools/redact.py:46-47``). Our EAC-compatible log carries our
  own checksum footer, the SHA-256 of the text above it (``eac_log_export``).
  Replacing a path in either would make a genuine log fail its own check — and a
  log that fails its check is worse evidence than a log that names a folder. So
  such a member is written **byte for byte**, and the manifest names it with the
  number of home paths it still carries and the reason. The receiver can
  redact after verifying, which is exactly what the fork's ingester does
  (``cyanrip@aa45b975:tools/ingest-bundle.py:555-560``: ``-Y`` on the original,
  then replace).
* **A line beginning ``HANDSHAKE-``**: a wire value of the shared handshake
  protocol, which the owner's rule leaves alone unless both sides agree. Copied
  unchanged and counted, the fork's rule word for word
  (``cyanrip@aa45b975:tools/redact.py:40-43``).

**Hostnames and the owner's name** are replaced too since 2026-10-16 (TASKS R16),
by the fork's rules, in :mod:`platterpus.export_identity`: a hostname becomes
``host`` and a name ``the owner``, each counted apart from the home paths, and a
name is checked only against a list kept outside the repository, so a record
without one says *not checked* rather than *none*.

**A drive's serial number** is masked too since 2026-12-21 (TASKS R407, the
owner's word: *"Hide it from now on"*), by :mod:`platterpus.drive_serial`: only
its bytes become ``*``, counted, **in a signed member as well**, whose record
then says the copy no longer passes its own check. Only what is sent or filed.

**It never raises and never decodes lossily**: ``surrogateescape`` round-trips any
bytes, so a member that is not valid UTF-8 still has its ASCII text replaced and
every other byte kept (the fork's helper skips such a member with a zero count,
which reports *none* for a file it did not read). Pure and Qt-free.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from platterpus.drive_serial import declared_serials, mask_serials
from platterpus.export_identity import (
    host_patterns,
    hostnames_in,
    name_patterns,
    replace_identity,
)

log = logging.getLogger(__name__)

#: The start of a name or path: after a non-word character, or straight after a
#: two-character ``\n``/``\r``/``\t`` escape. The 2026-10-20 Full acceptance run's JSON held
#: ``distrobox\n/home/<name>/…``; the escape's ``n`` is a word character, so the
#: plain lookbehind kept the username. Shared with ``export_identity``.
ESCAPE_AWARE_START: Final[str] = r"(?:(?<=\\[nrt])|(?<![\w.~-]))"

#: A home folder by its shape: the fork's ``HOME_PATH``
#: (``cyanrip@aa45b975:tools/redact.py:55-58``) plus the escape-aware start, which
#: goes to them in our next lap, written out so the regex sweep can time it. The
#: name stops at a separator or quote.
HOME_PATH: Final[re.Pattern[str]] = re.compile(
    r"(?:(?<=\\[nrt])|(?<![\w.~-]))(?:/var)?/home/[^/\s\"'<>|:;,)\]]+"
    r"|(?:(?<=\\[nrt])|(?<![\w.~-]))/Users/[^/\s\"'<>|:;,)\]]+"
    r"|\b[A-Za-z]:\\\\?Users\\\\?[^\\\s\"'<>|:;,)\]]+"
)

#: A wire value of the shared handshake protocol; left exactly as it is.
WIRE_LINE: Final[re.Pattern[str]] = re.compile(r"^HANDSHAKE-[A-Z0-9-]+:")

#: cyanrip's log signature line. The same pattern the fork's ingester keys its
#: ``-Y`` check on (``cyanrip@aa45b975:tools/ingest-bundle.py:367``), so a log we
#: keep as written is exactly a log they would verify.
SIGNED_CYANRIP_LOG: Final[re.Pattern[str]] = re.compile(r"^Log FUN512: \S+$", re.M)

#: The replacement, the fork's and the shell's spelling of "the home folder".
PLACEHOLDER: Final[str] = "~"

#: Why a cyanrip log is kept byte for byte. Stated in the manifest beside it.
KEPT_CYANRIP_SIGNED: Final[str] = (
    "kept as written: signed by cyanrip (its `Log FUN512:` line), and "
    "`cyanrip --verify-log` checks only the bytes cyanrip wrote, so replacing a "
    "path would make a genuine log fail its own check"
)

#: Why our EAC-compatible log is kept byte for byte.
KEPT_PLATTERPUS_CHECKSUM: Final[str] = (
    "kept as written: it ends in Platterpus's own log checksum (the SHA-256 of "
    "the text above it), so replacing a path would make it fail that check"
)

#: Added to a signed member's reason when its drive serial was masked anyway.
SERIAL_MASKED_IN_SIGNED: Final[str] = (
    "; except its drive serial number, masked all the same (TASKS R407), so "
    "this copy no longer passes that check"
)


@dataclass(frozen=True)
class Redaction:
    """What :func:`redact_member` did to one member. Never an exception."""

    #: The bytes to write — the input, unchanged, when nothing was replaced.
    data: bytes
    #: Home paths replaced with ``~``.
    replaced: int = 0
    #: Non-empty when the member was deliberately kept as written; says why.
    kept_reason: str = ""
    #: Home paths still present in a member kept as written (zero otherwise).
    left_in_place: int = 0
    #: ``HANDSHAKE-`` lines copied unchanged although they named a home folder.
    wire_lines_kept: int = 0
    #: False only when the member could not be examined at all, so its zero
    #: counts mean "not looked at", never "none found".
    examined: bool = True
    #: Hostnames replaced with ``host``, and the owner's names with ``the owner``
    #: (R16). In a member kept as written, the ones left in place.
    hosts_replaced: int = 0
    names_replaced: int = 0
    #: Drive serial numbers masked with ``*`` (R407), in a signed member too, and
    #: whether that masking means a signed log in it no longer passes its check.
    serials_replaced: int = 0
    serial_broke_signature: bool = False


def this_machines_homes() -> list[str]:
    """This machine's home folder as ``$HOME`` names it AND as it resolves.

    Both, because they differ on exactly the rig this matters for: on an
    rpm-ostree system `/home` is a link to `/var/home`, so a path written through
    one spelling and a home read through the other would not match. Never
    raises: a machine with no determinable home gets the shape-based replacement
    alone, which still covers `/home/<name>` and `/var/home/<name>`.
    """
    try:
        home = Path.home()
    except (RuntimeError, KeyError, OSError):
        log.warning("could not determine the home folder; shape-based only")
        return []
    homes = [str(home)]
    try:
        homes.append(str(home.resolve()))
    except OSError:
        log.warning("could not resolve the home folder %s", home, exc_info=True)
    return homes


def _exact_home_patterns(homes: Sequence[str]) -> list[re.Pattern[str]]:
    """One pattern per home folder this machine is known to have, longest first.

    A home that is ``/`` or relative is skipped: replacing ``/`` would rewrite
    every absolute path in the bundle, which is not a home folder being hidden
    but a bundle being destroyed. The lookahead stops ``/root`` matching inside
    ``/rootfs``.
    """
    usable: set[str] = set()
    for home in homes:
        candidate = (home or "").rstrip("/")
        if not candidate.startswith("/") or len(PurePosixPath(candidate).parts) < 2:
            continue
        usable.add(candidate)
    return [
        re.compile(
            r"(?:(?<=\\[nrt])|(?<![\w.~/-]))"
            + re.escape(home)
            + r"(?=$|[/\s\"'<>|:;,)\]])",
            re.M,
        )
        for home in sorted(usable, key=len, reverse=True)
    ]


@dataclass(frozen=True)
class Redacted:
    """What :func:`redact_all` did to one text."""

    text: str
    homes: int = 0
    hosts: int = 0
    names: int = 0
    wire_kept: int = 0
    serials: int = 0


def _serials_masked(text: str, serials: Sequence[str | bytes]) -> tuple[str, int]:
    """Drive serials masked (``drive_serial``); raises when it could not look,
    so each caller's own failure route says so, never a silent zero."""
    masked = mask_serials(text, serials)
    if not masked.examined:
        raise ValueError("the text could not be examined for drive serial numbers")
    return masked.text, masked.count


def redact_all(
    text: str,
    *,
    homes: Sequence[str] = (),
    hosts: Sequence[str] = (),
    names: Sequence[str] | None = None,
    serials: Sequence[str | bytes] = (),
) -> Redacted:
    """Replace home folders, hostnames, the owner's names and drive serials, counted.

    ``hosts`` adds hostnames to the ones the text names about itself
    (:func:`~platterpus.export_identity.hostnames_in`); ``serials`` adds drive
    serials to the ones its GET CONFIGURATION replies declare (R407).
    """
    masked, count = _serials_masked(text, serials)
    done = _redact(
        masked,
        _exact_home_patterns(homes),
        host_patterns({*hosts, *hostnames_in(text)}),
        name_patterns(names),
    )
    return Redacted(
        done.text, done.homes, done.hosts, done.names, done.wire_kept, count
    )


def redact_text(text: str, *, homes: Sequence[str] = ()) -> tuple[str, int, int]:
    """``(text with home folders replaced, replacements, wire lines kept)``.

    Home folders only, as before R16; :func:`redact_all` does all three.
    """
    done = _redact(text, _exact_home_patterns(homes), [], [])
    return done.text, done.homes, done.wire_kept


def names_a_home(text: str, *, homes: Sequence[str] = ()) -> bool:
    """Whether the export would replace a home folder in ``text``. Pure.

    Asked of :func:`redact_text` itself, so a check that keeps a home folder out
    of something we cannot redact later (a path cyanrip copies into the log it
    signs: ``adapters/stop_track_file_args.py``, TASKS R392) and the export that
    redacts it cannot disagree about what a home folder is.
    """
    return redact_text(str(text), homes=homes)[1] > 0


def _redact(
    text: str,
    exact: Sequence[re.Pattern[str]],
    host_res: Sequence[re.Pattern[str]],
    name_res: Sequence[re.Pattern[str]],
) -> Redacted:
    """Line by line, so a ``HANDSHAKE-`` line can be copied unchanged. ``keepends``
    makes the join reproduce every original line ending, so a member whose only
    change is a path differs from its source only at that path."""
    homes = hosts = names = wire = 0
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        if WIRE_LINE.match(line):
            patterns = (HOME_PATH, *exact, *host_res, *name_res)
            wire += int(any(p.search(line) for p in patterns))
            out.append(line)
            continue
        for pattern in (*exact, HOME_PATH):
            line, n = pattern.subn(PLACEHOLDER, line)
            homes += n
        line, n_hosts, n_names = replace_identity(line, host_res, name_res)
        hosts += n_hosts
        names += n_names
        out.append(line)
    return Redacted("".join(out), homes, hosts, names, wire)


#: The verified-read chase's record (``verified_read_chase.chase_log_section``):
#: per attempt, our header and argv lines, then that attempt's whole cyanrip log.
#: It holds several signed logs, so :func:`signed_reason` would keep it byte for
#: byte, our argv lines and their home folder included: the 2026-10-22 11:45 UTC
#: Full acceptance run exported the rig's home folder that way, five times per record. It
#: is redacted around its embedded logs instead, which stay as written.
CHASE_RECORD: Final[re.Pattern[str]] = re.compile(
    r"\A=== Platterpus verified-read chase: track \d{1,2}, attempt \d{1,2} ===\n"
)
#: One embedded cyanrip log: its banner line through its ``Log FUN512:`` line.
EMBEDDED_LOG: Final[re.Pattern[str]] = re.compile(
    r"^cyanrip \S{1,80} \([^)\n]{1,120}\)\n(?:(?!Log FUN512: )[^\n]*\n){0,20000}"
    r"Log FUN512: \S{1,200}\n",
    re.M,
)


def redact_chase_record(
    text: str,
    *,
    homes: Sequence[str] = (),
    hosts: Sequence[str] = (),
    names: Sequence[str] | None = None,
    serials: Sequence[str | bytes] = (),
) -> tuple[Redacted, list[str]]:
    """``text`` redacted everywhere except inside its embedded cyanrip logs.

    Returns the result and the embedded logs, as written, for the caller to
    verify. One function for the export and the evidence filing tool, so the two
    cannot redact a chase record differently.
    """
    pieces: list[str] = []
    logs: list[str] = []
    totals = [0, 0, 0, 0, 0]
    at = 0
    # A serial declared anywhere in the record is searched for in every piece.
    known = [*serials, *declared_serials(text)]

    def around(chunk: str) -> str:
        done = redact_all(chunk, homes=homes, hosts=hosts, names=names, serials=known)
        counts = (done.homes, done.hosts, done.names, done.wire_kept, done.serials)
        for i, n in enumerate(counts):
            totals[i] += n
        return done.text

    for match in EMBEDDED_LOG.finditer(text):
        pieces.append(around(text[at : match.start()]))
        logs.append(match.group(0))
        pieces.append(match.group(0))
        at = match.end()
    pieces.append(around(text[at:]))
    return Redacted("".join(pieces), *totals), logs


def signed_reason(text: str) -> str:
    """Why ``text`` must be kept byte for byte, or ``""`` when it need not be.

    Judged by CONTENT, never by file name: a cyanrip log is recognised by its
    signature line, and our EAC-compatible log by the checksum footer the module
    that writes it verifies — asked of that module, so the two cannot disagree
    about what the footer looks like.
    """
    if SIGNED_CYANRIP_LOG.search(text):
        return KEPT_CYANRIP_SIGNED
    from platterpus.eac_log_export import verify_eac_style_log_checksum

    if verify_eac_style_log_checksum(text) is not None:
        return KEPT_PLATTERPUS_CHECKSUM
    return ""


def redact_member(
    data: bytes,
    *,
    homes: Sequence[str] = (),
    hosts: Sequence[str] = (),
    names: Sequence[str] | None = None,
    serials: Sequence[str | bytes] = (),
) -> Redaction:
    """Replace home folders, hostnames, names and drive serials in one member.

    Never raises. ``surrogateescape`` both ways, so bytes that are not UTF-8 come
    back exactly as they went in and only the ASCII text around them changes.
    """
    try:
        text = data.decode("utf-8", errors="surrogateescape")
        if CHASE_RECORD.match(text):
            # The serial is masked in its embedded logs too (R407).
            masked, count = _serials_masked(text, serials)
            done, logs = redact_chase_record(
                masked, homes=homes, hosts=hosts, names=names, serials=serials
            )
            return Redaction(
                data=done.text.encode("utf-8", errors="surrogateescape"),
                replaced=done.homes,
                wire_lines_kept=done.wire_kept,
                hosts_replaced=done.hosts,
                names_replaced=done.names,
                serials_replaced=count + done.serials,
                serial_broke_signature=logs != EMBEDDED_LOG.findall(text),
            )
        done = redact_all(text, homes=homes, hosts=hosts, names=names, serials=serials)
        reason = signed_reason(text)
        if reason:
            # Byte for byte but for a drive serial, which is hidden all the same.
            masked, count = _serials_masked(text, serials)
            return Redaction(
                data=masked.encode("utf-8", errors="surrogateescape")
                if count
                else data,
                kept_reason=reason + (SERIAL_MASKED_IN_SIGNED if count else ""),
                left_in_place=done.homes,
                hosts_replaced=done.hosts,
                names_replaced=done.names,
                serials_replaced=count,
                serial_broke_signature=count > 0,
            )
        if not (done.homes or done.hosts or done.names or done.serials):
            return Redaction(data=data, wire_lines_kept=done.wire_kept)
        return Redaction(
            data=done.text.encode("utf-8", errors="surrogateescape"),
            replaced=done.homes,
            wire_lines_kept=done.wire_kept,
            hosts_replaced=done.hosts,
            names_replaced=done.names,
            serials_replaced=done.serials,
        )
    except Exception:  # noqa: BLE001 — an export must still write the member
        # Unreachable by construction (surrogateescape round-trips every byte),
        # and here because "never raises" is a claim with a branch for being
        # false. The member is written unchanged and the log says it was not
        # examined, so a zero count cannot read as "no paths found".
        log.warning("could not examine a bundle member for home paths", exc_info=True)
        return Redaction(
            data=data,
            kept_reason="kept as written: it could not be examined for home paths",
            examined=False,
        )
