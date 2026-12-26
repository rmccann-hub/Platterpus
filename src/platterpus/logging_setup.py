"""Logging configuration for the GUI.

Call `configure_logging()` once at startup (from `app.main`). After that,
every module that does `logging.getLogger(__name__).info(...)` writes to
three destinations:

  1. A rotating file at `LOG_PATH` — INFO by default, DEBUG when the
     "Debug logging" setting is on (`set_debug_logging`). The always-on,
     cross-session catch-all for problems with no rip folder to attach to.
  2. The console (INFO and up, configurable). A record may carry a shorter
     rendering for the terminal (:func:`console_summary`); the file and the
     buffer always keep the full message.
  3. An in-memory `SessionLogBuffer` — **always DEBUG**, independent of the
     toggle. It's the sole source for the `.platterpus.json` rip report's
     embedded log, so that per-album debug record is always fully verbose
     (it lives only in memory and is bounded, so DEBUG here is free).

Modules MUST NOT add their own handlers or call `logging.basicConfig` —
configuration is centralized here per CLAUDE.md's "Log with the `logging`
module, not `print`" rule. New code that wants extra detail just logs at
DEBUG: it always reaches the rip report, and reaches log.txt when the
Debug-logging setting is on.
"""

from __future__ import annotations

import logging
from datetime import datetime
from logging.handlers import RotatingFileHandler
from typing import Final

from platterpus.log_buffer import SessionLogBuffer, set_session_buffer
from platterpus.paths import LOG_DIR, LOG_PATH, OLD_LOG_DIR

# Rotation policy. Five backups of 1 MiB each keeps a useful history
# (~5 MiB total) without growing unbounded on long-running sessions.
# 8 MiB x 10 = a ~88 MiB retained window, raised from 1 MiB x 5 (~6 MiB) after the
# maintainer asked whether the 1 MiB split was sound. It was not, and the measurement
# is why: ONE 14-track rip writes enough that a handful of sessions evicted the
# oldest file, and rotation is BY SIZE ALONE — not per session, not per version — so
# the eviction is silent and the file that scrolls away is the one holding the rip
# you are trying to diagnose. Three of the four log files the maintainer uploaded
# were exactly 1 MiB, i.e. full, which is the tell.
#
# Text compresses and disks are large; a diagnosis you cannot reconstruct is the
# expensive thing. Paired with the report's own 256 KiB embedded-log budget
# (rip_report._MAX_EMBEDDED_LOG_BYTES), which stops the per-album JSON growing to
# 1.5 MB the way it had.
_LOG_MAX_BYTES: int = 8 * 1_048_576
_LOG_BACKUP_COUNT: int = 10

# Format chosen to be greppable by tail/less without being noisy in the
# console pane. Module name (%(name)s) makes it easy to track which
# subsystem emitted a line.
_LOG_FORMAT: str = "%(asctime)s %(levelname)s %(name)s: %(message)s"

# Sentinel attribute set on the root logger after configure_logging()
# runs once, so repeated imports during tests or re-entries don't pile
# up duplicate handlers.
_CONFIGURED_ATTR: str = "_platterpus_configured"
# Tag the file handler so `set_debug_logging()` can find it again after
# configure_logging() returns (handlers are otherwise anonymous).
_FILE_HANDLER_ATTR: str = "_platterpus_file_handler"
# Same idea for the in-memory session buffer (embedded in the rip report).
_BUFFER_HANDLER_ATTR: str = "_platterpus_buffer_handler"


#: The ``LogRecord`` attribute a caller sets, through ``extra=``, to give the
#: TERMINAL a shorter line for the same event. Namespaced so it cannot collide with
#: a standard record attribute or another library's ``extra``.
CONSOLE_SUMMARY_ATTR: Final[str] = "platterpus_console_summary"


def console_summary(text: str) -> dict[str, str]:
    """The ``extra=`` for a record whose terminal line should read ``text``.

    **Why a record can say two things.** The log file is the diagnostic record and
    must keep everything — `CLAUDE.md` requires the exact argv of every dependency
    we spawn. The terminal is what a person is reading while `--install-ripper`
    runs, and there the same record was the whole of a multi-line ``sh -c`` build
    script, escaped onto one enormous line, between the progress rows. Both needs
    are real and they are separable: one record, the full text for the file and
    the session buffer, this summary for the console handler only. Nothing is
    dropped — the file line is unchanged.
    """
    return {CONSOLE_SUMMARY_ATTR: text}


