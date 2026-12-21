#!/usr/bin/env bash
# install-appimage.sh — desktop-integrate the Platterpus AppImage.
#
# An AppImage is a single portable binary: by design it does NOT add itself
# to your application menu or drop a desktop icon (unlike the source install
# via dev-setup.sh). This script does that integration for a downloaded
# AppImage, so it behaves like an installed app: it copies the AppImage into
# ~/Applications and adds a menu entry (and a Desktop icon, if you have a
# Desktop folder) and an "Uninstall Platterpus" menu entry. `--uninstall`
# removes those and the icon file, and leaves the AppImage itself.
#
# It's standalone: it needs only the AppImage (not a repo checkout), and it
# pulls the icon out of the AppImage itself.
#
# Usage:
#   bash install-appimage.sh [path/to/platterpus-x86_64.AppImage]
#   bash install-appimage.sh --uninstall
#   bash install-appimage.sh --help
#
# With no path, it looks for platterpus*.AppImage in the current directory,
# then ~/Downloads, then ~/Applications.

set -euo pipefail

APP_NAME="Platterpus"
DESKTOP_ID="io.github.rmccann_hub.Platterpus"
APPS_DIR="$HOME/Applications"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"
DESKTOP_DIR="$DATA_DIR/applications"
ICON_DIR="$DATA_DIR/icons"
DESKTOP_FILE="$DESKTOP_DIR/$DESKTOP_ID.desktop"
ICON_FILE="$ICON_DIR/$DESKTOP_ID.png"
USER_DESKTOP="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"

# The "Uninstall Platterpus" launcher, and the copy of the comprehensive
# uninstaller it runs. uninstall.sh is staged next to the AppImage so the
# shortcut works even on an AppImage-only machine (no repo checkout).
UNINSTALL_ID="platterpus-uninstall"
UNINSTALL_DESKTOP="$DESKTOP_DIR/$UNINSTALL_ID.desktop"
UNINSTALL_SCRIPT="$APPS_DIR/platterpus-uninstall.sh"
REPO_RAW="https://raw.githubusercontent.com/rmccann-hub/Platterpus/main"

usage() {
    # The header comment only: from line 2 to the first line that is not a
    # comment, the way dev-setup.sh prints its own. A fixed `sed -n '2,20p'`
    # ran past the header's end into `set -euo pipefail` (TASKS R399).
    awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
}

# Refresh the freedesktop + KDE menu caches so the entry appears/disappears
# without a re-login. All best-effort.
refresh_menu() {
    command -v update-desktop-database >/dev/null 2>&1 \
        && update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
    for kbs in kbuildsycoca6 kbuildsycoca5; do
        if command -v "$kbs" >/dev/null 2>&1; then
            "$kbs" >/dev/null 2>&1 || true
            break
        fi
    done
}

do_uninstall() {
    rm -f "$DESKTOP_FILE" "$ICON_FILE" "$USER_DESKTOP/$DESKTOP_ID.desktop" \
          "$UNINSTALL_DESKTOP" "$UNINSTALL_SCRIPT"
    refresh_menu
    echo "Removed Platterpus menu entry, desktop icon, icon file, and the"
    echo "uninstall shortcut. The AppImage binary itself was left untouched."
    echo "(To remove the AppImage, config, and the Distrobox/cyanrip stack too,"
    echo " run uninstall.sh — interactively, with options.)"
}

# Stage the comprehensive uninstaller next to the AppImage and add an
# "Uninstall Platterpus" launcher that runs it in a terminal (so its
# interactive options are usable). Best-effort: a missing uninstaller just
# means no shortcut — the AppImage still installs fine.
install_uninstall_shortcut() {
    local here
    here="$(cd "$(dirname "$0")" && pwd)"
    mkdir -p "$APPS_DIR"
    if [ -f "$here/uninstall.sh" ]; then
        cp -f "$here/uninstall.sh" "$UNINSTALL_SCRIPT"
    elif command -v curl >/dev/null 2>&1 \
            && curl -fsSL "$REPO_RAW/uninstall.sh" -o "$UNINSTALL_SCRIPT"; then
        :
    else
        echo "Note: couldn't stage uninstall.sh; skipping the uninstall shortcut." >&2
        return 0
    fi
    chmod +x "$UNINSTALL_SCRIPT"
    cat > "$UNINSTALL_DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Name=Uninstall Platterpus
GenericName=Platterpus uninstaller
Comment=Remove Platterpus (with options for the Distrobox/cyanrip stack)
Exec=bash "$UNINSTALL_SCRIPT"
Icon=edit-delete
Terminal=true
Categories=AudioVideo;Audio;
Keywords=uninstall;remove;cyanrip;
EOF
    echo "Installed uninstall shortcut: $UNINSTALL_DESKTOP"
}

