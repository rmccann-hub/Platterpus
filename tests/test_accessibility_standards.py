"""WCAG 2.2 AA criteria this app can be held to, enforced rather than asserted.

**Where this came from.** The maintainer commissioned a UI/UX and accessibility
standards review (2026-08-14) and asked for an audit against it, plus rules "so
we do not regress". The review targets *web* line-of-business apps; Platterpus is
desktop Qt, so the DOM-specific half of it (``scroll-padding-top``,
``appearance: base-select``, reflow to 320 px, TV safe areas) does not transfer
and is deliberately not tested here. Pretending it did would be the kind of
box-ticking that makes a conformance claim worthless.

**What does transfer is tested here, and the audit found the app already passing
most of it.** That is exactly when a rule is worth writing down: a passing state
with nothing holding it decays silently, and `CLAUDE.md` is explicit that a
comment where a check belongs is not a fix. Each test below therefore pins a
property the app *currently has*, so the regression is what fails — not the
adoption.

Criteria covered, with why each is testable from source:

* **1.4.1 Use of Color (A)** — every verdict level must carry a non-colour
  marker. ~8% of men have red/green CVD, and a greyscale screenshot or a
  forced-colors theme drops hue entirely. Measured by calling the *real* verdict
  function, not by reading the source for glyphs.
* **2.1.4 Character Key Shortcuts (A)** — the review names this "the criterion
  most often missed on Excel-like grids". Single-character shortcuts fire on
  speech input. We have none; this keeps it that way.
* **3.2.6 Consistent Help (A)** — help stays in one place, reachable by the
  platform's standard key.
* **2.5.8 Target Size (AA)** — 24 px floor, 44 px for committing actions.
* **4.1.3 Status Messages (AA)** — a state change is announced without stealing
  focus.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Final

import pytest

SRC = Path(__file__).resolve().parent.parent / "src" / "platterpus"
UI = SRC / "ui"

#: Markers that carry a status without colour. Deliberately a small closed set:
#: a glyph nobody recognises is not a second channel, and an ad-hoc one per
#: message would let two levels drift into looking alike.
STATUS_MARKERS: frozenset[str] = frozenset("✓⚠ⓘ✖")

#: Qt numbers the keys that type a character by their Unicode code point, and
#: every other key (F1, Esc, Delete, the arrows) from 0x01000000 up.
_FIRST_NON_CHARACTER_KEY: int = 0x01000000


def is_character_key_shortcut(sequence: object) -> bool:
    """True when ``sequence`` (a ``QKeySequence``) fires on a character key alone.

    WCAG 2.1.4: a shortcut made only of a letter, number, punctuation or symbol
    key. Only the FIRST key of a chord matters — ``Ctrl+K, R`` needs Ctrl held
    before anything fires. Shift is not a modifier for this purpose, because
    Shift+R still types a character.
    """
    from PySide6.QtCore import Qt

    if sequence.isEmpty():  # type: ignore[attr-defined]  # a QKeySequence
        return False
    first = sequence[0]  # type: ignore[index]  # a QKeySequence
    held = first.keyboardModifiers() & (
        Qt.KeyboardModifier.ControlModifier
        | Qt.KeyboardModifier.AltModifier
        | Qt.KeyboardModifier.MetaModifier
    )
    return not held and first.key().value < _FIRST_NON_CHARACTER_KEY


class TestUseOfColour:
    """1.4.1 — colour is reinforcement, never the only channel."""

    def test_every_verdict_level_carries_a_non_colour_marker(self) -> None:
        """Measured by *calling* the verdict function across the real branches.

        Reading the source for glyph literals would pass on a branch that builds
        its message some other way, so each case is constructed and run.
        """
        from platterpus.verdict import accuraterip_verdict

        # The fakes speak the classifier's REAL contract, read out of
        # `parsers/rip_log.accuraterip_is_match`: a match is `confidence >= 1`
        # AND a non-all-zero `local_crc`. The first version of this test invented
        # a `matched` attribute nothing reads, so every case fell through to the
        # same branch — and the floor below is what caught it, which is the
        # entire reason the floor is there.
        class _AR:
            def __init__(self, confidence: int | None, crc: str = "1A2B3C4D") -> None:
                self.confidence = confidence
                self.local_crc = crc

        class _Track:
            def __init__(self, *, exact: bool, variant: bool = False) -> None:
                hit = _AR(129)
                miss = _AR(None)
                self.copy_crc = "DEADBEEF"
                self.accuraterip_v1 = hit if exact else miss
                self.accuraterip_v2 = hit if exact else miss
                self.accuraterip_offset = _AR(200) if variant else None

        class _Log:
            def __init__(self, tracks: list[_Track]) -> None:
                self.tracks = tracks

        cases = {
            "all verified -> ok": _Log([_Track(exact=True) for _ in range(3)]),
            "some verified -> warn": _Log([_Track(exact=True), _Track(exact=False)]),
            "exact plus offset-variant -> warn": _Log(
                [_Track(exact=True), _Track(exact=False, variant=True)]
            ),
            "only offset-variant -> warn": _Log(
                [_Track(exact=False, variant=True) for _ in range(2)]
            ),
            "none matched -> neutral": _Log([_Track(exact=False) for _ in range(2)]),
        }

        seen: dict[str, set[str]] = {}
        for name, log in cases.items():
            message, level = accuraterip_verdict(log)
            if not message:
                continue
            first = message.strip()[0]
            assert first in STATUS_MARKERS, (
                f"the {name!r} verdict starts with {first!r}, which is not a "
                f"status marker — its level would be conveyed by COLOUR ALONE, "
                f"invisible to a CVD reader, a greyscale screenshot, or a "
                f"forced-colors theme. Message: {message[:90]!r}"
            )
            seen.setdefault(level, set()).add(first)

        assert len(seen) >= 2, (
            f"only {len(seen)} level(s) were exercised ({sorted(seen)}) — this "
            "check can pass by examining almost nothing; broaden the cases"
        )
        # Two levels sharing a marker is the failure this exists to catch: the
        # text would read the same and only the tint would differ.
        for level, markers in seen.items():
            assert len(markers) == 1, (
                f"level {level!r} uses inconsistent markers {markers} — a reader "
                "cannot learn what the symbol means"
            )
        collapsed = [m for markers in seen.values() for m in markers]
        assert len(set(collapsed)) == len(collapsed), (
            f"two levels share a marker ({seen}) — in greyscale they are "
            "indistinguishable, which is the whole failure mode 1.4.1 names"
        )

    def test_the_marker_check_would_notice_a_bare_message(self) -> None:
        """Non-triviality floor. Without this, a `STATUS_MARKERS` containing
        every character would make the test above pass unconditionally."""
        assert "3" not in STATUS_MARKERS
        assert "A" not in STATUS_MARKERS
        assert not STATUS_MARKERS & set("abcdefghijklmnopqrstuvwxyz0123456789 ")


class TestCharacterKeyShortcuts:
    """2.1.4 — the criterion the standards review calls most-often-missed."""

    def test_no_single_character_shortcut_anywhere(self) -> None:
        """A bare letter shortcut fires on speech input mid-dictation.

        We currently have none — every shortcut is a `QKeySequence.StandardKey`,
        which resolves to a modified key on each platform. This keeps it true:
        the moment someone writes `setShortcut("R")` the suite says why not.
        """
        offenders: list[str] = []
        for path in sorted(UI.rglob("*.py")):
            for lineno, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                match = re.search(r'setShortcut\(\s*["\']([^"\']*)["\']', line)
                if not match:
                    continue
                sequence = match.group(1)
                # A modifier makes it safe; a bare printable character does not.
                if not re.search(r"(Ctrl|Alt|Meta|Shift|F\d|Esc|Del|Ins)", sequence):
                    offenders.append(
                        f"{path.relative_to(SRC.parent)}:{lineno}: {sequence!r}"
                    )
        assert not offenders, (
            "single-character keyboard shortcuts (WCAG 2.1.4 Character Key "
            "Shortcuts, level A). These fire while a speech-input user is "
            "dictating. Use QKeySequence.StandardKey, or add a modifier:\n  "
            + "\n  ".join(offenders)
        )

    def test_no_menu_action_anywhere_carries_a_character_key_shortcut(
        self, qapp: object
    ) -> None:
        """The RENDERED half of the rule: every action in every menu a person can
        open — the menu bar's, each submenu at any depth, and the disc panel's
        album menu — read off the built window.

        The source sweep above reads ``setShortcut("…")`` string literals, so it
        cannot see a shortcut set through a ``QKeySequence`` object, a
        ``Qt.Key``, a ``StandardKey`` that a platform theme binds to a bare key,
        or an action a submenu or context menu adds at run time. This reads what
        Qt ended up with. Walked by ``conftest.window_menus``, the same walk the
        mnemonic rule in ``tests/test_ui_conformance.py`` uses.
        """
        from conftest import destroy_window, window_menus
        from test_ui_main_window import _make_window

        window = _make_window(qapp)  # type: ignore[arg-type]  # the qapp fixture
        menus = window_menus(window)
        try:
            kinds: set[str] = set()
            actions = shortcuts = 0
            offenders: list[str] = []
            for where, menu in menus:
                if where.startswith("album menu"):
                    kinds.add("album menu")
                elif "→" in where:
                    kinds.add("submenu")
                else:
                    kinds.add("menu")
                for action in menu.actions():  # type: ignore[attr-defined]  # a QMenu
                    if action.isSeparator():
                        continue
                    actions += 1
                    for sequence in action.shortcuts():
                        shortcuts += 1
                        if is_character_key_shortcut(sequence):
                            offenders.append(
                                f"{where}: {action.text()!r} -> {sequence.toString()!r}"
                            )
        finally:
            for where, menu in menus:
                if where.startswith("album menu"):
                    menu.deleteLater()  # type: ignore[attr-defined]  # built for us
            destroy_window(window)

        # FLOORS, each surface asserted on its own: a walk that stopped
        # descending into submenus, or stopped building the album menu, would
        # otherwise pass on the menu bar alone.
        assert kinds == {"menu", "submenu", "album menu"}, kinds
        assert actions >= 15, f"only {actions} menu action(s) examined"
        assert shortcuts >= 3, (
            f"only {shortcuts} shortcut(s) found — Quit, Settings and the User "
            "Guide carry one each, so the walk is not reading what Qt bound"
        )
        assert not offenders, (
            "single-character keyboard shortcuts on menu actions (WCAG 2.1.4). "
            "They fire while a speech-input user is dictating:\n  "
            + "\n  ".join(offenders)
        )

    def test_the_character_key_classifier_can_fail(self, qapp: object) -> None:
        """Non-triviality for the classifier the rendered sweep relies on.

        Shift does not count as a modifier here: Shift+R still types a character,
        and WCAG 2.1.4 is about keys that type one. A chord that STARTS with a
        modifier is safe, because nothing fires until the modifier is held.
        """
        from PySide6.QtGui import QKeySequence

        for bare in ("R", "Shift+R", ",", "5"):
            assert is_character_key_shortcut(QKeySequence(bare)), bare
        for safe in ("Ctrl+R", "Alt+Q", "Meta+X", "F1", "Del", "Ctrl+,", "Ctrl+K, R"):
            assert not is_character_key_shortcut(QKeySequence(safe)), safe

    def test_the_sweep_actually_reaches_the_ui_package(self) -> None:
        """Floor: a broken glob would make the check above pass by scanning
        nothing, which is indistinguishable from conformance."""
        modules = list(UI.rglob("*.py"))
        assert len(modules) >= 20, (
            f"only {len(modules)} modules under {UI} — the sweep is not reaching "
            "the UI package, so a clean result means nothing"
        )
        assert any("setShortcut" in p.read_text(encoding="utf-8") for p in modules), (
            "no setShortcut call found at all — either the sweep is looking in "
            "the wrong place or the menu lost its shortcuts; both are findings"
        )


class TestConsistentHelp:
    """3.2.6 — help lives in one predictable place."""

    def test_help_is_a_menu_with_the_platform_help_key(self) -> None:
        source = (UI / "main_window.py").read_text(encoding="utf-8")
        assert 'addMenu("&Help")' in source, "the Help menu moved or was renamed"
        assert "QKeySequence.StandardKey.HelpContents" in source, (
            "the user guide lost its standard Help key (F1 on this platform); "
            "3.2.6 wants help reachable the same way every time"
        )


class TestStatusMessages:
    """4.1.3 — a state change reaches assistive tech without stealing focus."""

    def test_the_announce_helper_exists_and_is_used(self) -> None:
        from platterpus.ui import accessibility

        assert hasattr(accessibility, "announce")
        users = [
            p.relative_to(SRC.parent)
            for p in UI.rglob("*.py")
            if "announce(" in p.read_text(encoding="utf-8")
            and p.name != "accessibility.py"
        ]
        assert users, (
            "nothing calls `announce()` — status changes are silent to a screen "
            "reader (WCAG 4.1.3), and a helper nobody calls is the shape this "
            "project has shipped three times"
        )

    def test_announcing_does_not_move_focus(self) -> None:
        """The 'without stealing focus' half, which is the part that gets lost.

        An announcement implemented as `setFocus()` would be *heard* and would
        also yank the user out of whatever they were doing mid-rip.
        """
        import inspect

        from platterpus.ui import accessibility

        src = inspect.getsource(accessibility.announce)
        assert "setFocus" not in src, (
            "announce() moves focus; a status update must not relocate the user"
        )


class TestTargetSize:
    """2.5.8 — 24 px floor, 44 px for anything that commits.

    Qt sizes most controls from the platform style, which is the WCAG
    "user-agent control" exception — but the moment we set an explicit height we
    have taken responsibility for it. So the rule is applied to *our own*
    explicit sizing, which is the only part we control and the only part that
    can regress silently.
    """

    MINIMUM_PX = 24

    COMMIT_PX = 44

    #: Every Qt call that sets a widget's size explicitly. A maximum counts too:
    #: it can squeeze a target below the floor as surely as a fixed size can.
    _SIZE_CALLS: frozenset[str] = frozenset(
        f"set{kind}{dim}"
        for kind in ("Fixed", "Minimum", "Maximum")
        for dim in ("Height", "Width", "Size")
    )

    @staticmethod
    def _int_constants(tree: ast.Module) -> dict[str, int]:
        """Module- and class-level ``NAME = <int>`` assignments, by name."""
        found: dict[str, int] = {}
        bodies = [tree.body] + [
            node.body for node in tree.body if isinstance(node, ast.ClassDef)
        ]
        for body in bodies:
            for node in body:
                target = value = None
                if isinstance(node, ast.AnnAssign) and isinstance(
                    node.target, ast.Name
                ):
                    target, value = node.target.id, node.value
                elif (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                ):
                    target, value = node.targets[0].id, node.value
                if (
                    target
                    and isinstance(value, ast.Constant)
                    and type(value.value) is int
                ):
                    found[target] = value.value
        return found

    @staticmethod
    def _resolve(node: ast.expr, constants: dict[str, int]) -> tuple[int | None, str]:
        """``(pixels, name)``: the value if it can be read statically, and the
        constant's name if it came from one. ``None`` means computed at run time
        (e.g. ``max(hint.width(), …)``), which sizes from content."""
        if isinstance(node, ast.Constant) and type(node.value) is int:
            return node.value, ""
        name = (
            node.id
            if isinstance(node, ast.Name)
            else node.attr
            if isinstance(node, ast.Attribute)
            else ""
        )
        return constants.get(name), name

    #: The module that holds the shared target sizes (TASKS R224). Its constants
    #: are read into every file's table, because a file sizes a button with the
    #: imported name and has no ``NAME = 44`` of its own to resolve it from.
    _SHARED_SIZES: Path = UI / "accessibility.py"

    def _shared_constants(self) -> dict[str, int]:
        """The shared target sizes, read from the module's own source."""
        tree = ast.parse(self._SHARED_SIZES.read_text(encoding="utf-8"))
        return self._int_constants(tree)

    def _explicit_sizes(self) -> tuple[list[tuple[str, int, str]], int]:
        """Every statically-known explicit size in ``ui/``, and how many calls
        were examined in total (resolved or not)."""
        sizes: list[tuple[str, int, str]] = []
        calls = 0
        shared = self._shared_constants()
        for path in sorted(UI.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            # The file's own constants win over a shared name it shadows.
            constants = {**shared, **self._int_constants(tree)}
            for node in ast.walk(tree):
                if not (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr in self._SIZE_CALLS
                ):
                    continue
                calls += 1
                args: list[ast.expr] = list(node.args)
                if (
                    len(args) == 1
                    and isinstance(args[0], ast.Call)
                    and getattr(args[0].func, "id", getattr(args[0].func, "attr", ""))
                    == "QSize"
                ):
                    args = list(args[0].args)
                for arg in args:
                    value, name = self._resolve(arg, constants)
                    if value == 0 and node.func.attr.startswith("setMinimum"):
                        # A minimum of 0 is Qt's own default: CLEARING a size we
                        # set, which constrains nothing (`message_box_fit` moves a
                        # label into a scroll area and hands its width to the
                        # area). A fixed or maximum 0 still counts — it squeezes.
                        continue
                    if value is not None:
                        where = f"{path.relative_to(SRC.parent)}:{node.lineno}"
                        sizes.append((where, value, name))
        return sizes, calls

    def test_no_explicit_size_drops_below_the_floor(self) -> None:
        """Every explicit size we set, including ``setFixedSize``/``setMaximum*`` and
        sizes given through a named constant, is at least 24 px (TASKS
        ``conv.a11y-target-size``: the old scan read literal ``setFixed/Minimum``
        heights and widths only, and had no floor)."""
        sizes, calls = self._explicit_sizes()
        # FLOOR: 15 calls and 14 resolvable values measured 2026-09-25; a scan that
        # stopped matching would otherwise pass by finding nothing.
        assert calls >= 12, f"only {calls} explicit sizing call(s) examined"
        assert len(sizes) >= 10, f"only {len(sizes)} size(s) could be read"
        offenders = [
            f"{where}: {value}px"
            for where, value, _ in sizes
            if value < self.MINIMUM_PX
        ]
        assert not offenders, (
            "explicitly sized below the 24 px WCAG 2.5.8 floor:\n  "
            + "\n  ".join(offenders)
        )

    def test_a_COMMIT_size_is_at_least_44px(self) -> None:
        """The second half of the convention: 44 px for anything that commits.

        A button that commits is sized through the one shared constant,
        ``ui.accessibility.COMMIT_HEIGHT_PX`` (TASKS R224; the ripper picker and
        Run tests each had their own copy until 2026-12-05, and the main window's
        rip buttons had none), so the rule is checked on every use of it.
        """
        sizes, _ = self._explicit_sizes()
        commits = [(w, v) for w, v, name in sizes if "COMMIT" in name]
        # FLOOR: 4 call sites measured 2026-12-05 (the main window's rip
        # buttons, in one loop; the ripper picker's two; Run tests' one).
        assert len(commits) >= 4, f"only {commits} commit size(s) found"
        small = [f"{w}: {v}px" for w, v in commits if v < self.COMMIT_PX]
        assert not small, "a commit control below 44 px:\n  " + "\n  ".join(small)

    def test_the_shared_constants_are_the_conventions_numbers(self) -> None:
        """The shared module says 44 and 24, the numbers `CLAUDE.md` names."""
        from platterpus.ui.accessibility import COMMIT_HEIGHT_PX, TARGET_FLOOR_PX

        assert COMMIT_HEIGHT_PX == self.COMMIT_PX
        assert TARGET_FLOOR_PX == self.MINIMUM_PX

    def test_no_window_keeps_its_own_commit_height(self) -> None:
        """One constant for a committing button's height, not one per window (R224).

        Three windows each kept a private 44, and the window that most needed
        one, the main window's rip controls, kept none. A second copy is how a
        window drifts, so no ``ui/`` module but the shared one may DEFINE an
        integer constant with ``COMMIT`` in its name; each imports it instead.
        """
        owners = []
        for path in sorted(UI.rglob("*.py")):
            if path == self._SHARED_SIZES:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            owners += [
                f"{path.relative_to(SRC.parent)}: {name}"
                for name in self._int_constants(tree)
                if "COMMIT" in name
            ]
        assert not owners, (
            "a window defines its own commit height; import "
            "ui.accessibility.COMMIT_HEIGHT_PX instead:\n  " + "\n  ".join(owners)
        )
        # The check can fail: the shared module itself defines one.
        assert any("COMMIT" in n for n in self._shared_constants())

    def test_the_rip_buttons_are_44px_tall(self, qapp: object) -> None:
        """Start rip, Cancel and Force stop commit, so each is held to 44 px (R224).

        Measured on the built widget, not read from source: the sweep above
        proves a call exists, this proves the buttons the main window shows carry
        it. Force stop is hidden at rest and Cancel disabled; a minimum height is
        a property of the widget in every state, so each is checked as built.
        """
        from platterpus.config import Config
        from platterpus.ui.accessibility import COMMIT_HEIGHT_PX
        from platterpus.ui.rip_controls import RipControls

        controls = RipControls(Config())
        buttons = {
            "Start rip": controls._start_button,
            "Cancel": controls._cancel_button,
            "Force stop": controls._force_stop_button,
        }
        short = {
            label: button.minimumHeight()
            for label, button in buttons.items()
            if button.minimumHeight() < COMMIT_HEIGHT_PX
        }
        assert not short, f"a rip button below {COMMIT_HEIGHT_PX} px: {short}"
        controls.deleteLater()

    def test_every_committing_button_is_44px_tall(self, qapp: object) -> None:
        """Every button that commits a change to disk, the drive or the install
        is 44 px, measured on the built windows (TASKS R307, gap G39; the owner's
        "Every committing button (Recommended)" of 2026-12-05).

        The list is the owner's: Uninstall…, Save offset, Settings' OK (and
        Apply, which saves the same way), the ripper picker's Install and Run
        tests' Run (both swept above as uses of the shared constant, and Run is
        also measured in `tests/test_ui_run_tests_dialog.py`), and the rip
        buttons above. A button that only opens a window that
        asks first, or that saves nothing (Cancel, Restore Defaults), is not one.
        """
        from PySide6.QtWidgets import QDialogButtonBox

        from platterpus.adapters.rip_backend import RipBackend
        from platterpus.config import Config
        from platterpus.ui.accessibility import COMMIT_HEIGHT_PX
        from platterpus.ui.drive_setup_dialog import DriveSetupDialog
        from platterpus.ui.settings_dialog import SettingsDialog
        from platterpus.ui.uninstall_dialog import UninstallDialog

        class _Backend(RipBackend):
            def list_drives(self):  # type: ignore[no-untyped-def,override]
                return []

            def disc_info(self, drive, **_asked: object):  # type: ignore[no-untyped-def,override]
                raise NotImplementedError

            def rip(self, *a, **kw):  # type: ignore[no-untyped-def,override]
                raise NotImplementedError

            def version(self) -> str:
                return "fake"

            def supports_offset_detection(self) -> bool:
                return False

            def supports_cache_analysis(self) -> bool:
                return False

        settings = SettingsDialog(Config())
        uninstall = UninstallDialog(
            build_engine=lambda: (None, None),  # type: ignore[arg-type,return-value]  # no scan
            scan_on_open=False,
        )
        drive = DriveSetupDialog(_Backend(), "/dev/sr0")
        box = settings.findChild(QDialogButtonBox)
        assert box is not None
        buttons = {
            "Settings OK": box.button(QDialogButtonBox.StandardButton.Ok),
            "Settings Apply": box.button(QDialogButtonBox.StandardButton.Apply),
            "Uninstall…": uninstall._uninstall_button,
            "Save offset": drive._save_offset_button,
        }
        short = {
            label: (button.minimumHeight() if button is not None else None)
            for label, button in buttons.items()
            if button is None or button.minimumHeight() < COMMIT_HEIGHT_PX
        }
        assert not short, f"a committing button below {COMMIT_HEIGHT_PX} px: {short}"
        # Not a commit, so not held to it: the floor case proving the check reads
        # each button rather than the window.
        cancel = box.button(QDialogButtonBox.StandardButton.Cancel)
        assert cancel is not None and cancel.minimumHeight() < COMMIT_HEIGHT_PX
        for window in (settings, uninstall, drive):
            window.deleteLater()


#: Every button the program builds by hand, and whether pressing it changes something
#: at once: the album's files, the install or the drive. One that opens a window or a
#: question that asks first does not. A new button has to be put here, so that a
#: committing one cannot be left small by not being on a list (TASKS R520: *Set up*,
#: which installs programs, was 23 px high for that reason).
_BUTTONS: Final[dict[str, bool]] = {
    "clean_up_dialog._clear_button": True,
    "cover_again_row._button": True,
    "dialogs/diagnostics_dialog._copy_button": False,
    "dialogs/file_viewer._open_external_button": False,
    "dialogs/run_tests_dialog._edit_button": False,
    "dialogs/run_tests_dialog._run_button": True,
    "dialogs/run_tests_dialog.choose": False,
    "dialogs/script_console._damaged_button": False,
    "dialogs/script_console._pressed_button": False,
    "dialogs/script_console._run_button": False,
    "dialogs/script_console._stop_button": False,
    "dialogs/script_console.help_button": False,
    "dialogs/script_console.save_button": False,
    "dialogs/script_settings_box.clear": False,
    "dialogs/script_settings_box.use_button": False,
    "disc_info_panel._cover_button": False,
    "disc_info_panel._ctdb_cover_button": False,
    "drive_picker._eject_button": False,
    "drive_picker._refresh_button": False,
    "drive_picker._rescan_button": False,
    "drive_report_dialog._copy": False,
    "drive_setup_auto_check.button": False,
    "drive_setup_dialog._detect_button": False,
    "drive_setup_dialog._offset_button": False,
    "drive_setup_dialog._save_offset_button": True,
    "drive_setup_speed.button": False,
    "find_release_dialog._search_button": False,
    "getting_started_dialog._pause_button": False,
    "guide_navigation._next": False,
    "guide_navigation._previous": False,
    "host_setup_dialog._open_log_button": False,
    "host_setup_dialog._setup_button": True,
    "main_window_cache_check.dismiss": False,
    "main_window_drive_review.dismiss": False,
    "main_window_drive_review.later": False,
    "main_window_drive_review.recheck": False,
    "main_window_rip_on_insert.cancel": True,
    "main_window_unfinished_tests.button": False,
    "main_window_unfinished_tests.dismiss": False,
    "main_window_update.button": False,
    "main_window_update.dismiss": False,
    "old_rip_dialog._check_button": False,
    "old_rip_dialog._choose_button": False,
    "old_rip_dialog._fix_button": False,
    "old_rip_dialog._repair_button": False,
    "old_rip_dialog._stop_button": False,
    "rip_controls._cancel_button": True,
    "rip_controls._force_stop_button": True,
    "rip_controls._start_button": True,
    "rip_controls._stop_track_button": True,
    "rip_progress._bundle_button": False,
    "rip_progress._open_cancelled_folder_button": False,
    "rip_progress._open_failure_log_button": False,
    "rip_progress._open_folder_button": False,
    "rip_progress._view_cue_button": False,
    "rip_progress._view_log_button": False,
    "rip_progress._view_report_button": False,
    "settings_dialog.button": False,
    "setup_needed_notice._button": False,
    "uninstall_dialog._uninstall_button": True,
    "unknown_album._submit_button": False,
    "unsure_positions_dialog._choose_button": False,
    "unsure_positions_dialog._play_button": False,
}


def _buttons_built() -> dict[str, str]:
    """``module.name`` of every ``name = QPushButton(…)`` in ``ui/``: its source."""
    built: dict[str, str] = {}
    for path in sorted(UI.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        module = path.relative_to(UI).with_suffix("").as_posix()
        calls = len(re.findall(r"\bQPushButton\(", source))
        named = re.findall(
            r"(?:self\.)?(\w+)(?:: QPushButton)? = QPushButton\(", source
        )
        assert calls == len(named), f"{module}: a QPushButton with no name of its own"
        built.update({f"{module}.{name}": source for name in named})
    return built


def test_every_button_is_known_and_every_committing_one_is_44px() -> None:
    built = _buttons_built()
    assert sorted(built) == sorted(_BUTTONS), "say here whether the new button commits"
    small = [
        key
        for key, commits in _BUTTONS.items()
        if commits
        and f"{key.rpartition('.')[2]}.setMinimumHeight(COMMIT_HEIGHT_PX)"
        not in built[key]
        and "commit_button.setMinimumHeight(COMMIT_HEIGHT_PX)" not in built[key]
    ]
    assert not small, f"these commit, and are not 44 px: {small}"


class TestShortcutsSurviveAQtUpgrade:
    """2.1.1 — a menu action must stay keyboard-reachable across Qt versions.

    **A platform theme is a dependency, and this one moved under us.** The
    convention above says to use `QKeySequence.StandardKey` rather than a literal,
    so shortcuts resolve to a modified key per platform. What it assumed, and never
    checked, is that Qt actually *has* a binding for the key we ask about.

    PySide6 **6.11.2** stopped having two of them. Measured 2026-08-18, same
    machine, same `QT_QPA_PLATFORM=offscreen`, only the wheel changed:

        6.11.1   Quit -> 'Exit'   Preferences -> 'Settings'   HelpContents -> 'F1'
        6.11.2   Quit -> ''       Preferences -> ''           HelpContents -> 'F1'

    So on 6.11.2 the **Quit** and **Settings** items shipped with no shortcut at
    all — a WCAG 2.1.1 regression from a routine dependency release, with no change
    to our code. `main_window.standard_shortcut` asks Qt and then *checks the
    answer*.
    """

    def test_an_unbound_standard_key_falls_back_to_a_real_sequence(self, qapp) -> None:
        """The fallback fires when Qt supplies nothing.

        `StandardKey.UnknownKey` is used as the forced-empty case rather than
        `Quit`, because `Quit` is empty on 6.11.2 and non-empty on 6.11.1 — a test
        keyed on it would assert different things on different wheels, which is the
        problem, not a way to check it. `UnknownKey` is empty on both (verified).
        """
        from PySide6.QtGui import QKeySequence

        from platterpus.ui.main_window import standard_shortcut

        unbound = QKeySequence.StandardKey.UnknownKey
        assert QKeySequence(unbound).isEmpty(), (
            "UnknownKey is bound on this Qt, so this test no longer forces the "
            "empty branch — pick another unbound key rather than deleting the test"
        )
        got = standard_shortcut(unbound, "Ctrl+Q")
        assert not got.isEmpty(), "the fallback did not fire"
        assert got.toString() == "Ctrl+Q"

    def test_qt_wins_when_qt_has_an_answer(self, qapp) -> None:
        """Non-triviality: the fallback must not override a working binding.

        Without this, `standard_shortcut` could ignore Qt entirely and every other
        assertion here would still pass — the platform key is the whole reason
        StandardKey is the convention.
        """
        from PySide6.QtGui import QKeySequence

        from platterpus.ui.main_window import standard_shortcut

        help_key = QKeySequence.StandardKey.HelpContents
        qt_says = QKeySequence(help_key)
        assert not qt_says.isEmpty(), "HelpContents is unbound; pick a bound key"
        got = standard_shortcut(help_key, "Ctrl+Alt+Shift+Z")
        assert got.toString() == qt_says.toString(), (
            "the fallback overrode Qt's own binding — StandardKey must win when it "
            "resolves, or the per-platform behaviour is lost"
        )

    def test_every_menu_shortcut_goes_through_the_guard(self) -> None:
        """A raw `setShortcut(QKeySequence.StandardKey.X)` is the shape that broke.

        Swept rather than fixed at the three sites, because the next person adding a
        menu action will reach for the raw form — it is what the convention above
        literally says to do, and it is what silently lost a shortcut.
        """
        source = (UI / "main_window.py").read_text(encoding="utf-8")
        raw = re.findall(
            r"setShortcut\(\s*QKeySequence\.StandardKey\.(\w+)\s*\)", source
        )
        assert not raw, (
            "these shortcuts ask Qt without checking the answer, so a Qt release "
            f"that drops the binding removes them silently: {raw}. Wrap them in "
            "main_window.standard_shortcut(..., '<fallback with a modifier>')."
        )
        guarded = re.findall(
            r"standard_shortcut\(\s*QKeySequence\.StandardKey\.(\w+)", source
        )
        assert len(guarded) >= 3, (
            f"only {len(guarded)} guarded shortcut(s) found ({guarded}) — the sweep "
            "above can pass by there being no shortcuts at all"
        )

    def test_every_fallback_carries_a_modifier(self) -> None:
        """The fallback must not reintroduce the bare-letter problem (2.1.4)."""
        source = (UI / "main_window.py").read_text(encoding="utf-8")
        fallbacks = re.findall(
            r"standard_shortcut\(\s*QKeySequence\.StandardKey\.\w+\s*,\s*[\"']([^\"']+)[\"']",
            source,
        )
        assert fallbacks, "no fallbacks found — the sweep is not seeing the call sites"
        bare = [
            f
            for f in fallbacks
            if not re.search(r"(Ctrl|Alt|Meta|Shift|F\d|Esc|Del|Ins)", f)
        ]
        assert not bare, (
            f"these fallbacks are bare printable keys and fire during speech input "
            f"(WCAG 2.1.4): {bare}"
        )


# --- WCAG items 1 to 3, measured from rendered pixels (TASKS R225, gap G38) -----
#
# Every check below reads the colours Qt PAINTED, grabbed from the window on the
# offscreen platform, never the colours a module declares: a declared colour that
# a style sheet, a frozen palette or a theme change keeps off the screen measures
# as what is on the screen. Measured 2026-12-16 with PySide6 6.11.3, Fusion, and
# DejaVu Sans 9 pt (the conformance matrix's pinned font):
#
# * status text (`status_colours`, every level, on every background each side is
#   held to): 4.62:1 at the least (the dark side's error red on #3b4045), and the
#   painted colour was the declared one, pixel for pixel. PASS.
# * the Settings field border (non-text, 3:1): PASS on light, dark and both
#   high-contrast palettes; FAILED across a theme change, where a field marked
#   before the switch kept the old side's border (#a40e26 on a dark window,
#   1.45:1; dark then light, #ff8b83 on white, 2.26:1) and stayed a white box. FIXED (`ui/field_marks.py`).
# * the track table in greyscale and three colour blindnesses: every status cell
#   is the palette's text on the palette's base (no colour of ours), 13:1 or
#   more after every transform, and ✓, ⚠ and ⓘ are different shapes. PASS.
# * a field's mark under forced colours: it was colour alone (a 1 px frame,
#   recoloured), so it vanished in greyscale and under the person's colours.
#   FIXED: the desktop's error or warning icon in the field, a 2 px border,
#   the person's colour.

#: The palettes measured: Breeze light and dark as the conformance matrix pins
#: them (Plasma 6), and a white-on-black and a black-on-white high-contrast
#: scheme, the shape a desktop's high-contrast colours take.
_HIGH_CONTRAST: dict[str, dict[str, str]] = {
    "high-contrast black": {
        "Window": "#000000",
        "WindowText": "#ffffff",
        "Base": "#000000",
        "AlternateBase": "#000000",
        "Text": "#ffffff",
        "Button": "#000000",
        "ButtonText": "#ffffff",
        "Highlight": "#1aebff",
        "HighlightedText": "#000000",
    },
    "high-contrast white": {
        "Window": "#ffffff",
        "WindowText": "#000000",
        "Base": "#ffffff",
        "AlternateBase": "#ffffff",
        "Text": "#000000",
        "Button": "#ffffff",
        "ButtonText": "#000000",
        "Highlight": "#37006e",
        "HighlightedText": "#ffffff",
    },
}

#: Machado, Oliveira and Fernandes (2009), "A physiologically-based model for
#: simulation of color vision deficiency", IEEE TVCG 15(6), at severity 1.0: the
#: three dichromacies, applied to LINEAR RGB.
_CVD: dict[str, tuple[tuple[float, float, float], ...]] = {
    "protanopia": (
        (0.152286, 1.052583, -0.204868),
        (0.114503, 0.786281, 0.099216),
        (-0.003882, -0.048116, 1.051998),
    ),
    "deuteranopia": (
        (0.367322, 0.860646, -0.227968),
        (0.280085, 0.672501, 0.047413),
        (-0.011820, 0.042940, 0.968881),
    ),
    "tritanopia": (
        (1.255528, -0.076749, -0.178779),
        (-0.078411, 0.930809, 0.147602),
        (0.004733, 0.691367, 0.303900),
    ),
}

_RGB = tuple[int, int, int]


def _hex(rgb: _RGB) -> str:
    return f"#{rgb[0]:02x}{rgb[1]:02x}{rgb[2]:02x}"


def _to_linear(channel: int) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _to_srgb(linear: float) -> int:
    c = min(1.0, max(0.0, linear))
    c = 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055
    return round(c * 255)


def _greyscale(rgb: _RGB) -> _RGB:
    """The pixel as a greyscale screenshot or print shows it: its luminance."""
    lin = [_to_linear(c) for c in rgb]
    grey = _to_srgb(0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2])
    return (grey, grey, grey)


def _simulate(kind: str, rgb: _RGB) -> _RGB:
    """``rgb`` as a person with ``kind`` sees it (or ``grey``, or ``as painted``)."""
    if kind == "as painted":
        return rgb
    if kind == "greyscale":
        return _greyscale(rgb)
    lin = [_to_linear(c) for c in rgb]
    out = [sum(m * v for m, v in zip(row, lin, strict=True)) for row in _CVD[kind]]
    return (_to_srgb(out[0]), _to_srgb(out[1]), _to_srgb(out[2]))


_VIEWS: tuple[str, ...] = ("as painted", "greyscale", *_CVD)


def _palette(colours: dict[str, str]) -> object:
    from PySide6.QtGui import QColor, QPalette

    palette = QPalette()
    for role, colour in colours.items():
        palette.setColor(getattr(QPalette.ColorRole, role), QColor(colour))
    return palette


def _measured_palettes() -> dict[str, dict[str, str]]:
    from test_ui_conformance import PALETTES

    return {"Breeze light": PALETTES["light"], "Breeze dark": PALETTES["dark"]} | (
        _HIGH_CONTRAST
    )


def _grab_pixels(window: object, widget: object) -> list[list[_RGB]]:
    """``widget``'s pixels as the WINDOW painted them, rows of RGB.

    Grabbed from the window and cropped, never from the widget alone: a label
    grabbed on its own is painted on Qt's default grey, not on the window behind
    it (measured: every dark-side label read as on #efefef that way).
    """
    from PySide6.QtCore import QPoint, QRect
    from PySide6.QtGui import QImage

    image = window.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)  # type: ignore[attr-defined]  # a QWidget
    top_left = widget.mapTo(window, QPoint(0, 0))  # type: ignore[attr-defined]  # a QWidget
    rect = QRect(top_left, widget.size())  # type: ignore[attr-defined]  # a QWidget
    rows: list[list[_RGB]] = []
    for y in range(rect.top(), rect.bottom() + 1):
        row: list[_RGB] = []
        for x in range(rect.left(), rect.right() + 1):
            c = image.pixelColor(x, y)
            row.append((c.red(), c.green(), c.blue()))
        rows.append(row)
    return rows


