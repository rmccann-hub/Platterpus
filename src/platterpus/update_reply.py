"""The one answer *Check for updates* gives, for Platterpus and cyanrip together.

TASKS R262 (the owner, 2026-12-04). Setup & Updates had a Platterpus update check
and a cyanrip one, each with its own answer box. One *Check for updates* now runs
both checks (each on its own worker thread) and, when both have answered, says in
one reply what is current, what has an update, and offers an install for each.

This module is the words and the decisions, pure and Qt-free, so the reply can be
read by a test exactly as the owner reads it. The sentences are the ones the two
checks already used: the app's up-to-date and pre-release wording, and the cyanrip
offer's own question (`ripper_offer.install_question`) or paragraph
(`RipperOffer.detail`). Which cyanrip build may be installed, and whether it needs
consent, is the offer's decision (`deps/ripper_offer.py`), never re-derived here.
Nothing here raises.
"""

from __future__ import annotations

from dataclasses import dataclass

from platterpus.update_check import RELEASES_PAGE_URL, is_newer, is_prerelease_version

#: The reply's title: the button's own words (one name per thing).
TITLE: str = "Check for updates"


@dataclass
class PendingChecks:
    """The two answers *Check for updates* waits for, as each lands.

    ``*_landed`` is separate from the answer because ``None`` is a real answer
    (the app check could not reach GitHub), not "not yet".
    """

    app: object | None = None
    app_landed: bool = False
    ripper: object | None = None
    ripper_landed: bool = False

    @property
    def complete(self) -> bool:
        return self.app_landed and self.ripper_landed


@dataclass(frozen=True)
class UpdatesReply:
    """What the reply says, and the install it offers for each part."""

    text: str
    #: Under Show Details: the cyanrip check's paragraph, written for the record.
    details: str = ""
    #: The newer Platterpus on offer, or ``""``.
    app_version: str = ""
    app_is_prerelease: bool = False
    #: True when it can update in place (an AppImage); else the download page.
    app_in_place: bool = False
    app_url: str = ""
    #: The cyanrip build on offer, or ``""``; ``ripper_offer`` is handed to the
    #: install so it builds with the options the offer resolved.
    ripper_commit: str = ""
    ripper_needs_consent: bool = False
    ripper_offer: object | None = None


def _app_part(
    info: object | None,
    *,
    current: str,
    on_beta: bool,
    channel_home: str,
    appimage: bool,
) -> tuple[str, str, bool, str]:
    """``(sentence, newer version or "", is a pre-release, url)`` for Platterpus."""
    if info is None:
        return (
            "⚠ Couldn't check for updates (no connection, or GitHub is "
            f"unreachable). You can always look yourself:\n{RELEASES_PAGE_URL}",
            "",
            False,
            "",
        )
    version = str(getattr(info, "version", "") or "")
    url = str(getattr(info, "url", "") or RELEASES_PAGE_URL)
    if not is_newer(version, current):
        # Name the channel: on stable, a newer beta may exist and not be offered.
        channel = (
            " You're on the BETA channel, so pre-releases are included."
            if on_beta
            else (
                " You're on the stable channel — pre-releases (betas) are not "
                f"offered. {channel_home} can change that."
            )
        )
        running_beta = (
            " Note: you are running a pre-release build. Turn on the beta channel "
            f"in {channel_home} to be offered newer betas."
            if is_prerelease_version(current) and not on_beta
            else ""
        )
        return (
            f"✓ You're up to date — v{current} is the newest release available "
            f"to you.{channel}{running_beta}",
            "",
            False,
            "",
        )
    prerelease = is_prerelease_version(version) or bool(
        getattr(info, "is_prerelease", False)
    )
    how = (
        " Update Platterpus downloads it in the background, verifies it and "
        "installs it to ~/Applications; then the app restarts itself."
        if appimage
        else " Open the download page to get it."
    )
    beta = (
        f"\n⚠ {version} is a PRE-RELEASE (beta) build. It is published for "
        "testing: it may contain bugs, and its rip reports can name a ripper build "
        "no handshake round has approved. Your existing rips and settings are "
        "untouched, and you can reinstall a stable release at any time from "
        f"{RELEASES_PAGE_URL}."
        if prerelease
        else ""
    )
    return (
        f"ⓘ Version {version} is available (you have {current}).{how}{beta}",
        version,
        prerelease,
        url,
    )


def _ripper_part(offer: object | None) -> tuple[str, str, str, bool]:
    """``(sentence, details, commit on offer or "", needs consent)`` for cyanrip."""
    from platterpus.deps.ripper_offer import (
        OFFER_NOT_DETERMINED,
        OFFER_UP_TO_DATE,
        install_question,
    )

    if offer is None:
        return ("⚠ Couldn't check for a newer cyanrip build.", "", "", False)
    detail = str(getattr(offer, "detail", "") or "")
    commit = str(getattr(offer, "install_commit", "") or "")
    consent = bool(getattr(offer, "installable_with_consent", False))
    if commit and (consent or bool(getattr(offer, "auto_installable", False))):
        question = install_question(offer, needs_consent=consent)
        question = question.split("\n\nIt takes a few minutes", 1)[0]
        mark = "⚠" if consent else "ⓘ"
        return (f"{mark} {question}", detail, commit, consent)
    verdict = str(getattr(offer, "verdict", "") or "")
    mark = {OFFER_UP_TO_DATE: "✓", OFFER_NOT_DETERMINED: "⚠"}.get(verdict, "ⓘ")
    return (f"{mark} {detail}", "", "", False)


def compose(
    info: object | None,
    offer: object | None,
    *,
    current: str,
    on_beta: bool,
    channel_home: str,
    appimage: bool,
    busy: str = "",
) -> UpdatesReply:
    """The reply for both answers. ``busy`` names why nothing may install now
    (a rip is running): the reply still answers, without the install actions."""
    app_text, version, prerelease, url = _app_part(
        info,
        current=current,
        on_beta=on_beta,
        channel_home=channel_home,
        appimage=appimage,
    )
    ripper_text, details, commit, consent = _ripper_part(offer)
    text = f"Platterpus\n{app_text}\n\ncyanrip\n{ripper_text}"
    if busy and (version or commit):
        text += (
            f"\n\nPlatterpus will not install anything while {busy}. Check again "
            "when it has finished."
        )
        version, commit = "", ""
    return UpdatesReply(
        text=text,
        details=details,
        app_version=version,
        app_is_prerelease=prerelease,
        app_in_place=appimage,
        app_url=url,
        ripper_commit=commit,
        ripper_needs_consent=consent,
        ripper_offer=offer if commit else None,
    )
