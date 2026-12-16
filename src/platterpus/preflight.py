# SPDX-License-Identifier: GPL-3.0-only
"""Preflight ("doctor") checks — a first-pass test of the rip environment.

Everything the rip pipeline needs is exercised here EXCEPT the disc read
itself, so the whole thing runs with **no CD in the drive**:

  * the Distrobox -> ``~/.local/bin/cyanrip`` routing actually reaches cyanrip
    (the single most failure-prone link — Critical Rule #3);
  * the optical drive is detected and accessible (a drive lists fine empty);
  * the dependency tools are present at a usable version (reusing the ONE
    dependency subsystem — Critical Rule #6);
  * the host can reach MusicBrainz / the Cover Art Archive / CTDB, and LRCLIB
    when Settings' Lyrics is on (TASKS R352; with it off nothing is sent).

It does not, and cannot, prove a bit-perfect rip — that needs a real disc on
real hardware (the project's standing hardware gate). What it *does* is knock
out the boring environmental failure modes before you ever insert a disc, so a
real run is far more likely to work the first time.

Design notes for the next reader:
  * **Logic lives here, in the package**, so it's unit-testable with injected
    fakes; ``scripts/preflight.py`` and ``platterpus --doctor`` are thin CLIs
    over ``default_context()`` + ``run_preflight()``.
  * **Checks never raise.** A diagnostic that crashes is useless — every check
    catches its own failure and returns a ``CheckResult`` describing it (the
    same fail-safe ethos as the never-raise parsers).
  * **It reuses the real adapters**, it doesn't reimplement probing — so what
    it tests is what the GUI actually does.
"""

from __future__ import annotations

import enum
import os
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from platterpus import composition, diagnostics
from platterpus import config as config_module
from platterpus.adapters import lrclib
from platterpus.adapters.ctdb_client import CTDBClient, CtdbHttpImpl, CtdbLookupError
from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    MusicBrainzQueryError,
)
from platterpus.adapters.rip_backend import (
    RipBackend,
    RipError,
)
from platterpus.config import Config
from platterpus.container_scope import ContainerOwner, Ownership, container_owner
from platterpus.ctdb.toc import DiscToc
from platterpus.deps.manager import DependencyManager
from platterpus.deps.version import parse_version
from platterpus.drive_access import SEVERITY_OK, diagnose_drive_access
from platterpus.drive_profile_store import DriveProfileStore
from platterpus.offset_config import describe_applied_offset, offset_for_drive
from platterpus.paths import LOG_PATH
from platterpus.ripper_identity import identify_from_banner

if TYPE_CHECKING:
    from platterpus.deps.host_setup import HostSetup

# A well-formed MusicBrainz disc id used only to prove the server answers. We
# don't care whether it matches anything: a 404 ("not in DB") still means MB
# is reachable; only a network/parse error means it isn't.
_PROBE_DISC_ID = "arIS30RPWowvwNEqsqdDnZzDGhk-"

# A synthetic, structurally-valid TOC for the CTDB reachability probe. It won't
# be in the database (that's fine) — any answer proves CTDB responded; only a
# CtdbLookupError means the host can't reach it.
_PROBE_TOC = DiscToc(track_offsets=(150, 20000, 40000), leadout=60000)

# Where to ping the Cover Art Archive. We do a plain HTTP reachability check
# here rather than going through the cover_art adapter on purpose: that adapter
# is deliberately "never raises, returns None on any failure", so it CANNOT
# distinguish "service down" from "this release simply has no art" — exactly the
# distinction a reachability probe needs.
_CAA_URL = "https://coverartarchive.org/"


class Status(enum.Enum):
    """Outcome of one check, worst-to-best for the summary verdict."""

    FAIL = "fail"  # a hard blocker — a normal rip cannot work until fixed
    WARN = "warn"  # worth attention, but not a guaranteed blocker
    SKIP = "skip"  # not run (e.g. --no-network)
    OK = "ok"


# Display glyphs and ANSI colours, kept beside the enum so the CLIs render
# consistently. SKIP/OK are quiet; WARN/FAIL stand out.
_SYMBOL: dict[Status, str] = {
    Status.OK: "✓",
    Status.WARN: "!",
    Status.FAIL: "✖",
    Status.SKIP: "–",
}
_ANSI: dict[Status, str] = {
    Status.OK: "32",  # green
    Status.WARN: "33",  # yellow
    Status.FAIL: "31",  # red
    Status.SKIP: "90",  # grey
}


@dataclass(frozen=True)
class CheckResult:
    """The outcome of a single preflight check."""

    name: str
    status: Status
    summary: str  # one-line headline
    detail: str = ""  # optional fuller explanation (multi-line ok)
    hint: str = ""  # optional "what to do about it"
    always_show_detail: bool = False  # the drive report shows its detail when OK too


