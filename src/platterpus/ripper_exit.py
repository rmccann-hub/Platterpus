"""What the ripper's exit status says about WHO ended the rip.

**Why this exists.** The 2026-09-24 acceptance run lost its first whole-disc rip
95 seconds in. The facts were all captured: the ripper printed ``Trying to quit``,
exited **137**, and 130 ms later the next call through the Distrobox wrapper
failed with podman's own ``unable to start container … /etc/passwd: no such file
or directory`` — the container had been stopped underneath the rip. Nobody had
pressed Cancel and Platterpus had sent no signal. The status line the user read
was *"Rip failed — no diagnosis was captured"*.

That sentence was false, and it is the shape `CLAUDE.md` names under
*diagnostic completeness*: **capture without surfacing is the same bug from the
user's side.** Every fact needed to say what happened was on the worker, and
none of it reached a sentence, because the only thing that fed the status line
was a matched line of the ripper's *output* — and a process that is killed does
not get to print why.

**What an exit status can tell us, and where each reading comes from:**

* **The ripper's own codes are 0-5 on builds up to ``.24``.** The fork's provider
  contract derives its exit inventory from source and resolves exactly ``0``-``5``
  with no unresolved paths (``docs/handshake/inbound/artifacts/round-26-lap-01-
  provider-contract-g37f946b.md`` §P4). From ``.25`` (their round 35 lap 9 S10,
  ``cyanrip@292858d``) three classes join them: ``64`` for an argument or flag it
  refuses, ``74`` for the disc or drive, and ``128 + N`` when a signal N stopped a
  run after its footer said so; ``--verify-log``'s ``0``-``5`` do not move. So on
  ``.24`` and earlier a number above 5 did not come from cyanrip deciding to stop,
  and from ``.25`` a ``64`` or ``74`` did.
* **128 + N is a death by signal N**, in the shell convention the Distrobox
  wrapper's transport (``podman exec``) reports a killed child with; ``137`` is
  SIGKILL, ``143`` SIGTERM. A **negative** status is the same fact reported by
  ``Popen`` for the process it spawned itself (``-9`` for SIGKILL).
* **125 is podman's code for an error of its own** — the container tool failed
  before or around the command, rather than the command failing. That is the code
  the post-rip probe above returned.

**A signal comes from software.** A scratched disc, a failing drive or a bad read
offset make the ripper *report* an error and exit 1 (``74`` from ``.25`` for the
disc or drive); none of them sends a signal.
So when the ripper dies by a signal Platterpus did not send, the one thing this
module can say with certainty is that the disc and the drive are not the cause —
and that the rip is safe to run again. Which piece of software sent it is NOT
knowable from the exit status, so the sentence names the likely candidates and
never asserts one.

Pure; never raises. The worker decides whether *we* sent a signal (it is the only
place that knows) and passes the answer in.
"""

from __future__ import annotations

import signal
from typing import Final

from platterpus.ripper_line_wordings import QUIT_NOTICE_OLD

#: The shell's convention for "killed by signal N": exit status 128 + N.
_SIGNAL_EXIT_BASE: Final[int] = 128

#: Linux numbers its signals 1..64 (the real-time range tops out at 64). A status
#: past 128 + 64 is not a signal death under any convention, so it is not read as
#: one.
_HIGHEST_SIGNAL: Final[int] = 64

#: podman's exit status for "the error is podman's own" (podman-exec(1), *Exit
#: Status*: 125 is an error with podman itself, 126 a command that cannot be
#: invoked, 127 a command that cannot be found). Only 125 is named here: it is the one measured on the rig,
#: and it is the one that means the container itself was the problem.
CONTAINER_TOOL_ERROR: Final[int] = 125

#: The line cyanrip's signal handler writes when it is asked to stop. Named so the
#: worker and this module mean the same text; its origin and the single-`write(2)`
#: shape are measured in ``docs/testing.md`` §5.ay. ``.35``'s wording; ``.37``
#: words it ``Stopping after this read; ...`` (the fork's round 44 lap 3 S30), and
#: a reader asks ``ripper_line_wordings.is_quit_notice``, both forms, never this
#: one alone.
QUIT_NOTICE: Final[str] = QUIT_NOTICE_OLD


def signal_of(exit_code: int | None) -> int | None:
    """The signal that ended the process, or ``None`` if it exited by itself.

    ``None`` in is ``None`` out: an unreaped child has no exit status at all, and
    that is a different fact from "it was not signalled".
    """
    if exit_code is None:
        return None
    if exit_code < 0:
        number = -exit_code
    elif exit_code > _SIGNAL_EXIT_BASE:
        number = exit_code - _SIGNAL_EXIT_BASE
    else:
        return None
    return number if 1 <= number <= _HIGHEST_SIGNAL else None


def signal_label(number: int) -> str:
    """``"SIGKILL"`` for 9, and a plain ``"signal 70"`` for a number we cannot name."""
    try:
        return signal.Signals(number).name
    except ValueError:
        return f"signal {number}"


