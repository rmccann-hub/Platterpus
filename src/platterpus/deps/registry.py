"""Declarative dependency registry.

Every dependency the GUI needs is a `DependencySpec` in `SPECS` below.
The `DependencyManager` iterates `SPECS` to decide what to probe and how
to resolve. Per CLAUDE.md Critical Rule #6, this is the only place
dependencies are enumerated — adding a new dep (an MP3 encoder in P1,
say) is one entry here, no other code changes.

Each spec carries a `tier` label (AUTO/QUEUED/MANUAL), but resolution no longer
cascades on it: the GUI routes a missing dep by `from_setup_wizard` (container
tools → the setup wizard) and `install_command` (packaged deps → the off-thread
PendingInstallsDialog), else the manual-search dialog — see
`ui/main_window_deps._resolve_missing_unified`. `tier` is retained as the
canonical *descriptive* label for how a dep resolves (used in tests as a stable
property, and available to logs/reports); the once-planned manager-driven
cascade — and its now-removed companion `fallback_tiers` field — was TD-3.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum

from platterpus.deps.build_notes import BuildNote, cyanrip_build_note
from platterpus.deps.checks import (
    ProbeResult,
    check_cdparanoia,
    check_cyanrip,
    check_ffmpeg,
    check_flac,
    check_metaflac,
    check_picard_flatpak,
    check_python_pkg,
)
from platterpus.paths import CDPARANOIA_BINARY_DEFAULT, CYANRIP_BINARY_DEFAULT


class Tier(Enum):
    """Resolution tier for a missing dependency (brief P0 #11 a/b/c)."""

    AUTO = "auto"  # tier (a) — silent install after one OK
    QUEUED = "queued"  # tier (b) — Pending Installs dialog
    MANUAL = "manual"  # tier (c) — copyable search string only


@dataclass(frozen=True)
class DependencySpec:
    """One dependency the GUI needs.

    - `dep_id`: short stable identifier (used in logs and reports).
    - `display_name`: human-readable name shown in dialogs.
    - `probe`: a zero-argument callable returning a ProbeResult. Bind
      arguments at spec-construction time (`functools.partial`) so the
      manager can call every probe uniformly.
    - `min_version`: tuple version floor. `(0, 0, 0)` means "any version".
    - `tier`: a descriptive resolution-tier label (AUTO/QUEUED/MANUAL). Routing
      does not key on this (it keys on `from_setup_wizard` / `install_command`);
      it's the human-readable summary of how the dep resolves.
    - `install_command`: argv for the install command (used by AutoInstaller and
      the off-thread install dialog). None for manual-only deps.
    - `search_string`: copyable text for the tier (c) dialog. Phrased
      as a Google-search-friendly query.
    - `description`: one-line explanation shown in the dialog body.
    """

    dep_id: str
    display_name: str
    probe: Callable[[], ProbeResult]
    min_version: tuple[int, ...]
    tier: Tier
    install_command: list[str] | None
    search_string: str
    description: str = ""
    # When True, a missing/outdated probe is informational, not a problem:
    # the launch-time check won't nag or offer to install it, and the
    # summary lists it as "optional, not installed" rather than "missing".
    # Picard is the case in point — handy for unknown discs, not required.
    optional: bool = False
    # When True, this tool is provided by the one-time host-setup WIZARD
    # (Settings → Run setup again…), not a package the user installs by hand —
    # it's installed into the `ripping` container and exported to ~/.local/bin.
    # So when it's missing, the right fix is "run the wizard" (one click, no
    # terminal), NOT the tier-(c) "copy this search string" dialog. The manual
    # dialog offers the wizard for these (the search string stays as a last
    # resort). cyanrip/metaflac/flac/cd-paranoia set this; host packages do not.
    from_setup_wizard: bool = False
    # Optional: a pure function that reads the probe's captured output and says
    # WHICH BUILD of the tool is installed. A version number cannot answer that
    # for cyanrip — the Platterpus fork keeps upstream's version string byte for
    # byte, deliberately — so without this the dependency dialog showed a bare
    # "cyanrip 0.9.3" that was equally consistent with the fork and with stock.
    # Only cyanrip needs one today; the field exists so a second such tool is a
    # registry entry rather than a special case in the UI (Critical rule #6).
    build_note: Callable[[ProbeResult], BuildNote] | None = None
    # When True, this is a Python package that ships INSIDE Platterpus (bundled
    # into the AppImage at build time), not something the user installs. The
    # launch summary lists it under its own "Bundled components" line rather
    # than beside the tools a user can act on: "numpy (Python package) 2.5.5"
    # next to cyanrip read as one more thing to look after (UX review of
    # 0.7.127, W2). Probed and reported exactly as before; only the summary's
    # grouping reads it.
    bundled: bool = False


# --- Bound probes -----------------------------------------------------------
#
# Each spec's `probe` field needs to be a zero-arg callable. For probes
# that take parameters (`check_cyanrip` wants a path) we use a closure.
# Defining the closures here keeps SPECS readable.


def _probe_cyanrip() -> ProbeResult:
    return check_cyanrip(CYANRIP_BINARY_DEFAULT)


def _probe_metaflac() -> ProbeResult:
    return check_metaflac()


def _probe_picard() -> ProbeResult:
    return check_picard_flatpak()


def _probe_musicbrainzngs() -> ProbeResult:
    return check_python_pkg("musicbrainzngs")


def _probe_flac() -> ProbeResult:
    return check_flac()


def _probe_cdparanoia() -> ProbeResult:
    return check_cdparanoia(CDPARANOIA_BINARY_DEFAULT)


def _probe_ffmpeg() -> ProbeResult:
    return check_ffmpeg()


def _probe_numpy() -> ProbeResult:
    return check_python_pkg("numpy")


# --- The registry ----------------------------------------------------------

SPECS: list[DependencySpec] = [
    DependencySpec(
        dep_id="cyanrip",
        display_name="cyanrip",
        probe=_probe_cyanrip,
        min_version=(0, 9, 0),
        tier=Tier.MANUAL,  # Distrobox-routed; installed by the setup wizard
        install_command=None,
        search_string="install cyanrip Bazzite Fedora Distrobox COPR barsnick",
        description=(
            "The cyanrip CD ripping CLI — the sole ripping backend (KDD-18). "
            "Installed into the `ripping` container (the barsnick COPR package "
            "first, then rebuilt from the pinned Platterpus fork) and exported "
            "to ~/.local/bin/cyanrip by the one-time setup wizard."
        ),
        from_setup_wizard=True,
        # The version alone cannot say whether this is the fork; the build tag
        # can. See deps/build_notes.py.
        build_note=cyanrip_build_note,
    ),
    DependencySpec(
        dep_id="metaflac",
        display_name="metaflac (FLAC tag editor)",
        probe=_probe_metaflac,
        min_version=(1, 3, 0),
        tier=Tier.MANUAL,
        install_command=None,
        search_string="install metaflac flac Bazzite Fedora Distrobox",
        description=(
            "Part of the FLAC reference encoder package. Used to apply "
            "tags after a rip and to add placeholders for unknown discs. "
            "Installed + exported by the one-time setup wizard."
        ),
        from_setup_wizard=True,
    ),
    DependencySpec(
        dep_id="picard",
        display_name="MusicBrainz Picard (Flatpak)",
        probe=_probe_picard,
        min_version=(0, 0, 0),  # any installed version is fine
        tier=Tier.AUTO,
        # Install via the .flatpakref URL rather than `flathub <ref>`.
        # The .flatpakref includes the remote URL, so flatpak adds
        # flathub at user level on first install. This is necessary
        # because on Bazzite (and other Atomic distros) flathub is
        # configured as a *system* remote by default — a `--user`
        # install can't see system remotes and fails with
        # "error: No remote refs found for 'flathub'", as verified by
        # real-user testing on Bazzite (chat 2026-05-28).
        install_command=[
            "flatpak",
            "install",
            "--user",
            "-y",
            "https://dl.flathub.org/repo/appstream/org.musicbrainz.Picard.flatpakref",
        ],
        search_string=(
            "install MusicBrainz Picard Flathub user org.musicbrainz.Picard"
        ),
        description=(  # how `unknown_album.launch_picard_for` is reached (R399)
            "Optional. Used to tag a disc MusicBrainz does not know: Rip as unknown album "
            "opens it on the rip folder if you tick 'Launch MusicBrainz Picard when the rip finishes'."
        ),
        optional=True,  # not required — don't nag if it's absent
    ),
    DependencySpec(
        dep_id="musicbrainzngs",
        display_name="musicbrainzngs (Python package)",
        probe=_probe_musicbrainzngs,
        min_version=(0, 7, 1),
        tier=Tier.MANUAL,  # bundled in the AppImage; if missing the
        # AppImage is broken — point user at reinstall
        install_command=None,
        search_string="reinstall platterpus AppImage musicbrainzngs",
        description=(
            "Python MusicBrainz client. Bundled into the AppImage at "
            "build time; if missing, the AppImage build is incomplete."
        ),
        bundled=True,
    ),
    DependencySpec(
        dep_id="flac",
        display_name="flac (FLAC decoder)",
        probe=_probe_flac,
        min_version=(1, 3, 0),
        tier=Tier.MANUAL,
        install_command=None,
        search_string="install flac decoder Bazzite Fedora host export Distrobox",
        description=(
            "Optional. Only needed for the 'Verify with CTDB after a rip' "
            "setting: the CTDB audio check decodes the FLACs back to PCM on "
            "the host. The setup wizard installs it into the container "
            "alongside cyanrip and metaflac; re-run the wizard if it's missing."
        ),
        optional=True,  # absent only disables the optional CTDB audio check
        from_setup_wizard=True,
    ),
    DependencySpec(
        dep_id="ffmpeg",
        display_name="ffmpeg (transcoder for every format but FLAC)",
        probe=_probe_ffmpeg,
        min_version=(4, 0),
        tier=Tier.MANUAL,
        install_command=None,
        search_string="install ffmpeg Bazzite Fedora host export Distrobox",
        description=(
            "Optional. The encoder for the Output-format feature (KDD-22): "
            "transcodes the FLAC master to WavPack, MP3, WAV, ALAC, AIFF, Opus, "
            "Vorbis or AAC when a non-FLAC output is selected, AND verifies those derived "
            "files afterward (decode-to-PCM bit-compare for lossless, decode-clean "
            "for the lossy ones). MP3, Opus and Vorbis need the libmp3lame, libopus "
            "and libvorbis encoders, which distribution builds of ffmpeg carry. "
            "It also makes the whole-disc image, the de-emphasised copy of a "
            "pre-emphasised disc and the excerpts of unsure positions, and asks "
            "the tracks whether the disc carries HDCD. "
            "Absent only disables those (FLAC ripping is unaffected, "
            "and the FLAC master is always kept). It must be on the host's PATH: "
            "the setup wizard neither installs nor exports it, and the FFmpeg "
            "libraries inside the ripping container are not a command the app "
            "can run. Install it with your distribution's package manager."
        ),
        optional=True,  # absent only disables non-FLAC output (FLAC unaffected)
    ),
    DependencySpec(
        dep_id="cdparanoia",
        display_name="cd-paranoia (drive cache probe)",
        probe=_probe_cdparanoia,
        # Any version can run `-A`; libcdio's cd-paranoia reports "release 10.x".
        min_version=(0, 0, 0),
        tier=Tier.MANUAL,
        install_command=None,
        search_string="install cd-paranoia libcdio-utils Bazzite Fedora Distrobox",
        description=(
            "Optional. libcdio's cd-paranoia — the same read engine cyanrip uses. "
            "Its `-A` self-test measures whether this drive defeats its audio "
            "cache, so the EAC-compatible log's 'Defeat audio cache' line can "
            "carry a measured Yes/No instead of '(unknown)' (KDD-29). Absent only "
            "means that verdict stays unmeasured; ripping is unaffected. Installed "
            "into the container + exported by the one-time setup wizard."
        ),
        optional=True,  # absent only leaves the cache verdict unmeasured
        from_setup_wizard=True,
    ),
    DependencySpec(
        dep_id="numpy",
        display_name="numpy (Python package)",
        probe=_probe_numpy,
        min_version=(2, 4, 6),
        tier=Tier.MANUAL,  # bundled in the AppImage, like musicbrainzngs
        install_command=None,
        search_string="reinstall platterpus AppImage numpy",
        description=(
            "Optional. Locates the samples a rip differs from a CTDB entry in. "
            "Bundled in the AppImage; if missing, that location is not determined."
        ),
        optional=True,  # absent only leaves the CTDB localisation not determined
        bundled=True,
    ),
]


def probe_dependency(dep_id: str) -> ProbeResult | None:
    """Run the registered probe for ``dep_id`` (``None``: unknown id).

    How code outside this package asks "is it here?" (Critical rule #6): the CTDB
    localisation asks it of numpy before importing it.
    """
    spec = next((s for s in SPECS if s.dep_id == dep_id), None)
    return spec.probe() if spec is not None else None
