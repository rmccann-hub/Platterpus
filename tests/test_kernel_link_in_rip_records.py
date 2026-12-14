"""TASKS R254: a SATA link error the kernel logs during a rip, in that rip's records.

The owner, 2026-12-13, after two link resets that day: when the kernel logs a
SATA link error about the drive while a rip reads, the rip's report and its
EAC-layout log say so, so a cable, port or power fault is not read as a fault
of the disc. The lines below are the kernel's words on the rig (the Full
acceptance run of 2026-12-05, `record-kernel-log`, TASKS R254's row).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import kernel_link
from platterpus.eac_log_export import render_eac_style_log
from platterpus.kernel_link import LinkCheck, link_errors, link_sentence
from platterpus.kernel_log import KernelLine, drive_lines
from platterpus.parsers.rip_log import RipLog
from platterpus.rip_report import build_report
from platterpus.ui.main_window_kernel_link import KernelLinkMixin

#: 20:27:52Z on 2026-12-05: an ATA bus error during READ CD, the link reset, the
#: link back at 1.5 Gbps and UDMA/100 (R254's row, our round 44 lap 10 S6).
_RESET = (
    KernelLine(
        "2026-12-05T20:27:52+00:00",
        "ata2.00: exception Emask 0x10 SAct 0x0 SErr 0x40d0000 action 0x6 frozen",
    ),
    KernelLine(
        "2026-12-05T20:27:52+00:00",
        "ata2.00: irq_stat 0x00400040, connection status changed",
    ),
    KernelLine("2026-12-05T20:27:52+00:00", "ata2: SError: { CommWake 10B8B }"),
    KernelLine("2026-12-05T20:27:52+00:00", "ata2.00: failed command: READ CD"),
    KernelLine(
        "2026-12-05T20:27:52+00:00",
        "ata2.00: error: { ICRC ABRT } interface fatal error",
    ),
    KernelLine("2026-12-05T20:27:53+00:00", "ata2: hard resetting link"),
    KernelLine(
        "2026-12-05T20:27:54+00:00",
        "ata2: SATA link up 1.5 Gbps (SStatus 113 SControl 300)",
    ),
    KernelLine("2026-12-05T20:27:54+00:00", "ata2.00: configured for UDMA/100"),
)
_START = 1796502000.0  # 2026-12-05T20:20:00Z
_END = 1796502600.0  # 2026-12-05T20:30:00Z


def test_the_link_errors_are_picked_out_and_the_recovery_is_not_counted() -> None:
    errors = link_errors(list(_RESET), _END)
    messages = [e.message for e in errors]
    assert len(errors) == 5, messages
    assert not any("link up" in m or "configured for" in m for m in messages)
    assert not any("irq_stat" in m for m in messages)


def test_a_line_after_the_rips_window_is_another_rips() -> None:
    late = KernelLine("2026-12-05T21:00:00+00:00", "ata2: hard resetting link")
    assert link_errors([late], _END) == ()
    within_slack = KernelLine("2026-12-05T20:30:20+00:00", "ata2: hard resetting link")
    assert link_errors([within_slack], _END) == (within_slack,)


def test_the_sentence_says_each_answer_and_never_calls_unread_clean() -> None:
    hit = LinkCheck(kernel_link.READ, link_errors(list(_RESET), _END), port="ata2")
    assert "logged 5 link error(s)" in link_sentence(hit)
    assert "may be the link, not the disc" in link_sentence(hit)
    clean = LinkCheck(kernel_link.READ, ())
    assert "no link error" in link_sentence(clean)
    unread = LinkCheck(
        kernel_link.NOT_READ, problem="journalctl is not installed on the host"
    )
    said = link_sentence(unread)
    assert said.startswith("not checked") and "journalctl is not installed" in said
    assert "no link error" not in said


def test_the_rip_report_carries_the_block_and_its_schema_says_so() -> None:
    check = LinkCheck(
        kernel_link.READ,
        link_errors(list(_RESET), _END),
        since="2026-12-05T20:20:00+00:00",
        until="2026-12-05T20:30:00+00:00",
        port="ata2",
    )
    report = build_report(RipLog(), kernel_link=check)
    block = report["kernel_link"]
    assert block["state"] == "read" and block["errors"] == 5
    assert block["lines"][0]["message"].startswith("ata2.00: exception Emask")
    assert block["port"] == "ata2" and block["lines_elided"] == 0
    assert report["schema_version"] >= 52
    json.dumps(report)  # it serialises
    assert build_report(RipLog())["kernel_link"] is None, "not landed is null, not 0"


def test_many_errors_keep_the_head_and_the_tail() -> None:
    many = tuple(
        KernelLine(
            f"2026-12-05T20:2{n % 10}:00+00:00", f"ata2: hard resetting link {n}"
        )
        for n in range(30)
    )
    block = kernel_link.link_report_block(LinkCheck(kernel_link.READ, many))
    assert block is not None
    assert len(block["lines"]) == kernel_link.LINK_LINES_KEPT
    assert block["lines_elided"] == 30 - kernel_link.LINK_LINES_KEPT
    assert block["lines"][0]["message"].endswith(" 0")
    assert block["lines"][-1]["message"].endswith(" 29")


def test_the_eac_layout_log_says_it_in_its_status_report() -> None:
    check = LinkCheck(kernel_link.READ, link_errors(list(_RESET), _END))
    text = render_eac_style_log(RipLog(), kernel_link=check)
    line = next(ln for ln in text.splitlines() if ln.startswith("SATA link"))
    assert "logged 5 link error(s)" in line
    assert text.index(line) < text.index("End of status report")
    clean = render_eac_style_log(RipLog(), kernel_link=LinkCheck(kernel_link.READ))
    assert "SATA link           : the kernel logged no link error" in clean
    # Before the check lands the log says nothing about it: never invented.
    assert "SATA link" not in render_eac_style_log(RipLog())


@given(
    st.lists(
        st.builds(KernelLine, st.text(max_size=40), st.text(max_size=200)),
        max_size=20,
    ),
    st.floats(allow_nan=True, allow_infinity=True),
)
def test_picking_link_errors_never_raises(
    lines: list[KernelLine], until: float
) -> None:
    """A parser of external output never raises (`CLAUDE.md`)."""
    found = link_errors(lines, until)
    assert isinstance(found, tuple)
    assert isinstance(link_sentence(LinkCheck(kernel_link.READ, found)), str)


def test_the_journal_lines_reach_the_check(monkeypatch: pytest.MonkeyPatch) -> None:
    """The read's whole path, the process stood in for: journalctl's JSON, the
    drive's port from sysfs, the lines about the drive, the errors among them."""
    from platterpus import drive_speed_state

    journal = "\n".join(
        json.dumps(
            {
                "MESSAGE": line.message,
                "__REALTIME_TIMESTAMP": str(int(_START + 300) * 1_000_000),
            }
        )
        for line in _RESET
    )

    def fake_read(since: float, port: str | None, device: str) -> object:
        from platterpus.kernel_log import JournalRead

        assert since == _START
        return JournalRead(
            tuple(drive_lines(journal, port, device)), "", ("journalctl",), 0
        )

    monkeypatch.setattr(kernel_link, "read_journal", fake_read)
    monkeypatch.setattr(
        drive_speed_state,
        "link_state",
        lambda device: drive_speed_state.LinkState("ata2"),
    )
    check = kernel_link.check_rip_window(_START, _END, "/dev/sr0")
    assert check.state == kernel_link.READ and len(check.errors) == 5
    assert check.port == "ata2"


