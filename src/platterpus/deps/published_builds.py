"""The builds the cyanrip fork has published, as rows for *Change cyanrip build…*.

TASKS R262 (the owner, 2026-12-04: *"if i can download a beta cyanrip from one
button, why do we need two?"*). Setup & Updates had *Check for cyanrip updates*,
which reads the fork's release manifest online, and *Choose a build…*, which
lists the builds built into this Platterpus. Both ended in the same install. One
window now lists both, and this module turns the manifest's rows into what that
window shows: which rows, the line naming each, the sentence saying what it is,
and the offer the install is handed so it builds the row with the options the
fork published for it.

Pure and Qt-free, so the window does no reasoning and the reasoning is tested
without Qt. Nothing here raises.
"""

from __future__ import annotations

from platterpus.deps import fork_source
from platterpus.deps.ripper_manifest import (
    CHANNEL_BETA,
    CHANNEL_STABLE,
    RipperManifest,
    RipperRelease,
)
from platterpus.deps.ripper_offer import OFFER_AVAILABLE, RipperOffer


def published_rows(
    manifest: RipperManifest | None, channel: str
) -> tuple[RipperRelease, ...]:
    """The fork's newest published builds the user's ``channel`` offers.

    The stable row always (when the manifest carries one), and the beta row too
    on the beta channel, unless it is the same commit as the stable one. Empty
    when the manifest could not be read: "could not tell" is said by the check's
    own sentence, never by an empty list that looks like "nothing published".
    """
    if manifest is None:
        return ()
    rows: list[RipperRelease] = []
    stable = manifest.channel(CHANNEL_STABLE)
    if stable is not None:
        rows.append(stable)
    beta = manifest.channel(CHANNEL_BETA)
    if (
        channel == CHANNEL_BETA
        and beta is not None
        and not any(fork_source.same_commit(beta.commit, r.commit) for r in rows)
    ):
        rows.append(beta)
    return tuple(rows)


def is_approved(row: RipperRelease) -> bool:
    """True when this row is the approved build (our record, not theirs)."""
    return fork_source.same_commit(row.commit, fork_source.FORK_PIN)


def row_label(row: RipperRelease) -> str:
    """One line naming the row: its standing mark, channel, commit and version.

    The mark carries the meaning without colour (``✓`` approved, ``⚠`` not), as
    the built-in rows' labels do (`fork_source.RipperChoice.label`).
    """
    mark = "✓" if is_approved(row) else "⚠"
    return f"{mark} published, {row.channel}: {row.commit} ({row.version})"


def row_plain(row: RipperRelease) -> str:
    """The row's one plain first sentence (TASKS R306); :func:`row_why` is its Details."""
    kind = "beta (pre-release)" if row.channel == CHANNEL_BETA else "stable"
    if is_approved(row):
        return (
            f"A {kind} build the cyanrip fork has published; the build this "
            "Platterpus installs."
        )
    return f"A {kind} build the cyanrip fork has published; not approved yet."


def row_why(row: RipperRelease) -> str:
    """What the row is, in the record's words, for its Details line."""
    kind = "beta (pre-release)" if row.channel == CHANNEL_BETA else "stable"
    standing = (
        "It is the approved build."
        if is_approved(row)
        else "No closed handshake round has approved it yet."
    )
    state = "closed" if row.round_closed else "still open"
    return (
        f"The newest {kind} build the cyanrip fork has published (release "
        f"{row.release_seq}, from handshake round {row.handshake_round}, which "
        f"the fork records as {state}). {standing}"
    )


def offer_for_row(row: RipperRelease, check: RipperOffer | None) -> RipperOffer:
    """The offer an install of ``row`` is handed.

    The check's own offer when it already installs this commit, so nothing it
    decided is lost; otherwise an offer whose row IS this commit, so
    :meth:`RipperOffer.build_hint` gives the version and build options the fork
    published for it (a different row's options on this commit is the defect
    ``build_hint`` exists to stop).
    """
    if check is not None and fork_source.same_commit(check.install_commit, row.commit):
        return check
    return RipperOffer(
        verdict=OFFER_AVAILABLE,
        channel=row.channel,
        release=row,
        detail=row_why(row),
        would_be_unapproved=not is_approved(row),
        install_commit=row.commit,
    )
