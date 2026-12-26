# SPDX-License-Identifier: GPL-3.0-only
"""Save Check an old rip's report as a small text file, where a person sends things from.

The owner's design (2026-12-05): the outcome is kept as a short text report
**beside nothing**: never in the rip's folder (the originals are not written
to, not even a report beside them), but in the one folder the person sends
things from.

It goes in the one folder of files to send, ``paths.SEND_DIR``
(``output-platterpus/bundles/`` in Downloads, TASKS R270), which Help → Report a problem → Open the
folder of files to send opens, beside the test and report bundles. The pruning there
reads only bundle names (``evidence_bundle.prune_bundles``), so a report is never
pruned with them.

**The name** is ASCII letters and digits only, the convention for an artifact a
person handles by hand (``CLAUDE.md``, *Artifact filenames that cross machines*):
``oldripcheck20261205t164749z.txt``, the UTC time the check finished.

Written atomically (``atomic_write``): a report is either the old text or the new,
never half. Never raises: a report that could not be written comes back as the
reason, which the window shows beside the findings (they are still on screen).
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from platterpus import paths
from platterpus.atomic_write import atomic_write_text

log = logging.getLogger(__name__)


def reports_dir() -> Path:
    """Where the report goes: the one folder of files to send (R270).

    Read at call time, not import time, so a test that points ``paths.SEND_DIR``
    at a temporary folder is obeyed.
    """
    return paths.SEND_DIR


def report_name(when: datetime) -> str:
    """``oldripcheck<UTC stamp>.txt``: ASCII letters and digits only, then ``.txt``."""
    return f"oldripcheck{when.strftime('%Y%m%dt%H%M%Sz')}.txt"


def write_report(text: str, path: Path) -> str | None:
    """Write ``text`` to ``path`` atomically; ``None``, or why it could not be."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(path, text)
    except OSError as exc:
        log.warning("could not save the old-rip check report %s: %s", path, exc)
        return f"The report could not be saved to {path}: {exc}"
    log.info("old-rip check report saved: %s", path)
    return None