@dataclass
class PreflightContext:
    """The constructed pieces a preflight run probes through.

    Built once by ``default_context()`` (mirroring app.py's composition root)
    or assembled with fakes by tests. Holding them in one object keeps
    ``run_preflight()`` free of construction concerns.
    """

    cfg: Config
    backend: RipBackend
    backend_name: str
    mb_client: MusicBrainzClient
    ctdb_client: CTDBClient
    dependency_manager: DependencyManager


# --- Composition root (mirrors app.py) -------------------------------------


def default_context(cfg: Config | None = None) -> PreflightContext:
    """Build the real adapters exactly as app.py does, for a live run.

    Both this and app.py go through the shared composition root
    (`platterpus.composition`) for the backend + MusicBrainz client, so the
    `--doctor` diagnostic probes exactly what the GUI would construct.
    Construction does no I/O (no network, no subprocess), so this is safe to
    call before any check runs. `cfg` is injectable so tests don't touch the
    real config file.
    """
    cfg = cfg if cfg is not None else config_module.load()
    backend, backend_name = composition.build_backend(cfg)
    mb_client = composition.build_musicbrainz_client()
    ctdb_client = CtdbHttpImpl()
    dependency_manager = DependencyManager()

    return PreflightContext(
        cfg=cfg,
        backend=backend,
        backend_name=backend_name,
        mb_client=mb_client,
        ctdb_client=ctdb_client,
        dependency_manager=dependency_manager,
    )


# --- Individual checks (each NEVER raises) ---------------------------------


def check_settings(cfg: Config) -> CheckResult:
    """Echo back the settings that shape a rip, so the user can eyeball them."""
    # Per drive since 2026-11-12: the values are listed by the read-offset check.
    offset = (
        "per drive (see Read offset below)"
        if cfg.override_read_offset
        else "not applied (the Apply tick-box is off)"
    )
    detail = "\n".join(
        [
            "backend:        cyanrip",
            f"output dir:     {cfg.output_dir}",
            f"read offset:    {offset}",
            f"cover art:      {cfg.cover_art}",
            f"CTDB verify:    {'on' if cfg.ctdb_verify_after_rip else 'off'}",
        ]
    )
    return CheckResult(
        "Configuration",
        Status.OK,
        f"backend=cyanrip, output={cfg.output_dir}",
        detail=detail,
    )


def _is_writable(path: Path) -> bool:
    return os.access(path, os.W_OK)


def check_output_dir(
    cfg: Config, *, is_writable: Callable[[Path], bool] = _is_writable
) -> CheckResult:
    """Confirm rips can actually be written to the configured output location.

    The output dir itself may not exist yet (created on first rip); we walk up
    to the nearest existing ancestor and check *that* is writable.
    """
    target = Path(cfg.output_dir).expanduser()
    probe = target
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        writable = is_writable(probe)
    except OSError as exc:  # extremely unlikely, but a diagnostic never crashes
        return CheckResult(
            "Output location",
            Status.FAIL,
            f"could not test {probe}",
            detail=str(exc),
        )
    if writable:
        return CheckResult("Output location", Status.OK, f"writable ({target})")
    return CheckResult(
        "Output location",
        Status.FAIL,
        f"not writable: {probe}",
        hint="Pick a different output folder in Settings, or fix its permissions.",
    )


def _fmt_version(version: tuple[int, ...] | None) -> str:
    return ".".join(str(n) for n in version) if version else "present"