def _background_and_ink(pixels: list[_RGB]) -> tuple[_RGB, _RGB, float]:
    """The commonest colour (the background), the colour that stands out from it
    most (the core of the glyphs), and their WCAG ratio, unrounded."""
    from collections import Counter

    from platterpus.ui.status_colours import contrast_ratio

    background = Counter(pixels).most_common(1)[0][0]
    ink = max(set(pixels), key=lambda c: contrast_ratio(_hex(c), _hex(background)))
    return background, ink, contrast_ratio(_hex(ink), _hex(background))


@pytest.fixture
def painted(qapp: object) -> Iterator[list[object]]:
    """Fusion and the pinned font, as the conformance matrix measures; the app's
    own style, font and palette back afterwards; every window shown, closed."""
    from PySide6.QtWidgets import QApplication
    from test_ui_conformance import _measurement_font

    app = QApplication.instance()
    assert isinstance(app, QApplication)
    style, font, palette = app.style().name(), app.font(), app.palette()
    app.setStyle("Fusion")
    app.setFont(_measurement_font(1.0))  # type: ignore[arg-type]  # a QFont
    windows: list[object] = []
    yield windows
    for window in windows:
        window.close()  # type: ignore[attr-defined]  # a QWidget
    app.setPalette(palette)
    app.setFont(font)
    app.setStyle(style)


