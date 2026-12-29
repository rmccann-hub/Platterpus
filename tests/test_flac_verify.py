"""Tests for the post-rip FLAC encode-verify adapter + worker.

The `flac` subprocess is injected (a fake runner), so these run with no real
binary. The contract: never raise; distinguish "couldn't run" (error) from
"a file failed" (failures).
"""

from __future__ import annotations

import logging
import os
import threading
from pathlib import Path

import pytest

from platterpus import diagnostics
from platterpus.adapters import at_once, tool_run
from platterpus.adapters import flac_verify as fv
from platterpus.adapters.flac_verify import FlacVerifyResult, verify_flac_files
from platterpus.adapters.tool_run import ToolRun
from platterpus.workers.flac_verify_worker import verify_rip_dir

# --- adapter: verify_flac_files -------------------------------------------


def _out_of_order(failing: dict[str, ToolRun], count: int) -> tool_run.ToolRunner:
    """A runner whose first file ends last, so completion order is not file order."""
    others_done = threading.Semaphore(0)

    def runner(argv: list[str]) -> ToolRun:
        name = Path(argv[-1]).name
        if name == "01.flac":
            for _ in range(count - 1):
                assert others_done.acquire(timeout=10)
        others_done.release()
        return failing.get(name, ToolRun.of(0))

    return runner


def test_several_at_once_give_the_one_at_a_time_answer_and_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The result AND the report's diagnostics, in the files' order (TASKS R512).

    Two files fail and the first ends last. The answer, and what went on the
    record, must be what a plain loop gave.
    """
    files = [Path(f"{n:02d}.flac") for n in range(1, 9)]
    failing = {
        "01.flac": ToolRun.of(1, "01: got error while decoding"),
        "06.flac": ToolRun.of(1, "06: MD5 signature mismatch"),
    }
    seen: dict[int, tuple[FlacVerifyResult, list[str]]] = {}
    for at_a_time in (1, 4):
        monkeypatch.setattr(at_once, "files_at_once", lambda n=at_a_time: n)
        diagnostics.default_log().clear()
        # Alone, the first file cannot wait for the others: it is first.
        runner = _out_of_order(failing, 8 if at_a_time > 1 else 1)
        result = verify_flac_files(files, runner=runner)
        seen[at_a_time] = (
            result,
            [d.detail for d in diagnostics.default_log().items()],
        )
    assert seen[1] == seen[4]
    assert seen[4][0].checked == 8
    assert [p.name for p in seen[4][0].failures] == ["01.flac", "06.flac"]
    assert ["01" in seen[4][1][0], "06" in seen[4][1][1]] == [True, True]


@pytest.mark.parametrize("at_a_time", [1, 2, 4])
def test_flac_gone_half_way_blames_no_file_however_many_are_in_hand(
    monkeypatch: pytest.MonkeyPatch, at_a_time: int
) -> None:
    """The third file finds no `flac`. Later files that were begun beside it are
    not counted, not blamed, and not on the record: a plain loop never saw them."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: at_a_time)
    diagnostics.default_log().clear()

    def runner(argv: list[str]) -> ToolRun:
        number = int(Path(argv[-1]).stem)
        if number < 3:
            return ToolRun.of(0)
        return ToolRun.failed_to_run("'flac' not found", tuple(argv))

    files = [Path(f"{n:02d}.flac") for n in range(1, 13)]
    result = verify_flac_files(files, runner=runner)
    assert result.checked == 2 and result.failures == ()
    assert "'flac' not found" in (result.error or "")
    assert len(diagnostics.default_log().items()) == 1