# Find the AppImage to integrate: explicit arg, else search common spots.
find_appimage() {
    local arg="${1:-}"
    if [ -n "$arg" ]; then
        [ -f "$arg" ] || { echo "Not a file: $arg" >&2; return 1; }
        ( cd "$(dirname "$arg")" && printf '%s/%s\n' "$PWD" "$(basename "$arg")" )
        return 0
    fi
    # A glob, not parsed `ls` output (review 2026-10-27, item 3.6). Same order
    # as before (the glob sorts as `ls` did), but `-f` takes only a regular file:
    # `ls` of a FOLDER named platterpus*.AppImage printed the folder's contents,
    # bare names that are not paths at all. An unmatched glob stays literal and
    # fails `-f`, so no nullglob is needed.
    local dir hit
    for dir in "$PWD" "$HOME/Downloads" "$APPS_DIR"; do
        for hit in "$dir"/platterpus*.AppImage; do
            if [ -f "$hit" ]; then
                echo "$hit"
                return 0
            fi
        done
    done
    return 1
}

# Pull the bundled icon out of the AppImage. Falls back to the stock
# "media-optical" icon name (present in every icon theme) if extraction
# fails, so the launcher always ends up with *an* icon.
extract_icon() {
    local appimage="$1"
    local workdir
    workdir="$(mktemp -d)"
    local got=""
    # .DirIcon is the AppImage-standard icon; the named PNG is our 512px one.
    if ( cd "$workdir" && "$appimage" --appimage-extract io.github.rmccann_hub.Platterpus.png ) \
            >/dev/null 2>&1 && [ -f "$workdir/squashfs-root/io.github.rmccann_hub.Platterpus.png" ]; then
        got="$workdir/squashfs-root/io.github.rmccann_hub.Platterpus.png"
    elif ( cd "$workdir" && "$appimage" --appimage-extract .DirIcon ) \
            >/dev/null 2>&1 && [ -f "$workdir/squashfs-root/.DirIcon" ]; then
        got="$workdir/squashfs-root/.DirIcon"
    fi
    if [ -n "$got" ]; then
        mkdir -p "$ICON_DIR"
        cp -f "$got" "$ICON_FILE"
        echo "$ICON_FILE"
    else
        echo "media-optical"  # stock fallback icon name
    fi
    rm -rf "$workdir"
}

do_install() {
    local src icon_value appimage
    src="$(find_appimage "${1:-}")" || {
        echo "Couldn't find a platterpus*.AppImage." >&2
        echo "Pass its path: bash install-appimage.sh /path/to/platterpus-x86_64.AppImage" >&2
        exit 1
    }

    # Park the AppImage in ~/Applications so the launcher's path is stable.
    mkdir -p "$APPS_DIR"
    appimage="$APPS_DIR/$(basename "$src")"
    if [ "$src" != "$appimage" ]; then
        cp -f "$src" "$appimage"
        echo "Copied AppImage to $appimage"
    fi
    chmod +x "$appimage"

    icon_value="$(extract_icon "$appimage")"

    mkdir -p "$DESKTOP_DIR"
    cat > "$DESKTOP_FILE" <<EOF
[Desktop Entry]
Type=Application
Name=$APP_NAME
GenericName=CD Audio Ripper
Comment=Rip and verify audio CDs
Exec=$appimage
Icon=$icon_value
Terminal=false
Categories=AudioVideo;Audio;DiscBurning;
Keywords=cd;rip;flac;audio;cyanrip;musicbrainz;
EOF
    echo "Installed menu entry: $DESKTOP_FILE"

    # Also drop a clickable icon on the Desktop (executable + GNOME-trusted).
    if [ -d "$USER_DESKTOP" ]; then
        cp -f "$DESKTOP_FILE" "$USER_DESKTOP/$DESKTOP_ID.desktop"
        chmod +x "$USER_DESKTOP/$DESKTOP_ID.desktop"
        command -v gio >/dev/null 2>&1 \
            && gio set "$USER_DESKTOP/$DESKTOP_ID.desktop" metadata::trusted true \
               >/dev/null 2>&1 || true
        echo "Installed desktop icon: $USER_DESKTOP/$DESKTOP_ID.desktop"
    fi

    install_uninstall_shortcut

    refresh_menu
    echo
    echo "Done. \"$APP_NAME\" should now appear in your application menu."
    echo "(If not immediately, log out and back in.)"
}

case "${1:-}" in
    -h|--help) usage; exit 0 ;;
    --uninstall) do_uninstall ;;
    *) do_install "${1:-}" ;;
esac
