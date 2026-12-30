"""Hear a child program's lines while it still runs (TASKS R507).

``Popen.communicate`` gives nothing until the child ends. One script step has to know
sooner: `press-eject-in-search` asks a person to press the drive's own button, and may
ask only once cyanrip has begun to read, which it says in its output. So
:class:`LiveRead` reads the child's two pipes itself, one thread each, because a child
that fills one pipe while we wait on the other would stop for good.

**It is not another way to run a program.** :meth:`~platterpus.killable.KillableCommand.run`
starts the child, bounds it, kills it and reaps it, and uses this only in place of
``Popen.communicate``, whose contract :meth:`LiveRead.communicate` keeps: called again
after a timeout, it returns all that the killed child had said. A timeout carries what
was read so far, as ``Popen``'s own does: a child killed while something it started holds
its pipe open never ends the read, and its lines were in :attr:`LiveRead._kept` all along.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections.abc import Callable
from typing import IO

log = logging.getLogger(__name__)


class LiveRead:
    """Read a child's two pipes to their ends, handing on each line as it comes.

    ``on_line`` is called on a reading thread. It must be quick and must not raise.
    """

    def __init__(
        self, proc: subprocess.Popen[str], on_line: Callable[[str], None]
    ) -> None:
        self._proc: subprocess.Popen[str] = proc
        self._kept: tuple[list[str], list[str]] = ([], [])
        self._threads: list[threading.Thread] = [
            threading.Thread(
                target=self._drain,
                args=(pipe, kept, on_line),
                name="killable-live-read",
                daemon=True,
            )
            for pipe, kept in zip((proc.stdout, proc.stderr), self._kept, strict=True)
        ]
        for thread in self._threads:
            thread.start()

    @staticmethod
    def _drain(
        pipe: IO[str] | None, kept: list[str], on_line: Callable[[str], None]
    ) -> None:
        try:
            for line in pipe or ():
                kept.append(line)
                on_line(line)
        except (OSError, ValueError) as exc:  # the pipe was closed under the read
            log.warning("a child's output could not be read to its end: %s", exc)
        finally:
            if pipe is not None:
                pipe.close()  # as `communicate` does, once there is no more to read

    def communicate(self, timeout: float) -> tuple[str, str]:
        """Wait for both pipes to end and the child to exit, like ``Popen``'s own."""
        ends = time.monotonic() + timeout
        for thread in self._threads:
            thread.join(max(0.0, ends - time.monotonic()))
            if thread.is_alive():
                raise self._timed_out(timeout)
        try:
            self._proc.wait(max(0.0, ends - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise self._timed_out(timeout) from None
        return "".join(self._kept[0]), "".join(self._kept[1])

    def _timed_out(self, timeout: float) -> subprocess.TimeoutExpired:
        """The timeout to raise, with every line read so far in it."""
        out, err = ("".join(kept) for kept in self._kept)
        return subprocess.TimeoutExpired(self._proc.args, timeout, out, err)