def test_the_real_runner_captures_exit_code_argv_and_complete_output(
    monkeypatch: pytest.MonkeyPatch, caplog, tmp_path: Path
) -> None:
    """The real runner must carry flac's own words OUT, not merely log them.

    Was: it logged the last stderr line and returned an `int`, so the reason could
    not reach the result, the report, or the user. Asserts all four facts
    CLAUDE.md's diagnostic-completeness rule names — exit code, exact argv, complete
    output, and a readable sentence — plus that it still reaches the log.
    """

    folder = tmp_path / "bin"
    folder.mkdir()
    fake = folder / "flac"
    fake.write_text(
        "#!/bin/sh\necho some warning\n"
        "echo ERROR: got error while decoding >&2\nexit 1\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    with caplog.at_level(logging.WARNING):
        run = fv._default_runner(["flac", "--test", "x.flac"])
        # The pass puts it on the record, not the runner: once, in the files' order.
        diagnostics.default_log().clear()
        fv.verify_flac_files([Path("x.flac")], binary=str(fake))
    assert len(diagnostics.default_log().items()) == 1

    assert run.exit_code == 1
    assert run.argv == ("flac", "--test", "x.flac")
    # COMPLETE output, not a tail: the earlier warning survives too.
    assert "some warning" in run.output
    assert "got error while decoding" in run.output
    assert "got error while decoding" in run.summary
    # And it still reaches the log file, via the diagnostics collector.
    assert "got error while decoding" in caplog.text
    assert "platterpus-diagnostic" in caplog.text


def test_all_pass() -> None:
    seen: list[list[str]] = []

    def runner(argv: list[str]) -> ToolRun:
        seen.append(argv)
        return ToolRun.of(0)

    paths = [Path("01.flac"), Path("02.flac")]
    result = verify_flac_files(paths, binary="flac", runner=runner)

    assert result.ok and result.ran
    assert result.checked == 2
    assert result.failures == ()
    # `--silent` is deliberately NOT passed: it suppresses the message that explains
    # a failure, which is the one thing this pass exists to be able to quote.
    assert seen[0] == ["flac", "--test", "01.flac"]
    assert "--silent" not in seen[0]


def test_one_file_fails_and_the_result_carries_what_flac_said() -> None:
    def runner(argv: list[str]) -> ToolRun:
        if argv[-1].endswith("02.flac"):
            return ToolRun.of(1, "02.flac: ERROR while decoding data\n", tuple(argv))
        return ToolRun.of(0)

    result = verify_flac_files([Path("01.flac"), Path("02.flac")], runner=runner)

    assert not result.ok and result.ran
    assert result.checked == 2
    assert result.failures == (Path("02.flac"),)
    # THE REGRESSION: the reason must travel with the result, not only to the log.
    assert len(result.failure_details) == 1
    detail = result.failure_details[0]
    assert detail.path == Path("02.flac")
    assert detail.run.exit_code == 1
    assert "ERROR while decoding data" in detail.run.output
    assert "ERROR while decoding data" in detail.reason
    assert result.reasons() == ("02.flac: exit 1: 02.flac: ERROR while decoding data",)


def test_missing_binary_is_an_error_not_a_failure() -> None:
    def runner(argv: list[str]) -> ToolRun:
        return ToolRun.failed_to_run("'flac' not found", tuple(argv))

    result = verify_flac_files([Path("01.flac")], runner=runner)

    assert not result.ran  # couldn't even run → error, not a "corrupt file"
    assert not result.ok
    assert result.failures == ()
    assert "not found" in result.error


def test_timeout_marks_the_file_failed_and_names_the_duration() -> None:
    def runner(argv: list[str]) -> ToolRun:
        return ToolRun.timed_out(
            "timed out after 120s (child killed, never reaped)", argv=tuple(argv)
        )

    result = verify_flac_files([Path("01.flac")], runner=runner)

    # It ran — the tool works and wedged on THIS file — so blame the file, not the
    # pass. `started` is what separates the two; `ran` alone could not.
    assert result.ran
    assert result.failures == (Path("01.flac"),)
    assert "120s" in result.failure_details[0].reason
    # Tri-state: a killed child has NO exit code, and must never read as 0.
    assert result.failure_details[0].run.exit_code is None


def test_a_run_that_never_started_aborts_the_pass() -> None:
    def runner(argv: list[str]) -> ToolRun:
        return ToolRun.failed_to_run("could not run flac: permission denied")

    result = verify_flac_files([Path("01.flac")], runner=runner)

    assert not result.ran
    assert "could not run" in result.error


def test_empty_input() -> None:
    result = verify_flac_files([], runner=lambda argv: ToolRun.of(0))
    assert result.checked == 0
    assert result.failures == ()
    assert result.ran


# --- worker: verify_rip_dir -----------------------------------------------


def test_worker_no_flacs(tmp_path: Path) -> None:
    result = verify_rip_dir(tmp_path)
    assert not result.ran
    assert "no FLAC files" in result.error


def test_worker_passes_sorted_flacs_to_verifier(tmp_path: Path) -> None:
    (tmp_path / "02 - B.flac").write_bytes(b"")
    (tmp_path / "01 - A.flac").write_bytes(b"")
    seen: list[list[Path]] = []

    def verifier(paths: list[Path]) -> FlacVerifyResult:
        seen.append(paths)
        return FlacVerifyResult(checked=len(paths))

    result = verify_rip_dir(tmp_path, verifier=verifier)

    assert result.checked == 2
    assert [p.name for p in seen[0]] == ["01 - A.flac", "02 - B.flac"]  # sorted


def test_worker_joins_wait_for_first(tmp_path: Path) -> None:
    (tmp_path / "01.flac").write_bytes(b"")
    order: list[str] = []
    gate = threading.Event()

    def pre_work() -> None:
        gate.wait(2.0)
        order.append("pre")

    pre = threading.Thread(target=pre_work)
    pre.start()

    def verifier(paths: list[Path]) -> FlacVerifyResult:
        order.append("verify")
        return FlacVerifyResult(checked=len(paths))

    gate.set()  # let the pre-work finish
    verify_rip_dir(tmp_path, wait_for=pre, verifier=verifier)

    assert order == ["pre", "verify"]  # waited for the pre thread before verifying
    assert not pre.is_alive()


def test_worker_never_raises_when_verifier_explodes(tmp_path: Path) -> None:
    (tmp_path / "01.flac").write_bytes(b"")

    def verifier(paths: list[Path]) -> FlacVerifyResult:
        raise RuntimeError("kaboom")

    result = verify_rip_dir(tmp_path, verifier=verifier)
    assert not result.ran
    assert "unexpected error" in result.error


# ---------------------------------------------------------------------------
# A MISSING BINARY IS NOT A CORRUPT FILE — INCLUDING WHEN IT EXITS 127.
#
# Found by the cyanrip fork in our own 2026-09-19 evidence bundle (round 23 lap 1
# §H2), derived from the three files inside it with no code of ours read: every
# `verification.gates.flac_integrity` failure was `exit 127: /usr/bin/flac not
# found`, recorded as `ran: true, ok: false`. An archival record stating the
# user's masters failed an integrity check that never ran.
#
# The guard for exactly this already existed and could not fire. It keyed on
# `run.started`, which the runner sets False only on `FileNotFoundError` — a
# DIRECT exec of an absent binary. Every dependency here is reached through a
# host-exported Distrobox wrapper in ~/.local/bin: the wrapper exists, so the exec
# succeeds and `started` is True; it enters the container, cannot find the real
# binary, and exits 127. The guard was written against a failure mode this
# architecture cannot produce, and was blind to the one it does.
#
# The fork reported shipping the same defect in their own `rig-check.py` the same
# week, which is what makes this a shape rather than an incident.
# ---------------------------------------------------------------------------


def test_exit_127_aborts_the_pass_instead_of_blaming_the_files() -> None:
    """The shape that actually occurs: the wrapper ran, the binary did not."""

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun(
            exit_code=127,
            output="/usr/bin/flac: not found",
            argv=argv,
            started=True,  # the EXPORT WRAPPER started; the binary did not exist
        )

    result = verify_flac_files([Path("a.flac"), Path("b.flac")], runner=runner)
    assert result.error, "a missing binary must set `error`, not mark files failed"
    assert "cannot verify FLAC integrity" in result.error
    assert "/usr/bin/flac: not found" in result.error, (
        "the tool's own words must reach the message (it began with a bare dash "
        "until 2026-12-28: `error` is empty when it is the wrapper that ran)"
    )
    assert result.failures == (), (
        "files were blamed for a tool that was never there — the archival claim "
        "the fork found in our own bundle"
    )


def test_a_direct_FileNotFoundError_still_aborts_the_pass() -> None:
    """The original shape stays covered — the fix widened the guard, not moved it."""

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun(
            exit_code=None, output="", argv=argv, error="flac not found", started=False
        )

    result = verify_flac_files([Path("a.flac")], runner=runner)
    assert result.error
    assert result.failures == ()


def test_a_real_decode_failure_is_still_a_failure() -> None:
    """The non-triviality half: widening the guard must not swallow real corruption.

    Without this, a `binary_missing` that returned True for everything would pass
    both tests above while silently ending our ability to report a corrupt master
    at all — which is a worse defect than the one being fixed.
    """

    def runner(argv: list[str]) -> ToolRun:
        return ToolRun(exit_code=1, output="ERROR while decoding", argv=argv)

    result = verify_flac_files([Path("bad.flac")], runner=runner)
    assert result.error == "", "a decode failure is not a missing tool"
    assert result.failures == (Path("bad.flac"),)
    assert result.checked == 1


def test_binary_missing_is_the_shared_predicate_not_a_local_rule() -> None:
    """Stated on `ToolRun`, because every dependency is reached the same way.

    `flac` is where the fork found it; `cyanrip` and `metaflac` are invoked
    through the same kind of export wrapper and can fail the same way. A rule
    living in one adapter would have to be rediscovered in each of the others.
    """
    assert ToolRun(exit_code=127, output="", argv=[], started=True).binary_missing
    assert ToolRun(
        exit_code=None, output="", argv=[], error="nope", started=False
    ).binary_missing
    # And it does not fire on an ordinary failure or a success.
    assert not ToolRun(exit_code=1, output="", argv=[]).binary_missing
    assert not ToolRun(exit_code=0, output="", argv=[]).binary_missing
