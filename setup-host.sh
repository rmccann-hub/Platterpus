#!/usr/bin/env bash
# setup-host.sh — one-command host bootstrap for Platterpus.
#
# Automates README Steps 1-4 (the host stack that lives outside the GUI)
# and then the GUI install, so a new user goes from nothing to a launchable
# app in one command:
#
#   1. Ensure Distrobox + a container backend (podman/docker) are installed.
#   2. Create the `ripping` Distrobox container (Fedora-based).
#   3. Install cyanrip (from the barsnick COPR) + flac inside it.
#   4. Export the cyanrip/metaflac/flac binaries to ~/.local/bin on the host.
#   5. Clone the repo (if not already inside it) and run dev-setup.sh
#      (venv + editable install + desktop launcher).
#
# It does NOT calibrate the drive (Step 5) — that's the in-GUI drive setup
# wizard (Settings -> Set up drive...) — and it does NOT install Picard (Step 6).
# Picard is optional, so the GUI never offers it by itself; instead,
# Tools -> Check dependencies offers a one-click install (until 2026-12-21
# this said the GUI offers it on first run, which it does not; TASKS R399).
#
# Safe to re-run: every step checks current state first (idempotent).
#
# Usage:
#   bash setup-host.sh                 # interactive-ish; sane defaults
#   bash setup-host.sh --yes           # assume yes to confirmations
#   bash setup-host.sh --dry-run       # print every command, change nothing
#   bash setup-host.sh --no-gui        # host stack only; skip clone + dev-setup
#   bash setup-host.sh --container NAME --image IMAGE
#   bash setup-host.sh --help
#
# One-liner (the repo is public):
#   curl -fsSL https://raw.githubusercontent.com/rmccann-hub/Platterpus/main/setup-host.sh | bash

set -euo pipefail

# --- Defaults --------------------------------------------------------------
CONTAINER="ripping"
IMAGE="registry.fedoraproject.org/fedora-toolbox:latest"
DRY_RUN=0
ASSUME_YES=0
DO_GUI=1
REPO_URL="https://github.com/rmccann-hub/Platterpus.git"
# Where to clone if we're not already inside a checkout.
CLONE_DIR="${PLATTERPUS_CLONE_DIR:-$HOME/Platterpus}"

usage() {
    cat <<'HELP'
setup-host.sh — one-command host bootstrap for Platterpus.

Automates README Steps 1-4 (Distrobox, the `ripping` container, cyanrip +
flac install, binary export) and then clones + installs the GUI.

Steps performed:
  1. Ensure Distrobox + a container backend (podman/docker) are installed.
  2. Create the `ripping` container (Fedora-based).
  3. Install cyanrip (from the barsnick COPR) + flac inside it.
  4. Export cyanrip/metaflac/flac to ~/.local/bin on the host.
  5. Clone the repo (if needed) and run dev-setup.sh.

Not done here: drive calibration (in the GUI, Settings → Set up drive…)
and MusicBrainz Picard, which is optional: the GUI never offers it by
itself, but Tools → Check dependencies offers a one-click install.

Idempotent: re-running skips work that's already done.

Usage:
  bash setup-host.sh                 sane defaults
  bash setup-host.sh --yes           assume "yes" to confirmations
  bash setup-host.sh --dry-run       print every command, change nothing
  bash setup-host.sh --no-gui        host stack only; skip clone + dev-setup
  bash setup-host.sh --container NAME --image IMAGE
  bash setup-host.sh --help
HELP
}

# --- Arg parsing -----------------------------------------------------------
while [ $# -gt 0 ]; do
    case "$1" in
        --yes|-y) ASSUME_YES=1 ;;
        --dry-run) DRY_RUN=1 ;;
        --no-gui) DO_GUI=0 ;;
        --container) shift; CONTAINER="${1:?--container needs a value}" ;;
        --image) shift; IMAGE="${1:?--image needs a value}" ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

