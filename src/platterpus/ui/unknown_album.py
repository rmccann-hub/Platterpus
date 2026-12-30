"""Unknown-album flow — dialog confirming the rip + helper functions.

When MusicBrainz has no match for the disc, the user can rip it anyway with
placeholder tags (cyanrip has no `--unknown` flag, so the GUI does it):

- `UnknownAlbumDialog` — modal confirmation. Lets the user tick
  `LAUNCH_PICARD_LABEL` before committing, and, when the disc carries CD-TEXT,
  shows what it says and offers to fill the track list from it (TASKS R206;
  the proposal is `cd_text_offer.py`'s, the decision the user's). When the
  ripper printed a MusicBrainz submit address, it also offers **Submit this
  disc ID to MusicBrainz**, which opens that page in the browser on a click
  and never otherwise (TASKS R211).
- `apply_track_tags(metaflac, flac_files, album, tracks)` — writes the
  (possibly user-edited) album + per-track fields from the track table
  to the FLACs, falling back to the "Track NN" / "Unknown Album" /
  "Unknown Artist" placeholders for blank fields. This is the path the
  main window uses after an unknown rip.
- `apply_placeholder_tags(metaflac, flac_files)` — always the placeholders.
- `launch_picard_for(folder)` — opens Picard (Flatpak) on the rip folder.

The main window shows the dialog, rips with `unknown=True`, tags the FLACs
from the track table afterwards, and optionally opens Picard.
"""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from platterpus.adapters.metaflac import MetaflacAdapter, MetaflacError
from platterpus.tag_preview import unknown_album_tags
from platterpus.ui.ctdb_album_offer import CtdbAlbumOffer
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.external_open import OpenUrlFn, open_web_url

if TYPE_CHECKING:  # avoid importing Qt-heavy track_table at runtime
    from platterpus.adapters.musicbrainz_client import TrackSummary
    from platterpus.cd_text_offer import CdTextOffer
    from platterpus.ctdb_metadata_offer import CtdbAlbumChoice, CtdbMetadataOffer
    from platterpus.ui.track_table import AlbumMetadata

log = logging.getLogger(__name__)


# Picard's Flatpak app ID. Single constant so the dependency registry
# and this module agree on the spelling.
_PICARD_FLATPAK_ID: str = "org.musicbrainz.Picard"
#: The tick-box, the one way Platterpus opens Picard: Settings, the Guide and the registry quote it (R399).
LAUNCH_PICARD_LABEL: str = "Launch MusicBrainz Picard when the rip finishes"

#: The one wording of the Rip menu's item (plus "…"), this dialog's title and its
#: button, which differed until the owner's audit of 2026-12-04 (TASKS R262).
UNKNOWN_ALBUM_ACTION: str = "Rip as unknown album"

#: The button that opens the disc's MusicBrainz submit page (TASKS R211; the
#: wording Sound Juicer and Picard use for the same offer). No "…": it opens the
#: browser, not a window of ours that asks for something.
SUBMIT_DISC_ID_ACTION: str = "Submit this disc ID to MusicBrainz"

#: What the button does, said beside it, so nobody has to press it to find out.
SUBMIT_DISC_ID_EXPLAINED: str = (
    "Submit this disc ID to MusicBrainz opens the MusicBrainz website in your "
    "browser with this disc's ID and track layout filled in. There you can add "
    "the ID to the album if MusicBrainz already lists it, or add the album; after "
    "that, this disc is recognised the next time it is read. You need an account, "
    "and nothing is sent until you submit it on their site. Leave out a disc you "
    "made yourself: MusicBrainz asks for that. You can still rip now either way."
)