def describe_unrequested_exit(
    exit_code: int | None,
    *,
    we_stopped_it: bool,
    said_quit_notice: bool = False,
    quit_notice: str = QUIT_NOTICE,
) -> str:
    """One sentence a user can act on, or ``""`` when the exit needs no special words.

    ``we_stopped_it`` is True when this rip was cancelled or Platterpus itself sent
    the stop signal — then a signal death is the expected ending, and saying it came
    "from outside" would be false. ``said_quit_notice`` is whether the ripper's own
    output carried :data:`QUIT_NOTICE`, which is evidence it was ASKED to stop
    before it was killed; it is reported as that, not as a cause. ``quit_notice``
    is the notice as the ripper printed it, either form, quoted in the sentence.

    Returns ``""`` for a clean exit, for the ripper's own failure codes (its output
    carries the diagnosis for those, and other code surfaces it), and for anything
    this module cannot read with confidence.
    """
    if exit_code is None or exit_code == 0 or we_stopped_it:
        return ""
    number = signal_of(exit_code)
    if number is not None:
        asked = (
            f" It had printed '{quit_notice}' first, so it was asked to stop "
            f"before it was killed."
            if said_quit_notice
            else ""
        )
        return (
            f"The rip was stopped from outside Platterpus: the ripper ended on "
            f"{signal_label(number)} (exit {exit_code}), and Platterpus had not "
            f"asked it to stop.{asked} A signal comes from software, so the disc "
            f"and the drive are not the cause. Something on this computer ended "
            f"it — most often the Distrobox container the ripper runs in being "
            f"stopped or restarted (a system update, another app, or a manual "
            f"'distrobox stop'), or the system running out of memory. Start the "
            f"rip again."
        )
    if exit_code == CONTAINER_TOOL_ERROR:
        return (
            f"The rip could not run: the container tool (podman) reported an "
            f"error of its own (exit {exit_code}), so the ripper inside the "
            f"Distrobox container never got to work. The disc and the drive are "
            f"not the cause. Its own message is in the rip log view; if it says "
            f"the container could not be started, start the rip again — if it "
            f"keeps happening, Tools → Check dependencies checks the container."
        )
    return ""


#: cyanrip's exit for a refusal to start (an argument refused, a flag it lacks,
#: ``Offset is unset!``) on builds from ``.25``: ``CRIP_EXIT_USAGE``, EX_USAGE
#: (``cyanrip@3861b266:src/cyanrip_main.h:221``; ``.25``'s provider contract P4).
REFUSED_EXIT_WITH_CLASSES: Final[int] = 64

#: The same refusal on every earlier build, and on stock cyanrip: plain failure.
REFUSED_EXIT_BEFORE_CLASSES: Final[int] = 1

#: The first fork release whose exits carry the classes (``.25``, release 36;
#: ``cyanrip@292858d``).
FIRST_RELEASE_WITH_EXIT_CLASSES: Final[int] = 36


def refusal_exit_code(build_tag: str) -> int | None:
    """The exit status ``build_tag``'s build uses when it refuses to start.

    **Why this exists** (the 2026-10-20 Full acceptance run, section P2). The acceptance
    script expected ``1`` for ``Offset is unset!``, and ``.25`` exited ``64``, the
    class our round 35 lap 8 S9 asked for. The ripper was right and the script
    was stale. A refusal's code depends on the build, so the one place that knows
    which build does what answers it: ``64`` for a fork release from ``.25``,
    ``1`` for an earlier fork release or stock cyanrip, and ``None`` when the build
    is not one we can place (an unknown tag, a fork commit outside the release
    list): not determined, never a guess in either direction. Never raises.

    **One build is placed without a release number: the build under review
    while the fork has not published it** (``.38`` at ``6366c07`` from
    2026-12-09, the fork's round 45 lap 9 S8). It has no release sequence, so
    without this every refusal on the build the round's Full acceptance run
    tests would read "not determined". Its own filed contract answers instead:
    P4 of ``round-45-lap-09-provider-contract-g43349d5.md`` gives ``64``
    (``CRIP_EXIT_USAGE``, 59 sites) and the classes "from round 35". Read off
    the declaration, so the arm closes by itself when the build is published
    and its release row places it. (Idle from 2026-12-19: `.39`, the build under
    review, is published at release 56, TASKS R389, and so is `.40`, at 58, from
    2026-12-23, R423.)
    """
    from platterpus.deps import fork_source
    from platterpus.deps.fork_source import release_seq_for_commit
    from platterpus.ripper_identity import identify_ripper

    tag = (build_tag or "").strip()
    if not tag:
        return None
    identity = identify_ripper("", tag)
    if identity.kind == "stock":
        return REFUSED_EXIT_BEFORE_CLASSES
    if identity.kind != "fork":
        return None
    commit = tag.casefold().removesuffix("-dirty").rsplit("-g", 1)[-1]
    seq = release_seq_for_commit(commit)
    if (
        seq is None
        and not fork_source.PIN_UNDER_REVIEW_IS_PUBLISHED
        and fork_source.same_commit(commit, fork_source.PIN_UNDER_REVIEW)
    ):
        return REFUSED_EXIT_WITH_CLASSES
    if seq is None:
        return None
    if seq >= FIRST_RELEASE_WITH_EXIT_CLASSES:
        return REFUSED_EXIT_WITH_CLASSES
    return REFUSED_EXIT_BEFORE_CLASSES
