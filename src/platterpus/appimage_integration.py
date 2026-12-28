"""AppImage self-integration — make a downloaded AppImage behave like an
installed app, from inside the app itself (no `install-appimage.sh`, KDD-17).

An AppImage is a single portable binary: by design it doesn't add itself to
the application menu. On first run we offer to do that — write a `.desktop`
entry pointing at the AppImage, drop its icon, and refresh the menu caches —
so from then on the user launches it from their menu like any other app
(double-click the file once, then it's "installed").

When NOT running from an AppImage (source/pipx install), this is a no-op:
`dev-setup.sh` already installs a launcher.

The AppImage runtime exports two env vars we rely on:
  * ``APPIMAGE`` — absolute path to the .AppImage file the user launched
  * ``APPDIR``   — the mounted root, where the bundled icon lives

All filesystem locations are injectable so the logic is unit-testable without
a real AppImage, and the menu-cache refresh goes through an injected callable.
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import subprocess
from collections.abc import Callable
from pathlib import Path

from platterpus import safe_move
from platterpus.paths import APP_ID, APP_NAME, APP_SUMMARY

log = logging.getLogger(__name__)

# The freedesktop app-id drives the main .desktop filename and the bundled icon
# name (io.github.rmccann_hub.Platterpus), matching the AppStream metainfo
# <id> and the recipe's Icon= field. The secondary "uninstall" launcher uses
# the plain APP_NAME slug (it isn't an app in its own right).
DESKTOP_ID = APP_ID
_DISPLAY_NAME = "Platterpus"

_DATA_HOME = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share")))
DESKTOP_DIR = _DATA_HOME / "applications"
ICON_DIR = _DATA_HOME / "icons"
# The user's Desktop folder (for a clickable desktop icon, in addition to the
# applications-menu entry). Plain ~/Desktop matches dev-setup.sh's behaviour.
DESKTOP_FOLDER = Path.home() / "Desktop"
# Where an integrated AppImage should LIVE (real-user feedback, 2026-06-10:
# the menu entry pointing into ~/Downloads "defeats the purpose" — deleting
# a stray download would break the installed app). ~/Applications is the
# de-facto Linux convention (AppImageLauncher uses it too).
APPLICATIONS_DIR = Path.home() / "Applications"
# The artifact name every release publishes — also what the uninstaller
# looks for in APPLICATIONS_DIR.
CANONICAL_APPIMAGE_NAME = "platterpus-x86_64.AppImage"


def is_settled(appimage: Path, applications_dir: Path = APPLICATIONS_DIR) -> bool:
    """True if the AppImage already lives in its proper home.

    Real-user case this exists for: downloading an update OVER the path an
    old menu entry pointed at makes `is_integrated()` true, but the file is
    still sitting in Downloads — integration must still be offered so it
    gets moved (and the desktop icon remade).
    """
    try:
        return appimage.parent.resolve() == applications_dir.resolve()
    except OSError:
        return False


def relocate_to_applications(
    appimage: Path, applications_dir: Path = APPLICATIONS_DIR
) -> Path:
    """Move the AppImage into `applications_dir` and return its new path.

    Moving the file the app is currently running from is safe on Linux —
    the AppImage runtime holds the mounted/extracted image open, so the
    running session keeps working; only future launches use the new path.

    Never raises: already inside the target dir → returned unchanged; a
    failed move (permissions, exotic mounts) → logged, original returned,
    and integration simply proceeds where the file already is.
    """
    try:
        if appimage.parent.resolve() == applications_dir.resolve():
            return appimage
    except OSError:
        return appimage
    target = applications_dir / appimage.name
    if not appimage.exists() and target.exists():
        # Already moved, earlier in this session: ``$APPIMAGE`` keeps naming
        # the path the app was launched from. Returning the old path here wrote
        # a menu entry and a Desktop icon pointing at a file that was gone (the
        # owner's log, 2026-11-25: the first-run offer moved it at 14:27, and
        # *Add app shortcut* at 14:30 pointed both shortcuts back at Downloads).
        log.info("AppImage already moved to %s earlier; using that", target)
        return target
    try:
        applications_dir.mkdir(parents=True, exist_ok=True)
        safe_move.move(appimage, target)
    except OSError:
        log.warning("could not move %s to %s", appimage, target, exc_info=True)
        return appimage
    log.info("relocated AppImage: %s -> %s", appimage, target)
    return target


def appimage_path() -> Path | None:
    """The .AppImage file we're running from, or None if not an AppImage."""
    value = os.environ.get("APPIMAGE")
    return Path(value) if value else None


def appdir() -> Path | None:
    """The mounted AppImage root ($APPDIR), or None."""
    value = os.environ.get("APPDIR")
    return Path(value) if value else None


def running_as_appimage() -> bool:
    return appimage_path() is not None