class UnknownAlbumDialog(CenteredDialog):
    """Modal confirmation before running an unknown-album rip.

    With a ``cd_text_offer`` (the disc's CD-TEXT, ``cd_text_offer.py``), it also
    says what the disc's own text is and offers, in a box ticked by default, to
    fill the track list from it. The box is the user's: unticked, or the dialog
    cancelled, and the placeholders stay. Ticked by default because the text is
    shown right above it and every cell stays editable before the rip, so taking
    it is one look, not a leap.
    """

    def __init__(
        self,
        auto_launch_picard_default: bool = False,
        parent: QWidget | None = None,
        cd_text_offer: CdTextOffer | None = None,
        submit_url: str = "",
        open_url: OpenUrlFn | None = None,
        ctdb_offer: CtdbMetadataOffer | None = None,
        ctdb_sentence: str = "",
    ) -> None:
        super().__init__(parent)
        # The disc's MusicBrainz submit page (R211), already checked by
        # `parsers.cd_info.submittable_url`; "" offers no button. `open_url` is
        # QDesktopServices.openUrl unless a test injects one, so no test opens
        # a real browser.
        self._submit_url: str = submit_url
        self._open_url: OpenUrlFn | None = open_url
        self._submit_button: QPushButton | None = None
        # Which disc scan asked this (the window's read-request count), and
        # whether a newer scan closed it unanswered (TASKS R400), as the release
        # picker carries them: a superseded offer is nobody's Cancel.
        self.scan_request: int = 0
        self.superseded: bool = False
        self.setWindowTitle(UNKNOWN_ALBUM_ACTION)
        self.setModal(True)

        root = QVBoxLayout(self)

        intro = QLabel(
            "MusicBrainz has no record of this disc. You can still rip it, and "
            "nothing starts yet: type the album and track titles into the list, "
            "then press Start rip. They name the files and the tags; a title you "
            "leave stays Track 01, Track 02, … You can also edit the tags later "
            "in MusicBrainz Picard."
        )
        intro.setTextFormat(Qt.TextFormat.PlainText)
        intro.setWordWrap(True)
        root.addWidget(intro)

        # The disc's CD-TEXT, when it has some. The summary quotes the disc's own
        # text, which is external input: PlainText, so a title holding markup is
        # shown as written (Critical rule 12).
        self._cd_text_check: QCheckBox | None = None
        if cd_text_offer is not None:
            disc_text = QLabel(cd_text_offer.summary(), self)
            disc_text.setTextFormat(Qt.TextFormat.PlainText)
            disc_text.setWordWrap(True)
            disc_text.setObjectName("cdTextSummary")
            root.addWidget(disc_text)
            self._cd_text_check = QCheckBox(
                "Fill the track list from the disc's CD-TEXT instead of placeholders "
                "(what you typed stays, and every tag can still be edited before "
                "ripping)",
                self,
            )
            self._cd_text_check.setChecked(True)
            root.addWidget(self._cd_text_check)

        # CTDB's albums (R209), when the window asked CTDB or is asking; the
        # window hands a late answer to `ctdb_section().set_state`.
        self._ctdb_section: CtdbAlbumOffer | None = None
        if ctdb_offer is not None or ctdb_sentence:
            self._ctdb_section = CtdbAlbumOffer(ctdb_sentence, self)
            self._ctdb_section.set_state(ctdb_offer, ctdb_sentence)
            root.addWidget(self._ctdb_section)
            if self._cd_text_check is not None:
                self._ctdb_section.exclusive_with(self._cd_text_check)

        # SUBMIT THE DISC ID (R211). Only when the ripper printed an address and
        # it passed the check, and the page opens only when this button is
        # pressed: nothing is opened, sent or looked up on its own. The browser
        # opens through `open_web_url`, which hands the address to the desktop
        # (QDesktopServices) and returns at once, so the window never waits on
        # the browser; a desktop with no browser set up shows the address to
        # copy instead of doing nothing.
        if submit_url:
            explained = QLabel(SUBMIT_DISC_ID_EXPLAINED, self)
            explained.setTextFormat(Qt.TextFormat.PlainText)
            explained.setWordWrap(True)
            explained.setObjectName("submitDiscIdExplained")
            root.addWidget(explained)
            self._submit_button = QPushButton(SUBMIT_DISC_ID_ACTION, self)
            self._submit_button.setAccessibleName(SUBMIT_DISC_ID_ACTION)
            self._submit_button.setAccessibleDescription(SUBMIT_DISC_ID_EXPLAINED)
            # Never the dialog's default: Enter must still mean the rip button.
            self._submit_button.setAutoDefault(False)
            self._submit_button.clicked.connect(self._on_submit_disc_id)
            root.addWidget(self._submit_button)

        self._picard_check: QCheckBox = QCheckBox(LAUNCH_PICARD_LABEL, self)
        self._picard_check.setChecked(auto_launch_picard_default)
        root.addWidget(self._picard_check)

        button_box = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        button_box.button(QDialogButtonBox.StandardButton.Ok).setText(
            UNKNOWN_ALBUM_ACTION
        )
        button_box.accepted.connect(self.accept)
        button_box.rejected.connect(self.reject)
        root.addWidget(button_box)

    # --- Public surface -----------------------------------------------------

    def auto_launch_picard(self) -> bool:
        """Whether the user wants Picard to open after the rip."""
        return self._picard_check.isChecked()

    def use_cd_text(self) -> bool:
        """Whether the user chose the disc's CD-TEXT; False when none was offered."""
        return self._cd_text_check is not None and self._cd_text_check.isChecked()

    def ctdb_section(self) -> CtdbAlbumOffer | None:
        """The CTDB section, or None when CTDB was not asked (R209)."""
        return self._ctdb_section

    def ctdb_choice(self) -> CtdbAlbumChoice | None:
        """The CTDB album the person chose to fill the table from, or None."""
        section = self._ctdb_section
        return section.chosen() if section is not None else None

    def offers_submit(self) -> bool:
        """Whether the window offers to submit the disc ID (R211)."""
        return self._submit_button is not None

    def _on_submit_disc_id(self) -> None:
        """The person pressed Submit: open the disc's MusicBrainz page (R211).

        Logged both ways, so a report of "the button did nothing" has a line to
        point at; the dialog stays open, so they can still rip once they have
        submitted (or not).
        """
        log.info("opening the MusicBrainz disc-ID submit page at the user's click")
        opened = open_web_url(
            self._submit_url,
            parent=self,
            open_url=self._open_url,
            what="MusicBrainz submit page",
        )
        if opened:
            log.info("the desktop accepted the MusicBrainz submit page")


