# SPDX-License-Identifier: GPL-3.0-only
"""The rip report's ``ctdb.submission``: built, eligible, sent, and why not (TASKS R43).

Schema v54. Every rip whose CTDB check ran carries it, so the record says, of each
rip, whether it could have been sent to CTDB and why it was not, from the same
rule the dry run and a sender use (``ctdb/submission_eligibility.py``). In this
release nothing is built or sent by a rip: the gate is closed
(``ctdb/submission_gate.SUBMISSION_ALLOWED``), and building needs a second pass
over the audio (the syndromes) that a rip pays for only when it would send. The
dry run builds it on request (``uiscript/ctdb_submission_verbs.py``).

``not_sent_because`` takes the first reason that applies, in the order a sender
would meet them: the gate, then the person's setting, then the rip's own
eligibility. ``eligible`` and ``refusals`` are given whatever the gate says, so a
reader sees which rips would have been eligible.

Pure: reads only the report's own blocks; never raises.
"""

from __future__ import annotations

from collections.abc import Mapping

from platterpus.ctdb import submission_gate
from platterpus.ctdb.submission_eligibility import submission_eligibility
from platterpus.ctdb.submission_gate import GATE_CLOSED, SETTING_OFF

#: The ``Config`` field of the Settings row (``config.Config.ctdb_submit_after_rip``).
SETTING_KEY: str = "ctdb_submit_after_rip"


def _setting(report: Mapping[str, object]) -> bool | None:
    """The person's setting as the report recorded it; None when not recorded."""
    settings = report.get("settings")
    if not isinstance(settings, Mapping):
        return None
    value = settings.get(SETTING_KEY)
    return value if isinstance(value, bool) else None


def submission_block(report: Mapping[str, object]) -> dict[str, object]:
    """``ctdb.submission`` for ``report`` (module docstring). Never raises."""
    try:
        verdict = submission_eligibility(report)
        setting = _setting(report)
        if not submission_gate.SUBMISSION_ALLOWED:
            why = GATE_CLOSED
        elif setting is not True:
            why = SETTING_OFF
        elif not verdict.eligible:
            why = verdict.reason
        else:
            why = "a rip builds and sends only once the gate is open"
        return {
            "eligible": verdict.eligible,
            "reason": verdict.reason,
            "refusals": [
                {"code": r.code, "sentence": r.sentence} for r in verdict.refusals
            ],
            "built": False,
            "sent": False,
            "not_sent_because": why,
            "gate": "open" if submission_gate.SUBMISSION_ALLOWED else "closed",
            "setting": setting,
        }
    except Exception:  # noqa: BLE001 — a report field must never stop the report
        return {
            "eligible": False,
            "reason": "not determined: the report could not be read",
            "refusals": [],
            "built": False,
            "sent": False,
            "not_sent_because": GATE_CLOSED,
            "gate": "closed",
            "setting": None,
        }
