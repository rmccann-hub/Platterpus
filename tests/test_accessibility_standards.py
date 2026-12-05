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
from pathlib import Path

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
        from conftest import stop_window_threads, window_menus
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
            stop_window_threads(window)
            window.deleteLater()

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

            def disc_info(self, drive):  # type: ignore[no-untyped-def,override]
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
            build_engine=lambda _rips: (None, None),  # type: ignore[arg-type,return-value]  # no scan
            rips=(None, "not configured"),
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
