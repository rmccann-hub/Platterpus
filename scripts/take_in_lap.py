"""Take in one of the fork's laps: read it at their branch, check it, file it.

**Why.** Each lap of theirs was taken in by the same steps, from memory: fetch their
branch, see that the lap is sent, copy it byte for byte, check it, count its round,
compare the shared texts, and work out what it asks and what it left out. The fork had
one command for its half since round 32 (`cyanrip@f1866865:tools/take-in-lap.py`), and
the owner asked on 2026-12-27 for both sides *"to align on lap/round testing"*
(TASKS R463; `docs/cyanrip-handshake.md` §7.7p). This is ours. It runs the tools there
already are and holds no second copy of their rules.

**Fails closed.** Their branch that cannot be fetched, a lap that is not there, and a
filed copy with other bytes each end it. **A held lap is not opened**: its own line
saying so is the one thing read of it, and nothing of it is printed or written (§7.5c).

    python3 scripts/take_in_lap.py 48 5 --peer <clone of the fork>          # read, check
    python3 scripts/take_in_lap.py 48 5 --peer <clone of the fork> --file   # and file it
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Final

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lap_form import form_problems, the_format
from lap_lists import PEER_BRANCH, git, left_out_by_them

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_REF: Final[str] = f"origin/{PEER_BRANCH}"
_TIMEOUT_S: Final[int] = 120

#: Each text both sides hold, by its path here and there: the same bytes, always.
SHARED: Final[tuple[tuple[str, str], ...]] = (
    ("docs/handshake-protocol.md", "docs/handshake/PROTOCOL.md"),
    ("docs/seam-rules.md", "docs/seam-rules.md"),
    ("docs/seam-commands.md", "docs/seam-commands.md"),
    ("docs/OWNERSHIP.md", "docs/OWNERSHIP.md"),
)

_READY: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-READY-TO-READ:[ \t]*(?P<value>[^\r\n]*)", re.M
)
_ASK: Final[re.Pattern[str]] = re.compile(r"^S(\d+) ASK\b", re.M)

#: What filing a lap also moves, which only a reader can write.
BY_HAND: Final[tuple[str, ...]] = (
    "the round's row in docs/handshake/README.md, and STATUS-LAPS, -ROUND and "
    "-RUN-NEXT in docs/handshake/outbound/platterpusstatus.md",
    "the hash their HANDSHAKE-INBOUND-HELD gives for our last lap, in "
    "tests/test_sent_laps_are_immutable.py",
    "each ASK above: answered in our next lap, by its reference",
    "each finding about us: a row of TASKS.md before anything else is done with it",
)


def _bytes_at(repo: Path, ref: str, path: str) -> bytes | None:
    """A file's own bytes at a commit; text would lose what a hash is taken over."""
    try:
        asked = subprocess.run(
            ["git", "-C", str(repo), "show", f"{ref}:{path}"],
            capture_output=True,
            timeout=_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return asked.stdout if asked.returncode == 0 else None


def is_sent(lap: bytes) -> bool:
    """One line saying it may be read, beginning `yes`. Two lines, or none, is no."""
    said = _READY.findall(lap.decode("utf-8", "replace"))
    return len(said) == 1 and re.match(r"yes\b", said[0]) is not None


def different_texts(peer: Path) -> list[str]:
    """The shared texts that are not the same bytes on both sides."""
    different = []
    for ours, theirs in SHARED:
        here = _REPO_ROOT / ours
        there = _bytes_at(peer, _REF, theirs)
        if there is None or not here.is_file() or here.read_bytes() != there:
            different.append(ours)
    return different


def _checked(what: str, *command: str) -> bool:
    """Run one of our own tools, and show its answer's last lines."""
    print(f"\n$ python3 {' '.join(command)}")
    try:
        done = subprocess.run(
            [sys.executable, *command],
            cwd=_REPO_ROOT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as problem:
        print(f"  FAILED {what}: {problem}")
        return False
    for line in (done.stdout + done.stderr).strip().splitlines()[-6:]:
        print(f"  {line[:200]}")
    print(f"  {'ok' if done.returncode == 0 else 'FAILED'} {what}: {done.returncode}")
    return done.returncode == 0


def take_in(round_: int, lap: int, peer: Path, *, file_it: bool) -> int:
    """0 when the lap is sent, checks and is filed or can be; 1 when a check failed;
    2 when nothing of it was read."""
    name = f"round-{round_:02d}-lap-{lap:02d}.md"
    if git(peer, "fetch", "-q", "origin", PEER_BRANCH) is None:
        print(f"{name}: the fork's branch could not be fetched in {peer}")
        return 2
    path = f"docs/handshake/{name}"
    data = _bytes_at(peer, _REF, path)
    if data is None:
        print(f"{name}: not on their {PEER_BRANCH} yet")
        return 2
    if not is_sent(data):
        print(f"{name}: written and held, so it is not opened (§7.5c)")
        return 2
    commit = (git(peer, "log", "-1", "--format=%h %cI", _REF, "--", path) or "").strip()
    print(f"{name}: cyanrip {commit}, {len(data):,} bytes")
    print(f"  sha256 {hashlib.sha256(data).hexdigest()}")
    filed = _REPO_ROOT / "docs" / "handshake" / "inbound" / name
    if filed.is_file() and filed.read_bytes() != data:
        print(f"{name}: filed here with other bytes, and a sent lap never changes")
        return 1
    if file_it and not filed.is_file():
        filed.write_bytes(data)
        print(f"  filed: {filed.relative_to(_REPO_ROOT)}")
    with tempfile.TemporaryDirectory(prefix="platterpus-lap-") as folder:
        read = filed
        if not filed.is_file():
            read = Path(folder) / "inbound" / name
            read.parent.mkdir()
            read.write_bytes(data)
        good = [
            _checked("the protocol", "scripts/handshake.py", "--check", str(read)),
            _checked(
                "the lap language",
                *("scripts/lap_language.py", "check", str(read)),
                *("--peer", str(peer)),
            ),
        ]
    if filed.is_file():
        good.append(
            _checked("the round so far", "scripts/round_digest.py", str(round_))
        )
    different = different_texts(peer)
    print(
        f"\nShared texts not the same on both sides: {', '.join(different) or 'none'}"
    )
    text = data.decode("utf-8", "replace")
    out_of_form = form_problems(text, the_format(), name)
    print("Out of the shared form, for our next lap to say:" if out_of_form else "")
    print("\n".join(f"  {problem}" for problem in out_of_form) or "In the shared form")
    asks = [f"S{number}" for number in _ASK.findall(text)]
    print(f"It asks, so our next lap answers: {', '.join(asks) or 'nothing'}")
    behind = left_out_by_them((round_, lap + 1)) if filed.is_file() else None
    if behind is not None and behind[0] == name:
        print(f"Open on our list and not in it: {', '.join(behind[1]) or 'none'}")
    print("\nBy hand, in the same change:")
    for step in BY_HAND:
        print(f"  - {step}")
    return 0 if all(good) and not different else 1


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("round", type=int)
    parser.add_argument("lap", type=int)
    parser.add_argument("--peer", type=Path, required=True, help="a clone of the fork")
    parser.add_argument(
        "--file", action="store_true", help="write it to docs/handshake/inbound/"
    )
    args = parser.parse_args(argv)
    return take_in(args.round, args.lap, args.peer.resolve(), file_it=args.file)


if __name__ == "__main__":
    sys.exit(main())
