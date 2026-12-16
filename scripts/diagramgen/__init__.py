"""The diagrams the guide and the contributor docs show, drawn as SVG (TASKS R314, R316).

``scripts/emit_diagrams.py`` is the command; this package is what it draws, split
by audience so each module stays small (CLAUDE.md, *Modules*), the arrangement
``scripts/emit_bom.py`` has over ``scripts/bommap/``:

* ``shapes``     — a box of wrapped text, a numbered mark: the pieces every
                   diagram is made of
* ``guide``      — the getting-started guide's setup steps and how the app
                   reaches the ripper, for a first-time user
* ``window_parts``— what the guide's map of the main window shows, and why a
                   map and not a screenshot
* ``window_map`` — that map, drawn
* ``contributor``— the seam's route and a handshake round's laps, for
                   ``docs/architecture.md`` and ``docs/cyanrip-handshake.md``
* ``catalogue``  — every diagram, where its file lives and its text alternative

Every word a diagram shows that the app also shows (a button, a path, the
container's name) is read from the code that defines it, never retyped, so a
renamed button cannot leave a picture behind. The drawing itself is
``platterpus.svg_picture``, which the app's own chart uses too.
"""

from __future__ import annotations
