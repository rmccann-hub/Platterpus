"""The roadmap's live status and the pending parity list, generated from our records.

The owner's words (2026-12-16, TASKS R367): *"can you mke it so that any update
to the base file automatically updates any roadmaps and such? and looks for any
new or missing parity items and add them to a pending list?"* The base file is
``TASKS.md``. ``scripts/emit_roadmap.py`` is the command; this package is what it
runs, split by job so each module stays small (CLAUDE.md, *Modules*), the same
arrangement as ``scripts/emit_bom.py`` over ``scripts/bommap/``:

* ``records``       — the task list's rows and the state of each, read ONE way
                      for every reader (``tests/test_eac_parity_is_current.py``
                      reads through it too)
* ``parity_tables`` — ``docs/eac-parity.md``'s Part H.7 and Part F3 tables, and
                      the fork's own parity table
* ``steps``         — which rows each step of the roadmap names
* ``scan``          — the pending parity items: a gap one record names and another
                      does not, or a closed row still called open
* ``render``        — the two generated blocks, and the state a block carries
                      from one run to the next

**Every reader here is pure and never raises.** They read free text that people
edit by hand, so an odd line yields a best-effort answer, never an exception;
``tests/test_roadmap_emitted.py`` holds each to that with a ``hypothesis``
property. What could not be read is reported as a finding, never dropped.

The package needs nothing beyond the standard library, because the pre-commit
hook runs it with whatever ``python3`` the committer has.
"""

from __future__ import annotations