def check_dependencies(manager: DependencyManager) -> CheckResult:
    """Run the ONE dependency subsystem and summarise presence + versions.

    **Bounded by the app's own deadline** (2026-09-28). This ran ``check_all()``
    with no deadline, so a wedged ripping container held ``--doctor`` for every
    probe's own timeout in turn — minutes, with nothing printed — while the GUI's
    check stopped at `CHECK_DEADLINE_S`. It now passes the same deadline, read at
    call time, and a check that stopped early says which tools it did not reach:
    those are neither present nor missing, so they are never counted as either
    and the line is never "all present".
    """
    from platterpus.deps import manager as dep_manager

    try:
        report = manager.check_all(deadline_s=dep_manager.CHECK_DEADLINE_S)
    except Exception as exc:  # noqa: BLE001 — diagnostic must not crash
        return CheckResult(
            "Dependencies", Status.FAIL, "dependency probe failed", detail=str(exc)
        )

    ok_lines = [
        f"  ✓ {spec.display_name}: {_fmt_version(report.ok_versions.get(spec.dep_id))}"
        for spec in report.ok
    ]
    missing_required = [m for m in report.missing if not m.spec.optional]
    missing_optional = [m for m in report.missing if m.spec.optional]
    miss_lines = [
        f"  ✖ {m.spec.display_name}: MISSING"
        + ("" if not m.spec.optional else " (optional)")
        for m in report.missing
    ]
    not_checked = dep_manager.unchecked_names(report)
    unchecked_lines = [f"  ? {name}: NOT CHECKED" for name in not_checked]
    detail = "\n".join([*ok_lines, *miss_lines, *unchecked_lines])
    if not_checked:
        detail += f"\n{dep_manager.describe_unchecked(report)}"

    if missing_required:
        names = ", ".join(m.spec.display_name for m in missing_required)
        return CheckResult(
            "Dependencies",
            Status.FAIL,
            f"{len(missing_required)} required tool(s) missing: {names}",
            detail=detail,
            hint="Run the host-setup wizard (Settings → Run setup again…) "
            "or install the missing tools, then re-run preflight.",
        )
    if not_checked:
        # Before the optional-missing verdict, whose summary begins "all required
        # tools present" — the one thing a check that stopped early cannot say.
        return CheckResult(
            "Dependencies",
            Status.WARN,
            f"check incomplete: {len(not_checked)} tool(s) not checked: "
            f"{', '.join(not_checked)}",
            detail=detail,
            hint="Re-run --doctor in a minute: the first check after a restart "
            "starts the ripping container, which can be slow. If it stops again, "
            "the container is not answering; the ripper and container lines "
            "below say more.",
        )
    if missing_optional:
        names = ", ".join(m.spec.display_name for m in missing_optional)
        return CheckResult(
            "Dependencies",
            Status.WARN,
            f"all required tools present; optional missing: {names}",
            detail=detail,
            hint="Optional tools enable extras (e.g. flac for CTDB decode); "
            "rips work without them.",
        )
    return CheckResult(
        "Dependencies",
        Status.OK,
        f"all {len(report.ok)} dependencies present",
        detail=detail,
    )


def version_banner(raw: str) -> str:
    """Return the line of a ripper's ``-V`` output that actually carries a
    version number — or ``""`` when no line does.

    **Why this isn't just "line 1".** The thing we run is the host export, a
    wrapper that enters the Distrobox container, and a *cold* container makes
    distrobox print its own startup chatter first. ``run_capture`` merges stderr
    into stdout, so line 1 can be that chatter rather than
    ``cyanrip 0.9.3 (release)``. Scanning for the line that has a version in it
    both reports the right string *and* keeps a slow-but-working cold start from
    being mistaken for a broken ripper.

    **Why ``parse_version`` is the recogniser.** It is the dependency
    subsystem's own version parser — the same one ``deps/checks.check_cyanrip``
    runs over this exact ``-V`` output (Critical rule #6: one version parser, not
    a second private regex here). So this check accepts precisely what the
    cyanrip dependency probe accepts; the two can't disagree about whether a
    banner is a banner.

    Like every parser of external output it never raises: unrecognisable text is
    ``""`` (a best-effort answer the caller turns into a FAIL), not an exception.
    """
    for line in raw.splitlines():
        text = line.strip()
        # `parse_version` looks for a dotted numeric token ("0.9.3"), which is
        # what makes error chatter ("cannot connect to Podman", "command not
        # found") distinguishable from a real banner. Verified against cyanrip's
        # own source: `-V` prints "cyanrip <PROJECT_VERSION_STRING> (<vcstag>)",
        # and every release since 0.5 has had a dotted version.
        #
        # Honest limit: chatter that happens to CONTAIN a dotted number (a podman
        # version, a `libcdio.so.19.0` path) would satisfy this. That is why the
        # exit code — checked in the adapter, where it is visible — is the primary
        # guard and this is the second one; a shape check on text cannot decide
        # whether the tool succeeded. (The same weakness in the *dependency*
        # probes is its own open TASKS.md item, not fixed here.)
        if text and parse_version(text) is not None:
            return text
    return ""


