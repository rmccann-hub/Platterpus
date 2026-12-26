"""The folder of files to send: the words for it, and the names of what is in it.

**Why this module exists** (the owner, 2026-12-05: *"make it so everything, all
logs and files are all in the same locatoin to get here, i dont want to need to
look around"*; TASKS R270). Every test bundle and every report bundle is written
to ONE folder, `paths.SEND_DIR` (``output-platterpus/bundles/`` in
Downloads). For that to help,
three things have to be said the same way everywhere: what each file in the
folder is called (:func:`bundle_kind`), what the folder is called on the menu and
on every closing dialog's button (:data:`OPEN_SEND_FOLDER_LABEL`), and the lines
that name the one file to send (:func:`send_folder_lines`).

Pure and Qt-free, so the bundler (`evidence_bundle`), the test session
(`test_session`), the script runner and the window all take the words from here,
and a test can hold them without a window. The folder's PATH is not here: it is
`paths.send_dir`, with every other path the program uses.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from platterpus.help_content import WHERE_TO_SEND

#: The word a REPORT BUNDLE's name carries (the glossary's *report bundle*): one
#: rip's own archive, made by the rip pane. A test bundle carries its test's name
#: instead (:func:`bundle_kind`), so the folder of files to send
#: (`paths.SEND_DIR`) says what each file is without opening it (TASKS R270).
REPORT_BUNDLE_KIND: Final[str] = "Reportbundle"

#: What a test bundle is called when nothing names its test.
TEST_BUNDLE_KIND: Final[str] = "Testrun"


#: The words for the folder of files to send, on its menu item (Help) and on
#: every closing dialog's button, so the person meets one name for it (TASKS R270).
OPEN_SEND_FOLDER_LABEL: Final[str] = "Open the folder of files to send"

#: Where that item is on the menu bar: in Help's *Report a problem* submenu, with
#: the other ways to send us information, since the menu bar's redesign (TASKS
#: R348). Every route that names the menu item says this path. Spelled out, not
#: formatted from the label, so `tests/test_help_documents_the_menu.py` can read
#: the path it names; a test holds it to the label.
OPEN_SEND_FOLDER_PATH: Final[str] = (
    "Help → Report a problem → Open the folder of files to send"
)


def send_folder_lines(bundle: Path) -> str:
    """The lines every finished run and rip uses to name its one file. PURE.

    One function, so the test-run dialog, the rip pane and the app log say it
    the same way (the owner, 2026-12-05: *"i dont want to need to look around"*):
    the file, then the folder it is in, which is the same folder for every test
    bundle and report bundle, then how to get back there. The menu item is
    spelled out rather than formatted in from :data:`OPEN_SEND_FOLDER_LABEL`, so
    `tests/test_help_documents_the_menu.py` can read the path it names; a test
    holds the two equal.
    """
    # WHERE it goes, after where it is (TASKS R294, gap G21): the box used to say
    # "send this one file" and never said to whom. The sentence is the Guide's
    # too, from one constant, so the box and the Guide cannot name two routes.
    return (
        "Send this one file:\n\n"
        f"{bundle}\n\n"
        f"It is in the folder of files to send, {bundle.parent}, where every "
        "test bundle and report bundle goes. Help → Report a problem → Open the "
        f"folder of files to send opens it at any time.\n\n{WHERE_TO_SEND}"
    )


def bundle_kind(name: str, *, default: str = TEST_BUNDLE_KIND) -> str:
    """A test's or script's name as the word a bundle's file name carries. PURE.

    ASCII letters only, the first a capital and the rest lower case: "Disc
    census" becomes ``Disccensus``, ``fullacceptance.txt`` becomes
    ``Fullacceptance``. **Letters only, no digits**, so the stamp after it (which
    starts with a digit) is never read as part of the name: "Repeat rips ×5"
    becomes ``Repeatrips``. A name with no letters at all gives ``default``.
    A ``.txt`` suffix is dropped first, so a script file and the test it holds
    name their bundles alike.
    """
    stem = name[:-4] if name.lower().endswith(".txt") else name
    letters = "".join(ch for ch in stem if ch.isascii() and ch.isalpha()).lower()
    return letters.capitalize() if letters else default
