"""Every generated diagram: where its file lives, which document shows it, how to draw it.

**The document that shows a diagram owns its text alternative.** Each diagram is
shown by exactly one Markdown file, as ``![alt](target)``, and :func:`render`
reads that alt and writes it into the SVG's ``<desc>``. So the words a screen
reader hears are written once, where a reader of the Markdown sees them, and
editing them makes the committed picture stale until it is drawn again: the
``--check`` of ``scripts/emit_diagrams.py`` says so. A diagram no document shows
has no alt, and :func:`render` refuses it.

**Where the files live, and why there** (each a file by nature: a picture is not
text a Markdown page can hold, and GitHub drops inline SVG from Markdown):

* the guide's three, in ``src/platterpus/guide/diagrams/``: app content, shipped
  in the package like the guide itself (KDD-42 W6), beside the ``images/`` folder
  the rig shoot fills, and apart from it, because the shoot's pictures are
  photographs under their own budget and status and these are drawings;
* the contributors' twelve, in ``docs/diagrams/`` (two from 2026-12-16, ten from
  2026-12-21): they explain the code and must not ship to users, so not the
  package; not ``assets/``, which holds the app's icon for the build;
* the README's three, beside them in ``docs/diagrams/`` (2026-12-21, TASKS R399):
  the README is read on GitHub and in a source checkout, never inside the app, so
  they are not package content either.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from diagramgen import (
    acceptance,
    code_map,
    contracts,
    contributor,
    disc_flow,
    guide,
    protocol_states,
    readme,
    window_map,
    workflow,
)
from platterpus.getting_started import image_references
from platterpus.svg_picture import Picture

GUIDE_MD: Final[str] = "src/platterpus/guide/getting-started.md"


@dataclass(frozen=True)
class Diagram:
    """One diagram: its file and the document that shows it, both repo-relative."""

    path: str
    shown_in: str
    build: Callable[[str], Picture]

    @property
    def target(self) -> str:
        """The image's target as its document writes it: relative to the document."""
        return os.path.relpath(self.path, os.path.dirname(self.shown_in))


DIAGRAMS: Final[tuple[Diagram, ...]] = (
    Diagram(
        "src/platterpus/guide/diagrams/setup-steps.svg", GUIDE_MD, guide.setup_steps
    ),
    Diagram(
        "src/platterpus/guide/diagrams/how-it-reaches-cyanrip.svg",
        GUIDE_MD,
        guide.how_it_reaches_cyanrip,
    ),
    Diagram(
        "src/platterpus/guide/diagrams/main-window.svg",
        GUIDE_MD,
        window_map.main_window,
    ),
    Diagram(
        "docs/diagrams/seam-route.svg", "docs/architecture.md", contributor.seam_route
    ),
    Diagram(
        "docs/diagrams/handshake-round.svg",
        "docs/cyanrip-handshake.md",
        contributor.handshake_round,
    ),
    # The contributor guides' six (the owner, 2026-12-21: "add options, diagrams,
    # flow charts, whatever to make our readme and such easy to use").
    Diagram(
        "docs/diagrams/code-layers.svg", "docs/architecture.md", code_map.code_layers
    ),
    Diagram(
        "docs/diagrams/worker-threads.svg",
        "docs/architecture.md",
        code_map.worker_threads,
    ),
    Diagram(
        "docs/diagrams/release-prep.svg", "docs/architecture.md", workflow.release_prep
    ),
    Diagram(
        "docs/diagrams/release-workflow.svg",
        "docs/architecture.md",
        workflow.release_workflow,
    ),
    Diagram(
        "docs/diagrams/test-gates.svg", "docs/testing.md", workflow.where_tests_run
    ),
    Diagram(
        "docs/diagrams/branch-flow.svg",
        "docs/github-workflow-sop.md",
        workflow.branch_flow,
    ),
    # The README's three (the same word of the owner's; TASKS R399).
    Diagram("docs/diagrams/install-ways.svg", "README.md", readme.install_ways),
    Diagram("docs/diagrams/first-launch.svg", "README.md", readme.first_launch),
    Diagram("docs/diagrams/rip-path.svg", "README.md", readme.rip_path),
    # The reference documents' four (the same words of the owner's, 2026-12-21).
    Diagram(
        "docs/diagrams/test-chooser.svg", "docs/test-plan.md", acceptance.test_chooser
    ),
    Diagram(
        "docs/diagrams/full-run-discs.svg",
        "docs/test-plan.md",
        disc_flow.full_run_discs,
    ),
    Diagram(
        "docs/diagrams/rip-argv-checks.svg",
        "docs/dependency-contracts.md",
        contracts.rip_argv_checks,
    ),
    Diagram(
        "docs/diagrams/handshake-states.svg",
        "docs/cyanrip-handshake.md",
        protocol_states.handshake_states,
    ),
)


def alt_text(diagram: Diagram, root: Path) -> str:
    """The alt its document gives it, or ``""`` when the document does not show it."""
    try:
        text = (root / diagram.shown_in).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    found = [r.alt for r in image_references(text) if r.target == diagram.target]
    return found[0] if found else ""


def render(diagram: Diagram, root: Path) -> str:
    """The diagram's SVG text, with its document's alt as its description.

    Raises ``ValueError`` when the document shows it with no alt, or not at all:
    a picture with no text alternative is not finished (WCAG 1.1.1).
    """
    alt = alt_text(diagram, root)
    if not alt:
        raise ValueError(
            f"{diagram.shown_in} does not show {diagram.target} with alt text; "
            f"add ![<what it shows>]({diagram.target}) where it belongs"
        )
    return diagram.build(alt).svg()