def check_backend_build(backend: RipBackend, *, backend_name: str) -> CheckResult:
    """WHICH cyanrip binary the routing chain reaches — fork, upstream, unknown.

    Separate from :func:`check_backend_routing` on purpose: that check answers
    "can we reach a ripper at all", and folding a second question into it would
    make one line mean two things and one status cover both. A user whose
    container is fine but on the wrong build needs a different sentence from a
    user whose container is broken.

    **Never a FAIL.** Upstream cyanrip is a perfectly good ripper — it simply
    cannot report pre-gap length and provenance, sample peak, or per-track
    timings, so the archival log comes out with rows the fork would have filled.
    That is a WARN. An unrecognised build tag is *also* a WARN and not a FAIL,
    because "I could not tell" is not "you are on the wrong build" — the same
    tri-state discipline the log and the report use.

    Exists because the maintainer needs to confirm the container is on the fork
    **before** committing a disc to a rip, rather than discovering it from the
    log afterwards. `--doctor` is where that question belongs.
    """
    try:
        raw = backend.version()
    except Exception:  # noqa: BLE001 — routing already reported this; stay quiet
        return CheckResult(
            f"{backend_name} build",
            Status.WARN,
            "could not read the version banner",
            detail=(
                "The reachability check above reports the real problem; this "
                "check needs a version banner and there was none."
            ),
        )
    banner = version_banner(raw)
    identity = identify_from_banner(banner)
    if identity.kind == "fork":
        return CheckResult(
            f"{backend_name} build",
            Status.OK,
            f"{banner} — the Platterpus fork",
            detail=identity.detail,
        )
    if identity.kind == "stock":
        return CheckResult(
            f"{backend_name} build",
            Status.WARN,
            f"{banner} — unmodified upstream, not the Platterpus fork",
            detail=identity.detail,
            hint=(
                "Rips will work and will be bit-perfect. What is missing is "
                "archival detail: pre-gap length and provenance, sample peak, "
                "and per-track timings. Run Settings → Run setup again… to build "
                "and install the pinned fork — it needs no terminal, keeps the "
                "working upstream binary if the build fails, and verifies the "
                "result identifies as the fork before finishing."
            ),
        )
    return CheckResult(
        f"{backend_name} build",
        Status.WARN,
        f"{banner or '(no banner)'} — build not identified",
        detail=identity.detail,
        hint=(
            "Rips will work. The build tag is not one this version of "
            "Platterpus recognises, so whether it is the fork was not "
            "determined — the rip log will say exactly that rather than guess."
        ),
    )


def check_backend_routing(
    backend: RipBackend, *, backend_name: str, host: HostSetup | None = None
) -> CheckResult:
    """THE Distrobox-routing test: can we actually reach the ripper backend?

    This runs ``~/.local/bin/cyanrip -V``, which enters the Distrobox
    container — so a pass proves the whole host→container→cyanrip chain
    works. (May take a few seconds on a cold container.)

    **What counts as a PASS, and why the bar moved.** A pass means cyanrip
    *answered with a version*: the probe exited 0 — `CyanripImpl.version()` runs
    its ``-V`` with ``strict=True``, so a non-zero exit arrives here as a
    ``RipError`` — **and** its output contains a recognisable version. It used to
    be "the call returned any string at all", which made this check report OK
    while printing whatever the tool said as *the version*: a broken ripper's
    error line, or even the literal ``"(no version output)"`` when it printed
    nothing. That is a false PASS on the single most failure-prone link in the
    app (Critical rule #3) — the worst possible place for one, because the user
    then goes looking for the problem everywhere except where it is, and
    ``--doctor`` exits 0 while the rip cannot work.

    On failure it drills down through the host→container→backend chain so the
    report names *which* link is broken (no Distrobox / no container / not
    installed / not exported / present-but-broken), which is far more
    actionable than a bare "unreachable". `host` is injectable for tests; in
    production it's a real `HostSetup` built lazily only on the failure path.
    """
    try:
        raw = backend.version()
    except RipError as exc:
        detail, hint = _routing_failure_diagnosis(
            backend_name, host, f"backend error: {exc}"
        )
        return CheckResult(
            f"{backend_name} reachable",
            Status.FAIL,
            f"could not run {backend_name}",
            detail=detail,
            hint=hint,
        )
    except Exception as exc:  # noqa: BLE001 — any failure is a routing failure
        detail, hint = _routing_failure_diagnosis(
            backend_name, host, f"backend error: {exc}"
        )
        return CheckResult(
            f"{backend_name} reachable",
            Status.FAIL,
            f"could not run {backend_name}",
            detail=detail,
            hint=hint,
        )
    version = version_banner(raw)
    if not version:
        # Ran, exited 0, but said nothing we can recognise as a version. Treated
        # as a hard blocker on purpose: the whole job of this check is to *prove*
        # the chain reaches cyanrip, and a wrapper that silently no-ops (or a
        # tool that prints an error on a zero exit) looks exactly like this.
        # "Proof" that admits any string is not proof. The raw output is quoted
        # so the user can see what did answer — never hide the evidence.
        # Head and tail, the gap counted: a wrapper's error is its LAST line.
        snippet = (
            diagnostics.bounded_chars(raw.strip(), head=150, tail=150)
            or "(no output at all)"
        )
        detail, hint = _routing_failure_diagnosis(
            backend_name,
            host,
            f"{backend_name} -V printed no recognisable version. It said: {snippet}",
        )
        return CheckResult(
            f"{backend_name} reachable",
            Status.FAIL,
            f"{backend_name} ran but reported no version",
            detail=detail,
            hint=hint,
        )
    return CheckResult(f"{backend_name} reachable", Status.OK, version)


# Standard remediation for any broken link in the provisioning chain.
_WIZARD_HINT = (
    "Run Settings → Run setup again… (or scripts/setup-host.sh) to provision it."
)


