#!/usr/bin/env python3
"""Rasterize the Platterpus logo (the SVG) into the PNG icons the build needs.

The canonical icon is **`assets/platterpus-logo.svg`** (a platypus whose round
body is a CD). This script renders it to PNG at the sizes Linux desktops and the
AppImage want, so we keep ONE editable source (the SVG) and regenerate the
bitmaps from it instead of hand-drawing them.

Outputs, one file per size and no size twice (the owner, 2026-12-19: *"Standard
places, drop duplicates"*; TASKS R395):
  * ``build/python-appimage/io.github.rmccann_hub.Platterpus.png`` — the 512px
    icon python-appimage bundles (its name matches the recipe's ``Icon=`` field
    and the freedesktop app-id). python-appimage reads its size from the PNG and
    installs it as ``usr/share/icons/hicolor/512x512/apps/`` in the AppImage, and
    it takes no other icon (python_appimage 1.4.7, commands/build/app.py:193-225).
  * ``build/python-appimage/usr/share/icons/hicolor/<N>x<N>/apps/
    io.github.rmccann_hub.Platterpus.png`` for N in 16/32/48/64/128/256 — the
    smaller sizes, in the folders desktops look in. ``build_appimage.sh`` hands
    this ``usr/`` tree to python-appimage as ``--extra-data``, which copies it into
    the AppImage's own ``usr/`` (app.py:293-301). The README shows the 256px one.

Until 2026-12-19 the sizes went to ``assets/icons/`` as ``-<N>.png``, with a 512px
copy of the recipe icon and a ``favicon.png`` identical to the 32px one; no build
read any of them.

Needs ONE of these SVG rasterizers on PATH (checked in order): ``rsvg-convert``,
``inkscape``, ``magick``/``convert`` (ImageMagick), or the Python ``cairosvg``
module. If none is present it prints what to install and exits non-zero (the
AppImage build still works — `build_appimage.sh` drops a grey placeholder when
the PNG is missing — but the real logo won't appear until this is run).

    python3 build/make_icon.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT: Path = Path(__file__).resolve().parent.parent
SVG: Path = REPO_ROOT / "assets" / "platterpus-logo.svg"
APP_ID: str = "io.github.rmccann_hub.Platterpus"

RECIPE_DIR: Path = REPO_ROOT / "build" / "python-appimage"
#: The icon python-appimage installs itself, at the size the recipe gives it.
RECIPE_PNG: Path = RECIPE_DIR / f"{APP_ID}.png"
RECIPE_SIZE: int = 512
#: The hicolor theme tree the build hands python-appimage as ``--extra-data``.
HICOLOR_DIR: Path = RECIPE_DIR / "usr" / "share" / "icons" / "hicolor"
#: The sizes in that tree. 512 is not one: the recipe icon is that size.
HICOLOR_SIZES: tuple[int, ...] = (16, 32, 48, 64, 128, 256)


def outputs() -> list[tuple[Path, int]]:
    """Every PNG this script writes, with its size: the recipe icon first.

    One list, read by :func:`main` and by ``tests/test_build_harness.py``, which
    holds it equal to the icons committed, so a size added here and never
    committed (or committed and never written) fails a test.
    """
    tree = [
        (HICOLOR_DIR / f"{size}x{size}" / "apps" / f"{APP_ID}.png", size)
        for size in HICOLOR_SIZES
    ]
    return [(RECIPE_PNG, RECIPE_SIZE), *tree]


def _render(svg: Path, out: Path, size: int) -> bool:
    """Render `svg` to `out` at `size`x`size` using the first tool available.

    Returns False only when NO rasterizer is available; raises if a present
    tool fails (a real error worth surfacing).
    """
    out.parent.mkdir(parents=True, exist_ok=True)
    if shutil.which("rsvg-convert"):
        cmd = [
            "rsvg-convert",
            "-w",
            str(size),
            "-h",
            str(size),
            str(svg),
            "-o",
            str(out),
        ]
    elif shutil.which("inkscape"):
        cmd = [
            "inkscape",
            str(svg),
            "--export-type=png",
            f"--export-filename={out}",
            "-w",
            str(size),
            "-h",
            str(size),
        ]
    elif magick := shutil.which("magick") or shutil.which("convert"):
        # One lookup, bound and tested together, so `magick` is the str the branch
        # was entered on (it was looked up twice, and the second answer was typed
        # `str | None` because nothing tied it to the first).
        cmd = [
            magick,
            "-background",
            "none",
            "-density",
            "384",
            str(svg),
            "-resize",
            f"{size}x{size}",
            str(out),
        ]
    else:
        try:
            # No stubs ship for cairosvg, and it is optional, so the module is
            # missing or untyped depending on the machine; `pyproject.toml` gives it
            # a targeted `ignore_missing_imports`, as for musicbrainzngs.
            import cairosvg
        except ImportError:
            return False
        cairosvg.svg2png(
            url=str(svg),
            write_to=str(out),
            output_width=size,
            output_height=size,
        )
        return True
    subprocess.run(cmd, check=True)  # noqa: S603 — a list argv naming a rasterizer found on PATH, no shell
    return True


def main() -> int:
    if not SVG.is_file():
        print(f"Missing {SVG}", file=sys.stderr)
        return 1
    for out, size in outputs():
        if not _render(SVG, out, size):
            print(
                "No SVG rasterizer found. Install ONE of:\n"
                "  rsvg-convert (librsvg)  |  inkscape  |  imagemagick  |  "
                "pip install cairosvg\n"
                f"then rerun: python3 {Path(__file__).relative_to(REPO_ROOT)}",
                file=sys.stderr,
            )
            return 2
        print(f"Wrote {out.relative_to(REPO_ROOT)} ({size}x{size})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