# --- the window's half: it lands in its own album's records -------------------


@dataclass
class _Record:
    ctdb: object = None
    kernel_link: object = None
    rip_window: tuple[float, float] | None = (_START, _END)


@dataclass
class _Window(KernelLinkMixin):
    """A stand-in carrying exactly what the mixin reaches for."""

    _rip_generation: int = 3
    _post_rip_records: dict[int, Any] = field(default_factory=dict)
    kernel_link_checked: object = "the signal"
    recorded: list[tuple[int, str, object]] = field(default_factory=list)
    rewritten: list[tuple[int, object]] = field(default_factory=list)
    launched: list[tuple[Any, object, str]] = field(default_factory=list)

    def _post_rip_record(self, generation: int | None = None) -> Any:
        return self._post_rip_records.get(
            self._rip_generation if generation is None else generation
        )

    def _launch_post_rip_daemon(
        self, compute: Any, signal: object, thread_attr: str, gate: str | None = None
    ) -> object:
        self.launched.append((compute, signal, thread_attr))
        return None

    def _record_post_rip_result(
        self, generation: int, attribute: str, value: object
    ) -> None:
        self.recorded.append((generation, attribute, value))
        setattr(self._post_rip_records[generation], attribute, value)

    def _rewrite_eac_log_with_ctdb(self, generation: int, result: object) -> None:
        self.rewritten.append((generation, result))


def test_a_finished_rip_starts_its_check_off_the_gui_thread(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = _Window(_post_rip_records={3: _Record()})
    seen: list[tuple[float, float, str]] = []
    monkeypatch.setattr(
        kernel_link,
        "check_rip_window",
        lambda s, e, d: seen.append((s, e, d)) or LinkCheck(kernel_link.READ),
    )
    window._start_kernel_link_check("/dev/sr0")
    ((compute, signal, attr),) = window.launched
    assert signal == "the signal" and attr == "_kernel_link_thread"
    assert seen == [], "nothing is read on the caller's thread"
    assert isinstance(compute(lambda: True), LinkCheck)
    assert seen == [(_START, _END, "/dev/sr0")], "the rip's own window is read"
    # No window recorded: nothing to check, nothing launched.
    bare = _Window(_post_rip_records={3: _Record(rip_window=None)})
    bare._start_kernel_link_check("/dev/sr0")
    assert bare.launched == []


def test_a_landed_check_goes_into_its_own_albums_report_and_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A check for album 2 that lands while album 3 is current is album 2's."""
    window = _Window(_post_rip_records={2: _Record(ctdb="ctdb answer"), 3: _Record()})
    check = LinkCheck(kernel_link.READ, link_errors(list(_RESET), _END))
    with caplog.at_level("WARNING"):
        window._on_kernel_link_checked(2, check)
    assert window.recorded == [(2, "kernel_link", check)]
    assert window._post_rip_records[3].kernel_link is None
    assert window.rewritten == [(2, "ctdb answer")], "CTDB's answer is kept in the log"
    assert "SATA link during the rip" in caplog.text
    window._on_kernel_link_checked(2, "not a check")
    assert len(window.recorded) == 1


def test_the_records_render_passes_the_check_to_the_log() -> None:
    from platterpus.ui.post_rip_record import EacLogRender

    render = EacLogRender(RipLog(), "0", "", {}, "", None, None, None)
    text, _ = render.render(kernel_link=LinkCheck(kernel_link.READ))
    assert "SATA link" in text
    assert "SATA link" not in render.render()[0]


def test_the_report_write_forwards_the_check(tmp_path: Path) -> None:
    from platterpus.rip_report import write_report

    log_file = tmp_path / "Album.log"
    log_file.write_text("", encoding="utf-8")
    written = write_report(RipLog(), log_file, kernel_link=LinkCheck(kernel_link.READ))
    assert written is not None
    assert (
        json.loads(written.read_text(encoding="utf-8"))["kernel_link"]["state"]
        == "read"
    )