def routing_drilldown(backend_name: str, host: HostSetup) -> tuple[str, str]:
    """Pinpoint which link in host→container→backend is broken.

    Returns ``(detail, hint)``. Reuses `HostSetup`'s presence checks so the
    diagnosis matches what the setup wizard would do. Never raises — a broken
    diagnosis must not crash the doctor.
    """
    container = getattr(host, "container", "ripping")
    try:
        if not host.distrobox_present():
            return ("Distrobox is not installed on the host.", _WIZARD_HINT)
        if not host.backend_present():
            return (
                "No container backend (podman/docker) found on the host.",
                _WIZARD_HINT,
            )
        if not host.container_exists():
            return (
                f"The '{container}' Distrobox container does not exist.",
                _WIZARD_HINT,
            )
        in_container, exported = host.cyanrip_in_container, host.cyanrip_exported
        if not in_container():
            return (
                f"{backend_name} is not installed inside the '{container}' container.",
                _WIZARD_HINT,
            )
        if not exported():
            return (
                f"{backend_name} is not exported to ~/.local/bin.",
                _WIZARD_HINT,
            )
        return (
            f"{backend_name} appears installed but its version command failed "
            "— it may be misconfigured.",
            f"Check {LOG_PATH}, or re-run the host-setup wizard.",
        )
    except Exception as exc:  # noqa: BLE001 — the drilldown itself never crashes
        return (f"could not diagnose the backend setup: {exc}", _WIZARD_HINT)


def _routing_failure_diagnosis(
    backend_name: str, host: HostSetup | None, problem: str
) -> tuple[str, str]:
    """Build the (detail, hint) for a failed backend probe, preserving the raw
    error so no information is hidden.

    `problem` is already-rendered text rather than an exception because not every
    routing failure *is* an exception: a probe that exits 0 and prints no version
    fails this check too, and it has no exception to quote (see
    `check_backend_routing`).
    """
    if host is None:
        from platterpus.deps.host_setup import HostSetup
        from platterpus.deps.step_engine import SubprocessRunner

        # HostSetup requires a runner; use the real subprocess-backed one so the
        # drilldown can probe the host (its presence checks are fast shutil.which
        # calls). Without this the doctor crashed here whenever the backend was
        # unreachable — exactly the case it exists to diagnose.
        host = HostSetup(runner=SubprocessRunner())
    detail, hint = routing_drilldown(backend_name, host)
    return (f"{detail}\n({problem})", hint)


def _fmt_offset(offset: int | None) -> str:
    return "?" if offset is None else f"{offset:+d}"


def check_drives(backend: RipBackend) -> CheckResult:
    """Detect optical drives (no disc required) and show their read offsets."""
    try:
        drives = backend.list_drives()
    except Exception as exc:  # noqa: BLE001 — never crash the diagnostic
        return CheckResult(
            "Optical drive detected",
            Status.WARN,
            "could not list drives",
            detail=str(exc),
        )
    if not drives:
        return CheckResult(
            "Optical drive detected",
            Status.WARN,
            "no optical drive found",
            hint="Connect/power on the drive (a disc is NOT needed for "
            "detection). If the backend check above failed, fix that first.",
        )
    lines = [
        f"  {d.device}: {d.vendor} {d.model} (offset {_fmt_offset(d.read_offset)})"
        for d in drives
    ]
    return CheckResult(
        "Optical drive detected",
        Status.OK,
        f"{len(drives)} drive(s) found",
        detail="\n".join(lines),
    )


def check_read_offset(
    cfg: Config,
    *,
    backend_name: str = "cyanrip",
    store: DriveProfileStore | None = None,
) -> CheckResult:
    """Surface the read offset cyanrip will apply, drive by drive.

    The offset is the one setting that silently corrupts a rip if it's wrong.
    cyanrip needs it every run (``-s``); it reads no config file of its own.
    Since 2026-11-12 each drive keeps its own, in its profile, and the one rule
    that decides what a rip applies is ``offset_config.offset_for_drive`` — this
    check asks it for every saved drive rather than restating it. ``store`` is
    injectable for tests; left out, the saved profiles are loaded (a read that
    never raises). Never raises.
    """
    del backend_name  # cyanrip is the sole backend; kept for signature parity
    hint = (
        "cyanrip needs a read offset to rip bit-perfectly — set it in the "
        "drive-setup wizard (Settings → Set up drive…), which "
        "looks it up from the AccurateRip drive list or takes it by hand, once "
        "for each drive, and keep “Apply this read offset to every rip” ticked."
    )
    if not cfg.override_read_offset:
        # No offset reaches cyanrip on any drive (not bit-perfect).
        return CheckResult(
            "Read offset", Status.WARN, "no read offset configured", hint=hint
        )
    try:
        loaded = store if store is not None else DriveProfileStore.load()
    except Exception as exc:  # noqa: BLE001 — never crash the diagnostic
        return CheckResult(
            "Read offset", Status.WARN, "could not read the saved drives", str(exc)
        )
    profiles = loaded.all()
    moved = loaded.global_offset_moved
    lines: list[str] = []
    for profile in profiles:
        if profile.offset is None:
            continue
        decision = offset_for_drive(profile.offset, apply_offsets=True)
        name = f"{profile.vendor} {profile.model}".strip() or profile.fingerprint
        lines.append(f"  {name}: {describe_applied_offset(decision)}")
    if not moved:
        # The single offset of older versions has not been handed to a drive
        # yet: that happens when the app next starts with a drive selected.
        lines.append(
            f"  (older versions' single offset, {cfg.read_offset:+d}, goes to "
            "the drive selected when Platterpus next starts, unless a drive "
            "above already holds it)"
        )
    if not lines:
        return CheckResult(
            "Read offset",
            Status.WARN,
            "no drive has a read offset saved yet",
            hint=hint,
        )
    return CheckResult(
        "Read offset",
        Status.OK,
        "per drive (applied as cyanrip's -s)",
        detail="\n".join(lines),
    )