def find_bundled_icon(app_dir: Path | None) -> Path | None:
    """Locate the app icon inside the mounted AppImage, or None.

    python-appimage puts our PNG at the AppDir root and also writes a
    ``.DirIcon``; fall back through the likely spots.
    """
    if app_dir is None:
        return None
    candidates = [
        app_dir / f"{DESKTOP_ID}.png",
        app_dir / ".DirIcon",
        app_dir / "usr/share/icons/hicolor/256x256/apps" / f"{DESKTOP_ID}.png",
    ]
    return next((p for p in candidates if p.is_file()), None)


def _desktop_file(desktop_dir: Path) -> Path:
    return desktop_dir / f"{DESKTOP_ID}.desktop"


def _quote_exec_path(appimage: Path) -> str:
    """Return the AppImage path as a properly-quoted ``Exec=`` argument.

    The freedesktop Desktop Entry spec requires an argument that contains
    reserved characters to be wrapped in double quotes with the double quote,
    backtick, dollar sign, and backslash each backslash-escaped inside them.
    We were dropping the raw path between quotes, so an AppImage under a path
    containing ``"`` / `` ` `` / ``$`` / ``\\`` (e.g. a user folder with a
    dollar sign) would break the quoting — or, in a launcher that hands the
    line to a shell, allow command substitution via ``$(...)`` / backticks
    (#26). Escaping backslash FIRST avoids double-escaping the ones we add.
    """
    escaped = str(appimage)
    for char in ("\\", '"', "`", "$"):
        escaped = escaped.replace(char, "\\" + char)
    # BUG-11: also neutralise newline/tab/CR. A raw newline in the path would end
    # the ``Exec=`` line, letting the remainder inject a second .desktop key;
    # tab/CR can corrupt the value too. Map them to the freedesktop value-escape
    # sequences so a control character can never break the single-line value. A
    # normal path has none of these, so this is a no-op in practice.
    for raw, esc in (("\n", "\\n"), ("\r", "\\r"), ("\t", "\\t")):
        escaped = escaped.replace(raw, esc)
    return f'"{escaped}"'


def is_integrated(appimage: Path, desktop_dir: Path = DESKTOP_DIR) -> bool:
    """True if a desktop entry exists that launches *this* AppImage.

    We check the Exec path so that a moved or updated AppImage re-integrates
    (a stale entry pointing at an old path doesn't count as integrated).
    """
    target = _desktop_file(desktop_dir)
    try:
        # errors="replace" — a mangled byte in someone else's .desktop file must
        # yield "not integrated", not a UnicodeDecodeError (a ValueError, which
        # the OSError guard would miss).
        text = target.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    # Exec is written quoted+escaped ('Exec="<path>" %U'); match that exact form.
    return f"Exec={_quote_exec_path(appimage)}" in text


def _desktop_contents(appimage: Path, icon: str) -> str:
    # Exec is quoted+escaped (freedesktop spec) so a path with spaces or reserved
    # characters still launches and can't be misparsed — see _quote_exec_path.
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={_DISPLAY_NAME}\n"
        "GenericName=CD Ripper\n"
        f"Comment={APP_SUMMARY}\n"
        f"Exec={_quote_exec_path(appimage)} %U\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        # WHAT MAKES THE TASKBAR ICON THE SAME ICON. Without this line a Plasma
        # panel launcher and the running window are two unrelated things: the
        # pinned entry never lights up, a second task button appears beside it,
        # and clicking the pin starts a SECOND copy instead of raising the one
        # already open. Reported by the maintainer, 2026-09-22, as "should there
        # be a difference between the desktop icon and the taskbar icon".
        #
        # The value is MEASURED, not guessed, and it is not the one the docs
        # imply. Qt 6.11.2 on xcb reports `WM_CLASS(STRING) = "__main__.py",
        # "platterpus"` — res_name is argv[0]'s basename (the AppImage runs
        # `python -m platterpus`, hence `__main__.py`) and res_class is
        # `QCoreApplication::applicationName()`. So the stable half is APP_NAME,
        # which is why this interpolates it rather than DESKTOP_ID: the file is
        # named for the app-id, and the window is not.
        #
        # `QGuiApplication::setDesktopFileName()` is the API that is *supposed*
        # to cover this and DOES NOT here — measured the same way, both values
        # unchanged with it set. It is still called in `app.py` because it is
        # what native Wayland and D-Bus activation read, and we force XWayland
        # today only to dodge a Plasma 6 repaint bug. Do not delete this line on
        # the strength of that call; they fix different surfaces, and
        # `tests/test_appimage_integration.py` holds the two to one key.
        f"StartupWMClass={APP_NAME}\n"
        "Categories=AudioVideo;Audio;\n"
        "Keywords=cd;rip;flac;cyanrip;audio;\n"
    )