# --- Helper functions -------------------------------------------------------


def apply_placeholder_tags(
    metaflac: MetaflacAdapter,
    flac_files: Sequence[Path],
) -> list[Path]:
    """Apply "Track NN" placeholder tags to each FLAC.

    Tags written per file:
        TITLE       = Track NN
        ARTIST      = Unknown Artist
        ALBUM       = Unknown Album
        TRACKNUMBER = NN

    Returns the list of files that succeeded. Files that fail
    individually are logged at WARNING; we don't abort the whole batch
    because partial placeholders are still better than no tags at all.
    """
    succeeded: list[Path] = []
    for flac_path in flac_files:
        # From the FILENAME, not the list position — see `_leading_track_number` and
        # the note in `apply_track_tags`. Same off-by-one lived here: with track 1
        # deselected, `02 - …` was tagged `Track 01` / `TRACKNUMBER=01`.
        number_from_name = _leading_track_number(flac_path)
        if number_from_name is None:
            log.warning(
                "skipping placeholder tags for %s — its name does not start with a "
                "track number, so we cannot tell which track it is",
                flac_path.name,
            )
            continue
        number = f"{number_from_name:02d}"
        tags = {
            "TITLE": f"Track {number}",
            "ARTIST": "Unknown Artist",
            "ALBUM": "Unknown Album",
            "TRACKNUMBER": number,
        }
        try:
            metaflac.write_tags(flac_path, tags)
            succeeded.append(flac_path)
        except MetaflacError as exc:
            log.warning("placeholder tag write failed for %s: %s", flac_path, exc)
    return succeeded


# The default pattern opens with the track number, so a file's own name carries it.
# Anchored and bounded: a stray leading digit run must not be mistaken for one, and
# `tag_preview.track_of_each_file` says whether a name may be trusted at all.
_LEADING_TRACK_NUMBER = re.compile(r"^(?P<number>\d{1,3})\b")


def _leading_track_number(path: Path) -> int | None:
    """The track number a rip filename starts with, or None if it doesn't.

    Returning None rather than a guess is deliberate: the caller skips the file and
    says so, because a *wrong* TRACKNUMBER on an archival master is worse than a
    missing one — it is indistinguishable from a correct one to every later reader.
    """
    match = _LEADING_TRACK_NUMBER.match(path.stem)
    if match is None:
        return None
    number = int(match.group("number"))
    return number if number > 0 else None