# --- Helpers ---------------------------------------------------------------
# run(): echo a command; execute it unless --dry-run.
#
# CRITICAL: every command runs with stdin redirected from /dev/null. When
# this script is invoked as `curl … | bash`, the script itself IS bash's
# stdin — and any command that reads stdin (notably `distrobox enter`)
# would otherwise swallow the rest of the script, so execution silently
# stops partway. None of our commands need real stdin, so </dev/null is
# both safe and the fix. (User-facing prompts use /dev/tty via confirm().)
run() {
    if [ "$DRY_RUN" -eq 1 ]; then
        echo "DRY-RUN: $*"
    else
        echo "+ $*"
        "$@" </dev/null
    fi
}

# confirm(): yes/no prompt. Auto-yes with --yes; auto-yes in dry-run (we're
# not changing anything anyway). Reads from /dev/tty, not stdin, so it works
# under `curl … | bash` (where stdin is the script) and never consumes it.
confirm() {
    local prompt="$1"
    if [ "$ASSUME_YES" -eq 1 ] || [ "$DRY_RUN" -eq 1 ]; then
        return 0
    fi
    if [ ! -r /dev/tty ]; then
        echo "No terminal to confirm on; re-run with --yes if you meant to." >&2
        return 1
    fi
    read -r -p "$prompt [y/N] " reply </dev/tty
    case "$reply" in
        [yY]|[yY][eE][sS]) return 0 ;;
        *) return 1 ;;
    esac
}

have() { command -v "$1" >/dev/null 2>&1; }

step() { echo; echo "=== $* ==="; }

die() { echo "ERROR: $*" >&2; exit 1; }

# note_installed(): record a system package THIS script installed, so the
# uninstaller may offer to remove it and nothing else (TASKS R190). The same
# file and format as src/platterpus/deps/system_packages_marker.py: one name
# per line in the app's settings folder. Skipped on a dry run; never fatal.
note_installed() {
    [ "$DRY_RUN" -eq 1 ] && return 0
    local note_dir="${XDG_CONFIG_HOME:-$HOME/.config}/platterpus"
    local note="$note_dir/installed-system-packages.txt"
    mkdir -p "$note_dir" 2>/dev/null || return 0
    grep -qx "$1" "$note" 2>/dev/null || echo "$1" >>"$note" 2>/dev/null || true
}

# distrobox runs a command inside the container and returns.
in_container() { run distrobox enter "$CONTAINER" -- "$@"; }

# --- Step 1: Distrobox -----------------------------------------------------
ensure_distrobox() {
    step "Step 1/5 — Distrobox"
    if have distrobox; then
        echo "Distrobox already installed: $(distrobox --version 2>/dev/null || echo present)"
        return
    fi
    echo "Distrobox not found. It's preinstalled on Bazzite/Silverblue; on"
    echo "other distros it needs installing."
    if ! confirm "Install Distrobox now?"; then
        die "Distrobox is required. Install it and re-run (see README Step 1)."
    fi
    # Pick the host package manager from /etc/os-release (OS_RELEASE_FILE
    # lets tests point this at a fixture).
    local id_like=""
    local os_release="${OS_RELEASE_FILE:-/etc/os-release}"
    # os-release is a file of shell assignments, made to be sourced; its path
    # is chosen at run time, so ShellCheck can't follow it.
    # shellcheck source=/dev/null
    [ -r "$os_release" ] && id_like="$(. "$os_release"; echo "${ID:-} ${ID_LIKE:-}")"
    case "$id_like" in
        *fedora*|*rhel*|*centos*) run sudo dnf install -y distrobox ;;
        *debian*|*ubuntu*)        run sudo apt-get install -y distrobox ;;
        *arch*)                   run sudo pacman -S --noconfirm distrobox ;;
        *suse*)                   run sudo zypper --non-interactive install distrobox ;;
        *)
            # No automatic install here. This used to pipe distrobox's
            # main-branch installer, unverified, into `sudo sh` (external
            # review 2026-10-27, item 1.2). Distrobox is preinstalled on
            # Bazzite/Silverblue and packaged by every family above, so the
            # remaining case is rare: tell the user how, and stop, rather
            # than run a downloaded script as root.
            die "Unknown distro, so this script will not install Distrobox itself. Install it with your distribution's package manager, or follow https://distrobox.it/#installation, then re-run."
            ;;
    esac
    if [ "$DRY_RUN" -eq 0 ] && ! have distrobox; then
        die "Distrobox install did not succeed. See README Step 1."
    fi
    note_installed distrobox
}