def _default_refresh() -> None:
    """Best-effort refresh of the freedesktop + KDE menu caches.

    Fire-and-forget: `kbuildsycoca6` in particular can take tens of seconds
    to rebuild KDE's system cache, and this is sometimes called on the GUI
    thread (e.g. right after an in-app update). Blocking on it froze the
    window ("Not Responding") — a real-user report 2026-06-13. We don't
    need the result (the menu entry appears once the cache catches up on its
    own), so we launch each command detached and return immediately.
    """
    cmds = [
        ["update-desktop-database", str(DESKTOP_DIR)],
        ["kbuildsycoca6"],
        ["kbuildsycoca5"],
    ]
    for argv in cmds:
        if shutil.which(argv[0]) is None:
            continue
        try:
            # Popen (not run): start it and move on — never wait. start_new_session
            # detaches it so it isn't tied to our process group.
            subprocess.Popen(  # noqa: S603 — fixed argv from the list above, each found on PATH first, no shell
                argv,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except (OSError, subprocess.SubprocessError):  # best-effort only
            log.debug("menu refresh via %s failed to launch", argv[0], exc_info=True)


def integrate(
    appimage: Path,
    *,
    app_dir: Path | None = None,
    desktop_dir: Path = DESKTOP_DIR,
    icon_dir: Path = ICON_DIR,
    desktop_folder: Path | None = DESKTOP_FOLDER,
    refresh: Callable[[], None] | None = None,
) -> Path:
    """Install a menu entry + icon for `appimage`. Returns the .desktop path.

    Idempotent: re-running just rewrites the entry. Ensures the AppImage is
    executable (so launchers can run it), copies the bundled icon to the user
    icon dir when found, drops a clickable icon in the Desktop folder (when one
    exists), and refreshes the menu caches.
    """
    if not appimage.is_file():
        # Never write a shortcut to a file that is not there: the menu entry and
        # Desktop icon would launch nothing. The callers show "couldn't add".
        raise FileNotFoundError(f"no AppImage at {appimage}; no shortcut written")
    desktop_dir.mkdir(parents=True, exist_ok=True)
    icon_dir.mkdir(parents=True, exist_ok=True)

    # Launchers can only run the AppImage if it's executable.
    try:
        mode = appimage.stat().st_mode
        appimage.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    except OSError:
        log.warning("could not set +x on %s", appimage, exc_info=True)

    # Copy the icon out of the mounted AppImage; fall back to a stock name.
    icon_value = "media-optical"
    bundled = find_bundled_icon(app_dir if app_dir is not None else appdir())
    if bundled is not None:
        icon_dest = icon_dir / f"{DESKTOP_ID}.png"
        try:
            shutil.copyfile(bundled, icon_dest)
            icon_value = str(icon_dest)
        except OSError:
            log.warning("could not copy icon from %s", bundled, exc_info=True)

    contents = _desktop_contents(appimage, icon_value)
    target = _desktop_file(desktop_dir)
    target.write_text(contents, encoding="utf-8")
    log.info("integrated AppImage: wrote %s", target)

    # A separate "Uninstall Platterpus" menu entry (menu only — deliberately
    # NOT on the Desktop) that opens the in-app uninstaller directly via the
    # app's --uninstall mode. Filed under System so it doesn't sit beside the
    # app in the Multimedia menu. The uninstaller removes this entry too.
    uninstall_entry = desktop_dir / f"{APP_NAME}-uninstall.desktop"
    uninstall_entry.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Uninstall Platterpus\n"
        "Comment=Remove Platterpus and everything it installed "
        "(your music is kept)\n"
        f"Exec={_quote_exec_path(appimage)} --uninstall\n"
        f"Icon={icon_value}\n"
        "Terminal=false\n"
        "Categories=System;\n",
        encoding="utf-8",
    )
    log.info("wrote uninstaller menu entry %s", uninstall_entry)

    # Also drop a clickable icon on the Desktop (only if the user has a Desktop
    # folder — don't create one). Mark it executable; GNOME may still need a
    # one-time right-click "Allow Launching", KDE shows it directly.
    if desktop_folder is not None and desktop_folder.is_dir():
        try:
            shortcut = desktop_folder / f"{DESKTOP_ID}.desktop"
            shortcut.write_text(contents, encoding="utf-8")
            shortcut.chmod(0o755)
            _mark_trusted(shortcut)
            log.info("wrote desktop shortcut %s", shortcut)
        except OSError:
            log.warning("could not write desktop shortcut", exc_info=True)

    (refresh or _default_refresh)()
    return target


def _mark_trusted(shortcut: Path) -> None:
    """Best-effort: tell GNOME the .desktop is trusted so it launches on
    double-click without the 'Untrusted application launcher' prompt. No-op
    where `gio` is absent (e.g. KDE, which doesn't need it).

    Fire-and-forget (Popen, not run): `integrate()` runs on the GUI thread
    (first-run offer, post-update re-integration), and a slow/hung `gio`
    would freeze the window — the same blocking-on-the-GUI-thread class as
    the kbuildsycoca freeze fixed 2026-06-13. We don't need the result.
    """
    # Run the gio that `which` found, not the bare name: the check and the
    # launch then name the same file (ruff S607, external review 2026-10-27).
    gio = shutil.which("gio")
    if gio is None:
        return
    try:
        subprocess.Popen(  # noqa: S603 — fixed argv with gio's resolved path, no shell
            [gio, "set", str(shortcut), "metadata::trusted", "true"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except (OSError, subprocess.SubprocessError):
        log.debug("gio trust failed to launch", exc_info=True)