def check_ripper_wrapper_exits(
    *, run_probe: Callable[[], object] | None = None
) -> CheckResult:
    """Does the host-exported ripper wrapper EXIT when cyanrip does?

    **This check exists because two consecutive rig mornings produced zero
    rips** — 2026-08-26 and 2026-08-27 — and neither failed at ripping. Both
    ended mid-probe at the ripper banner: `~/.local/bin/cyanrip --version`
    printed its version in full and then did not return, until a 60-second
    `timeout` killed it (exit 137). The cyanrip fork established three
    independent ways that the hang is not in cyanrip (their round-15 lap 1 §2),
    the strongest being that *our own* installer reads the banner through a
    command substitution, which blocks until the child exits and demonstrably
    returned.

    Their ask was three shell commands for the maintainer to run. `CLAUDE.md`:
    *never hand back an instruction file* — every "now run this, then run that"
    is a thing the software was supposed to do. So the app runs them.

    **A hang here is a WARN, not a FAIL, and that is a deliberate line.** The
    app's own invocations pipe their I/O and are not affected — `--doctor`
    reaching this check at all proves the routing works, because
    `check_backend_routing` above ran the wrapper successfully. What a hang
    breaks is *anything invoking the export from an interactive shell*, which is
    a real and diagnosable problem but not a blocker on ripping. Calling it a
    blocker would stop a rig that can, in fact, rip.

    `NOT_DETERMINED` is reported as SKIP rather than OK: a wrapper we could not
    test is not a working wrapper.
    """
    from platterpus.deps import ripper_wrapper_probe

    probe = run_probe or ripper_wrapper_probe.probe
    try:
        report = probe()
    except Exception as exc:  # noqa: BLE001 — a diagnostic must not crash the doctor
        return CheckResult(
            "Ripper wrapper exits",
            Status.SKIP,
            "could not run the wrapper probe",
            detail=str(exc),
        )
    verdict = getattr(report, "verdict", None)
    summary = getattr(report, "summary", "")
    detail = ripper_wrapper_probe.render(report)  # type: ignore[arg-type]  # duck-typed
    if verdict is ripper_wrapper_probe.Verdict.EXITS:
        return CheckResult("Ripper wrapper exits", Status.OK, summary)
    if verdict is ripper_wrapper_probe.Verdict.HANGS:
        return CheckResult(
            "Ripper wrapper exits",
            Status.WARN,
            summary,
            detail=detail,
            hint=(
                "Ripping is unaffected — the app pipes its I/O. Redirect stdin "
                "when calling the export by hand: "
                "`~/.local/bin/cyanrip --version < /dev/null`."
            ),
        )
    return CheckResult(
        "Ripper wrapper exits",
        Status.SKIP,
        summary or "not determined",
        detail=detail,
    )


def check_container_owner(owner: ContainerOwner | None = None) -> CheckResult:
    """Name the app or terminal the ``ripping`` container belongs to.

    A container whose monitor lives inside an app's or terminal's systemd unit
    dies when that unit ends, taking any rip in it (2026-09-23, section F). From
    0.6.59 a container Platterpus starts gets its own scope; one started from a
    terminal, or by an older Platterpus, still belongs to that starter.
    """
    found = owner if owner is not None else container_owner()
    name = "Container owner"
    if found.ownership is Ownership.OWN_SCOPE:
        return CheckResult(
            name,
            Status.OK,
            "its own scope: closing a window or terminal will not stop it",
        )
    if found.ownership is Ownership.NOT_RUNNING:
        return CheckResult(
            name,
            Status.OK,
            "not running; Platterpus starts it in its own scope when needed",
        )
    if found.ownership is Ownership.UNKNOWN:
        return CheckResult(
            name, Status.WARN, "could not tell which app owns the container"
        )
    who = found.app or found.unit
    return CheckResult(
        name,
        Status.WARN,
        f"belongs to {who}: if that ends, the container stops and a rip in it is killed",
        detail=f"monitor pid {found.pid}, unit {found.unit}",
        hint="Close Platterpus and that app or terminal, run `distrobox stop -Y ripping`, "
        "then open Platterpus again: the container it starts gets its own scope.",
    )


