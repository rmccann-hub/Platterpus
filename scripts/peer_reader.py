"""The fork's own checkers, run on a lap of ours before it is sent (TASKS R463).

Our language checker and the fork's were written apart, from one spec. A lap ours
passes and theirs refuses is read by them as malformed, and each such lap so far was
found out only after it was sent, by the other side. So the reader that will judge the
lap is asked first, and so is their check for personal details, which knows a hostname
and a drive's serial number where ours knew a home folder alone. Both are taken from
the fork's branch as fetched, with the laps they hold, which a lap's references are
looked up in.

They are Python of the owner's own project, unpacked to a folder made for the run and
started with `-I`, so nothing beside them is imported by accident. **Fails closed**: a
checker that cannot be taken, does not finish, or gives no answer, has not passed the
lap. The owner's real name is looked for only where a list of it is kept outside both
repositories, so its absence is not claimed here.
"""

from __future__ import annotations

import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path
from typing import Final

from lap_lists import git
from lap_sections import checker_named

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]

#: Where the fork keeps them, and the branch they are read from.
READER: Final[str] = "tools/lap-statements.py"
DETAILS: Final[str] = "tools/redact.py"
_TAKEN: Final[tuple[str, str]] = ("tools", "docs/handshake")
_REF: Final[str] = "origin/platterpus-fork"
#: As many of its refusals as are worth reading at once; the count says the rest.
_SHOWN: Final[int] = 5
#: Each reads our longest lap in under a second; this ends only a hang.
_TIMEOUT_S: Final[int] = 60

#: Asks their `redact.py` what it would hide, by line and kind and never the thing.
_ASK_DETAILS: Final[str] = """
import pathlib, sys
sys.path.insert(0, sys.argv[1])
import redact
text = pathlib.Path(sys.argv[2]).read_text(encoding="utf-8")
found = redact.findings(text, redact.local_names()) + redact.serial_findings(text)
for line, kind in found:
    print(f"line {line}: {kind}")
print(f"{len(found)} personal detail(s)")
raise SystemExit(1 if found else 0)
"""


def reader_problems(lap: Path, peer: Path) -> list[str]:
    """What the fork's checkers refuse in ``lap``, or why they could not be asked."""
    with tempfile.TemporaryDirectory(prefix="platterpus-reader-") as folder:
        packed = Path(folder) / "tools.tar"
        try:
            taken = subprocess.run(
                ["git", "-C", str(peer), "archive", "-o", str(packed), _REF, *_TAKEN],
                capture_output=True,
                timeout=_TIMEOUT_S,
                check=False,
            )
            if taken.returncode != 0:
                return [_not_asked(lap, READER, f"it could not be read from {peer}")]
            with tarfile.open(packed) as archive:
                archive.extractall(folder, filter="data")
        except (OSError, subprocess.TimeoutExpired, tarfile.TarError) as problem:
            return [_not_asked(lap, READER, str(problem))]
        reader = [str(Path(folder) / READER), str(lap)]
        reader += ["--peer", str(_REPO_ROOT), "--ours", str(peer)]
        details = ["-c", _ASK_DETAILS, str(Path(folder) / "tools"), str(lap)]
        said = _asked(lap, READER, reader) + _asked(lap, DETAILS, details)
        return said + _which(lap, peer)


def _which(lap: Path, peer: Path) -> list[str]:
    """The checkers run just now are the ones at the commit the lap's D7 names, so it
    need not be the branch's newest; one whose tools differ is another checker."""
    named = checker_named(lap.read_text(encoding="utf-8", errors="replace"))
    ran = git(peer, "rev-parse", f"{_REF}:tools")
    if named and ran and git(peer, "rev-parse", f"{named}:tools") == ran:
        return []
    tip = (git(peer, "rev-parse", _REF) or "none found").strip()
    return [
        f"{lap.name}: its D7 names {f'cyanrip@{named}' if named else 'no commit'}, and "
        f"the checkers that read it are those of cyanrip@{tip} (TASKS R463)"
    ]


def _asked(lap: Path, checker: str, arguments: list[str]) -> list[str]:
    """Run one checker: silence is no answer, whatever it ended with."""
    try:
        done = subprocess.run(
            [sys.executable, "-I", *arguments],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as problem:
        return [_not_asked(lap, checker, str(problem))]
    said = [line for line in (done.stdout + done.stderr).splitlines() if line]
    if not said:
        why = f"it ended with {done.returncode} and said nothing"
        return [_not_asked(lap, checker, why)]
    if done.returncode == 0:
        return []
    refused = [line for line in said if line.startswith("REFUSED")][:_SHOWN]
    told = [*refused, said[-1]] if refused else said[-_SHOWN:]
    return [
        f"{lap.name}: the fork's own checker refuses it ({checker}, exit "
        f"{done.returncode}): {' / '.join(told)} (TASKS R463)"
    ]


def _not_asked(lap: Path, checker: str, why: str) -> str:
    return (
        f"{lap.name}: the fork's own checker was not asked ({checker}): {why} "
        "(TASKS R463)"
    )
