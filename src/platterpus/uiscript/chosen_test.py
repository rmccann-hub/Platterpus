"""What a person chose on the Run tests screen, and the sentences that describe it.

TASKS R188. The screen offers three ways to choose (a pre-built test, a
combination of blocks, a script file); each becomes one :class:`ChosenTest`,
the one value the session is started from, so the three cannot drift into three
ways of starting a run. The box under the choice (*what will run, its time
estimate, and whether it counts as evidence*) is :func:`summary`, here and pure,
so a test can read the exact sentence the owner will.

**Titles, never internal names.** The first build showed "needripper,
drivesetup" in its "Runs, in order" line, and the owner's screenshots caught it.
Every name shown here goes through :func:`platterpus.uiscript.blocks.title_of`.

Pure and Qt-free; nothing here raises.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.uiscript import find_script, run_sizes
from platterpus.uiscript.prebuilt import (
    PrebuiltTest,
    combination_test,
    evidence_sentence,
)
from platterpus.uiscript.script_files import ScriptFileCheck
from platterpus.update_check import is_newer

#: The name a script file's run carries in its report: never "" (which a hand
#: run in the console has) and never "full", so a file is never evidence.
FILE_TEST_PREFIX: Final[str] = "file:"

#: The name a run started from the test-script console carries in its report
#: (TASKS R262): never "" and never "full", so an edited script is never evidence,
#: and letters only, because the session writes it into a file of this name.
CONSOLE_TEST_NAME: Final[str] = "console"

#: How a size reads on the screen.
SIZE_WORDS: Final[dict[str, str]] = {
    run_sizes.QUICK: "Quick",
    run_sizes.STANDARD: "Standard",
    run_sizes.FULL: "Full",
}


@dataclass(frozen=True)
class ChosenTest:
    """One test, ready to run: what it is, what it runs, and why it cannot."""

    #: The name the report records (``uiscript/prebuilt.py``, or ``file:<name>``).
    name: str
    title: str
    size: str
    #: The script text it runs, ``run-block`` lines unexpanded.
    text: str
    #: The file it IS, when it is one; the session then loads that file.
    path: Path | None
    blocks: tuple[str, ...] = ()
    #: What it runs, in order, by title.
    titles: tuple[str, ...] = ()
    duration: str = ""
    #: Why it cannot run; ``""`` when it can.
    problem: str = ""
    #: Something to know before running it; ``""`` for nothing.
    note: str = ""

    @property
    def runnable(self) -> bool:
        return not self.problem and bool(self.text.strip())


def from_prebuilt(test: PrebuiltTest) -> ChosenTest:
    """A pre-built test as a choice (a combination is one, too)."""
    text, problem = test.text()
    return ChosenTest(
        test.name,
        test.title,
        test.size,
        text,
        test.packaged_path(),
        test.block_names(),
        test.run_titles(),
        test.duration,
        problem,
    )


def from_combination(ticked: list[str]) -> ChosenTest:
    """The ticked blocks as a choice; not runnable when nothing is ticked."""
    choice = from_prebuilt(combination_test(ticked))
    if not ticked:
        return ChosenTest(
            choice.name,
            choice.title,
            choice.size,
            "",
            None,
            problem="Tick at least one test.",
        )
    return choice


def from_file(check: ScriptFileCheck, *, yours: bool = False) -> ChosenTest:
    """A checked script file as a choice; its problems are why it cannot run."""
    label = f"{check.path.name} (yours)" if yours else check.path.name
    return ChosenTest(
        FILE_TEST_PREFIX + check.path.name,
        label,
        run_sizes.FULL,
        check.text,
        check.path,
        titles=(f"the script {label}, {check.steps} step(s)",),
        problem="\n".join(check.problems),
        note=other_copy_note(check),
    )


def other_copy_note(check: ScriptFileCheck) -> str:
    """Said when a file has a packaged script's name and is not that script.

    TASKS R165: a test downloaded for an older Platterpus and kept is chosen by its
    name, and runs that version's steps and time limits. Only ``--run-script`` said
    which copy it had found; the screen people use did not.
    """
    shipped = find_script.packaged_script_it_differs_from(check.path, check.text)
    if not shipped:
        return ""
    return (
        f"⚠ This file is not the same as the {shipped} inside this Platterpus: it is "
        "from another version, or it was changed."
    )


def newer_version_note(newest: str, current: str) -> str:
    """Said above Run when ``newest`` is a later Platterpus than ``current``, or ``""``.

    TASKS R165. The tests come inside the app, so an old app runs its own old tests
    and nothing in them can say so. A test then takes hours and tells about a
    version that has already been replaced.
    """
    if not is_newer(newest, current):
        return ""
    return (
        f"⚠ Platterpus {newest} is out, and this is {current}. Update first, with "
        "Help → Check for updates…: a test tells only about the version it runs on."
    )


def from_console(text: str, size: str = run_sizes.FULL) -> ChosenTest:
    """The test-script console's script as a choice (TASKS R262).

    ``size`` is the size of the test Run tests opened in the console, or Full
    for a script typed in. Not runnable when the editor is empty: an empty text
    with no file would otherwise reach the session's default script.
    """
    return ChosenTest(
        CONSOLE_TEST_NAME,
        "the script in the test-script console",
        size,
        text,
        None,
        titles=("the script in the test-script console",),
        problem="" if text.strip() else "The test-script console holds no script.",
    )


def summary(choice: ChosenTest, estimate: str = "") -> str:
    """The box under the choice: what runs, how long, and whether it is evidence.

    The choice's own note comes first: it is to be read before pressing Run.
    """
    if choice.problem:
        return f"⚠ {choice.title} cannot run:\n{choice.problem}"
    lines = [choice.note] if choice.note else []
    lines.append(f"Runs, in order: {', '.join(choice.titles)}.")
    size = SIZE_WORDS.get(choice.size, choice.size)
    time = f"Size: {size}."
    # One figure, not two (TASKS R263): the window's own estimate when there is
    # one (this disc, this drive), else the test's worked-out length.
    if choice.duration and not estimate:
        time += f" Takes {choice.duration}."
    lines.append(time)
    if estimate:
        lines.append(estimate)
    lines.append(evidence_sentence(choice.size, choice.name))
    return "\n".join(lines)


def run_words(title: str, named: str, fallback: str) -> str:
    """A message's words about a test run, naming the test when it is known.

    Gap G33 (TASKS R305): a Disc census or a Drive tests run was told "The
    acceptance test did not start" or "Acceptance run finished". ``named`` holds
    ``{test}``, filled with the chosen test's title in quotes, so a census reads
    “Disc census” finished; ``fallback`` is the old wording, kept for a caller
    that named no title. Pure; ``str.replace``, so a brace in a title is safe.
    """
    title = title.strip()
    if not title:
        return fallback
    return named.replace("{test}", f"\u201c{title}\u201d")
