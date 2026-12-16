# SPDX-License-Identifier: GPL-3.0-only
"""THE GATE: whether Platterpus may send anything to CTDB. It is closed (TASKS R43).

:data:`SUBMISSION_ALLOWED` is ``False``. The one sender,
``adapters/ctdb_submit.CtdbHttpSubmitter.submit``, returns before it builds a byte
while it is, and the rip report's ``ctdb.submission`` says so on every rip. Here,
in a module with no network and no adapter, so the report builder, which is kept
adapter-free (``ctdb/coverage.py`` says why), can read it too.

**Why closed.** The owner's word of 2026-12-16, on a real submission: *"wait until
we can do a get some better confirmed acceptance testing done here one our own pc
first, but build the structure to do so."* It opens only on the owner's word,
after the acceptance TASKS R43 records:

1. a dry run in the Full acceptance run builds the reference disc's submission and
   never sends it, and the run finds it equal to what CTDB holds for entry 32115
   (``ctdb-submission-dry-run compare``, then ``expect-ctdb-submission 32115``;
   ``compare``, not ``eligible``, because on the owner's drive track 5 is usually
   repaired from CTDB and the rule refuses a repaired rip, so the real submission
   of step 4 needs a rip whose track 5 was read right: TASKS R43);
2. the damaged disc's rip is refused, with its reason
   (``ctdb-submission-dry-run refused``);
3. two Full acceptance runs build the identical submission (the dry run's ``fingerprint``);
4. then one real confirmation of entry 32115, on the owner's word, read back from
   CTDB to see it counted. Only after that is the default (off) revisited.

``tests/test_ctdb_submit.py`` pins it ``False``. Opening it is a one-line commit
that names the owner's word and the acceptance it followed.
"""

from __future__ import annotations

from typing import Final

#: THE GATE. ``False`` until the owner's word after R43's acceptance (module docstring).
SUBMISSION_ALLOWED: Final[bool] = False

#: The sentence every surface gives while the gate is closed.
GATE_CLOSED: Final[str] = (
    "sending to CTDB is not available in this version: it opens once a test "
    "submission has been checked (TASKS R43)"
)

#: The sentence when the gate is open and the person's setting is off.
SETTING_OFF: Final[str] = "sending to CTDB is off in Settings"
