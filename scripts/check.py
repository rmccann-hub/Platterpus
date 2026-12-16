#!/usr/bin/env python3
"""Run the gates CI runs, and report each one's TRUE exit status.

**Why this exists.** The gates themselves are fine. What kept going wrong was
*reading their result*. Typing

    python3 -m pytest ... | tail -15 ; echo "EXIT=$?"

reports **tail's** status, so a run with real failures prints `0`. That mistake
has been made four times across two sessions in this repository, and the standing
countermeasure was a sentence in `CLAUDE.md` — the one file every session is
guaranteed to read. It was read, and the mistake happened twice more. So the
countermeasure is wrong in kind: a rule that must be remembered at the moment of
typing cannot compete with a habit. Removing the *need* to pipe is the fix.

This script therefore:

* runs each gate with a **fixed argv and no shell**, so no pipeline exists whose
  last stage could shadow the status;
* keeps each gate's **complete** output in a file and prints a bounded excerpt —
  head *and* tail, because a tool's fatal message is the last thing it prints and
  a head-only cap drops exactly the line that explains the failure;
* prints a final table of gate → real exit code, so the verdict is legible
  without arithmetic;
* refuses to report success if the pytest run did not reach session-finish. A
  truncated run exits 0 with no summary — that exact thing marked a CI job green
  at 76% once — so the `.pytest-session-complete` sentinel is checked, and its
  **absence is a failure, not a missing nicety**;
* says, before the suite runs, when this clone cannot answer the suite's
  questions about `origin/main`: when it is shallow, or when its `origin/main` is
  behind the remote's. It warns and changes no verdict (see `clone_warnings`).

It is not a replacement for CI, which remains the authority. It is the local
command whose answer can be trusted without a second thought.

Usage:

    python3 scripts/check.py                 # every gate
    python3 scripts/check.py --only lint     # one or more: lint format types tests
    python3 scripts/check.py --no-coverage   # faster suite run, no floor applied
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import os
import shutil
import signal
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
SENTINEL: Final[Path] = REPO_ROOT / ".pytest-session-complete"

#: Branch-coverage floor. Mirrors `.github/workflows/ci.yml`; the workflow remains
#: the authority. Stated here so a local run applies the same bar rather than a
#: politer one — a local gate that is easier than CI's is a gate that teaches the
#: wrong thing.
COVERAGE_FLOOR: Final[int] = 93

#: Per-gate wall-clock bound. The suite measured 266 s clean and 320 s under
#: coverage instrumentation, so 30 minutes is far above any healthy run while
#: still bounding a wedged child. Every CI job here carries a timeout for the same
#: reason: an unbounded hang is indistinguishable from slowness.
_GATE_TIMEOUT_S: Final[float] = 1800.0

#: Excerpt budget per end when output is elided. Head *and* tail, always.
_EXCERPT_CHARS: Final[int] = 1500

#: How long to wait for the remote when comparing `origin/main` with it. A
#: preflight that can hang is worse than none, so this is short and bounded, and
#: a timeout is reported as "could not compare", never as "fresh".
_REMOTE_TIMEOUT_S: Final[float] = 20.0

#: The sentence a test prints before any advice to exempt a lap, when a check
#: that reads `origin/main` fails. The handshake tests take it from here, so the
#: script and the tests give one answer to "is it the clone?" (2026-09-29
#: configuration re-check, A21).
STALE_CLONE_HINT: Final[str] = (
    "First rule out the clone: these checks read origin/main, so a shallow clone "
    "or one whose origin/main is behind the remote fails them for laps that are "
    "fine. Run `git fetch --unshallow origin` (in a full clone, `git fetch origin "
    "main`) and re-run before treating this as a problem with a lap. "
    "`python3 scripts/check.py` warns when it can see this, but not when origin "
    "is a fork whose own main is behind this repository's."
)

#: How long any one local git read may take before it counts as "could not tell".
_LOCAL_GIT_TIMEOUT_S: Final[float] = 10.0


@dataclass(frozen=True)
class CloneState:
    """What this checkout can say about `origin/main`, read without changing it.

    Tri-state throughout: `None` means "could not tell", which is never read as
    "fine", and is kept apart from a definite "no".
    """

    #: True in a git checkout, False where there is no `.git` at all (an unpacked
    #: sdist), None when git could not be asked.
    in_git: bool | None
    #: `git rev-parse --is-shallow-repository`, or None if git could not say.
    shallow: bool | None
    #: What this clone has as `origin/main`, or None if it has none or git could
    #: not say (`local_main_missing` tells the two apart).
    local_main: str | None
    #: True only when git answered that `origin/main` does not exist here.
    local_main_missing: bool
    #: `refs/heads/main` as the remote reports it, or None if not read.
    remote_main: str | None
    #: Why the remote could not be read, or None if it was (or was not asked).
    remote_error: str | None


def clone_warnings(state: CloneState) -> list[str]:
    """The lines to print before the suite runs. Pure, so it is tested directly.

    **Why this exists.** A fresh cloud session starts shallow, with an
    `origin/main` hundreds of commits old (2026-09-29: 511 commits visible,
    `origin/main` at the 0.6.60 release, 894 behind). Ten tests that ask "is this
    lap's commit on `origin/main`?" then fail, and their messages blamed the laps
    and offered the exemption list as the remedy. The laps were fine; the clone
    was stale. Nothing here changes a verdict: it says which of the two it is,
    before anyone reads the failures.
    """
    if state.in_git is False:
        return []
    if state.in_git is None:
        return [
            "could not ask git about this clone. If the suite reports laps the peer "
            "cannot fetch, check the clone before believing it."
        ]
    lines: list[str] = []
    if state.shallow is True:
        lines.append(
            "this clone is shallow, so tests that read origin/main (the handshake "
            "reachability checks) fail for laps that are fine. Run "
            "`git fetch --unshallow origin` first."
        )
    elif state.shallow is None:
        lines.append("could not tell whether this clone is shallow.")
    if state.local_main is None:
        if state.local_main_missing:
            lines.append(
                "this clone has no origin/main, which the handshake checks read. Run "
                "`git fetch origin main` first."
            )
        else:
            lines.append("could not read this clone's origin/main.")
    elif state.remote_main is not None and state.remote_main != state.local_main:
        lines.append(
            f"origin/main here is {state.local_main[:9]}, but the remote's main is "
            f"{state.remote_main[:9]}, so tests that read origin/main answer about "
            f"{state.local_main[:9]}. Run `git fetch origin main` first."
        )
    if state.remote_error is not None:
        lines.append(
            f"could not compare origin/main with the remote ({state.remote_error}). "
            "If the suite reports laps the peer cannot fetch, fetch before believing it."
        )
    return lines


@dataclass(frozen=True)
class _GitAnswer:
    """One git command's result. `code is None` means it never answered."""

    code: int | None
    out: str
    err: str