class _OffsetFormatter(logging.Formatter):
    """Local time with its UTC offset: ``2026-11-25 14:20:09,585-0500`` (TASKS R168).

    **Why.** The log's clock was local time with nothing saying which: the
    cyanrip fork, reading the owner's log of 2026-11-25, had to work out that it
    was UTC−5 before it could line our lines up with its own UTC records (its
    round 43 lap 1 S37). The offset follows the milliseconds with no space, so a
    reader splitting a line on spaces finds the same fields as before.
    """

    def formatTime(  # noqa: N802 — logging's own method name
        self, record: logging.LogRecord, datefmt: str | None = None
    ) -> str:
        local = datetime.fromtimestamp(record.created).astimezone()
        return f"{local:%Y-%m-%d %H:%M:%S},{int(record.msecs):03d}{local:%z}"


class _ConsoleFormatter(_OffsetFormatter):
    """The console's formatter: a record's :func:`console_summary` if it has one.

    Formats a COPY of the record rather than editing it. Handlers share one record
    object and the file handler may format it after this one, so changing
    ``record.msg`` here would put the summary in the file too — the one place it
    must not replace the full text.
    """

    def format(self, record: logging.LogRecord) -> str:
        summary = getattr(record, CONSOLE_SUMMARY_ATTR, None)
        if not isinstance(summary, str) or not summary:
            return super().format(record)
        shown = logging.makeLogRecord(record.__dict__)
        shown.msg = summary
        shown.args = None
        return super().format(shown)


class _BannerRotatingFileHandler(RotatingFileHandler):
    """A ``RotatingFileHandler`` that stamps an app+version banner at the top of
    every file it writes — the initial ``log.txt`` at each session start AND every
    rotated backup.

    Why: a log excerpt is often the only thing in a bug report, and a *rotated*
    backup (``log.txt.3``) could otherwise carry no clue which Platterpus version
    produced it. Writing the banner on open and after each rollover guarantees
    every physical log file says its version (maintainer's ask). This is a
    standard logging pattern (override ``doRollover``), not metaprogramming.
    """

    def __init__(self, *args: object, banner: str, **kwargs: object) -> None:
        # Store the banner before super().__init__ opens the stream, so the very
        # first _write_banner() below has it.
        self._banner: str = banner
        super().__init__(*args, **kwargs)  # type: ignore[arg-type]
        self._write_banner()

    def _write_banner(self) -> None:
        """Write the version banner to the current stream. Best-effort — a logging
        handler must never crash the app, so an I/O error is swallowed (the next
        real log line still lands; only the cosmetic header is lost)."""
        try:
            if self.stream is not None:
                self.stream.write(self._banner + "\n")
                self.stream.flush()
        except OSError:
            pass

    def doRollover(self) -> None:  # noqa: N802 — RotatingFileHandler override
        # Re-stamp the banner onto the freshly-opened file after each rotation
        # (see the class docstring).
        super().doRollover()
        self._write_banner()


