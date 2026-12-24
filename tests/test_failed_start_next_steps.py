# SPDX-License-Identifier: GPL-3.0-only
"""A failed start says cyanrip's next step beside its error, and is never saved as a
reading of the drive (the fork's round 47 lap 1, S8 and S13).

`.38` prints a next step under a refused start; `.40` (`cyanrip@9559c6fd`) adds one
for a device libcdio-paranoia does not take for a CD drive, and a line saying how to
report it. Each text here is the source's,
as `ripper_line_wordings` cites it. `.39`'s form must read as it did.

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import ripper_line_wordings, ripper_message_inventory
from platterpus.adapters import drive_declarations_probe
from platterpus.adapters.rip_backend import ripper_failure_words, ripper_sentence
from platterpus.parsers.cyanrip_log import is_ripper_error_line

_STEP: Final[str] = (
    "libcdio-paranoia does not take this for a CD drive it can read audio from: check "
    "that -d names the CD drive, for example -d /dev/sr0, then run cyanrip again."
)
_REPORT: Final[str] = (
    "To report this, run the same command again with --diagnostics FILE added: the "
    "file records what the drive answered."
)
_FAILED_START: Final[str] = (
    f'Unable to init cddap context!\n{_STEP}\ncdio: "x"\n{_REPORT}\n'
)


def test_both_new_lines_reach_the_words_a_person_reads() -> None:
    words = ripper_failure_words(_FAILED_START)
    assert words.startswith(f"Unable to init cddap context! — {_STEP} — {_REPORT}")
    # And what does the same here, since the person typed no command.
    assert words.endswith(f"({ripper_line_wordings.REPORT_WITH_RECORD_HERE})")
    assert "Set up drive…" in words
    # `.39` printed the first line alone, and that is still all it says.
    assert ripper_failure_words("Unable to init cddap context!\n") == (
        "Unable to init cddap context!"
    )
    assert ripper_sentence(_FAILED_START) == "Unable to init cddap context!"
    assert ripper_failure_words("all well\n") == ""


@pytest.mark.parametrize(
    "line",
    [
        _STEP,
        "libcdio-paranoia could not open the disc for reading: check that a disc is in "
        "the drive and has finished loading, then run cyanrip again.",
        "libcdio-paranoia could not be set up to read this disc: run cyanrip again, and "
        "if this repeats, try the disc in another drive.",
    ],
)
def test_each_next_step_is_shown_beside_the_line_it_explains(line: str) -> None:
    assert ripper_line_wordings.is_open_failure_cause(line)
    assert is_ripper_error_line(line)
    assert ripper_failure_words(f"Unable to open device!\n{line}\n").endswith(line)
    assert not ripper_line_wordings.is_open_failure_cause("  " + line)


#: The seven failure messages the fork's contract listed first in round 47 lap 3 (its
#: S6), though `.38` and `.40` already printed them, as each prints on a failed open:
#: the lines above it, then itself. `cyanrip@9559c6fd:src/cyanrip_main.c:502-546,
#: 1043-1047,1089-1103`.
_REFUSED: Final[str] = "Unable to open device: /dev/sr0"
_SEVEN: Final[tuple[tuple[str, str], ...]] = (
    ("open(2) of %s: %s", "open(2) of /dev/sr0: Permission denied"),
    (
        "open(2) of %s: succeeded, so the refusal is libcdio's (any lines above are "
        "its own)",
        "open(2) of /dev/sr0: succeeded, so the refusal is libcdio's (any lines above "
        "are its own)",
    ),
    (
        "%s belongs to group %s, and this user is not in it.",
        "/dev/sr0 belongs to group cdrom, and this user is not in it.",
    ),
    (
        "%s belongs to group %u, and this user is not in it.",
        "/dev/sr0 belongs to group 11, and this user is not in it.",
    ),
    (
        "libcdio opens the files a .toc names relative to the current folder, not the "
        ".toc's own: change to %s, then run cyanrip again with -d %s.",
        "libcdio opens the files a .toc names relative to the current folder, not the "
        ".toc's own: change to /x, then run cyanrip again with -d y.toc.",
    ),
    (_STEP, _STEP),
    (_REPORT, _REPORT),
)


@pytest.mark.parametrize(("published", "printed"), _SEVEN)
def test_a_next_step_never_replaces_the_reason(published: str, printed: str) -> None:
    """TASKS R423: each of the seven is now in the inventory the matcher is built
    from, so each counts as a diagnostic by itself. The reason must still come first,
    and the step after it, in every place a person reads the pair."""
    rows = [m for m in ripper_message_inventory.MESSAGES if m.text == published]
    assert [m.evidence for m in rows] == ["control flow"], published
    assert is_ripper_error_line(printed)
    output = f"{_REFUSED}\n{printed}\n"
    assert ripper_sentence(output) == _REFUSED
    words = ripper_failure_words(output)
    assert words.startswith(f"{_REFUSED} — {printed}")


def test_a_failed_disc_read_carries_them(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    import platterpus.adapters.rip_backend as mod
    from platterpus.adapters.cyanrip_backend import CyanripImpl

    monkeypatch.setattr(
        mod.INFO_PROBE,
        "run",
        lambda *a, **k: SimpleNamespace(returncode=1, stdout=_FAILED_START, stderr=""),
    )
    with pytest.raises(mod.RipError) as info:
        CyanripImpl().disc_info("/dev/sr0")
    assert _STEP in str(info.value) and _REPORT in str(info.value)


def _mode_sense(byte_6: int) -> str:
    page = bytearray(22)
    page[0], page[1], page[6] = 0x2A, 20, byte_6
    page[8:10] = (7056).to_bytes(2, "big")
    header = bytearray(8)
    header[0:2] = (6 + len(page)).to_bytes(2, "big")
    return (bytes(header) + bytes(page)).hex().upper()


def test_a_failed_start_that_read_the_drive_is_an_error_and_keeps_the_record(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The new state `.40` creates (their S13): the record names the drive although
    the run failed. Before this it would have been saved over the drive's profile as
    a reading with no accurate-stream and no C2 answer, and the failure not said."""
    record = {
        "schema": "cyanrip-diagnostics/18",
        "rip": None,
        "drive_declared": {
            "inquiry": {
                "bytes": "05800032" + "00" * 4 + b"ACME    MODEL X         ".hex()
            },
            "mode_sense_all_pages": [
                {"page_control": "current", "answered": True, "bytes": _mode_sense(1)}
            ],
        },
    }

    def run(tool: str, binary: str, args: list[str], **kw: Any) -> tuple[int, str]:
        (kw["cwd"] / args[args.index("--diagnostics") + 1]).write_text(
            json.dumps(record), encoding="utf-8"
        )
        return 1, f"Unable to open device!\n{_STEP}\n"

    monkeypatch.setattr(drive_declarations_probe, "run_capture", run)
    monkeypatch.setattr(drive_declarations_probe.paths, "LOG_DIR", tmp_path)
    reading = drive_declarations_probe.probe(
        "cyanrip", "/dev/sr0", "platterpus-fork 1280aa4"
    )
    assert reading.declarations is None, "a failed start is not a reading to save"
    assert "Unable to open device!" in reading.error and _STEP in reading.error
    assert "the drive did answer what it is" in reading.error
    kept = [p.name for p in tmp_path.iterdir()]
    assert len(kept) == 1 and kept[0].startswith("drivesetupacmemodelx"), kept


@given(
    st.one_of(
        st.text(max_size=400),
        st.sampled_from([_STEP, _REPORT, _FAILED_START]).flatmap(
            lambda s: st.tuples(st.integers(0, len(s)), st.text(max_size=20)).map(
                lambda cut: s[: cut[0]] + cut[1] + s[cut[0] :]
            )
        ),
    )
)
def test_no_output_makes_the_words_raise(output: str) -> None:
    assert isinstance(ripper_failure_words(output), str)
    assert ripper_line_wordings.is_report_with_record(output) in (True, False)