def _settings_with_a_marked_field(
    windows: list[object], colours: dict[str, str], severity: str = "error"
) -> object:
    """Settings, shown, with the output folder marked at ``severity``.

    The box holds a short path of the test's own, never the default under the
    home folder: a path longer than the box scrolls it, the text then starts at
    the left edge, and whether the pixel :func:`_across_the_left_edge` samples is
    background or a letter depends on how long the home folder's name is
    (measured 2026-12-26: failed at 60, 70, 80, 90 and 100 characters, passed at
    85 and 110)."""
    from PySide6.QtWidgets import QApplication

    from platterpus.config import Config
    from platterpus.settings_validation import ValidationIssue
    from platterpus.ui.settings_dialog import SettingsDialog

    QApplication.setPalette(_palette(colours))  # type: ignore[arg-type]  # a QPalette
    dialog = SettingsDialog(Config(output_dir="/m"))
    windows.append(dialog)
    dialog.show()
    dialog._groups.show_group(dialog._groups.section_of(dialog._output_dir_edit))
    dialog._render_validation(
        [ValidationIssue("output_dir", "Output directory: not usable.", severity)]
    )
    QApplication.processEvents()
    return dialog


def _across_the_left_edge(dialog: object, field: object) -> list[_RGB]:
    """The pixels on one row across ``field``'s left edge: three outside it, the
    border, three inside."""
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QImage

    image = dialog.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)  # type: ignore[attr-defined]  # a QWidget
    corner = field.mapTo(dialog, QPoint(0, 0))  # type: ignore[attr-defined]  # a QWidget
    y = corner.y() + field.height() // 2  # type: ignore[attr-defined]  # a QWidget
    out: list[_RGB] = []
    for x in range(corner.x() - 3, corner.x() + 5):
        c = image.pixelColor(x, y)
        out.append((c.red(), c.green(), c.blue()))
    return out


