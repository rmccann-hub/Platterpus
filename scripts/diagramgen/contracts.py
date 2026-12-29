"""``docs/dependency-contracts.md``'s picture (the owner, 2026-12-21: *"add options,
diagrams, flow charts, whatever to make our readme and such easy to use. make it
accurate"*): every check a rip's arguments pass before cyanrip runs.

The route the checked arguments then take is ``docs/architecture.md`` §1's picture
(``contributor.seam_route``), not drawn twice.

**Read, never typed.** The checks are the calls ``CyanripImpl._build_rip_argv`` and
the chokepoint ``assert_metadata_lookup_disabled`` make, read from their source in
order, so a check added, renamed or removed changes the picture or makes it raise.
The handshake's states are ``protocol_states.py``'s, a module of their own because
the two pictures share nothing but the seam.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from pathlib import Path
from typing import Final

from diagramgen.contributor import HOST_EXPORT, WIDTH
from diagramgen.shapes import (
    SOURCE,
    Step,
    column,
    heading,
)
from platterpus.adapters import (
    cyanrip_backend,
    cyanrip_name_lengths,
    cyanrip_shared_names,
)
from platterpus.svg_picture import Picture

REPO: Final[Path] = Path(__file__).resolve().parents[2]

#: A call of one of the module's guards: ``assert_numeric_args_in_range(argv)``.
_ASSERT_CALL: Final[re.Pattern[str]] = re.compile(r"\b(assert_\w+)\(")
#: The builder's own input checks a box names, each a function the module has.
_INPUT_CHECKS: Final[tuple[str, ...]] = (
    "_tracks_on_disc",
    "_disc_position",
    "_reject_path_reference_values",
)


def _calls(function: Callable[..., object]) -> list[str]:
    """The ``assert_…`` guards ``function`` calls, in order, each once."""
    source = inspect.getsource(function)
    body = source.split('"""', 2)[-1] if source.count('"""') >= 2 else source
    found: list[str] = []
    for name in _ASSERT_CALL.findall(body):
        if name not in found:
            found.append(name)
    return found


def _module_has(name: str) -> str:
    """``name``, after checking ``cyanrip_backend`` defines it: a rename raises."""
    if not callable(getattr(cyanrip_backend, name, None)):
        raise ValueError(f"the argv picture names {name}, which cyanrip_backend lacks")
    return name


def rip_argv_checks(alt: str) -> Picture:
    """``docs/diagrams/rip-argv-checks.svg``: what a rip's arguments pass first."""
    pic = Picture(
        WIDTH, 0, "What a rip's arguments pass before cyanrip runs", alt, SOURCE
    )
    heading(
        pic,
        "What a rip's arguments pass before cyanrip runs",
        "adapters/cyanrip_backend.py, its calls read in order; any refusal is a "
        "RipError and the rip does not start",
    )
    builder = cyanrip_backend.CyanripImpl._build_rip_argv
    chokepoint = cyanrip_backend.assert_metadata_lookup_disabled
    built = _calls(builder)
    if chokepoint.__name__ not in built:
        raise ValueError(f"_build_rip_argv no longer calls {chokepoint.__name__}")
    at = built.index(chokepoint.__name__)
    before, after = built[:at], built[at + 1 :]
    chained = [name for name in _calls(chokepoint) if name != chokepoint.__name__]
    if not chained or not after:
        raise ValueError(f"{chokepoint.__name__} or the builder's tail calls no guard")
    # A guard is the backend's own, or one about the files' names, whose two modules
    # the builder imports inside itself because they import the backend.
    homes = (cyanrip_backend, cyanrip_name_lengths, cyanrip_shared_names)
    for name in (*before, *after):
        if not any(callable(getattr(home, name, None)) for home in homes):
            raise ValueError(f"_build_rip_argv calls {name}, which no module defines")
    inputs = ", ".join((*(_module_has(name) for name in _INPUT_CHECKS), *before))
    steps = (
        Step(
            "CyanripImpl._build_rip_argv",
            "Builds every rip's arguments from the settings and your tags, -N "
            f"always. A value the disc or cyanrip cannot take is refused here: {inputs}.",
        ),
        Step(
            f"{chokepoint.__name__}: the argv chokepoint",
            "Refuses a rip without -N (Critical rule 5), then runs, in order: "
            + ", ".join(chained)
            + ". A script's cyanrip step goes through it too.",
            "accent",
        ),
        Step(
            "Then three flags only a drive test may send",
            "Refused in a rip: " + ", ".join(after) + ".",
        ),
        Step(
            "subprocess.Popen(argv), with no shell",
            f"To {HOST_EXPORT}, which enters the container: the route is "
            "architecture.md §1's picture.",
        ),
    )
    spans = column(pic, 20, 70, WIDTH - 40, steps, gap=22.0)
    pic.height = int(spans[-1][1] + 20)
    return pic
