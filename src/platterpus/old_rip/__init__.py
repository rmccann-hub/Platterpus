# SPDX-License-Identifier: GPL-3.0-only
"""Check an old rip (TASKS R204): AccurateRip and CTDB on FLAC files already on disk.

On the owner's word of 2026-12-05 (*"Check an old rip"*): Tools → Check an old
rip… picks a folder from an earlier rip, by Platterpus or by anyone, and says per
track and for the whole disc whether it is verified, wrong, or not in either
database. When the checksums match only with the audio shifted, it says the rip
was made with a wrong read offset, and offers corrected copies in a NEW folder;
when CTDB can repair damaged samples, it offers the existing repair, also into a
new folder. The originals are never written to.

The package, one job per module (``CLAUDE.md``: small and focused):

* ``cue`` reads a cue sheet (external text, so it never raises);
* ``folder`` validates the picked folder at the boundary, in a pure function;
* ``geometry`` turns the folder's files and their lengths into the disc's TOC;
* ``disc_id`` names the disc to AccurateRip (the ID cyanrip prints);
* ``ar_sweep`` computes AccurateRip checksums at every offset in one pass;
* ``judge`` decides each track's verdict and whether a shifted offset fits;
* ``check`` runs the whole check (decode, hash, look up), injected and testable;
* ``wording`` and ``report_file`` say it in plain words and keep it as text;
* ``shift`` and ``fix_offset`` write offset-corrected copies and verify them;
* ``repair_copy`` runs the existing CTDB repair on copies in a new folder.

The worker (``workers/old_rip_worker.py``) runs every heavy step off the GUI
thread; the window is ``ui/old_rip_dialog.py``.
"""

from __future__ import annotations