def _git(repo: Path, *args: str, timeout: float) -> _GitAnswer:
    """Run one read-only git command, bounded, with no way to wait on a person.

    - No terminal: stdin is closed, `GIT_TERMINAL_PROMPT=0` stops git asking for
      credentials, and a new session has no controlling terminal, so ssh cannot
      ask for a passphrase either. A credential prompt fails at once instead of
      holding the preflight for its whole timeout.
    - Bounded: on timeout the whole process group is killed (git and any ssh it
      started), and the reap after that is bounded too (CLAUDE.md rule 9).
    - Never raises on odd bytes: output is decoded with `errors="replace"`,
      because a path, URL or server message need not be UTF-8.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        proc = subprocess.Popen(  # fixed argv, shell=False
            ["git", *args],
            cwd=repo,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
            start_new_session=True,
        )
    except OSError as exc:
        return _GitAnswer(None, "", f"git could not start: {exc}")
    try:
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.communicate(timeout=5)
        return _GitAnswer(None, "", f"no answer in {timeout:.0f}s")
    return _GitAnswer(
        proc.returncode,
        out_b.decode("utf-8", errors="replace"),
        err_b.decode("utf-8", errors="replace"),
    )


def read_clone_state(repo: Path, *, ask_remote: bool) -> CloneState:
    """Read what `clone_warnings` needs. Never raises and never writes.

    `git ls-remote` reads the remote's refs without fetching anything, so the
    checkout is left exactly as it was. It is bounded by `_REMOTE_TIMEOUT_S`, and
    each local read by `_LOCAL_GIT_TIMEOUT_S`.
    """
    if not (repo / ".git").exists():
        return CloneState(False, None, None, False, None, None)
    probe = _git(repo, "rev-parse", "--git-dir", timeout=_LOCAL_GIT_TIMEOUT_S)
    if probe.code != 0:
        return CloneState(None, None, None, False, None, None)
    flag = _git(
        repo, "rev-parse", "--is-shallow-repository", timeout=_LOCAL_GIT_TIMEOUT_S
    )
    shallow = (
        {"true": True, "false": False}.get(flag.out.strip()) if flag.code == 0 else None
    )
    ref = _git(
        repo,
        "rev-parse",
        "--verify",
        "--quiet",
        "refs/remotes/origin/main",
        timeout=_LOCAL_GIT_TIMEOUT_S,
    )
    local_main = (ref.out.strip() or None) if ref.code == 0 else None
    # `--verify --quiet` exits 1 with no output for a ref that does not exist;
    # anything else (a timeout, another code) is "could not tell".
    local_main_missing = ref.code == 1 and not ref.out.strip()
    remote_main: str | None = None
    remote_error: str | None = None
    if ask_remote:
        answer = _git(
            repo,
            "ls-remote",
            "--exit-code",
            "origin",
            "refs/heads/main",
            timeout=_REMOTE_TIMEOUT_S,
        )
        first = answer.out.split()
        if answer.code == 0 and first:
            remote_main = first[0]
        elif answer.code is None:
            remote_error = answer.err
        else:
            said = (answer.err.strip().splitlines() or ["no output"])[-1]
            remote_error = f"git ls-remote exited {answer.code}: {said[:200]}"
    return CloneState(
        True, shallow, local_main, local_main_missing, remote_main, remote_error
    )


@dataclass
class Gate:
    """One check to run: a name, an argv, and where its output landed."""

    name: str
    argv: list[str]
    #: Populated after the run.
    code: int | None = None
    output: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """True only for an exit code of exactly 0 with no added objection.

        `code is None` — never run, or the child was never reaped — is deliberately
        NOT a pass. Tri-state: "no result" is not agreement.
        """
        return self.code == 0 and not self.notes


def _excerpt(text: str) -> str:
    """Bounded output with head AND tail, and any elision counted, never silent."""
    if len(text) <= _EXCERPT_CHARS * 2:
        return text
    dropped = len(text) - _EXCERPT_CHARS * 2
    return (
        f"{text[:_EXCERPT_CHARS]}\n"
        f"    [... {dropped} characters elided from the middle ...]\n"
        f"{text[-_EXCERPT_CHARS:]}"
    )


#: Most failing tests listed by name after the table; past it, head and tail
#: with the rest counted, as every bounded output here is.
_FAILING_LIST_MAX: Final[int] = 60


def failing_tests(output: str) -> list[str]:
    """Every ``FAILED``/``ERROR`` line of pytest's short summary in ``output``.

    Read from the gate's FULL output, not the excerpt: the excerpt keeps only its
    head and tail, and on 2026-12-16 four real failures sat in the cut middle of
    a run whose printed list showed only the eleven expected ones, so the run was
    reported clean apart from those (TASKS R369's merge).
    """
    return [
        line.rstrip()
        for line in output.splitlines()
        if line.startswith(("FAILED ", "ERROR "))
    ]


def failing_list(output: str) -> list[str]:
    """The lines printed after the table for a failed tests gate."""
    found = failing_tests(output)
    if not found:
        return ["  no FAILED or ERROR line in its output: read the full log above"]
    lines = [f"  every failing test ({len(found)}), read from the full output:"]
    if len(found) <= _FAILING_LIST_MAX:
        return lines + [f"    {line}" for line in found]
    half = _FAILING_LIST_MAX // 2
    return (
        lines
        + [f"    {line}" for line in found[:half]]
        + [f"    [... {len(found) - 2 * half} more, in the full log ...]"]
        + [f"    {line}" for line in found[-half:]]
    )


def _captured_text(captured: bytes | str | None) -> str:
    """What a timed-out child printed before it was killed, as text.

    `subprocess.TimeoutExpired` carries the output as BYTES even when the call
    asked for `text=True` (the Python documentation says so, and CPython's POSIX
    `_communicate` builds it with `b"".join`), and as None when nothing arrived.
    This used to be `(exc.stdout or "") + (exc.stderr or "")`, which raised
    `TypeError: can't concat str to bytes` the moment a gate printed anything and
    then hung: the runner whose job is to report a timeout crashed instead, and the
    partial output that would explain the hang was lost with it. Found when
    `mypy` was first run over `scripts/` (2026-10-05).
    """
    if captured is None:
        return ""
    if isinstance(captured, bytes):
        # `replace`, not `strict`: a gate's output is diagnostic text, and a
        # malformed byte must not cost the rest of it.
        return captured.decode("utf-8", errors="replace")
    return captured


def _run(gate: Gate) -> None:
    """Run one gate. Records the real exit code, or None if it could not run."""
    try:
        proc = subprocess.run(  # fixed argv, shell=False
            gate.argv,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=_GATE_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        gate.code = None
        gate.output = _captured_text(exc.stdout) + _captured_text(exc.stderr)
        gate.notes.append(
            f"TIMED OUT after {_GATE_TIMEOUT_S:.0f}s — no verdict, which is not a pass"
        )
        return
    except OSError as exc:
        gate.code = None
        gate.notes.append(f"could not start: {exc}")
        return
    gate.code = proc.returncode
    gate.output = proc.stdout + proc.stderr


def _build_gates(only: set[str], coverage: bool) -> list[Gate]:
    py = sys.executable
    # `-n auto`: the suite runs on one pytest-xdist worker per CPU, as CI does
    # (2026-09-26). The completion sentinel is written by the controller only, so
    # the check below still reads a verdict for the whole run.
    pytest_argv = [py, "-m", "pytest", "-n", "auto"]
    if coverage:
        pytest_argv += [
            "--cov=platterpus",
            "--cov-report=term",
            f"--cov-fail-under={COVERAGE_FLOOR}",
        ]
    ruff_paths = ("src", "tests", "scripts", "build")  # CI's, test_check_script holds
    catalogue = {
        "lint": Gate("lint (ruff check)", [py, "-m", "ruff", "check", *ruff_paths]),
        "format": Gate(
            "format (ruff format --check)",
            [py, "-m", "ruff", "format", "--check", *ruff_paths],
        ),
        "types": Gate("types (mypy)", [py, "-m", "mypy"]),
        "tests": Gate("tests (pytest)", pytest_argv),
    }
    unknown = only - catalogue.keys()
    if unknown:
        raise SystemExit(
            f"check: unknown gate(s) {sorted(unknown)}; choose from {sorted(catalogue)}"
        )
    wanted = only or set(catalogue)
    # Cheap gates first: a lint failure should not cost five minutes of suite.
    return [gate for key, gate in catalogue.items() if key in wanted]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Run the CI gates locally and report each one's real exit status. "
            "Exits non-zero if any gate failed or produced no verdict."
        )
    )
    parser.add_argument(
        "--only",
        nargs="+",
        default=[],
        metavar="GATE",
        help="run only these gates: lint format types tests",
    )
    parser.add_argument(
        "--no-coverage",
        action="store_true",
        help="run the suite without coverage or the floor (faster; proves less)",
    )
    parser.add_argument(
        "--log-dir",
        type=Path,
        default=None,
        help="where to write each gate's complete output (default: a temp dir)",
    )
    args = parser.parse_args(argv)

    gates = _build_gates(set(args.only), coverage=not args.no_coverage)

    log_dir = args.log_dir or (REPO_ROOT / ".check-logs")
    log_dir.mkdir(parents=True, exist_ok=True)

    running_tests = any(gate.name.startswith("tests") for gate in gates)
    if running_tests:
        # Clear it first: a stale sentinel from an earlier run would vouch for this
        # one. Same reason `pytest_sessionstart` clears it.
        SENTINEL.unlink(missing_ok=True)
        # Said BEFORE the suite runs, so it is read before its failures are, and
        # flushed so it arrives first through a pipe too. A warning only: nothing
        # here may stop a gate from running or change its verdict.
        try:
            warnings = clone_warnings(read_clone_state(REPO_ROOT, ask_remote=True))
        except (OSError, subprocess.SubprocessError, UnicodeError, ValueError) as exc:
            warnings = [
                f"could not read the clone's state ({exc}); no verdict uses it."
            ]
        for line in warnings:
            print(f"  ! clone: {line}", flush=True)

    runnable: list[Gate] = []
    for gate in gates:
        if shutil.which(gate.argv[0]) is None and not Path(gate.argv[0]).exists():
            gate.notes.append(f"interpreter {gate.argv[0]!r} not found")
            continue
        runnable.append(gate)
    # **The gates run at the same time.** They are independent processes that
    # share nothing but the checkout, so lint, format and mypy now finish inside
    # the suite's time instead of in front of it (2026-09-26: about 40 s off a
    # local run). Each result is still read from its own process's exit code, and
    # the report below is printed in the fixed gate order once all have ended.
    if runnable:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(runnable)) as pool:
            list(pool.map(_run, runnable))

    for gate in gates:
        print(f"==> {gate.name}")
        if gate not in runnable:
            print(f"    SKIPPED: {gate.notes[-1]}")
            continue
        log_path = log_dir / (gate.name.split()[0] + ".log")
        log_path.write_text(gate.output, encoding="utf-8")
        verdict = "ok" if gate.code == 0 else "FAILED"
        print(f"    exit={gate.code} ({verdict})   full output: {log_path}")
        if gate.code != 0:
            print(_excerpt(gate.output))

    # The sentinel check. Its absence means the pytest process vanished mid-run,
    # in which case its exit code means nothing at all — including when it is 0.
    tests_gate = next((g for g in gates if g.name.startswith("tests")), None)
    if tests_gate is not None:
        if not SENTINEL.exists():
            tests_gate.notes.append(
                "the pytest session never reached session-finish (no "
                ".pytest-session-complete), so its exit code is not a verdict"
            )
        else:
            recorded = SENTINEL.read_text(encoding="utf-8").strip()
            if recorded != str(tests_gate.code):
                tests_gate.notes.append(
                    f"the sentinel records status {recorded!r} but the process "
                    f"exited {tests_gate.code} — these must agree"
                )

    print()
    print("=" * 62)
    width = max(len(gate.name) for gate in gates)
    for gate in gates:
        state = "PASS" if gate.passed else "FAIL"
        code = "none" if gate.code is None else str(gate.code)
        print(f"  {gate.name:<{width}}  exit={code:>4}  {state}")
        for note in gate.notes:
            print(f"  {'':<{width}}    ! {note}")
    failed = [gate for gate in gates if not gate.passed]
    print("=" * 62)
    # Always print the denominator, so "no failures" carries a count with it.
    print(f"{len(gates) - len(failed)}/{len(gates)} gates passed")
    if tests_gate is not None and tests_gate.code not in (0, None):
        for line in failing_list(tests_gate.output):
            print(line)
    if tests_gate is not None and tests_gate.passed:
        for line in tests_gate.output.splitlines():
            if "Required test coverage" in line or line.startswith("TOTAL"):
                print(f"  {line.strip()}")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
