"""The generated diagrams: current, described, drawn for both themes, and true (R314, R316).

``scripts/emit_diagrams.py`` draws five pictures (``scripts/diagramgen/``): three
for the getting-started guide and two for contributors. Each test here checks one
promise a picture makes:

* it is the generator's output, byte for byte, so nobody edited it by hand and no
  edit to the generator was left undrawn (``--check``, run into a temporary
  folder so a test never writes into the repository: ``docs/testing.md`` §7,
  TASKS R370);
* the document that shows it gives it alt text, and the picture's own
  description is that text;
* Qt can draw it in the light theme and in the dark one, and the two differ;
* the map of the main window names only what the real window shows, in the
  real window's order; the guide's other pictures name only labels the app has.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from xml.sax.saxutils import escape

import pytest
from conftest import stop_window_threads
from PySide6.QtCore import QByteArray, QRectF
from PySide6.QtGui import QColor, QImage, QPainter, QPalette
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QHeaderView,
    QLabel,
    QProgressBar,
    QTabBar,
    QWidget,
)

from platterpus.colour_tokens import picture_colour
from platterpus.svg_picture import STYLE_AUTO, for_theme

REPO_ROOT: Path = Path(__file__).resolve().parents[1]
UI_DIR: Path = REPO_ROOT / "src" / "platterpus" / "ui"
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from diagramgen import catalogue, guide, window_parts, workflow  # noqa: E402 — after the path insert

#: Floor: the five pictures R314 and R316 asked for. A catalogue emptied by
#: mistake must not pass every sweep below by finding nothing.
MIN_DIAGRAMS: int = 5


def _emitter() -> ModuleType:
    path = REPO_ROOT / "scripts" / "emit_diagrams.py"
    spec = importlib.util.spec_from_file_location("emit_diagrams", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# --- Current, and never hand-edited --------------------------------------------------


def test_the_committed_diagrams_are_the_generator_s_output() -> None:
    assert len(catalogue.DIAGRAMS) >= MIN_DIAGRAMS
    assert _emitter().main(["--check"]) == 0, (
        "a diagram is stale: run python3 scripts/emit_diagrams.py"
    )


def test_the_coverage_leg_is_the_one_ci_names() -> None:
    """REGRESSION (2026-12-28, TASKS R101): it was taken for the newest Python, so a
    new leg in the matrix moved the floor in the picture and not in CI."""
    ci = (
        '        python-version: ["3.12", "3.14", "3.15"]\n'
        "        include:\n"
        '          - python-version: "3.14"\n'
        "            coverage: true\n"
    )
    assert workflow.ci_pythons(ci) == (["3.12", "3.14", "3.15"], "3.14")
    with pytest.raises(ValueError, match="one coverage leg"):
        workflow.ci_pythons(ci.replace("coverage: true", "coverage: false"))
    with pytest.raises(ValueError, match="not in its matrix"):
        workflow.ci_pythons(ci.replace('"3.14", ', ""))


def test_the_check_catches_a_hand_edit_in_a_copy(tmp_path: Path) -> None:
    """Generated into a temporary folder, never the repository (R370)."""
    emitter = _emitter()
    assert emitter.main(["--out", str(tmp_path)]) == 0
    written = sorted(
        p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*.svg")
    )
    assert written == sorted(d.path for d in catalogue.DIAGRAMS)
    assert emitter.main(["--check", "--root", str(tmp_path)]) == 0
    edited = tmp_path / catalogue.DIAGRAMS[0].path
    edited.write_text(
        edited.read_text(encoding="utf-8").replace("<title", "<title data-x='1'", 1),
        encoding="utf-8",
    )
    assert emitter.main(["--check", "--root", str(tmp_path)]) == 1


# --- Described --------------------------------------------------------------------------


@pytest.mark.parametrize("diagram", catalogue.DIAGRAMS, ids=lambda d: Path(d.path).stem)
def test_each_diagram_is_shown_with_alt_text_that_is_its_description(
    diagram: catalogue.Diagram,
) -> None:
    alt = catalogue.alt_text(diagram, REPO_ROOT)
    assert len(alt) >= 60, f"{diagram.shown_in} gives {diagram.target} no real alt text"
    svg = (REPO_ROOT / diagram.path).read_text(encoding="utf-8")
    assert f'<desc id="desc">{escape(alt)}</desc>' in svg
    assert STYLE_AUTO in svg, "the picture does not carry both themes"


def test_a_diagram_no_document_shows_is_refused(tmp_path: Path) -> None:
    """No alt, no picture: the generator stops rather than draw an undescribed one."""
    lonely = catalogue.Diagram("x.svg", "nowhere.md", guide.setup_steps)
    with pytest.raises(ValueError, match="alt text"):
        catalogue.render(lonely, tmp_path)


# --- Drawn for both themes ------------------------------------------------------------------


def _pixel(svg: str, x: int, y: int) -> str:
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    assert renderer.isValid()
    size = renderer.defaultSize()
    image = QImage(size, QImage.Format.Format_ARGB32)
    image.fill(QColor("#ff00ff"))
    painter = QPainter(image)
    renderer.render(painter, QRectF(0, 0, size.width(), size.height()))
    painter.end()
    return image.pixelColor(x, y).name()


@pytest.mark.parametrize("diagram", catalogue.DIAGRAMS, ids=lambda d: Path(d.path).stem)
def test_qt_draws_each_diagram_in_each_theme_s_own_colours(
    qapp: QApplication, diagram: catalogue.Diagram
) -> None:
    svg = (REPO_ROOT / diagram.path).read_text(encoding="utf-8")
    # Inside the rounded corner: the picture's own surface, in each theme.
    for theme in ("light", "dark"):
        assert _pixel(for_theme(svg, theme), 14, 14) == picture_colour("surface", theme)
    # Left to itself, Qt ignores the media query and draws the light values: the
    # measurement `for_theme` exists for. If this ever fails, Qt learned the query.
    assert _pixel(svg, 14, 14) == picture_colour("surface", "light")


# --- True to the app -------------------------------------------------------------------------


def _ui_source() -> str:
    """Every UI source file joined, mnemonic ampersands dropped (``&&`` kept)."""
    joined = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(UI_DIR.rglob("*.py"))
    )
    return joined.replace("&&", "\x00").replace("&", "").replace("\x00", "&")


def test_the_guide_pictures_name_only_labels_the_app_has() -> None:
    source = _ui_source()
    assert len(guide.APP_LABELS) >= 3
    missing = [label for label in guide.APP_LABELS if f'"{label}' not in source]
    assert not missing, f"the pictures name labels the app does not show: {missing}"


def _shown_texts(window: QWidget) -> dict[str, int]:
    """Every text the window shows, with the y of the first widget showing it."""
    found: dict[str, int] = {}

    def add(text: str, widget: QWidget) -> None:
        clean = text.replace("&&", "\x00").replace("&", "").replace("\x00", "&")
        y = widget.mapTo(window, widget.rect().topLeft()).y()
        found.setdefault(clean, y)

    for action in window.menuBar().actions():  # type: ignore[attr-defined]  # a QMainWindow
        add(action.text(), window.menuBar())  # type: ignore[attr-defined]  # as above
    for widget in window.findChildren(QWidget):
        if not widget.isVisibleTo(window):
            continue
        if isinstance(widget, (QLabel, QAbstractButton)):
            add(widget.text(), widget)
        elif isinstance(widget, QProgressBar):
            add(widget.text(), widget)
        elif isinstance(widget, QTabBar):
            for index in range(widget.count()):
                add(widget.tabText(index), widget)
        elif isinstance(widget, QHeaderView) and widget.model() is not None:
            for section in range(widget.count()):
                add(
                    str(widget.model().headerData(section, widget.orientation())),
                    widget,
                )
    return found


@pytest.fixture()
def idle_window(qapp: QApplication) -> Any:
    """The real main window, idle, as it opens with no disc: what the map draws."""
    from types import SimpleNamespace

    from platterpus.adapters.metaflac import MetaflacAdapter
    from platterpus.adapters.rip_backend import RipBackend
    from platterpus.config import Config
    from platterpus.deps.manager import DependencyManager
    from platterpus.ui.main_window import MainWindow

    class _Backend(RipBackend):
        def list_drives(self) -> list[object]:  # type: ignore[override]  # a stand-in
            return []

        def disc_info(self, drive: str, **_asked: object) -> object:  # type: ignore[override]  # as above
            raise NotImplementedError

        def rip(self, *args: object, **kwargs: object) -> object:  # type: ignore[override]  # as above
            raise NotImplementedError

        def version(self) -> str:
            return "fake 0"

    window = MainWindow(
        config=Config(),
        backend=_Backend(),
        mb_client=SimpleNamespace(),
        metaflac=MetaflacAdapter(),
        dependency_manager=DependencyManager(specs=[]),
        save_config=lambda _cfg: None,
    )
    window._unattended = True
    window.resize(1000, 760)
    window.show()
    for _ in range(10):
        qapp.processEvents()
    yield window
    stop_window_threads(window)
    window.hide()  # a shown main window needs hiding before deleteLater
    window.deleteLater()


def test_the_window_map_names_what_the_real_window_shows_in_its_order(
    idle_window: Any,
) -> None:
    shown = _shown_texts(idle_window)
    parts = window_parts.PARTS
    assert len(parts) >= 8
    missing = [
        (part.name, label)
        for part in parts
        for label in part.labels
        if label not in shown
    ]
    assert not missing, f"the map draws words the idle window does not show: {missing}"
    anchors = [shown[part.labels[0]] for part in parts]
    assert anchors == sorted(anchors), (
        "the map's parts are not in the window's order, top to bottom: "
        + ", ".join(f"{p.name} at y={y}" for p, y in zip(parts, anchors, strict=True))
    )
    assert len(set(anchors)) == len(anchors), "two parts share one row of the window"


def test_the_map_refuses_to_draw_a_word_no_part_lists() -> None:
    with pytest.raises(ValueError, match="not among part"):
        window_parts.say(0, "Not a menu")


# --- Shown in the app -----------------------------------------------------------------


def test_the_guide_viewer_draws_each_picture_for_the_window_s_theme(
    qapp: QApplication,
) -> None:
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QTextDocument

    from platterpus.ui.getting_started_dialog import GettingStartedDialog
    from platterpus.ui.status_colours import palette_is_dark

    shown = {d.target for d in catalogue.DIAGRAMS if d.shown_in == catalogue.GUIDE_MD}
    assert len(shown) >= 3
    original = QPalette(qapp.palette())
    dialog = GettingStartedDialog()
    try:
        assert set(dialog.pictures()) == shown

        def corner(url: str) -> str:
            image = dialog._view.document().resource(
                QTextDocument.ResourceType.ImageResource, QUrl(url)
            )
            assert isinstance(image, QImage) and not image.isNull()
            return image.pixelColor(14, 14).name()

        theme = "dark" if palette_is_dark(dialog.palette()) else "light"
        for url in shown:
            assert corner(url) == picture_colour("surface", theme)
        # A theme change while the guide is open draws every picture again.
        dark = QPalette(original)
        dark.setColor(QPalette.ColorRole.Window, QColor("#202326"))
        dark.setColor(QPalette.ColorRole.WindowText, QColor("#fcfcfc"))
        qapp.setPalette(dark)
        qapp.processEvents()
        for url in shown:
            assert corner(url) == picture_colour("surface", "dark"), url
    finally:
        qapp.setPalette(original)
        qapp.processEvents()
        dialog.deleteLater()


def test_the_readme_shows_the_guide_s_pictures_from_the_repository_root() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for diagram in catalogue.DIAGRAMS:
        if diagram.shown_in == catalogue.GUIDE_MD:
            assert re.search(rf"\]\({re.escape(diagram.path)}\)", readme), diagram.path


def test_a_readme_picture_refuses_a_name_or_an_order_the_code_no_longer_has() -> None:
    """TASKS R399: the README's pictures are drawn from the code, so a renamed label,
    a lost file or constant, or a reordered first-run question stops the draw
    rather than shipping a stale box."""
    from diagramgen import code_words

    with pytest.raises(ValueError, match="no longer holds"):
        code_words.label(code_words.MAIN_WINDOW, "Check for nothing…")
    with pytest.raises(ValueError, match="in this order"):
        code_words.in_order(
            code_words.PROVISION,
            "_make_first_run_offers",
            ("_maybe_offer_drive_setup", "_maybe_offer_appimage_integration"),
        )
    with pytest.raises(ValueError, match="does not exist"):
        code_words.existing("src/platterpus/no_such_module.py")
    with pytest.raises(ValueError, match="no string constant"):
        code_words.constant(code_words.PROVISION, "NO_SUCH_TITLE")


def test_the_first_launch_picture_numbers_every_setup_step_in_the_plan_s_order() -> (
    None
):
    """The right-hand column is the setup plan's own steps, one box each, in order."""
    from diagramgen import code_words

    titles = code_words.setup_step_titles()
    assert len(titles) >= 6 and titles[0] == "Distrobox", titles
    first = next(d for d in catalogue.DIAGRAMS if d.path.endswith("/first-launch.svg"))
    svg = catalogue.render(first, REPO_ROOT)
    places = [svg.find(f">{number}. ") for number in range(1, len(titles) + 1)]
    assert -1 not in places and places == sorted(places), places
