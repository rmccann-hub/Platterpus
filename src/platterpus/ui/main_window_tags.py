"""The window's half of the tag view: what goes in it, and which files to read.

TASKS R351 (the owner, 2026-12-12): right-click shows every tag a rip will write
and, after the rip, every tag its files hold. A mixin of ``MainWindow``
(``docs/architecture.md`` §3.6). Two doors, one view (`ui/dialogs/tag_view_dialog`):

* the track list's right-click *Show the tags…*, for the tracks highlighted;
* the disc panel's right-click *Show every tag…*, for the whole disc. That action
  is the window's, added to the panel's menu here rather than in the menu bar's
  construction, because it acts on the album on screen (`ui/album_menu.py`).

**What will be written** is the snapshot a rip would be handed now
(`_rip_metadata_for`, the rip's own), turned into tags by `tag_preview`, which
reads them off the rip's own arguments. An unknown album also gets the tags
Platterpus writes after its rip, from the same function that writes them.

**What the files hold** is read only for the files the LAST rip of THIS disc
wrote: the last rip's log names them, and its disc ID must be the disc's on
screen, so a rip of the previous disc is never read as this one's. The reading
itself is the view's, on a daemon thread, through ``MetaflacAdapter``.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction

from platterpus import cover_preview, lyrics, tag_preview
from platterpus.ui.dialogs.tag_view_dialog import TagViewDialog
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.workers.rip_worker import RipParameters

log = logging.getLogger(__name__)

#: The disc panel's right-click item. Alt+T: the album menu's other letters are
#: C (Copy), A (Select All), F (Set cover art from file…) and R (Find the release).
ALBUM_TAGS_TEXT: str = "Show every &tag…"


class TagViewMixin(MainWindowShared):
    """Open the tag view for some tracks, or the whole disc."""

    #: The newest tag view and its reading thread. Each view is the window's
    #: child, so Qt keeps every one alive until it is closed; the thread is kept
    #: so the test harness joins it as it joins the window's other daemon threads
    #: (`tests/conftest.stop_window_threads`).
    _tag_view: TagViewDialog | None
    _tag_view_thread: threading.Thread | None

    def _init_tag_view(self) -> None:
        """Wire both doors to the view; ``MainWindow.__init__`` calls this."""
        self._tag_view = None
        self._tag_view_thread = None
        self._track_table.tags_requested.connect(self._on_tags_requested)
        action = QAction(ALBUM_TAGS_TEXT, self)
        # A no-argument lambda: `triggered` hands its slot a `checked` bool.
        action.triggered.connect(lambda: self.open_tag_view())
        self._disc_info_panel.add_album_action(action)

    def _on_tags_requested(self, numbers: object) -> None:
        """The track list asked for some tracks' tags (GUI thread)."""
        if isinstance(numbers, list):
            self.open_tag_view([n for n in numbers if isinstance(n, int)])

    def open_tag_view(self, numbers: Sequence[int] | None = None) -> TagViewDialog:
        """Open the tag view for ``numbers`` (every track when None or empty)."""
        all_numbers = [track.number for track in self._track_table.tracks()]
        wanted = [n for n in (numbers or all_numbers) if n in all_numbers]
        release_id = (self._current_release_id or "").strip()
        unknown = self._rip_controls.is_unknown_mode()
        if unknown:
            release_id = ""  # an unknown-album rip sends none (`_as_unknown_params`)
        params = RipParameters(
            drive="",
            release_id=release_id,
            output_dir=Path(),
            track_template="",
            disc_template="",
            unknown=unknown,
        )
        metadata = self._rip_metadata_for(params)
        plan = tag_preview.planned_tags(
            metadata, release_id, self._current_num_tracks or None
        )
        album = self._track_table.album_metadata()
        after = (
            {
                t.number: tag_preview.unknown_album_tags(
                    album.artist, album.title, album.year, t.number, t.title, t.artist
                )
                for t in metadata.tracks
            }
            if unknown
            else None
        )
        embed, _save = cover_preview.planned_actions(
            self._config.cover_art,
            self._current_release_id,
            self._manual_cover_path or "",
        )
        cover = (
            "The front cover, when there is one, goes into each file as a picture, "
            "not a tag."
            if embed
            else "No cover picture goes into the files (Settings: Cover art)."
        )
        planned = tag_preview.render_plan(
            plan,
            wanted,
            after_rip=after,
            cover=cover,
            lyrics=lyrics.plan_sentence(self._config.fetch_lyrics, release_id),
        )
        files = self._ripped_files_of_this_disc(wanted)
        title = album.title or "this disc"
        if len(wanted) == len(all_numbers):
            which = "every track"
        else:
            which = ", ".join(f"track {n}" for n in wanted)
        # One of each (the owner's window rule, TASKS R348): a second request
        # replaces the open view instead of stacking another beside it, so the
        # view on screen is always the tracks asked for last. Its reading thread
        # is a daemon `threading.Thread` whose late signal is guarded, so closing
        # the old view mid-read is safe.
        self._close_tag_view()
        dialog = TagViewDialog(
            f"Tags — {title} ({which})",
            planned,
            files,
            self._metaflac.export_tags,
            self,
        )
        # Deleted when closed: shown without waiting, it would otherwise stay
        # behind as a hidden child of the window. The reading thread's late
        # signal is guarded (`TagViewDialog._read_in_background`).
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._tag_view = dialog
        self._tag_view_thread = dialog.reading_thread()
        dialog.show()
        log.info("tag view opened for %s (%d file(s) to read)", which, len(files))
        return dialog

    def _close_tag_view(self) -> None:
        """Close the open tag view, if any; its C++ side may already be gone."""
        view = self._tag_view
        self._tag_view = None
        if view is None:
            return
        try:
            view.close()
        except RuntimeError:
            log.debug("the tag view's C++ side was already deleted")

    def _ripped_files_of_this_disc(self, numbers: Sequence[int]) -> dict[int, Path]:
        """The last rip's FLAC for each of ``numbers``, if that rip was of this disc."""
        rip_log = self._last_rip_log
        log_file = self._last_rip_log_file
        disc_id = getattr(rip_log, "disc_id", "") or ""
        if rip_log is None or log_file is None or not disc_id:
            return {}
        if disc_id != self._current_disc_id:
            return {}
        files = tag_preview.ripped_files_by_track(rip_log, log_file.parent)
        return {n: path for n, path in files.items() if n in numbers}
