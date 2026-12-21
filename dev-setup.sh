#!/usr/bin/env bash
# Post-clone setup for Platterpus development.
#
# Run this once after cloning the repo. It turns on the repository's git
# hooks, creates a Python virtual environment in .venv/, upgrades pip,
# installs the package in editable mode so changes to src/platterpus/ are
# picked up live, links ~/.local/bin/platterpus to it, and adds a
# Platterpus entry to your application menu (and Desktop, if you have one).
#
# Usage:
#   bash dev-setup.sh             # set up venv + install runtime deps
#   bash dev-setup.sh --dev       # also install the dev tools (pytest,
#                                 # ruff, mypy: the dev extra)
#   bash dev-setup.sh --help      # this text
#
# Re-running is safe — uses an existing .venv if present.

set -euo pipefail

cd "$(dirname "$0")"

# --- Parse args ---
INSTALL_DEV=0
for arg in "$@"; do
    case "$arg" in
        --dev)  INSTALL_DEV=1 ;;
        -h|--help)
            # The header comment only: from line 2 to the first line that is
            # not a comment (the old `head -15` of every comment in the file
            # printed the shebang and the section markers below).
            awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "$0"
            exit 0
            ;;
        *)
            echo "Unknown argument: $arg" >&2
            echo "Use --help for usage." >&2
            exit 1
            ;;
    esac
done

# --- Activate the committed git hooks ---
# Point git at the version-controlled .githooks/ dir so the pre-commit guard
# (enforces CLAUDE.md Critical Rule #8 — never commit audio/copyrighted media)
# runs on every commit. Best-effort: only if this is a git checkout.
if [ -d .githooks ] && git rev-parse --git-dir >/dev/null 2>&1; then
    git config core.hooksPath .githooks
    echo "Enabled git hooks (.githooks/): the pre-commit audio guard is active."
fi

# --- Create venv if missing ---
if [ ! -d .venv ]; then
    echo "Creating virtual environment in .venv/..."
    python3 -m venv .venv
else
    echo "Reusing existing .venv/"
fi

# --- Source and upgrade pip ---
# shellcheck disable=SC1091
source .venv/bin/activate
echo "Upgrading pip in the venv..."
pip install --upgrade pip --quiet

# --- Install the package ---
if [ "$INSTALL_DEV" -eq 1 ]; then
    echo "Installing platterpus in editable mode (with the dev extra: pytest, ruff, mypy)..."
    pip install -e ".[dev]"
else
    echo "Installing platterpus in editable mode..."
    pip install -e .
fi

REPO_ROOT="$(cd "$(dirname "$0")" && pwd)"

# --- CLI on PATH ---
# Symlink the venv's console script into ~/.local/bin so plain
# `platterpus` works from any terminal without activating the venv. The
# launcher's shebang points at the venv's python, so the symlink runs in
# the right environment regardless of cwd or activation. uninstall.sh
# removes it.
LOCAL_BIN="$HOME/.local/bin"
mkdir -p "$LOCAL_BIN"
ln -sf "$REPO_ROOT/.venv/bin/platterpus" "$LOCAL_BIN/platterpus"
echo "Linked $LOCAL_BIN/platterpus -> the venv launcher"
case ":$PATH:" in
    *":$LOCAL_BIN:"*) ;;
    *) echo "NOTE: $LOCAL_BIN is not on your PATH — add it, or use the app icon." ;;
esac

# --- Desktop entry ---
# Install a launcher into the user's app menu so the GUI is reachable
# without a terminal. Points Exec at the venv's platterpus (absolute
# path, so it works from the menu regardless of cwd). Uses the stock
# `media-optical` icon name — present in essentially every icon theme —
# so we don't need to ship a bitmap. uninstall.sh removes this file.
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$DESKTOP_DIR/io.github.rmccann_hub.Platterpus.desktop"
mkdir -p "$DESKTOP_DIR"
cat > "$DESKTOP_FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Platterpus
GenericName=CD Audio Ripper
Comment=A secure, EAC-style CD ripper for Linux (FLAC, WAV, WavPack, MP3)
Exec=$REPO_ROOT/.venv/bin/platterpus
Icon=media-optical
Terminal=false
Categories=AudioVideo;Audio;DiscBurning;
Keywords=cd;rip;flac;audio;cyanrip;musicbrainz;
DESKTOP
# Refresh the desktop caches so the entry shows up without a re-login.
# update-desktop-database handles the freedesktop MIME cache, but KDE
# Plasma's application launcher reads its own ksycoca cache — so on KDE
# (the project's primary target) we must also run kbuildsycoca, or the
# entry won't appear until the next login. All best-effort + quiet.
command -v update-desktop-database >/dev/null 2>&1 \
    && update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1 || true
for _kbs in kbuildsycoca6 kbuildsycoca5; do
    if command -v "$_kbs" >/dev/null 2>&1; then
        "$_kbs" >/dev/null 2>&1 || true
        break
    fi
done
echo "Installed desktop entry: $DESKTOP_FILE"

# Also drop a copy on the user's Desktop so there's a clickable icon there,
# not just in the app menu. KDE/GNOME require the Desktop launcher to be
# executable; KDE may still ask once to "trust" it on first click.
DESKTOP_USER_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$DESKTOP_USER_DIR" ]; then
    cp -f "$DESKTOP_FILE" "$DESKTOP_USER_DIR/io.github.rmccann_hub.Platterpus.desktop"
    chmod +x "$DESKTOP_USER_DIR/io.github.rmccann_hub.Platterpus.desktop"
    # GNOME's "trusted" flag (no-op elsewhere; ignore if gio is absent).
    command -v gio >/dev/null 2>&1 \
        && gio set "$DESKTOP_USER_DIR/io.github.rmccann_hub.Platterpus.desktop" \
               metadata::trusted true >/dev/null 2>&1 || true
    echo "Installed desktop icon: $DESKTOP_USER_DIR/io.github.rmccann_hub.Platterpus.desktop"
fi
echo "(If it doesn't appear in the menu immediately, log out and back in.)"

# --- Done ---
cat <<EOF

----------------------------------------
Setup complete.

A "Platterpus" entry has been added to your application menu.

To launch the GUI:
    source .venv/bin/activate
    platterpus

Or in one shot, no activation needed:
    .venv/bin/platterpus

EOF

if [ "$INSTALL_DEV" -eq 1 ]; then
    cat <<EOF
To run tests:
    source .venv/bin/activate
    pytest

EOF
fi

cat <<EOF
The venv is in .venv/ — to leave it after activation, run \`deactivate\`.
----------------------------------------
EOF
