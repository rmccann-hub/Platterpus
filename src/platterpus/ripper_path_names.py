"""The folder and file names cyanrip makes from our tags, cut the way it cuts them.

**Why this must be right (TASKS R88).** Before a rip, Platterpus looks whether the
album's folder already holds a rip, and asks before writing over it. It can only
look in the folder it PREDICTS. A wrong prediction finds nothing, asks nothing,
and a finished rip can be written over. That happened once, over one character
(2026-08-23).

cyanrip does more with a name than put the tags in. In this order
(`cyanrip@9559c6fd:src/naming.c`, the same rules in every fork build from `.28`,
``3f288fb``, to `.42`, ``1cac8a8a``):

1. It reads each tag with the spaces at both ends taken off (FFmpeg's
   ``av_get_token``, which its ``-a`` and ``-t`` values go through). So the album
   ``Greatest Hits `` in ``%d (%Y)`` is ``Greatest Hits (1999)``, with one space.
2. It swaps each character a file name cannot hold for a look-alike, and from `.28`
   each control character (a tab, say) for its picture.
3. It takes spaces and tabs off both ends of every folder and file name
   (``crip_trim_path_components``).
4. A name that is only ``.`` or ``..`` gets look-alike dots (``crip_name_dots``).
5. A name Windows keeps for a device gets a ``_``: an artist called ``CON`` is the
   folder ``CON_`` (``crip_name_device``).
6. **A name over 255 bytes is cut** (``crip_name_cut``): bytes come off the end of
   the LONGEST tag in it, the later of two as long, never inside a character. The
   track number and the scheme's own text are never cut. A name that these alone
   keep over 255 bytes is left whole, and cannot be made.

Rules 4 to 6 apply only to a name that has a tag in it, and only from `.28`
(:data:`NAME_RULES_FROM_BUILD`); 1 to 3 are every build's.

Each character is kept with where it came from, because the cut needs to know:
a tag, or the scheme. This is the one renderer: :func:`platterpus.naming.render_scheme`
is this for a build before `.28`. Checked against cyanrip's own C code, compiled
(``tests/fixtures/ripper_path_names.json`` holds its answers).

Pure: no I/O, no Qt, never raises.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, NamedTuple

from platterpus import naming
from platterpus.track_record_sources import fork_build_number

#: The first fork build with rules 4 to 6 (`cyanrip@ed50558d`, released in `.28`).
NAME_RULES_FROM_BUILD: Final[int] = 28

#: What FFmpeg's ``av_get_token`` takes off both ends of a value.
_TOKEN_WHITESPACE: Final[str] = " \n\t\r"
#: What cyanrip takes off both ends of a folder or file name.
_EDGE_WHITESPACE: Final[str] = " \t"

#: Where a character came from. Text of the scheme's own is never cut.
_FROM_SCHEME: Final[int] = 0
#: The track number: a tag, so the rules apply to its name, but never cut.
_FROM_TRACK_NUMBER: Final[int] = -1
# Every other tag has its own number, from 1, in the order written.

#: Each control character and its picture, U+0001 to U+001F to U+2401 to U+241F.
_CONTROL_PICTURES: Final[dict[int, int]] = {n: 0x2400 + n for n in range(1, 32)}

#: The look-alike a lone dot becomes (U+2024, ONE DOT LEADER).
_DOT_LOOK_ALIKE: Final[str] = "․"

#: Windows' device names, as cyanrip lists them (``crip_device_names``). Kept as
#: bytes because it compares A to Z without regard to case and nothing else, which
#: is what ``bytes.upper`` does.
_DEVICE_NAMES: Final[frozenset[bytes]] = frozenset(
    name.encode()
    for name in (
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"{port}{n}" for port in ("COM", "LPT") for n in "123456789¹²³"),
    )
)


class _Cell(NamedTuple):
    """One character of a name: itself, its bytes on disk, and where it came from."""

    text: str
    size: int
    origin: int


@dataclass(frozen=True)
class PathName:
    """One folder or file name as cyanrip makes it.

    ``name`` keeps a typed ``"`` as ``"``: which of two look-alikes cyanrip writes
    is left to the caller that reads the disk. Its size is counted right.
    ``rendered_bytes`` is the size before any cut and ``byte_count`` after it, so
    the two differ exactly when the name was cut.
    """

    name: str
    rendered_bytes: int
    byte_count: int

    @property
    def fits(self) -> bool:
        """Can a Linux file system hold this name?"""
        return self.byte_count <= naming.NAME_MAX_BYTES


def cuts_long_names(ripper_version: str) -> bool:
    """Does the ripper with this version banner cut a name over 255 bytes?

    True from fork build `.28`. False for an older build, for stock cyanrip (which
    has no such rule) and for a ripper nobody could name: those would read the
    whole track and then fail to make its file, so the rip is still refused before
    it starts. Never raises.
    """
    build = fork_build_number(ripper_version)
    return build is not None and build >= NAME_RULES_FROM_BUILD


def path_names(
    scheme: str, tags: Mapping[str, str], *, extension: str = "", rules: bool = True
) -> tuple[PathName, ...]:
    """Every folder level of ``scheme``, or its folders and the file, in order.

    ``extension`` (without its dot) is for a scheme that ends in a file name; the
    last name then gets it. ``rules`` is False for a ripper that cuts nothing.
    A key ``tags`` does not hold is written as the key itself, as cyanrip does.
    """
    if not isinstance(scheme, str):
        return ()
    parts: list[list[_Cell]] = [[]]
    for cell in _cells(scheme, tags, rules):
        # A "/" inside a tag has become its look-alike, so any "/" left is the
        # scheme's own and starts the next folder level.
        if cell.text == "/":
            parts.append([])
        else:
            parts[-1].append(cell)
    names: list[PathName] = []
    for index, part in enumerate(parts):
        is_file = bool(extension) and index == len(parts) - 1
        cells = _trimmed(part)
        if is_file:
            cells += _scheme_cells(f".{extension}")
        rendered = _size(cells)
        if rules and any(cell.origin != _FROM_SCHEME for cell in cells):
            cells = _with_rules(cells, is_file)
        text = "".join(cell.text for cell in cells)
        names.append(PathName(text, rendered, _size(cells)))
    return tuple(names)


def _cells(scheme: str, tags: Mapping[str, str], rules: bool) -> list[_Cell]:
    """Every character of the rendered scheme, after rules 1 and 2."""
    cells: list[_Cell] = []
    position = 0
    values = 0
    for match in naming.SCHEME_KEY.finditer(scheme):
        cells += _scheme_cells(scheme[position : match.start()])
        position = match.end()
        key = match.group(1)
        value = tags.get(key)
        if not value:
            cells += _scheme_cells(key)
            continue
        values += 1
        origin = _FROM_TRACK_NUMBER if key == "track" else values
        text = naming._sanitise_value(value.strip(_TOKEN_WHITESPACE))
        if rules:
            text = text.translate(_CONTROL_PICTURES)
        cells += (_Cell(ch, naming.name_bytes_on_disk(ch), origin) for ch in text)
    return cells + _scheme_cells(scheme[position:])


def _scheme_cells(text: str) -> list[_Cell]:
    """The scheme's own text, with rule 2 as a tag has it but for the ``/``, which
    stays the end of a folder. Its ``:`` was left as typed until 2026-12-29 (R524)."""
    return [
        _Cell(
            ch if ch == "/" else naming._sanitise_value(ch),
            naming.name_bytes_on_disk(ch),
            _FROM_SCHEME,
        )
        for ch in text
    ]


def _size(cells: list[_Cell]) -> int:
    return sum(cell.size for cell in cells)


def _trimmed(cells: list[_Cell]) -> list[_Cell]:
    """Without the spaces and tabs at either end."""
    start, end = 0, len(cells)
    while start < end and cells[start].text in _EDGE_WHITESPACE:
        start += 1
    while end > start and cells[end - 1].text in _EDGE_WHITESPACE:
        end -= 1
    return cells[start:end]


def _trimmed_after_cut(cells: list[_Cell], is_file: bool) -> list[_Cell]:
    """Trimmed again after a cut (``crip_name_trim``): a file name also loses the
    spaces the cut may have left before its extension."""
    cells = _trimmed(cells)
    if not is_file:
        return cells
    dot = max((i for i, cell in enumerate(cells) if cell.text == "."), default=0)
    return _trimmed(cells[:dot]) + cells[dot:] if dot else cells


def _with_rules(cells: list[_Cell], is_file: bool) -> list[_Cell]:
    """Rules 4 to 6 on one name, in cyanrip's order (``crip_name_apply``).

    A cut can leave a name another rule applies to, so they run again until it
    fits. Every turn that does not return takes at least one character away, so
    the loop ends.
    """
    while True:
        cells = _dots_replaced(cells)
        cells = _device_name_marked(cells)
        size = _size(cells)
        if size <= naming.NAME_MAX_BYTES:
            return cells
        cuttable = sum(cell.size for cell in cells if cell.origin > 0)
        if size - cuttable > naming.NAME_MAX_BYTES:
            return cells  # not even without every tag: cyanrip leaves it whole
        cells = _trimmed_after_cut(_cut(cells, size - naming.NAME_MAX_BYTES), is_file)


def _dots_replaced(cells: list[_Cell]) -> list[_Cell]:
    """Rule 4: ``.`` and ``..`` name this folder and the one above, not an album."""
    if not 1 <= len(cells) <= 2 or any(cell.text != "." for cell in cells):
        return cells
    size = len(_DOT_LOOK_ALIKE.encode())
    return [_Cell(_DOT_LOOK_ALIKE, size, cell.origin) for cell in cells]


def _device_name_marked(cells: list[_Cell]) -> list[_Cell]:
    """Rule 5: a ``_`` after a device's name, which ends at the first dot."""
    # The longest device name is four characters, so a longer one is none.
    stem = 0
    while stem < len(cells) and cells[stem].text != ".":
        stem += 1
        if stem > 4:
            return cells
    text = "".join(cell.text for cell in cells[:stem])
    if text.encode("utf-8", "replace").upper() not in _DEVICE_NAMES:
        return cells
    return [*cells[:stem], _Cell("_", 1, _FROM_SCHEME), *cells[stem:]]


def _cut(cells: list[_Cell], excess: int) -> list[_Cell]:
    """Rule 6: ``excess`` bytes or a little more off the ends of the longest tags.

    Whole characters go, so up to three bytes more than asked. A tag shorter than
    what is left to take goes altogether, and the next longest gives the rest.
    """
    sizes: dict[int, int] = {}
    for cell in cells:
        if cell.origin > 0:
            sizes[cell.origin] = sizes.get(cell.origin, 0) + cell.size
    gone: set[int] = set()
    while excess > 0 and sizes:
        # The longest tag; of two as long, the one written later.
        origin = max(sizes, key=lambda number: (sizes[number], number))
        del sizes[origin]
        taken = 0
        for index in range(len(cells) - 1, -1, -1):
            if cells[index].origin != origin:
                continue
            gone.add(index)
            taken += cells[index].size
            if taken >= excess:
                break
        excess -= taken
    return [cell for index, cell in enumerate(cells) if index not in gone]
