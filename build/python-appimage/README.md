# `python-appimage` recipe

This directory is the recipe consumed by
`python -m python_appimage build app .` to produce the Platterpus
AppImage. The actual build is driven by `../build_appimage.sh`.

## Build prerequisites

- Python 3.12+ (the project's floor, `requires-python` in `pyproject.toml`;
  the release job builds on 3.12, and the AppImage bundles its own 3.14)
- `python3 -m pip install --require-hashes --only-binary=:all: -r build/locks/release.lock`
  (in a venv: `build`, `python-appimage`, the build backend and `sigstore`, at the
  exact versions the release job uses, verified by hash; the wheel is built with
  `--no-isolation` from them)
- Linux x86_64 (python-appimage's manylinux2014 base is x86_64-only).
  Arm64 support requires upstream changes — out of scope for v1.

## Files

| File | Purpose |
|---|---|
| `requirements.txt` | pip deps bundled into the AppImage. The locally-built platterpus wheel is resolved via the `PIP_FIND_LINKS` the build script exports (a global `--find-links .` line does **not** work — python-appimage installs each line from a temp dir). Version pins use `~=` (or an exact `==`) because `<`/`>` get read as shell redirections during the build. |
| `requirements.lock` | **Generated** by `../lock-requirements.sh`; do not hand-edit. The exact version and sha256s of every third-party package `requirements.txt` resolves to, for the CPython this AppImage bundles. The build installs only what it names (see *Reproducible dependency bytes* below). |
| `entrypoint.sh` | Launch script. AppImage runtime sets `$APPDIR`; we run `$APPDIR/opt/python*/bin/python -m platterpus`. **Must keep an extension** — python-appimage globs `entrypoint.*` and silently ignores a bare `entrypoint`. |
| `io.github.rmccann_hub.Platterpus.desktop` | Desktop integration metadata (named for the freedesktop app-id). |
| `io.github.rmccann_hub.Platterpus.appdata.xml` | The AppStream metainfo software centres show: name, summary, description, licence, links and releases. python-appimage bundles the first `*.appdata.xml` here into `usr/share/metainfo/` and reads no other ending, so it is not `*.metainfo.xml` (it was, in `data/`, where no build read it, until 2026-12-19; TASKS R240). **At a release, add the version as the first `<release>` line, dated as the CHANGELOG heading;** the version-bump gate fails until you do. Check it with `appstreamcli validate`. |
| `io.github.rmccann_hub.Platterpus.png` | App icon (512×512), the one icon python-appimage installs on its own, at `usr/share/icons/hicolor/512x512/apps/`. `build_appimage.sh` generates a grey placeholder if missing; regenerate the real one with `build/make_icon.py`. |
| `usr/share/icons/hicolor/<N>x<N>/apps/io.github.rmccann_hub.Platterpus.png` | The smaller icon sizes (16, 32, 48, 64, 128, 256), laid out as they land in the AppImage. `build_appimage.sh` hands this `usr/` folder to python-appimage as `--extra-data`, which copies it into the AppImage's own `usr/`, and then checks every file arrived. Put nothing here that should not ship. The README shows the 256 px one. |

## Building

From the repo root:

```bash
bash build/build_appimage.sh
```

The script builds a wheel from the current source, drops it next to
`requirements.txt`, and runs `python-appimage`. It also normalises the
artifact name, embeds the zsync update-information (install `zsync` locally
to get a `.zsync`; releases require it), stamps a git build fingerprint into
the wheel, and pins `SOURCE_DATE_EPOCH` for reproducible builds — details in
the script header. The resulting
`platterpus-x86_64.AppImage` appears at the repo root.

### Offline / rate-limited build hosts

By default python-appimage downloads a CPython base AppImage from the
GitHub **API**, which returns HTTP 403 when the unauthenticated rate
limit is exhausted. To build anyway, pre-download the matching base
image from the
[`niess/python-appimage`](https://github.com/niess/python-appimage/releases)
releases (keep its upstream filename, e.g.
`python3.14.<patch>-cp314-cp314-manylinux2014_x86_64.AppImage`) and point the
build at it. **Pick the CPython minor the release build uses** —
`PLATTERPUS_PYTHON_VERSION` in `build/build_appimage.sh`, **3.14** today —
because an override image *replaces* `--python-version` rather than being
checked against it, so a mismatched image silently builds a different
interpreter from the one that ships. (This example named 3.11 until the
2026-09-22 document audit, and 3.12 until 2026-11-04; the build pinned 3.12 from
v0.5.7 and has pinned 3.14 since 2026-11-02, TASKS R100.)

```bash
PLATTERPUS_BASE_IMAGE=/path/to/python3.14.x-cp314-cp314-manylinux2014_x86_64.AppImage \
  bash build/build_appimage.sh
```

On a build host without FUSE (e.g. many CI containers), also export
`APPIMAGE_EXTRACT_AND_RUN=1` so the bundled appimagetool extracts itself
instead of mounting.

## The app icon

`io.github.rmccann_hub.Platterpus.png` (a 512×512 CD-disc icon) and the six
smaller sizes under `usr/share/icons/hicolor/` are committed and used as-is by the
build, one file per size (TASKS R395; until 2026-12-19 the smaller sizes sat in
`assets/icons/`, where no build read them, beside a second 512 px copy and a
`favicon.png` equal to the 32 px one). They are generated by
[`../make_icon.py`](../make_icon.py) from `assets/platterpus-logo.svg` — edit the
SVG and rerun the script (`python3 build/make_icon.py`, which needs an SVG
rasterizer on PATH: `rsvg-convert`, Inkscape, ImageMagick, or the `cairosvg`
module — **not** Pillow) to change the icon, then commit the regenerated PNGs.
`rsvg-convert` 2.58.0 redraws the committed files byte for byte (2026-12-19).
ImageMagick reads SVG through `rsvg-convert` on many systems and fails without
it. If the 512 px file is ever missing, the build script falls back to a 16×16
grey placeholder so the build still succeeds.

**Why the smaller sizes go in as `--extra-data`.** python-appimage installs one
icon of its own accord: the first `<Icon=>.png` or `.svg` beside the `.desktop`
file, at the size its PNG header gives (python-appimage 1.4.7,
`python_appimage/commands/build/app.py:193-225`). It has no recipe setting for
more. Its `build app --extra-data <path>` option copies a folder under `$APPDIR/`
by the folder's own name, merging into folders already there (`app.py:293-301`,
`utils/fs.py:51-75`), so handing it this recipe's `usr/` puts each size at
`$APPDIR/usr/share/icons/hicolor/<N>x<N>/apps/`, where desktops look.

## Updating pinned dependency versions

When `DEPENDENCIES.md` bumps a pin, update **both** `pyproject.toml`
`[project].dependencies` (what dev/pipx installs resolve) and the matching
`requirements.txt` line here (what the AppImage bundles; `~=` form — see `requirements.txt` under
*Files* above) in the same commit, so the three stay in lockstep.

Then regenerate the locks in the same commit — `bash build/lock-requirements.sh`
— so `requirements.lock` names the new version and its hashes, or the next
build's hash gate rejects the changed wheel. `tests/test_dependency_locks.py`
fails until you do.

## Reproducible dependency bytes (hash-verified wheelhouse)

`SOURCE_DATE_EPOCH` already makes the wheel and squashfs timestamps
deterministic. The exact *dependency* bytes are pinned too (defends against
PyPI or a mirror serving a swapped artifact for a pinned version), by a
**hash-verified wheelhouse, required since 2026-10-27**:

1. **The lock.** `bash build/lock-requirements.sh` (needs
   [uv](https://docs.astral.sh/uv/)) writes `requirements.lock` here, with every
   other hashed lock. It resolves the third-party closure (PySide6 → shiboken6,
   musicbrainzngs, tomli-w, cryptography, sigstore, numpy and their dependencies)
   with `uv pip compile --generate-hashes` **for the AppImage's own target**, not
   the machine it runs on: CPython 3.14 (the interpreter python-appimage bundles,
   `APPIMAGE_PYTHON`, held equal to `build_appimage.sh`'s default by the test) on
   `manylinux_2_34_x86_64` (PySide6 6.11's glibc floor, the lowest that resolves).
   Each `name==version` carries the sha256 of every file PyPI publishes for it.
   The header names the target. The local `platterpus` wheel is intentionally
   *not* locked (built here every commit; pinned by `SOURCE_DATE_EPOCH` instead).

2. **It is committed**, as small text; the wheelhouse it rebuilds from is
   transient and git-ignored (`.wheelhouse/`).

3. **Build as usual.** `build_appimage.sh` reads the target out of the lock's
   header, refuses a build for a different CPython, and
   `pip download --require-hashes --only-binary=:all:`-es the closure for that
   CPython and every manylinux tag up to the lock's glibc into `.wheelhouse/`
   (aborting on any hash mismatch). It then installs python-appimage's per-line
   deps **offline** from it (`PIP_NO_INDEX`), so the bundle holds exactly what the
   lock names. **No lock ⇒ the build stops**: a supply-chain check that falls back
   to an unhashed install when its input is missing can be passed by deleting a
   file. (Replayed on 2026-10-27: python-appimage 1.4.6's per-line installs, run
   offline from that wheelhouse on CPython 3.12.3, installed exactly the 36 locked
   versions.)

**Validation is a real-build step:** confirm the *full* AppImage (not just the
wheel) is byte-identical across two rebuilds of the same commit once the lock
is in place. That can't be done in a sandbox that can't run the AppImage build.

---

*Last updated for Platterpus v0.7.141.*