def check_drive_access(
    *, diagnose: Callable[[], object] = diagnose_drive_access
) -> CheckResult:
    """Check the drive device node is present and readable (permissions)."""
    try:
        diag = diagnose()
    except Exception as exc:  # noqa: BLE001 — a failed check is a WARN row, never a crashed doctor
        return CheckResult(
            "Drive access",
            Status.WARN,
            "could not diagnose drive access",
            detail=str(exc),
        )
    if getattr(diag, "severity", None) == SEVERITY_OK:
        return CheckResult("Drive access", Status.OK, getattr(diag, "summary", "ok"))
    return CheckResult(
        "Drive access",
        Status.WARN,
        getattr(diag, "summary", "drive not accessible"),
        detail=getattr(diag, "detail", ""),
        hint=getattr(diag, "fix_command", "") or "",
    )


def check_musicbrainz(
    mb_client: MusicBrainzClient, *, disc_id: str = _PROBE_DISC_ID
) -> CheckResult:
    """Prove the host can reach MusicBrainz (needed to identify discs)."""
    try:
        releases = mb_client.releases_by_disc_id(disc_id)
    except MusicBrainzQueryError as exc:
        return CheckResult(
            "MusicBrainz reachable",
            Status.WARN,
            "could not reach MusicBrainz",
            detail=str(exc),
            hint="Identified rips need MusicBrainz; unknown-disc rips still "
            "work, and the GUI tags them from this host-side lookup.",
        )
    except Exception as exc:  # noqa: BLE001 — a failed check is a WARN row, never a crashed doctor
        return CheckResult(
            "MusicBrainz reachable",
            Status.WARN,
            "MusicBrainz probe failed",
            detail=str(exc),
        )
    return CheckResult(
        "MusicBrainz reachable",
        Status.OK,
        f"reachable ({len(releases)} release(s) for the probe disc id)",
    )


def check_cover_art_archive(
    *,
    opener: Callable[..., Any] = urllib.request.urlopen,  # returns a urlopen-style CM
    url: str = _CAA_URL,
) -> CheckResult:
    """Prove the host can reach the Cover Art Archive (embedded cover art)."""
    try:
        with opener(url, timeout=10) as resp:
            code = getattr(resp, "status", 200)
        return CheckResult(
            "Cover Art Archive reachable", Status.OK, f"reachable (HTTP {code})"
        )
    except urllib.error.HTTPError as exc:
        # The server answered (even a 4xx/5xx) — that's "reachable".
        return CheckResult(
            "Cover Art Archive reachable", Status.OK, f"reachable (HTTP {exc.code})"
        )
    except (urllib.error.URLError, OSError) as exc:
        return CheckResult(
            "Cover Art Archive reachable",
            Status.WARN,
            "could not reach the Cover Art Archive",
            detail=str(exc),
            hint="Cover art is fetched after a rip; rips still succeed without it.",
        )
    except Exception as exc:  # noqa: BLE001 — a failed check is a WARN row, never a crashed doctor
        return CheckResult(
            "Cover Art Archive reachable",
            Status.WARN,
            "cover-art probe failed",
            detail=str(exc),
        )


def check_ctdb(ctdb_client: CTDBClient, *, toc: DiscToc = _PROBE_TOC) -> CheckResult:
    """Prove the host can reach CTDB (an optional second verification path)."""
    try:
        result = ctdb_client.lookup(toc)
    except CtdbLookupError as exc:
        return CheckResult(
            "CTDB reachable",
            Status.WARN,
            "could not reach CTDB",
            detail=str(exc),
            hint="CTDB verify is optional; rips work without it.",
        )
    except Exception as exc:  # noqa: BLE001 — a failed check is a WARN row, never a crashed doctor
        return CheckResult(
            "CTDB reachable", Status.WARN, "CTDB probe failed", detail=str(exc)
        )
    state = "in DB" if result.in_database else "not in DB (expected for the probe)"
    return CheckResult("CTDB reachable", Status.OK, f"reachable ({state})")


