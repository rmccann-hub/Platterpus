"""One AccurateRip result as one line of the re-read record: the one builder.

Two places write this line: the rip, into the sidecar it leaves beside the log, and
``rip_addendum``, when it rebuilds that block from a report. Each had its own copy,
and both added the confidence after words that already gave it, so a person read
*"accurately ripped, confidence 128 — confidence 128"* (TASKS R417).

Pure: no I/O, no Qt.
"""

from __future__ import annotations

import re
from typing import Final

#: A confidence as the ripper's own words give it, the whole number.
_CONFIDENCE: Final = re.compile(r"\bconfidence (\d{1,9})\b")


def accuraterip_text(crc: object, result: object, confidence: object) -> str:
    """``<CRC> — <result> — confidence <n>``, each part only when there is one.

    The confidence is added only when the ripper's own words do not already give
    it, as cyanrip's always do. It is left out, never written as ``confidence
    None``, when the ripper reported none: a made-up zero would read as "checked,
    no agreement" where the truth is "not reported".
    """
    words = str(result or "").strip()
    parts = [part for part in (str(crc or "").strip(), words) if part]
    if isinstance(confidence, int):
        # Compared whole: "confidence 12" is not given by "confidence 128".
        if str(confidence) not in _CONFIDENCE.findall(words):
            parts.append(f"confidence {confidence}")
    return " — ".join(parts)
