"""The window's half of TASKS R254: check the SATA link for each finished rip.

**Why** (the owner, 2026-12-13, after two link resets that day): a rip whose
reads the kernel interrupted with a SATA link reset can read differently, and
without a word in the rip's own records that difference is put down to the
disc. ``platterpus.kernel_link`` reads the kernel's log for the rip's window and
words it; this mixin runs that read once per finished rip and writes the answer
into the album's report (``kernel_link``) and its EAC-layout log (a ``SATA
link`` line).

**Off the GUI thread.** ``journalctl`` is a process, bounded at 20 s; it runs
on a post-rip daemon through the window's one launcher
(``RipMixin._launch_post_rip_daemon``), which carries the rip generation, so a
check that lands after the next Start still writes into its own album's
records and never into the next one's. It feeds no verification gate: a check
of the host, not of the rip's files, must not hold up the library move.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from platterpus import kernel_link

if TYPE_CHECKING:
    from collections.abc import Callable

    from platterpus.ui.post_rip_record import PostRipRecord

log = logging.getLogger(__name__)


class KernelLinkMixin:
    """Starts the link check at a rip's finish, and lands it in that rip's records."""

    if TYPE_CHECKING:
        _rip_generation: int
        _post_rip_records: dict[int, PostRipRecord]
        kernel_link_checked: object

        def _post_rip_record(
            self, generation: int | None = None
        ) -> PostRipRecord | None: ...

        def _launch_post_rip_daemon(
            self,
            compute: Callable[[Callable[[], bool]], object],
            signal: object,
            thread_attr: str,
            gate: str | None = None,
        ) -> object: ...

        def _record_post_rip_result(
            self, generation: int, attribute: str, value: object
        ) -> None: ...

        def _rewrite_eac_log_with_ctdb(
            self, generation: int, result: object
        ) -> None: ...

    def _start_kernel_link_check(self, device: str) -> None:
        """Read the kernel's log for the rip that just finished. GUI thread; quick.

        ``device`` is the drive the rip read (its ``-d``). The window is the
        album record's own (``rip_window``, set at finish), so the check reads
        exactly this rip's time. A record with no window (a report written
        outside a rip) is left alone: there is no rip time to check.
        """
        record = self._post_rip_record()
        window = record.rip_window if record is not None else None
        if window is None:
            log.info("no rip window recorded, so the SATA link is not checked")
            return
        start, end = window

        def compute(_still_current: Callable[[], bool]) -> object:
            # On the daemon: a bounded journalctl read, no Qt. A check of a past
            # rip is still that rip's, so it is not dropped when a new one starts.
            return kernel_link.check_rip_window(start, end, device)

        self._launch_post_rip_daemon(
            compute, self.kernel_link_checked, "_kernel_link_thread"
        )

    def _on_kernel_link_checked(self, generation: int, check: object) -> None:
        """Land a link check in its own album's report and EAC-layout log.

        GUI thread (a queued signal). Logged at WARNING when the kernel logged a
        link error, so the session log carries it too; the EAC-layout log is
        written again through the same path CTDB's answer takes (it keeps CTDB's
        answer if it already landed), and the report is rewritten.
        """
        if not isinstance(check, kernel_link.LinkCheck):
            return
        sentence = kernel_link.link_sentence(check)
        if check.errors:
            log.warning("SATA link during the rip: %s", sentence)
        else:
            log.info("SATA link during the rip: %s", sentence)
        record = self._post_rip_records.get(generation)
        self._record_post_rip_result(generation, "kernel_link", check)
        if record is not None:
            self._rewrite_eac_log_with_ctdb(generation, record.ctdb)

    def _rip_device_for_link_check(self) -> str:
        """The drive the finished rip read (its ``-d``), or "" when not known."""
        params = getattr(self, "_active_rip_params", None)
        drive = getattr(params, "drive", "")
        return drive if isinstance(drive, str) else ""