def check_lrclib(cfg: Config, *, fetcher: lrclib.Fetcher | None = None) -> CheckResult:
    """Prove the host can reach LRCLIB, asked only with Lyrics on (TASKS R352).

    The opt-in reaches ``--doctor`` too: with the setting off, nothing is sent
    and the row says why. The request is the adapter's (Critical rule 1)."""
    name = "LRCLIB reachable"
    if not cfg.fetch_lyrics:
        return CheckResult(name, Status.SKIP, "skipped (Lyrics is off in Settings)")
    answered, detail = lrclib.probe(fetcher)
    if answered:
        return CheckResult(name, Status.OK, f"reachable ({detail})")
    return CheckResult(
        name,
        Status.WARN,
        "could not reach LRCLIB",
        detail=detail,
        hint="Lyrics are looked up after a rip; rips still succeed without them.",
    )


# --- Orchestration ---------------------------------------------------------

# The network checks, by name, so --no-network can emit SKIPs for them.
_NETWORK_CHECK_NAMES = (
    "MusicBrainz reachable",
    "Cover Art Archive reachable",
    "CTDB reachable",
    "LRCLIB reachable",
)


def run_preflight(
    ctx: PreflightContext,
    *,
    network: bool = True,
    on_result: Callable[[CheckResult], None] | None = None,
) -> list[CheckResult]:
    """Run every check in order; return all results.

    `on_result`, if given, is called as each result lands — the CLIs use it to
    stream progress (some checks take a second or two), so the terminal never
    looks frozen.
    """
    results: list[CheckResult] = []

    def emit(result: CheckResult) -> None:
        results.append(result)
        if on_result is not None:
            on_result(result)

    emit(check_settings(ctx.cfg))
    emit(check_output_dir(ctx.cfg))
    emit(check_dependencies(ctx.dependency_manager))
    emit(check_backend_routing(ctx.backend, backend_name=ctx.backend_name))
    emit(check_backend_build(ctx.backend, backend_name=ctx.backend_name))
    emit(check_drives(ctx.backend))
    emit(check_read_offset(ctx.cfg, backend_name=ctx.backend_name))
    from platterpus import __version__, drive_report  # R137: drive_report imports us

    emit(drive_report.check_drive_report(app_version=__version__))
    # After the routing check, deliberately: this probe only makes sense once we
    # know the wrapper can be reached at all, and its own bounded deadlines are
    # the reason a hang here costs seconds rather than the whole doctor run.
    emit(check_ripper_wrapper_exits())
    # After the probes above, which may have started the container: by now it is
    # running if it can run, so its owner is the one a rip would depend on.
    emit(check_container_owner())
    emit(check_drive_access())
    if network:
        emit(check_musicbrainz(ctx.mb_client))
        emit(check_cover_art_archive())
        emit(check_ctdb(ctx.ctdb_client))
        emit(check_lrclib(ctx.cfg))
    else:
        for name in _NETWORK_CHECK_NAMES:
            emit(CheckResult(name, Status.SKIP, "skipped (--no-network)"))
    return results


def summarize(results: list[CheckResult]) -> dict[Status, int]:
    """Count results by status."""
    counts: dict[Status, int] = {s: 0 for s in Status}
    for r in results:
        counts[r.status] += 1
    return counts


def exit_code(results: list[CheckResult]) -> int:
    """0 when nothing is a hard blocker (FAIL); 1 otherwise."""
    return 1 if any(r.status is Status.FAIL for r in results) else 0


# --- Rendering -------------------------------------------------------------


def _paint(text: str, status: Status, *, color: bool) -> str:
    if not color:
        return text
    return f"\033[{_ANSI[status]}m{text}\033[0m"


def format_line(result: CheckResult, *, color: bool = False) -> str:
    """One status line: ``[✓] Name — summary``."""
    glyph = _paint(_SYMBOL[result.status], result.status, color=color)
    return f"[{glyph}] {result.name} — {result.summary}"


def format_details(results: list[CheckResult]) -> str:
    """The detail/hint blocks for any non-OK, non-SKIP result (for the footer)."""
    blocks: list[str] = []
    for r in results:
        if r.status in (Status.OK, Status.SKIP) and not r.always_show_detail:
            continue
        lines = [f"{_SYMBOL[r.status]} {r.name}: {r.summary}"]
        if r.detail:
            lines.extend(f"    {line}" for line in r.detail.splitlines())
        if r.hint:
            lines.append(f"    → {r.hint}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def format_summary(results: list[CheckResult], *, color: bool = False) -> str:
    """The final verdict line."""
    counts = summarize(results)
    verdict_status = (
        Status.FAIL
        if counts[Status.FAIL]
        else Status.WARN
        if counts[Status.WARN]
        else Status.OK
    )
    verdict = (
        "NOT ready — fix the blocker(s) above"
        if counts[Status.FAIL]
        else "ready (review warnings)"
        if counts[Status.WARN]
        else "ready"
    )
    head = (
        f"{counts[Status.OK]} OK, {counts[Status.WARN]} warning(s), "
        f"{counts[Status.FAIL]} blocker(s)"
    )
    return _paint(f"Preflight: {head} — {verdict}", verdict_status, color=color)