# --- Step 1.5: container backend (podman/docker) ---------------------------
# Distrobox is only a front-end; it needs podman or docker to actually create
# containers. On Bazzite/Silverblue podman is preinstalled, but on Ubuntu/Debian
# `apt install distrobox` does NOT reliably pull a backend (podman is only a
# Recommends, which `--no-install-recommends` setups skip), and the upstream
# installer ships no backend at all. Without one, `distrobox create` fails with
# "Cannot find a container manager." Ensure podman is present; it's the
# Distrobox default and is in every target distro's repos.
ensure_container_backend() {
    step "Step 1.5/5 — container backend (podman/docker)"
    if have podman; then
        echo "Found podman: $(podman --version 2>/dev/null || echo present)"
        return
    fi
    if have docker; then
        echo "Found docker — Distrobox can use it."
        return
    fi
    echo "No container backend (podman/docker) found. Distrobox needs one."
    if ! confirm "Install podman now?"; then
        die "A container backend is required. Install podman or docker and re-run."
    fi
    local id_like=""
    local os_release="${OS_RELEASE_FILE:-/etc/os-release}"
    # os-release is a file of shell assignments, made to be sourced; its path
    # is chosen at run time, so ShellCheck can't follow it.
    # shellcheck source=/dev/null
    [ -r "$os_release" ] && id_like="$(. "$os_release"; echo "${ID:-} ${ID_LIKE:-}")"
    case "$id_like" in
        *fedora*|*rhel*|*centos*) run sudo dnf install -y podman ;;
        *debian*|*ubuntu*)        run sudo apt-get install -y podman ;;
        *arch*)                   run sudo pacman -S --noconfirm podman ;;
        *suse*)                   run sudo zypper --non-interactive install podman ;;
        *)                        die "Unknown distro; install podman or docker manually and re-run." ;;
    esac
    if [ "$DRY_RUN" -eq 0 ] && ! have podman; then
        die "podman install did not succeed. Install podman or docker and re-run."
    fi
    note_installed podman
}

# --- Step 2: container -----------------------------------------------------
container_exists() {
    have distrobox || return 1
    # Captured first, searched second. Piped straight into `grep -q`, a failed
    # `distrobox list` read as "no container", and under `set -o pipefail` so
    # could a long listing (`grep -q` exits at its first match, and the producer
    # dies of SIGPIPE mid-write). "Could not tell" must not become "absent".
    local listing
    if ! listing=$(distrobox list 2>&1); then
        die "Could not list Distrobox containers (\`distrobox list\` failed): ${listing%%$'\n'*}"
    fi
    grep -qw "$CONTAINER" <<<"$listing"
}

ensure_container() {
    step "Step 2/5 — '$CONTAINER' container"
    if container_exists; then
        echo "Container '$CONTAINER' already exists — leaving it as is."
        return
    fi
    echo "Creating container '$CONTAINER' from $IMAGE"
    # --yes auto-confirms the image pull (the ':latest' pull prompt bit a
    # real user during testing).
    run distrobox create --yes --name "$CONTAINER" --image "$IMAGE"
}

