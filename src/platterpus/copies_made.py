# SPDX-License-Identifier: GPL-3.0-only
"""Which copies a finished rip has beside its FLACs, by name.

Asked when the FLACs are replaced and the copies cannot be made again (a CTDB repair,
or a cover that came later, TASKS R490), and before a new rip would cause that
(R477). Both used to read the settings the rip had, which say what was asked for.
One of them, the de-emphasised copy, is on for everybody and makes nothing on nearly
every disc, so a person with only FLACs was told that a copy they never had was out of
date (R492, found by review before 0.7.144 was released).

So the answer is what the step says it made. Before it has said anything, the copies it
was asked for count, and the de-emphasised one only when the rip log flags a track.

Not every copy can hold a cover (a WAV cannot), and one that cannot is not out of date
when the cover comes later (R503): ``with_cover`` asks for the ones that can.

Pure: no Qt, no I/O, and never raises.
"""

from __future__ import annotations

from platterpus import cue_emphasis, derived_extras, disc_image
from platterpus.adapters.transcode import EMBEDS_COVER_ART, TranscodeResult
from platterpus.extra_formats import FORMAT_NAMES

COVER: str = "cover art"
IMAGE: str = "the disc image"
DEEMPHASISED: str = "the de-emphasised copy"


def copies_of(
    transcode_fmt: str,
    plan: derived_extras.ExtrasPlan | None,
    rip_log: object | None,
    *,
    transcoded: object | None = None,
    extras: object | None = None,
    with_cover: bool = False,
) -> tuple[str, ...]:
    """The rip's copies, in the order they are made; ``()`` for a rip of FLACs only.

    ``transcode_fmt``, ``plan`` and ``rip_log`` are what the rip was asked and what it
    read; ``transcoded`` and ``extras`` are the two steps' own results, None until
    each has ended. ``with_cover``: only the copies that hold the album's cover.
    """
    formats: list[str] = []
    if transcode_fmt and (
        not isinstance(transcoded, TranscodeResult) or transcoded.transcoded > 0
    ):
        formats.append(transcode_fmt)
    image = deemphasised = False
    if isinstance(extras, derived_extras.ExtrasResult):
        formats += [f.fmt for f in extras.formats if f.transcode.transcoded > 0]
        made = extras.disc_image
        image = made is not None and made.outcome == disc_image.BUILT
        copy = extras.deemphasis
        # Some of its tracks can be there when others could not be made.
        deemphasised = copy is not None and (
            copy.outcome == derived_extras.DEEMPH_MADE or any(f.ok for f in copy.files)
        )
    elif plan is not None:
        formats += plan.formats
        image = bool(plan.disc_image)
        deemphasised = (
            plan.deemphasised_copy
            and plan.emphasis_handling == cue_emphasis.KEPT
            and any(
                getattr(track, "pre_emphasis", None) is True
                for track in getattr(rip_log, "tracks", None) or ()
            )
        )
    if with_cover:
        formats = [fmt for fmt in formats if fmt in EMBEDS_COVER_ART]
        image = False  # one WAV or FLAC of the whole disc, written without a cover
    names = [FORMAT_NAMES.get(fmt, fmt.upper()) for fmt in dict.fromkeys(formats)]
    return (
        *names,
        *([IMAGE] if image else []),
        *([DEEMPHASISED] if deemphasised else []),
    )


__all__ = ["COVER", "DEEMPHASISED", "IMAGE", "copies_of"]