def apply_track_tags(
    metaflac: MetaflacAdapter,
    flac_files: Sequence[Path],
    album: AlbumMetadata,
    tracks: Sequence[TrackSummary],
    *,
    numbers: Mapping[Path, int] | None = None,
) -> list[Path]:
    """Apply the user's (possibly edited) album + per-track tags to FLACs.

    This is the edit-aware version of `apply_placeholder_tags`: it reads
    whatever the user typed into the track table for an unknown disc and
    writes it to the FLACs after the rip. Files are matched to table rows
    by track number. Any blank field falls back to the unknown-album
    placeholder, so a half-filled table still yields complete, sensible tags
    rather than empty ones.

    ``numbers`` says which track each file is (``tag_preview.track_of_each_file``);
    a file it does not name is skipped. ``None`` reads the number off the front of
    each file name.

    Tags written per file:
        TITLE        = edited title          (fallback "Track NN")
        ARTIST       = edited track artist   (fallback album artist)
        ALBUM        = edited album title    (fallback "Unknown Album")
        ALBUMARTIST  = edited album artist   (fallback "Unknown Artist")
        TRACKNUMBER  = NN
        DATE         = edited year           (omitted when blank)

    Returns the list of files that tagged successfully; per-file failures
    are logged at WARNING without aborting the batch.
    """
    by_number = {track.number: track for track in tracks}

    succeeded: list[Path] = []
    for flac_path in flac_files:
        # Take the track number from the LOG or the FILENAME, never from the file's
        # position in the list. They agree only when every track was ripped — and
        # the Rip? column lets the user deselect tracks, so they routinely do not.
        #
        # The bug this replaces: `enumerate(flac_files, start=1)` used the position
        # as the track number. Untick track 1, and the files are `02 - …` onward, so
        # the file for track 2 was written track 1's title and `TRACKNUMBER=01`, the
        # file for track 3 got track 2's, and so on — **every tag on the archival
        # master silently off by one**, with the UI reporting success (audit,
        # 2026-07-29).
        number = (
            _leading_track_number(flac_path)
            if numbers is None
            else numbers.get(flac_path)
        )
        if number is None:
            # Nothing to key on. Tagging with a guessed number is worse than
            # skipping: a wrong TRACKNUMBER is indistinguishable from a real one.
            log.warning(
                "skipping tags for %s — %s, so we cannot tell which track it is",
                flac_path.name,
                "its name does not start with a track number"
                if numbers is None
                else "the rip log does not name it",
            )
            continue
        track = by_number.get(number)
        # The tags themselves come from the one function the tag view's "will
        # be written" list also reads (TASKS R351), so the two cannot disagree.
        tags = unknown_album_tags(
            album.artist,
            album.title,
            album.year,
            number,
            track.title if track else "",
            track.artist_credit if track else "",
        )
        try:
            metaflac.write_tags(flac_path, tags)
            succeeded.append(flac_path)
        except MetaflacError as exc:
            log.warning("tag write failed for %s: %s", flac_path, exc)
    return succeeded


def launch_picard_for(folder: Path) -> bool:
    """Launch MusicBrainz Picard via Flatpak with `folder` as an argument.

    Returns True if the subprocess started, False on FileNotFoundError
    (flatpak missing) or OSError. Doesn't block — Picard runs detached.
    """
    argv: list[str] = [
        "flatpak",
        "run",
        _PICARD_FLATPAK_ID,
        str(folder),
    ]
    try:
        # start_new_session=True detaches Picard into its own session/process
        # group (BUG-7) so it isn't killed when Platterpus exits and can't be
        # caught by a signal aimed at our group — consistent with the other
        # fire-and-forget launch (main_window_update.py).
        subprocess.Popen(argv, start_new_session=True)  # noqa: S603 — fixed flatpak argv plus the album folder as one argument, no shell
    except (FileNotFoundError, OSError) as exc:
        log.warning("launch_picard_for(%s) failed: %s", folder, exc)
        return False
    return True
