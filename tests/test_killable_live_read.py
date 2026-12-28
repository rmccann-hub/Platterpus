"""TASKS R507: hearing a child's lines as they come changes nothing else.

``run(on_line=…)`` reads the child's two pipes itself instead of through
``Popen.communicate``. Every promise the plain run makes has to hold on this road
too: the whole output of both pipes, the exit code, what a killed child had said
(`test_killable_timeout_capture.py`), and a cancel that ends it at once.
"""

from __future__ import annotations

import subprocess
import sys
import threading
import time
from collections.abc import Callable

import pytest

from platterpus.killable import CancelledRun, KillableCommand, KillableJob


def _python(code: str) -> list[str]:
    return [sys.executable, "-u", "-c", code]


_BOTH_PIPES = (
    "import sys\n"
    "for n in range(20000):\n"
    "    print('out', n)\n"
    "    print('err', n, file=sys.stderr)\n"
    "print('no newline at the end', end='')\n"
    "sys.exit(7)\n"
)


def test_the_result_is_the_plain_runs_own_however_much_is_said() -> None:
    """Both pipes well past what one holds, so a reader that waited on one while the
    child filled the other would hang here."""
    heard: list[str] = []
    live = KillableCommand("live").run(
        _python(_BOTH_PIPES), timeout=60, on_line=heard.append
    )
    plain = KillableCommand("plain").run(_python(_BOTH_PIPES), timeout=60)
    assert (live.returncode, live.stdout, live.stderr) == (
        plain.returncode,
        plain.stdout,
        plain.stderr,
    )
    assert live.returncode == 7 and len(live.stdout) > 65_536
    assert sorted(heard) == sorted(
        [*live.stdout.splitlines(True), *live.stderr.splitlines(True)]
    )


def test_a_line_is_heard_while_the_child_still_runs() -> None:
    """The point of it: the line is known before the child has ended."""
    heard = threading.Event()
    done: list[subprocess.CompletedProcess[str]] = []
    command = KillableCommand("live")

    def work() -> None:
        done.append(
            command.run(
                _python("import time\nprint('Loading data')\ntime.sleep(60)"),
                timeout=60,
                on_line=lambda line: heard.set() if "Loading" in line else None,
            )
        )

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    assert heard.wait(20), "the line was only heard once the child had ended"
    assert thread.is_alive() and not done
    began = time.monotonic()
    command.cancel()
    thread.join(20)
    assert not thread.is_alive() and time.monotonic() - began < 15
    assert done[0].returncode < 0 and "Loading data" in done[0].stdout


def test_what_a_killed_child_had_said_is_kept() -> None:
    code = (
        "import sys, time\n"
        "print('reading sector 12345')\n"
        "print('it hangs here', file=sys.stderr)\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        KillableCommand("live").run(_python(code), timeout=2, on_line=lambda _l: None)
    assert "reading sector 12345" in (caught.value.stdout or "")
    assert "it hangs here" in (caught.value.stderr or "")
    assert caught.value.timeout == 2


@pytest.mark.parametrize("make", [KillableCommand, KillableJob])
def test_a_binary_that_is_not_there_is_said_the_same(
    make: Callable[[str], KillableCommand],
) -> None:
    with pytest.raises(FileNotFoundError):
        make("live").run(["/no/such/tool"], timeout=5, on_line=lambda _l: None)


def test_a_cancelled_job_starts_nothing_here_either() -> None:
    job = KillableJob("live")
    job.cancel()
    heard: list[str] = []
    result = job.run(_python("print('no')"), timeout=20, on_line=heard.append)
    assert isinstance(result, CancelledRun) and heard == []
