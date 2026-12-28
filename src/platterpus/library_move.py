"""Move a finished rip's album folder into the user's library folder.

The "auto-move completed rips to a library folder" feature (Settings →
*Move finished rips to*, empty = off): after a successful rip **and after every
post-rip check has settled** (tagging, cover art, transcode, CTDB/FLAC/derived
verification, checksums, the report's debounced re-write — the caller owns that
gate, see ``main_window_rip``), the whole album folder is relocated from the
working output directory into the library.

Pure and Qt-free by design (same shape as ``rip_compare``/``checksums``): a
single entry point that **never raises** — it returns a :class:`MoveResult`
either way, because it runs on a best-effort post-rip daemon thread where an
exception would just vanish. The move itself is ``safe_move.move``: a rename on
one disk; between two, a copy that is checked and named in one step before the
original is deleted, so a full disk leaves nothing of the album in the library
(TASKS R517).

Safety rules, all tested:

* never overwrite — a name collision in the library lands in a fresh
  ``<name> (2)`` / ``(3)`` … sibling instead (same "keep both" convention as
  the known-disc overwrite dialog);
* refuse to move a folder into itself/its own subtree (a library configured
  *inside* the album folder), and refuse a source that is the library itself;
* a folder already sitting in the library is a clean no-op success.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from platterpus import diagnostics, safe_move

log = logging.getLogger(__name__)

# How many "<name> (N)" siblings to try before giving up. Two rips of one album
# in a day is plausible; ninety-nine means something is looping — stop and say so.
_MAX_SUFFIX: int = 99


@dataclass(frozen=True)
class MoveResult:
    """Outcome of a library move. ``destination`` is the album's final folder
    (set on success — including the already-in-the-library no-op); ``message``
    is a short human line for the rip log view either way. ``left`` says, after a
    move that worked, why something of the original is still where it was; "" when
    it is gone."""

    ok: bool
    destination: Path | None
    message: str
    left: str = ""


def free_destination(library_dir: Path, folder_name: str) -> Path | None:
    """The first non-existing ``library_dir/<folder_name>``-style path.

    Tries the plain name, then ``<name> (2)`` … ``<name> (99)``. Returns None
    when every candidate exists (pathological — the caller reports it rather
    than overwriting anything). Pure: no filesystem writes, only existence
    probes.
    """
    plain = library_dir / folder_name
    if not plain.exists():
        return plain
    for n in range(2, _MAX_SUFFIX + 1):
        candidate = library_dir / f"{folder_name} ({n})"
        if not candidate.exists():
            return candidate
    return None


def move_album_folder(
    rip_dir: Path, library_dir: Path, *, stop: Callable[[], bool] = lambda: False
) -> MoveResult:
    """Move ``rip_dir`` (one album's folder) into ``library_dir``. Never raises.

    ``stop`` is asked while a library on another disk is copied to; a True ends the
    move with the album whole where it was.

    Every guard degrades to a ``MoveResult(ok=False, …)`` with a specific
    message — the rip itself already succeeded, so a failed move must never
    look like a failed rip, just tell the user the folder stayed put.
    """
    try:
        source = Path(rip_dir).resolve()
        library = Path(library_dir).resolve()

        if not source.is_dir():
            return MoveResult(False, None, f"rip folder not found: {rip_dir}")
        if source == library:
            # The "album folder" IS the library root — moving it into itself is
            # meaningless and a sign the caller mis-derived the folder. Refuse.
            return MoveResult(False, None, "rip folder and library folder are the same")
        if library.is_relative_to(source):
            return MoveResult(
                False,
                None,
                "library folder is inside the rip folder — refusing to move "
                "a folder into itself",
            )
        if source.parent == library:
            # Already home (e.g. output dir == library dir): clean no-op.
            return MoveResult(True, source, "rip is already in the library")

        library.mkdir(parents=True, exist_ok=True)
        destination = free_destination(library, source.name)
        if destination is None:
            return MoveResult(
                False,
                None,
                f"no free name for “{source.name}” in the library "
                f"(tried up to “{source.name} ({_MAX_SUFFIX})”)",
            )
        left = safe_move.move(source, destination, stop=stop)
        log.info("moved rip %s → %s", source, destination)
        if left:
            diagnostics.warning(
                "library.original_left",
                f"the rip is in your library, and part of the original is still in "
                f"{rip_dir}: {left}. The copy in the library is whole.",
                where="library_move.move_to_library",
            )
        return MoveResult(True, destination, f"moved to {destination}", left)
    except safe_move.MoveStopped as exc:
        log.info("library move of %s stopped", rip_dir)
        return MoveResult(False, None, str(exc))
    except OSError as exc:
        why = safe_move.plain_reason(exc)
        log.warning("library move of %s failed: %s", rip_dir, why, exc_info=exc)
        # The user's audio is still where the rip put it, so this is a warning, not
        # an error — but they asked for it to be moved and it was not, and that fact
        # had no home in the report.
        diagnostics.warning(
            "library.move_failed",
            f"the finished rip could not be moved into the library: {why}. Your "
            f"audio is still in {rip_dir}.",
            detail=f"{type(exc).__name__}: {exc.__cause__ or exc}",
            where="library_move.move_to_library",
        )
        return MoveResult(False, None, why)
    except Exception:  # noqa: BLE001 — daemon-thread boundary: a surprise here
        # must degrade to a reported failure, never a vanished thread.
        log.exception("library move of %s failed unexpectedly", rip_dir)
        diagnostics.error(
            "library.move_failed",
            f"an unexpected error stopped the library move; your audio is still in "
            f"{rip_dir}",
            where="library_move.move_to_library",
        )
        return MoveResult(False, None, "move failed unexpectedly (see log)")