# --- Step 3: cyanrip + flac ------------------------------------------------
install_tools() {
    step "Step 3/5 — flac + cyanrip (in container)"
    # flac provides flac (decoder, for FLAC verify + the CTDB audio check) and
    # metaflac (the tag editor used after a rip).
    in_container sudo dnf install -y flac

    # cyanrip is the sole ripping backend (KDD-18). Fedora doesn't package it;
    # the prebuilt source is the COPR barsnick/non-fed (GPG-checked). Same
    # stanza the GUI's host-setup wizard writes (deps/host_setup.py) — keep the
    # two in sync. The stanza is passed as a positional "$1" so $releasever is
    # never shell-expanded; the repo is enabled only INSIDE the container.
    # Single quotes on purpose: "$1" and $releasever must reach the container's
    # shell unexpanded (ShellCheck SC2016 reads that as a mistake).
    # shellcheck disable=SC2016
    in_container sudo sh -c 'printf %s "$1" > /etc/yum.repos.d/copr-barsnick-non-fed.repo' write-copr-repo \
'[copr:copr.fedorainfracloud.org:barsnick:non-fed]
name=Copr repo for non-fed owned by barsnick (provides cyanrip)
baseurl=https://download.copr.fedorainfracloud.org/results/barsnick/non-fed/fedora-$releasever-$basearch/
type=rpm-md
gpgcheck=1
gpgkey=https://download.copr.fedorainfracloud.org/results/barsnick/non-fed/pubkey.gpg
repo_gpgcheck=0
skip_if_unavailable=True
enabled=1
'
    in_container sudo dnf install -y cyanrip
}

# --- Step 4: export to host ------------------------------------------------
export_binaries() {
    step "Step 4/5 — export cyanrip + metaflac + flac to ~/.local/bin"
    in_container distrobox-export --bin /usr/bin/cyanrip
    in_container distrobox-export --bin /usr/bin/metaflac
    in_container distrobox-export --bin /usr/bin/flac
    if [ "$DRY_RUN" -eq 0 ]; then
        if [ -x "$HOME/.local/bin/cyanrip" ]; then
            echo "Exported: $HOME/.local/bin/cyanrip"
        else
            die "Export did not create ~/.local/bin/cyanrip — see README Step 4."
        fi
        case ":$PATH:" in
            *":$HOME/.local/bin:"*) ;;
            *) echo "NOTE: ~/.local/bin is not on your PATH; add it for terminal use." ;;
        esac
    fi
}

# --- Step 5: clone + GUI ---------------------------------------------------
# Locate this script's directory; if it sits in a checkout (dev-setup.sh +
# pyproject.toml next to it), use that. Otherwise we were piped from curl and
# need to clone.
script_repo_dir() {
    local src="${BASH_SOURCE[0]:-}"
    [ -n "$src" ] || return 1
    local dir
    dir="$(cd "$(dirname "$src")" 2>/dev/null && pwd)" || return 1
    if [ -f "$dir/dev-setup.sh" ] && [ -f "$dir/pyproject.toml" ]; then
        echo "$dir"
        return 0
    fi
    return 1
}

install_gui() {
    step "Step 5/5 — clone + install the GUI"
    local repo_dir
    if repo_dir="$(script_repo_dir)"; then
        echo "Running from a checkout: $repo_dir"
    else
        if [ -d "$CLONE_DIR/.git" ]; then
            echo "Reusing existing clone at $CLONE_DIR"
        else
            run git clone "$REPO_URL" "$CLONE_DIR"
        fi
        repo_dir="$CLONE_DIR"
    fi
    run bash "$repo_dir/dev-setup.sh"
    echo
    echo "GUI installed. Launch it from your app menu (\"Platterpus\") or:"
    echo "    source \"$repo_dir/.venv/bin/activate\" && platterpus"
}

# --- Main ------------------------------------------------------------------
echo "Platterpus host setup"
[ "$DRY_RUN" -eq 1 ] && echo "(DRY RUN — no changes will be made)"

have git || die "git is required (to clone the repo). Install git and re-run."

ensure_distrobox
ensure_container_backend
ensure_container
install_tools
export_binaries
if [ "$DO_GUI" -eq 1 ]; then
    install_gui
else
    step "Step 5/5 — skipped (--no-gui)"
fi

echo
echo "Done. Next: open Platterpus, then Settings -> Set up drive... to calibrate"
echo "your drive (insert a popular CD), and rip."