def configure_logging(console_level: int = logging.INFO, debug: bool = False) -> None:
    """Initialize the root logger with a rotating file and a console handler.

    Idempotent: a second call only re-applies the requested verbosity. Safe to
    call before any other module logs (it's the very first thing `app.main`
    does).

    `console_level` controls how chatty the terminal is. The file handler is at
    INFO by default; `debug=True` (the Settings "Debug logging" toggle,
    `Config.debug_logging`) bumps it to DEBUG so a bug report captures every
    probe/subprocess/parse step. Toggle later at runtime with
    `set_debug_logging()`.
    """
    root = logging.getLogger()
    if getattr(root, _CONFIGURED_ATTR, False):
        # Already configured (e.g. a second QApplication in tests) — still
        # honour the requested verbosity.
        set_debug_logging(debug)
        return

    # An older version's log and histories, brought into the one folder BEFORE the
    # log file is opened, so the history goes on instead of starting again (R442).
    # Imported here: `old_places` is needed once per start and by nothing else.
    from platterpus import old_places

    brought = old_places.bring_old_logs(new=LOG_DIR)

    # Root captures everything; per-handler levels do the filtering.
    root.setLevel(logging.DEBUG)

    formatter = _OffsetFormatter(_LOG_FORMAT)

    # The banner every log file is stamped with (session start + each rollover),
    # so any excerpt — even a rotated backup — says which build wrote it. Built
    # here (not import-time) so it reflects the running version/build. Kept cheap
    # and dependency-light; build_fingerprint() just reads a constant/generated
    # file and never raises.
    from platterpus import __version__
    from platterpus.build_info import build_fingerprint

    banner = f"──── Platterpus {__version__} (build {build_fingerprint()}) ────"

    # A LOG THAT CANNOT BE WRITTEN MUST NOT KEEP THE APP FROM STARTING. Downloads is
    # a person's own folder: it can be read-only or on a full disk, which the hidden
    # folder used until R442 hardly ever was. The terminal and the in-memory log
    # still work, and both say so.
    file_handler: logging.Handler | None = None
    no_file = ""
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        file_handler = _BannerRotatingFileHandler(
            LOG_PATH,
            maxBytes=_LOG_MAX_BYTES,
            backupCount=_LOG_BACKUP_COUNT,
            encoding="utf-8",
            banner=banner,
        )
    except OSError as exc:
        no_file = f"no log file: {LOG_PATH} could not be opened ({exc})"
    if file_handler is not None:
        file_handler.setLevel(logging.DEBUG if debug else logging.INFO)
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(console_level)
    # The console's own formatter, so a record can give the terminal a short line
    # while the file keeps the full one (see `console_summary`).
    console_handler.setFormatter(_ConsoleFormatter(_LOG_FORMAT))

    # In-memory session buffer: ALWAYS DEBUG, independent of the file handler and
    # the Debug-logging toggle. Rationale: this buffer is the SOLE source for the
    # `.platterpus.json` report's embedded log, whose whole job is to be "verbose
    # enough to debug a rip from alone." It lives only in memory (no second file
    # on disk) and is bounded (see SessionLogBuffer's record cap), so capturing
    # DEBUG here is free. Pinning it to the file handler's level meant a
    # default-settings bug report shipped a JSON missing every subprocess/probe/
    # parse DEBUG line — the "not verbose enough" gap. The report is now always
    # fully verbose; the toggle below governs only how chatty log.txt is on disk.
    buffer_handler = SessionLogBuffer()
    buffer_handler.setLevel(logging.DEBUG)
    buffer_handler.setFormatter(formatter)

    root.addHandler(console_handler)
    root.addHandler(buffer_handler)

    # Quiet third-party libraries that log chatter at INFO/DEBUG. musicbrainzngs
    # emits ~40 "in <ws2:artist>, uncaught attribute type-id" lines per release
    # lookup (harmless XML-schema notes) — they flooded both log.txt and the
    # rip report's embedded debug log (real rip: 40+ noise lines). Pin it to
    # WARNING so our own DEBUG stays readable; a real MB error still shows.
    logging.getLogger("musicbrainzngs").setLevel(logging.WARNING)

    # Remember the file + buffer handlers so the runtime toggle can re-level
    # both, and expose the buffer to the report builder.
    setattr(root, _FILE_HANDLER_ATTR, file_handler)
    setattr(root, _BUFFER_HANDLER_ATTR, buffer_handler)
    set_session_buffer(buffer_handler)
    # Mark configured so subsequent calls bail out early.
    setattr(root, _CONFIGURED_ATTR, True)
    # Said now that there is a log to say it in.
    if said := brought.line(OLD_LOG_DIR, LOG_DIR):
        logging.getLogger(__name__).info("%s", said)
    if no_file:
        logging.getLogger(__name__).error("%s", no_file)


def set_debug_logging(enabled: bool) -> None:
    """Raise/lower the FILE log's verbosity at runtime (the Settings toggle).

    DEBUG when enabled, INFO otherwise; the console level is left alone. A
    no-op if logging hasn't been configured yet (configure_logging applies the
    initial level itself).
    """
    root = logging.getLogger()
    file_handler = getattr(root, _FILE_HANDLER_ATTR, None)
    if file_handler is None:
        return
    file_handler.setLevel(logging.DEBUG if enabled else logging.INFO)
    # The in-memory buffer is deliberately NOT re-leveled here: it stays at DEBUG
    # always (set in configure_logging) so the `.platterpus.json` report is the
    # fully-verbose per-album record regardless of this toggle — which now governs
    # only log.txt's on-disk verbosity.
    logging.getLogger(__name__).info(
        "debug logging %s", "ENABLED" if enabled else "disabled"
    )