def test_the_measured_palettes_are_all_there() -> None:
    """The floor under the sweeps parametrized over the palettes: Breeze light
    and dark, and two high-contrast schemes, so an empty table cannot pass."""
    assert len(_HIGH_CONTRAST) == 2
    assert sorted(_measured_palettes()) == [
        "Breeze dark",
        "Breeze light",
        "high-contrast black",
        "high-contrast white",
    ]


class TestContrastFromPixels:
    """1.4.3 (text, 4.5:1) and 1.4.11 (a control's boundary, 3:1), from pixels."""

    def test_every_status_level_measures_4_5_to_1_on_every_background(
        self, painted: list[object]
    ) -> None:
        from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

        from platterpus.ui import status_colours as sc

        measured = 0
        for side, backgrounds in (
            ("light", sc.LIGHT_BACKGROUNDS),
            ("dark", sc.DARK_BACKGROUNDS),
        ):
            text = "#000000" if side == "light" else "#ffffff"
            for background in backgrounds:
                window = QWidget()
                painted.append(window)
                window.setPalette(
                    _palette({"Window": background, "WindowText": text})  # type: ignore[arg-type]  # a QPalette
                )
                window.setAutoFillBackground(True)
                layout = QVBoxLayout(window)
                labels = {}
                for level in ("ok", "warn", "neutral", "error"):
                    label = QLabel("✓ Bit-perfect: all 14 tracks verified", window)
                    layout.addWidget(label)
                    sc.apply_status_style(label, level)
                    labels[level] = label
                window.show()
                QApplication.processEvents()
                for level, label in labels.items():
                    pixels = [p for row in _grab_pixels(window, label) for p in row]
                    ground, ink, ratio = _background_and_ink(pixels)
                    where = f"{side} {level} on {background}"
                    assert _hex(ground) == background, where
                    # The colour painted is the colour declared: the sheet took.
                    assert _hex(ink) == sc.status_colour(level, window.palette()), where
                    # Never rounded: 4.499 fails (WCAG Understanding 1.4.3).
                    assert ratio >= 4.5, f"{where}: {ratio:.3f}:1"
                    measured += 1
        # A floor: every level on every background was measured.
        assert measured == 4 * (len(sc.LIGHT_BACKGROUNDS) + len(sc.DARK_BACKGROUNDS))

    def test_the_pixel_measurement_can_fail(self, painted: list[object]) -> None:
        """Grey on grey measures under 4.5:1, so a pass above is a measurement."""
        from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

        window = QWidget()
        painted.append(window)
        window.setPalette(_palette({"Window": "#808080"}))  # type: ignore[arg-type]  # a QPalette
        window.setAutoFillBackground(True)
        label = QLabel("✓ Bit-perfect", window)
        label.setStyleSheet("QLabel { color: #9a9a9a; font-weight: bold; }")
        QVBoxLayout(window).addWidget(label)
        window.show()
        QApplication.processEvents()
        pixels = [p for row in _grab_pixels(window, label) for p in row]
        assert _background_and_ink(pixels)[2] < 4.5

    @pytest.mark.parametrize("scheme", sorted(_measured_palettes()))
    def test_a_marked_fields_border_is_3_to_1_against_both_sides(
        self, painted: list[object], scheme: str
    ) -> None:
        from platterpus.ui.field_marks import BORDER_PX
        from platterpus.ui.status_colours import contrast_ratio

        dialog = _settings_with_a_marked_field(painted, _measured_palettes()[scheme])
        row = _across_the_left_edge(dialog, dialog._output_dir_edit)  # type: ignore[attr-defined]  # a SettingsDialog
        outside, border, inside = row[2], row[3], row[3 + BORDER_PX]
        assert row[3 : 3 + BORDER_PX] == [border] * BORDER_PX, (scheme, row)
        for side, colour in (("outside", outside), ("inside", inside)):
            ratio = contrast_ratio(_hex(border), _hex(colour))
            assert ratio >= 3.0, (
                f"{scheme}: border {_hex(border)} vs {side} {_hex(colour)}: {ratio:.3f}:1"
            )

    def test_the_marked_field_shows_the_same_text_whatever_the_home_folder(
        self, painted: list[object], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The border's test read a letter instead of the box's background on a
        machine whose home folder had a long name (an outside audit, 2026-12-26)."""
        from test_ui_conformance import PALETTES

        import platterpus.config as config_module

        long_default = Path("/home") / ("h" * 60) / "Music" / "rips"
        monkeypatch.setattr(config_module, "_DEFAULT_OUTPUT_DIR", long_default)
        assert config_module.Config().output_dir == str(long_default)
        dialog = _settings_with_a_marked_field(painted, PALETTES["light"])
        field = dialog._output_dir_edit  # type: ignore[attr-defined]  # a SettingsDialog
        assert field.text() == "/m"
        assert field.fontMetrics().horizontalAdvance(field.text()) < field.width() // 2

    @pytest.mark.parametrize(
        ("before", "after"), [("light", "dark"), ("dark", "light")]
    )
    def test_a_marked_field_follows_a_theme_change(
        self, painted: list[object], before: str, after: str
    ) -> None:
        """Measured failing before R225: light then dark kept #a40e26 on the dark
        window (1.45:1) and the field a white box, until the next keystroke."""
        from PySide6.QtWidgets import QApplication
        from test_ui_conformance import PALETTES

        from platterpus.ui.status_colours import (
            DARK_VARIANTS,
            LIGHT_VARIANTS,
            contrast_ratio,
        )

        dialog = _settings_with_a_marked_field(painted, PALETTES[before])
        QApplication.setPalette(_palette(PALETTES[after]))  # type: ignore[arg-type]  # a QPalette
        QApplication.processEvents()
        row = _across_the_left_edge(dialog, dialog._output_dir_edit)  # type: ignore[attr-defined]  # a SettingsDialog
        expected = (DARK_VARIANTS if after == "dark" else LIGHT_VARIANTS)["error"]
        assert _hex(row[3]) == expected, row
        assert _hex(row[-1]) == PALETTES[after]["Base"], "the field kept the old theme"
        assert contrast_ratio(_hex(row[3]), _hex(row[2])) >= 3.0


class TestGreyscaleAndColourBlindness:
    """1.4.1 on the track table: its status survives greyscale and every
    dichromacy, because colour never carried it."""

    #: One row per level the table shows, Status and Verified as a rip leaves them.
    _ROWS: tuple[tuple[str, str], ...] = (
        ("✓ Done", "✓ 200 matching rips"),
        ("⚠ Stopped", "⚠ Mismatch"),
        ("✓ Done", "ⓘ Not in database"),
        ("⚠ Unreadable on this drive", "ⓘ Not checked"),
    )

    def _cells(
        self, painted: list[object], colours: dict[str, str]
    ) -> dict[str, list[list[_RGB]]]:
        """Each Status and Verified cell's pixels, by the text it shows."""
        from PySide6.QtWidgets import QApplication

        from platterpus.adapters.musicbrainz_client import (
            ReleaseDetail,
            ReleaseSummary,
            TrackSummary,
        )
        from platterpus.ui.track_results import Cell, TrackResultCells
        from platterpus.ui.track_table import _COL_STATUS, _COL_VERIFIED, TrackTable

        QApplication.setPalette(_palette(colours))  # type: ignore[arg-type]  # a QPalette
        table = TrackTable()
        painted.append(table)
        table.resize(900, 320)
        table.set_release(
            ReleaseDetail(
                summary=ReleaseSummary(mbid="m", title="T", artist_credit="A"),
                tracks=tuple(
                    TrackSummary(number=n, title=f"Track {n}", artist_credit="A")
                    for n in range(1, len(self._ROWS) + 1)
                ),
            )
        )
        empty = Cell("")
        table.set_results(
            {
                n: TrackResultCells(Cell(status), Cell(verified), empty, empty, empty)
                for n, (status, verified) in enumerate(self._ROWS, start=1)
            }
        )
        table.show()
        QApplication.processEvents()
        view = table._view
        viewport = view.viewport()
        cells: dict[str, list[list[_RGB]]] = {}
        for row in range(len(self._ROWS)):
            for col in (_COL_STATUS, _COL_VERIFIED):
                index = table._model.index(row, col)
                rect = view.visualRect(index)
                image = viewport.grab(rect).toImage()
                text = str(table._model.data(index))
                cells[text] = [
                    [
                        (
                            image.pixelColor(x, y).red(),
                            image.pixelColor(x, y).green(),
                            image.pixelColor(x, y).blue(),
                        )
                        for x in range(image.width())
                    ]
                    for y in range(image.height())
                ]
        return cells

    @staticmethod
    def _marker_mask(rows: list[list[_RGB]]) -> tuple[tuple[bool, ...], ...]:
        """The first glyph's shape: the ink columns from the left up to the first
        blank column after them, as a mask of ink and not ink."""
        from platterpus.ui.status_colours import contrast_ratio

        ground, _, _ = _background_and_ink([p for row in rows for p in row])
        inked = [
            [contrast_ratio(_hex(p), _hex(ground)) >= 2.0 for p in row] for row in rows
        ]
        columns = range(len(inked[0]))
        has_ink = [any(r[x] for r in inked) for x in columns]
        start = has_ink.index(True)
        end = start
        while end < len(has_ink) and has_ink[end]:
            end += 1
        return tuple(tuple(r[start:end]) for r in inked if any(r[start:end]))

    @pytest.mark.parametrize("scheme", ["Breeze light", "Breeze dark"])
    def test_no_status_cell_carries_a_colour_of_its_own(
        self, painted: list[object], scheme: str
    ) -> None:
        """Every status cell is the palette's text on the palette's base: the
        level is in the words and the marker, never in a hue."""
        colours = _measured_palettes()[scheme]
        cells = self._cells(painted, colours)
        assert len(cells) >= 7, sorted(cells)  # a floor: the cells were found
        allowed = {colours["Base"], colours["AlternateBase"]}
        for text, rows in cells.items():
            ground, ink, _ = _background_and_ink([p for row in rows for p in row])
            assert _hex(ground) in allowed, (text, _hex(ground))
            assert _hex(ink) == colours["Text"], (text, _hex(ink))

    @pytest.mark.parametrize("scheme", ["Breeze light", "Breeze dark"])
    @pytest.mark.parametrize("view", _VIEWS)
    def test_every_level_reads_and_differs_in_greyscale_and_each_dichromacy(
        self, painted: list[object], scheme: str, view: str
    ) -> None:
        cells = self._cells(painted, _measured_palettes()[scheme])
        seen = {
            text: [[_simulate(view, p) for p in row] for row in rows]
            for text, rows in cells.items()
        }
        for text, rows in seen.items():
            ratio = _background_and_ink([p for row in rows for p in row])[2]
            assert ratio >= 4.5, f"{scheme}, {view}: {text!r} at {ratio:.3f}:1"
        # ✓, ⚠ and ⓘ are three different shapes, as this view sees them.
        masks = {
            marker: self._marker_mask(seen[text])
            for marker, text in (
                ("✓", "✓ 200 matching rips"),
                ("⚠", "⚠ Mismatch"),
                ("ⓘ", "ⓘ Not in database"),
            )
        }
        assert len(set(masks.values())) == 3, f"{scheme}, {view}: markers look alike"

    def test_the_shape_check_can_fail(self, painted: list[object]) -> None:
        """Two cells with the same marker give the same mask: the check above
        is comparing shapes, not just finding three of something."""
        cells = self._cells(painted, _measured_palettes()["Breeze light"])
        assert self._marker_mask(cells["⚠ Stopped"]) == self._marker_mask(
            cells["⚠ Mismatch"]
        )


class TestForcedColours:
    """Item 3: under the desktop's high-contrast colours, ours give way, and a
    marked field still says it is marked, with an icon and a shape."""

    def test_the_platform_hint_can_be_read_again_and_again(self, qapp: object) -> None:
        """PySide6 6.11.3 deleted the hints object under a one-line chain
        (`status_colours.forced_colours`); held names answer every time."""
        import gc

        from platterpus.ui.status_colours import forced_colours

        for _ in range(5):
            assert forced_colours() is False  # the offscreen platform asks for none
            gc.collect()

    def test_under_forced_colours_every_status_colour_is_the_persons(
        self, painted: list[object], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from platterpus.ui import status_colours as sc

        monkeypatch.setattr(sc, "forced_colours", lambda: True)
        for colours in _HIGH_CONTRAST.values():
            palette = _palette(colours)
            for level in ("ok", "warn", "neutral", "error"):
                assert sc.status_colour(level, palette) == colours["WindowText"]  # type: ignore[arg-type]  # a QPalette

    @pytest.mark.parametrize("scheme", sorted(_HIGH_CONTRAST))
    def test_under_forced_colours_a_marked_field_is_drawn_in_the_persons_colour(
        self, painted: list[object], monkeypatch: pytest.MonkeyPatch, scheme: str
    ) -> None:
        from platterpus.ui import status_colours as sc

        monkeypatch.setattr(sc, "forced_colours", lambda: True)
        colours = _HIGH_CONTRAST[scheme]
        dialog = _settings_with_a_marked_field(painted, colours)
        row = _across_the_left_edge(dialog, dialog._output_dir_edit)  # type: ignore[attr-defined]  # a SettingsDialog
        assert _hex(row[3]) == colours["WindowText"], row

    @pytest.mark.parametrize(
        ("severity", "level"), [("error", "error"), ("warning", "warn")]
    )
    def test_a_marked_field_carries_an_icon_and_a_shape(
        self, painted: list[object], severity: str, level: str
    ) -> None:
        """Greyscale, a colour blindness or forced colours take the colour; the
        icon in the field and the 2 px border are what is left, and both are
        there, drawn: measured from the field's pixels, marked and not."""
        from test_ui_conformance import PALETTES

        from platterpus.settings_validation import ValidationIssue
        from platterpus.ui.field_marks import BORDER_PX, mark_level

        dialog = _settings_with_a_marked_field(painted, PALETTES["light"], severity)
        field = dialog._output_dir_edit  # type: ignore[attr-defined]  # a SettingsDialog
        assert mark_level(field) == level
        assert field.accessibleDescription() == "Output directory: not usable."
        row = _across_the_left_edge(dialog, field)
        # Twice the 1 px frame it replaces: a change of shape, not only of colour.
        assert BORDER_PX >= 2
        assert row[3 : 3 + BORDER_PX] == [row[3]] * BORDER_PX and row[3] != row[2], row
        marked = self._field_end(dialog, field)
        # A goal's own description survives a mark, during and after; a spin box
        # carries the icon in its own edit.
        spin = dialog._secure_rerip_spin  # type: ignore[attr-defined]  # a SettingsDialog
        assert spin.accessibleDescription() == "A goal sets this option."
        dialog._render_validation(  # type: ignore[attr-defined]  # a SettingsDialog
            [ValidationIssue("secure_rerip_matches", "Matching reads: too many.")]
        )
        assert mark_level(spin) == "error"
        assert spin.accessibleDescription() == (
            "Matching reads: too many. A goal sets this option."
        )
        # Fixed, every mark goes, the icon with it.
        dialog._render_validation([])  # type: ignore[attr-defined]  # a SettingsDialog
        assert mark_level(field) == "" and mark_level(spin) == ""
        assert field.accessibleDescription() == ""
        assert field.styleSheet() == ""
        assert spin.accessibleDescription() == "A goal sets this option."
        # The icon was drawn: the field's end held ink that is gone unmarked.
        from PySide6.QtWidgets import QApplication

        QApplication.processEvents()
        assert marked != self._field_end(dialog, field)

    @staticmethod
    def _field_end(dialog: object, field: object) -> list[_RGB]:
        """The pixels of the field's last 24 px, inside its border, as painted."""
        rows = _grab_pixels(dialog, field)
        return [p for row in rows[4:-4] for p in row[-28:-4]]

    def test_error_and_warning_icons_are_two_shapes_in_greyscale(
        self, painted: list[object]
    ) -> None:
        """The icon is a second channel only if the two levels differ without hue."""
        from test_ui_conformance import PALETTES

        seen = {}
        for severity in ("error", "warning"):
            dialog = _settings_with_a_marked_field(painted, PALETTES["light"], severity)
            field = dialog._output_dir_edit  # type: ignore[attr-defined]  # a SettingsDialog
            seen[severity] = [_greyscale(p) for p in self._field_end(dialog, field)]
        assert len(set(seen["error"])) > 2  # a floor: something was drawn there
        assert seen["error"] != seen["warning"]
