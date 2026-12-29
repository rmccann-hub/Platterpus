"""Find the file a script's ``cyanrip`` step tells the ripper to read (TASKS R338).

**The fault this ends.** A round 8 script named an EAC log as
``…Every Breath You Take-The Classics.log``; the file on disk had a space after
the hyphen. ``cyanrip --verify-log`` then exits non-zero because the file cannot
be OPENED, and the step after it, ``expect-exit 1``, passes: on the one test
whose whole purpose was to tell that apart from *"the log was refused"*. It was
caught because a person was asked to list the folder first.

``find_script.py`` already loosens the script's OWN name for this reason. This
module does the same, by the same rule (``find_script.normalise``), for a file a
step hands to the ripper:

* the path as typed, when it is there: nothing changes and nothing is said;
* otherwise, folder by folder, the one entry whose name is the same once case,
  spaces and ASCII punctuation are ignored. It is used, and the step's record
  says what was typed and what was found;
* no such entry, or more than one: the ripper is NOT run. A step that ran
  nothing leaves no exit code, so an ``expect-exit`` after it cannot pass.

**Only files that must be there when the ripper starts** (:data:`READ_OPTIONS`). A
path it writes (``-D``, ``--diagnostics``) need not exist yet. ``--stop-track-file``
is read, but may appear while it reads the disc. ``-d`` can name an image file, but
names the drive, and a script may name one that is not there to see it refused.

It reads folders, so the caller runs it off the window's thread (the rips folder
can be on a network share). It never raises: a folder that cannot be listed has
no entries, and the answer says the file was not found.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.uiscript.find_script import normalise

#: The ripper's options whose value names a file it must open: the log check and
#: cover art, from the option list of the fork's ``PROVIDER-CONTRACT.json``.
READ_OPTIONS: Final[frozenset[str]] = frozenset({"-Y", "--verify-log", "-C", "--cover"})
#: Of those, the ones that may carry ``<title or track>=`` before the path, or a
#: web address instead of one.
_COVER_OPTIONS: Final[frozenset[str]] = frozenset({"-C", "--cover"})

#: How many of the names that fit are listed when more than one does.
_NAMES_SHOWN: Final[int] = 5


@dataclass(frozen=True)
class ReadPaths:
    """What to run, and what to say about it."""

    #: The arguments, each file's path replaced by the one found.
    args: tuple[str, ...]
    #: One sentence for each path that was not where it was typed; "" for none.
    note: str = ""
    #: Why the ripper must not be run, or "" when it may.
    problem: str = ""


def find_file(typed: str, start: Path) -> tuple[Path | None, str]:
    """The file ``typed`` means, or ``None`` and why there is none. Never raises.

    ``start`` is the folder a relative path counts from (the ripper's own).
    """
    try:
        whole = start / Path(typed)
        if whole.is_file():
            return whole, ""
        current = Path(whole.anchor)
        for part in whole.parts[1:] if whole.anchor else whole.parts:
            exact = current / part
            if exact.exists():
                current = exact
                continue
            matches = _same_name(current, part)
            if len(matches) == 1:
                current = matches[0]
                continue
            if matches:
                names = ", ".join(repr(m.name) for m in matches[:_NAMES_SHOWN])
                return None, (
                    f"{part!r} could be any of {len(matches)} names in {current}: "
                    f"{names}"
                )
            return None, f"nothing named {part!r} is in {current}"
        if current.is_file():
            return current, ""
        return None, f"{current} is not a file"
    except (OSError, ValueError, RuntimeError) as exc:
        # ValueError: a NUL byte in the path. RuntimeError: a symlink loop.
        return None, f"could not be looked for: {exc}"


def _same_name(folder: Path, name: str) -> list[Path]:
    """The entries of ``folder`` that are ``name`` by ``find_script.normalise``."""
    key = normalise(name)
    if not key:
        return []
    try:
        return sorted(p for p in folder.iterdir() if normalise(p.name) == key)
    except OSError:
        return []


def _path_in(option: str, value: str) -> tuple[str, str]:
    """``value`` as ``(what comes before the path, the path)``; "" for no path."""
    if option not in _COVER_OPTIONS:
        return "", value
    if "://" in value:
        return value, ""  # a web address: the ripper fetches it, nothing to find
    title, equals, rest = value.partition("=")
    if equals and "/" not in title:
        return title + equals, rest
    return "", value


def resolve_read_paths(args: Sequence[str], start: Path) -> ReadPaths:
    """``args`` with every file the ripper is to read found on disk. Never raises."""
    out = list(args)
    notes: list[str] = []
    index = 0
    while index < len(out):
        option, equals, joined = out[index].partition("=")
        if option not in READ_OPTIONS:
            index += 1
            continue
        at = index if equals else index + 1
        index = at + 1
        if at >= len(out):
            break  # the option with no value: the ripper says so itself
        before, typed = _path_in(option, joined if equals else out[at])
        if not typed:
            continue
        found, why = find_file(typed, start)
        if found is None:
            return ReadPaths(
                tuple(args),
                problem=(
                    f"the file {option} names was not found, so the ripper was not "
                    f"run: {typed!r}: {why}"
                ),
            )
        if found == start / Path(typed):
            continue  # there as typed: hand it over exactly as written
        out[at] = (f"{option}=" if equals else "") + before + str(found)
        notes.append(
            f"{option} was given {typed!r}, which is not there; the one file with "
            f"the same name once spaces, punctuation and case are ignored is "
            f"{str(found)!r}, so that was used"
        )
    return ReadPaths(tuple(out), "; ".join(notes))
