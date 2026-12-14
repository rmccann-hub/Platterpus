"""The GUI build picker — the caller `--install-ripper list` never had.

Every assertion here is about a *relation* between two surfaces, because the
defects this dialog closes were all of that shape: the terminal knew which build
an acceptance run needed and the GUI had no way to install it, and three
expressions independently decided *"which build?"* until two of them disagreed
in one day.
"""

from __future__ import annotations

import pytest
from conftest import ROUND_STATES, supply_round_state
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from platterpus.deps import fork_source
from platterpus.ui.ripper_picker import RipperPickerDialog


@pytest.fixture(params=ROUND_STATES)
def picker(
    request: pytest.FixtureRequest,
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> RipperPickerDialog:
    """The dialog in each round state, supplied rather than read from the tree.

    Every test that takes this runs three times. Read live, the tests below could
    only run in the state the constants happened to hold: the second-row test
    skipped whenever no round was open (2026-09-26).
    """
    del qapp
    supply_round_state(monkeypatch, request.param)
    return RipperPickerDialog()


@pytest.fixture(params=[state for state in ROUND_STATES if state != "no-round"])
def picker_with_a_choice(
    request: pytest.FixtureRequest,
    qapp: QApplication,
    monkeypatch: pytest.MonkeyPatch,
) -> RipperPickerDialog:
    """The dialog in the states that offer more than one build."""
    del qapp
    supply_round_state(monkeypatch, request.param)
    return RipperPickerDialog()


def test_the_picker_offers_exactly_what_the_cli_lists(
    picker: RipperPickerDialog,
) -> None:
    """**The relation, and the whole reason this file exists.**

    `--install-ripper list` and this dialog answer one question, so they read one
    function. A GUI list that drifted from the CLI's would send an operator to a
    build the acceptance script refuses — which is the abort that has ended an
    overnight run three times, arriving through a new door.
    """
    offered = [pin for _button, pin in picker._buttons]
    listed = [choice.pin for choice in fork_source.ripper_choices()]
    assert offered == listed, (
        f"the GUI picker and --install-ripper list disagree: {offered} vs {listed}"
    )
    # **The floor follows the round, and it used to be propped up.** Until
    # 2026-09-23 the menu listed round 21's test pin on every round, so it always
    # had at least two rows and a flat `>= 2` always held. That row was stale —
    # the maintainer found it in the picker at round 26 — and removing it means
    # the menu is ONE row whenever no round is reviewing a build. Two is still
    # the floor while one is, because that is when the pre-selection below has a
    # real choice to make.
    assert offered, "the picker offers nothing"
    if fork_source.a_round_is_reviewing_a_build():
        assert len(offered) >= 2, (
            f"only {len(offered)} build(s) offered while a round reviews "
            f"{fork_source.PIN_UNDER_REVIEW} — the approved build and the one "
            "under review should both be there"
        )
    else:
        assert offered == [fork_source.FORK_PIN], (
            f"no round is open, so the approved build is the only one to offer; "
            f"got {offered}"
        )


def test_the_preselected_build_is_the_one_the_rig_needs(
    picker: RipperPickerDialog,
) -> None:
    """Pre-selection is `pin_the_rig_should_install()`, not a position.

    Round 16 is the first round to name a test pin DISTINCT from the pin under
    review, and both other surfaces that answer this got it wrong that week: the
    menu's own reason line called the reviewed pin mandatory, and the acceptance
    script's abort message told an operator to install it. One function decides
    it now, and this asserts the dialog uses that function rather than, say,
    defaulting to the last row.
    """
    checked = [pin for button, pin in picker._buttons if button.isChecked()]
    assert len(checked) == 1, f"expected exactly one pre-selected row, got {checked}"
    assert fork_source.same_commit(
        checked[0], fork_source.pin_the_rig_should_install()
    ), (
        f"the picker pre-selects {checked[0]} but the rig needs "
        f"{fork_source.pin_the_rig_should_install()}"
    )


def test_the_preselected_build_is_one_the_acceptance_script_ACCEPTS(
    picker: RipperPickerDialog,
) -> None:
    """The end-to-end relation: pick the default, and section A must pass.

    `expect-ripper-under-test` accepts the reviewed pin or the agreed test pin.
    A picker whose default is neither would hand an operator a four-second abort
    *after* they had done the clicking — the exact experience this dialog was
    written to remove, with the terminal step deleted and the failure kept.
    """
    checked = next(pin for button, pin in picker._buttons if button.isChecked())
    accepted = {fork_source.PIN_UNDER_REVIEW, fork_source.FORK_TEST_PIN}
    assert any(fork_source.same_commit(checked, pin) for pin in accepted), (
        f"the default {checked} is not one section A accepts ({sorted(accepted)})"
    )


def test_cancelling_installs_nothing(qapp: QApplication) -> None:
    """Empty is a real answer.

    Falling back to `WIZARD_TARGET` on cancel would install a build the user did
    not ask for — a worse outcome than the terminal command this replaces, which
    at least could not run without being typed.
    """
    del qapp
    assert RipperPickerDialog().chosen_pin() == ""


def test_choosing_a_row_returns_that_row(
    picker_with_a_choice: RipperPickerDialog,
) -> None:
    """Non-triviality floor for the two tests above: the dialog must actually
    read the buttons, not return its default whatever is checked.

    It used to skip when the tree had no round open, because then the menu has
    one row. The states with a second row are now supplied, so it always runs.
    """
    picker = picker_with_a_choice
    others = [pin for button, pin in picker._buttons if not button.isChecked()]
    assert others, "the fixture's state offers only one build"
    other = others[0]
    for button, pin in picker._buttons:
        button.setChecked(pin == other)
    picker._accept_choice()
    assert picker.chosen_pin() == other


def test_every_label_carrying_a_reason_is_PlainText(
    picker: RipperPickerDialog,
) -> None:
    """The inbound-seam rule, applied so this file does not become a 14th
    unswept `QLabel` site.

    Qt's default `AutoText` auto-detects HTML, so a `<` in any of this text is
    swallowed as an unknown tag and the reader never learns text went missing.
    The strings are our own constants today; the rule is about the widget, and
    `TASKS.md` already tracks 13 sites that were left to be judged individually.
    """
    labels = picker.findChildren(QLabel)
    assert labels, "no labels found — this sweep would pass by finding nothing"
    for label in labels:
        assert label.textFormat() == Qt.TextFormat.PlainText, (
            f"a label is not PlainText: {label.text()[:60]!r}"
        )


def test_the_unapproved_expectation_is_stated_once(
    picker: RipperPickerDialog,
) -> None:
    """An operator who meets a column of `unapproved` verdicts unwarned stops a
    run that was working. The dialog says so before the install, which is the
    honest place — a surprise in a rip report reads as a defect."""
    text = " ".join(label.text() for label in picker.findChildren(QLabel))
    assert "not yet approved" in text  # the glossary's words (TASKS R261)
    assert "not a fault" in text


def test_the_menu_offers_no_test_pin_the_open_round_did_not_nominate() -> None:
    """A test pin is a round's nomination, not a standing menu item.

    Real-user report, 2026-09-23: the picker still listed `3952c03`, *"the
    round-21 test pin"*, during round 26, which names no test pin at all. The
    same defect had been fixed at round 24 in `rig_installs_the_test_pin` and
    left standing in `ripper_choices` — one predicate, two surfaces, fixed in
    one. Asserted against the predicate rather than against round 26's state, so
    it holds on every round: a test-pin row appears exactly when the rig is told
    to install it.
    """
    kinds = [choice.kind for choice in fork_source.ripper_choices()]
    assert ("test-pin" in kinds) == fork_source.rig_installs_the_test_pin(), (
        f"the menu lists {kinds}, but rig_installs_the_test_pin() is "
        f"{fork_source.rig_installs_the_test_pin()} (test pin "
        f"{fork_source.FORK_TEST_PIN} belongs to round "
        f"{fork_source.FORK_TEST_PIN_ROUND}; round {fork_source.PIN_UNDER_REVIEW_ROUND} "
        "is under review)"
    )


# --- One cyanrip button (TASKS R262, the owner, 2026-12-04) ------------------
#
# *"if i can download a beta cyanrip from one button, why do we need two?"* Setup
# & Updates' Check for cyanrip updates and Choose a build… became one Change
# cyanrip build…, whose window lists the built-in builds and the fork's newest
# published ones (checked off the GUI thread), with the beta tick-box.


def _row(channel: str, commit: str, seq: int) -> object:
    from platterpus.deps.ripper_manifest import RipperRelease

    return RipperRelease(
        channel=channel,
        version=f"0.9.4+platterpus.{seq}",
        commit=commit,
        release_seq=seq,
        handshake_round=40,
        round_closed=channel == "stable",
        install_url="https://github.com/example/cyanrip",
        meson_options=("-Ddeclare_released=true",),
    )


def _manifest(*rows: object) -> object:
    from platterpus.deps.ripper_manifest import RipperManifest

    return RipperManifest(
        schema=2,
        project="cyanrip-fork",
        default_channel="stable",
        channels={row.channel: row for row in rows},  # type: ignore[attr-defined]  # RipperRelease rows
    )


def test_published_rows_follow_the_channel() -> None:
    from platterpus.deps.published_builds import published_rows

    stable, beta = _row("stable", "aaaaaaa", 30), _row("beta", "bbbbbbb", 31)
    manifest = _manifest(stable, beta)
    assert published_rows(manifest, "stable") == (stable,)  # type: ignore[arg-type]  # a RipperManifest
    assert published_rows(manifest, "beta") == (stable, beta)  # type: ignore[arg-type]  # a RipperManifest
    same = _manifest(stable, _row("beta", "aaaaaaa", 30))
    assert published_rows(same, "beta") == (stable,)  # type: ignore[arg-type]  # a RipperManifest
    assert published_rows(None, "beta") == ()


def _offer(channel: str, *rows: object, detail: str = "the check's sentence") -> object:
    from platterpus.deps.ripper_offer import OFFER_UP_TO_DATE, RipperOffer

    return RipperOffer(
        verdict=OFFER_UP_TO_DATE,
        channel=channel,
        release=None,
        detail=detail,
        published=tuple(rows),  # type: ignore[arg-type]  # RipperRelease rows
    )


def test_the_picker_says_checking_then_lists_the_published_builds(
    qapp: QApplication,
) -> None:
    """The built-in rows at once; the published ones when the check answers,
    under the check's own sentence; choosing one returns its commit and an offer
    whose row is that commit, so the install gets the fork's build options."""
    from platterpus.ui.ripper_picker import CHECKING, TITLE

    del qapp
    asked: list[bool] = []
    picker = RipperPickerDialog(request_check=lambda: asked.append(True))
    assert picker.windowTitle() == TITLE == "Change cyanrip build"
    picker.start_check()
    assert asked == [True]
    assert picker._published_status.text() == CHECKING
    built_in = len(picker._buttons)

    row = _row("stable", "1234567", 41)
    picker.show_published(_offer("stable", row))
    assert [r for _b, r in picker._published] == [row]
    assert "the check's sentence" in picker._published_status.text()
    assert len(picker._buttons) == built_in, "the built-in rows changed"

    button = picker._published[0][0]
    button.setChecked(True)
    picker._accept_choice()
    assert picker.chosen_pin() == "1234567"
    offer = picker.chosen_offer()
    assert offer is not None and offer.release is row
    assert offer.build_hint() == (row.version, row.meson_options)  # type: ignore[attr-defined]  # a RipperRelease


def test_a_failed_check_shows_its_own_words_and_lists_nothing(
    qapp: QApplication,
) -> None:
    del qapp
    picker = RipperPickerDialog(request_check=lambda: None)
    picker.show_published(_offer("stable", detail="Couldn't reach the fork."))
    assert picker._published == []
    assert "Couldn't reach the fork." in picker._published_status.text()


def test_an_answer_for_the_old_channel_asks_again(qapp: QApplication) -> None:
    """The beta box changed while the check was out: that answer is stale."""
    del qapp
    asked: list[bool] = []
    picker = RipperPickerDialog(
        channel="beta", request_check=lambda: asked.append(True)
    )
    picker.show_published(_offer("stable", _row("stable", "1234567", 41)))
    assert picker._published == []
    assert asked == [True]


def test_a_published_build_that_is_built_in_is_listed_once(
    qapp: QApplication,
) -> None:
    del qapp
    picker = RipperPickerDialog(request_check=lambda: None)
    approved = _row("stable", fork_source.FORK_PIN, 40)
    picker.show_published(_offer("stable", approved))
    assert picker._published == []


def test_setup_and_updates_has_one_cyanrip_button_that_opens_the_picker(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The button merge, through the real window: one ripper button, its label
    the picker's title, and the window's cyanrip check lands in the open picker
    instead of a message box."""
    from conftest import stop_window_threads
    from PySide6.QtWidgets import QDialog, QMenu
    from test_ui_main_window import _make_window

    from platterpus.ui.ripper_picker import TITLE

    window = _make_window(qapp)
    try:
        # Its one menu home since TASKS R348: Settings → Change cyanrip build….
        labels = [
            action.text().replace("&", "")
            for menu in window.menuBar().findChildren(QMenu)
            for action in menu.actions()
        ]
        assert labels.count(TITLE + "…") == 1, labels
        checks: list[bool] = []
        monkeypatch.setattr(
            type(window),
            "_on_check_ripper_updates",
            lambda self, *, automatic=False: checks.append(automatic),
        )
        seen: list[str] = []

        def answer(picker: RipperPickerDialog) -> int:
            window._on_ripper_update_result(
                _offer("stable", _row("stable", "7654321", 42))
            )
            seen.extend(row.commit for _b, row in picker._published)
            return int(QDialog.DialogCode.Rejected)

        monkeypatch.setattr(RipperPickerDialog, "exec", answer)
        window._on_pick_ripper_build()
        assert checks == [False], "the picker did not ask for the published list"
        assert seen == ["7654321"]
        assert window._ripper_picker is None
    finally:
        stop_window_threads(window)
        window.deleteLater()


def test_the_cyanrip_checks_answers_have_one_title() -> None:
    """Both boxes answering the cyanrip check read RIPPER_ANSWER_TITLE (TASKS
    R262: "Check for cyanrip updates" and "cyanrip update" before, the first
    naming a button that is gone)."""
    import inspect

    from platterpus.ui import main_window_update

    source = inspect.getsource(main_window_update.UpdateMixin)
    assert source.count("setWindowTitle(RIPPER_ANSWER_TITLE)") == 2
    assert 'setWindowTitle("Check for cyanrip updates")' not in source
    assert 'setWindowTitle("cyanrip update")' not in source


# --- One plain first sentence per build, the record under Details (R306) ------
#
# The owner's word of 2026-12-09 (*"Do recommended"*, option a): Change cyanrip
# build… and About described a build in the handshake's record, "both projects
# approved it in handshake round 44 … Over +platterpus.35 …". Each build now
# opens with one plain sentence, and the record sits under a Details line.

#: Words of the record that must not reach a build's first sentence.
_RECORD_WORDS: tuple[str, ...] = ("handshake", "round", "+platterpus", "release ")


def test_each_built_in_row_says_one_plain_sentence_then_its_details(
    picker: RipperPickerDialog,
) -> None:
    labels = [label.text() for label in picker.findChildren(QLabel)]
    choices = fork_source.ripper_choices()
    assert choices, "floor: the picker has built-in rows"
    for choice in choices:
        assert choice.plain in labels, f"{choice.kind}: no plain line {labels}"
        assert f"Details: {choice.why}" in labels, f"{choice.kind}: no Details line"
        index = labels.index(choice.plain)
        assert labels[index + 1] == f"Details: {choice.why}", (
            "the record must sit directly under the plain sentence"
        )
        for word in _RECORD_WORDS:
            assert word not in choice.plain.lower(), (choice.kind, word)


@pytest.mark.parametrize("kind", ["approved", "under-review", "test-pin"])
def test_every_kind_has_its_own_plain_sentence(kind: str) -> None:
    sentence = fork_source.plain_build_sentence(kind)
    assert sentence and sentence.endswith(".")
    others = {
        fork_source.plain_build_sentence(k)
        for k in ("approved", "under-review", "test-pin")
        if k != kind
    }
    assert sentence not in others
    for word in _RECORD_WORDS:
        assert word not in sentence.lower(), word


def test_a_published_row_says_one_plain_sentence_then_its_details(
    qapp: QApplication,
) -> None:
    from platterpus.deps import published_builds
    from platterpus.deps.ripper_manifest import CHANNEL_BETA, RipperRelease
    from platterpus.deps.ripper_offer import OFFER_AVAILABLE, RipperOffer

    row = RipperRelease(
        channel=CHANNEL_BETA,
        commit="abc1234",
        version="0.9.4-rc3+platterpus.39",
        release_seq=60,
        handshake_round=46,
        round_closed=False,
        install_url="https://example.invalid/cyanrip",
    )
    offer = RipperOffer(
        verdict=OFFER_AVAILABLE,
        channel=CHANNEL_BETA,
        release=row,
        published=(row,),
        detail="x",
    )
    dialog = RipperPickerDialog(None, channel=CHANNEL_BETA)
    try:
        dialog.show_published(offer)
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        plain = published_builds.row_plain(row)
        assert plain in labels and "round" not in plain
        assert labels[labels.index(plain) + 1] == (
            f"Details: {published_builds.row_why(row)}"
        )
    finally:
        dialog.deleteLater()
