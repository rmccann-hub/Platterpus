#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
#
# Unattended half of a rig session. Everything here runs without a person
# watching, captures its own output, and writes one artifact per step.
#
# THE POINT (cyanrip fork, lap 24 §E2): *"the rig session is the scarce resource;
# anything that runs unattended and writes an artifact is worth more than a
# checklist line."* So the checklist is now only the steps that genuinely need a
# human — insert a disc, click Cancel, watch a window — and this script does the
# rest.
#
# NEVER SILENT: every step announces itself, records its exit code, and writes a
# file even when it finds nothing. A step that produced no artifact is
# distinguishable from one that passed, which the returned session sheet with
# three ticks is the reason for.
#
# Usage:
#   bash scripts/rig_session.sh <output-dir> [path-to-appimage]
#
# Safe to re-run: it only reads, probes and writes into <output-dir>.

# ERREXIT IS ON, and every probe explicitly opts out of it — which is the honest
# way to satisfy both requirements at once.
#
# `tests/test_security_no_shell.py::test_shell_scripts_enable_errexit` requires
# `set -e` in every shipped script, and it is right to: a script that silently
# continues past a failed step is the shell-side version of the swallowed error
# this project keeps finding. But this script's whole purpose is that **a failing
# probe is data** — `-x` wedging IS the measurement — so it must not abort.
#
# The first draft resolved that by dropping `-e` and explaining why in a comment.
# That is exactly the shape CLAUDE.md refuses: weakening a check because your case
# feels special. So errexit stays on, and `run()` neutralises it per-call with an
# `if ! …` guard, which keeps the exemption visible at each site instead of
# implicit for the whole file.
set -euo pipefail

OUT="${1:?usage: rig_session.sh <output-dir> [appimage]}"
APP="${2:-$HOME/Applications/platterpus-x86_64.AppImage}"
RIPPER="$HOME/.local/bin/cyanrip"

mkdir -p "$OUT"
SUMMARY="$OUT/00-summary.txt"
: >"$SUMMARY"

say() { printf '\n=== %s\n' "$*" | tee -a "$SUMMARY"; }
note() { printf '    %s\n' "$*" | tee -a "$SUMMARY"; }

# Run a command, tee it to its own artifact, and record the exit code in the
# summary. The exit code is recorded even on success — a "silent success" is
# still a fact, and this project has been bitten by not logging one.
run() {
  local label="$1" file="$2"; shift 2
  say "$label"
  note "argv: $*"
  # `|| rc=$?` — a command followed by `||` does not trigger errexit, so the
  # failure becomes a value instead of a fatal.
  #
  # **NOT `if ! "$@"; then rc=$?; fi`**, which was the first version and was
  # wrong in the worst possible direction: `!` inverts the status, so `$?` inside
  # the branch is **0** and every failure was recorded as `exit: 0`. A script
  # whose whole purpose is that a failing step is visible, silently reporting
  # success for all of them. Caught by the smoke test's floor — "with every binary
  # absent, at least one non-zero exit must be recorded" — which is the only
  # assertion that could have caught it, since the artifacts were all present and
  # the script exited 0 either way.
  #
  # ELAPSED TIME IS RECORDED, and it is not decoration. The C1 investigation
  # turns entirely on *how long* step 5b took — 15 seconds is "the hang did not
  # reproduce", 31 minutes is "it did" — and for three sessions this harness
  # logged the exit code and not the duration, so the one number the question
  # needed had to be eyeballed out of terminal scrollback by a person. That is
  # work handed back (`CLAUDE.md`: every "now go and read this" in a procedure is
  # a thing the software was supposed to do).
  local rc=0 t0 t1
  t0=$(date -u +%s)
  "$@" >"$OUT/$file" 2>&1 || rc=$?
  t1=$(date -u +%s)
  local secs=$((t1 - t0))
  LAST_SECS=$secs
  LAST_RC=$rc
  note "exit: $rc   elapsed: ${secs}s   artifact: $file ($(wc -c <"$OUT/$file") bytes)"
  return 0   # never propagate: the caller reads the artifact, not our status
}

#: Facts the diagnosis block reports, filled in as the run goes. Empty means the
#: step never ran, which is a different answer from a step that ran and found
#: nothing — the tri-state this project applies everywhere else.
LAST_SECS=""
LAST_RC=""
C1_BARE_SECS=""; C1_BARE_RC=""
C1_DIAG_SECS=""; C1_DIAG_RC=""

say "rig session $(date -u +%Y-%m-%dT%H:%M:%SZ)"
note "app:    $APP"
note "ripper: $RIPPER"
note "out:    $OUT"

# ---------------------------------------------------------------- identity ---
# P1/P3 from the sheet, automated. These are the two facts every later claim
# depends on, and both have been left blank on a returned sheet before.
run "P1  app version"      "01-app-version.txt"    "$APP" --version
run "P3  ripper banner"    "02-ripper-version.txt" "$RIPPER" --version

if grep -qE -- '-dirty|-grelease|-gunknown' "$OUT/02-ripper-version.txt" 2>/dev/null; then
  note "!! BANNER IS NOT A VALID TEST BUILD — -dirty/-grelease/-gunknown. STOP AND REPORT."
fi

# ------------------------------------------------------------------ doctor ---
run "P4  doctor"           "03-doctor.txt"         "$APP" --doctor

# ------------------------------------------- the fork's two unsent flags ------
# Our argv surface is 16 flags and contains neither -x nor -j, so these are
# direct invocations of their binary. Scratch dir; nothing touches the library.
mkdir -p "$OUT/scratch"

# 5a. -x / --cache-probe. NO LONGER RUN — and this is the second site of one fix.
#
#     It was executed on a real drive for the first time on 2026-08-19 (BDR-209D,
#     `platterpus-fork-gddf7ac3`), which is what this step existed for, and it
#     answered: `Cache probe: 32 sectors, 73.5 KiB, uncached read 362.6 ms`.
#
#     **And then it went on to rip the entire disc** — ETA 1h 3m. Which means this
#     step, in the command a person is told to run *after every rig pass*, spent
#     five minutes ripping the disc into `$OUT/scratch`, held the drive, and left
#     an unreapable child behind (`exit: 124`, then nothing to reap). A "probe"
#     that costs five minutes of drive time and leaves the device busy is not a
#     diagnostic; it is the thing that breaks the diagnosis after it.
#
#     The rig script `rig_scripts/rigcancelandoverread.txt` (beside this file in
#     the package since 2026-08-28) dropped its own `-x` step the same day. This
#     is the SAME defect at a second call site, and finding it required looking
#     for the call rather than fixing the place the
#     lesson was learned (`docs/testing.md` §5.o). Grep before believing a fix is
#     complete.
#
#     It comes back when the fork ships a build whose `-x` exits after measuring;
#     that is an ask on them (`docs/cyanrip-handshake.md`). The measurement above
#     is recorded so the number is not lost with the step, and the single home for
#     the flag's behaviour is `docs/dependency-contracts.md`.
say "5a  their cache probe (-x) — NOT RUN, deliberately"
note "2026-08-19: at least 32 sectors (73.5 KiB, uncached read 362.6 ms) — the"
note "  64-sector READ FAILED, so 32 was the device queue limit, not the cache."
note "2026-08-25: at least 2048 sectors (uncached read 362.8 ms) — OUR ceiling was"
note "  reached, so 2048 is our bound and not the drive's. Timing stable to 0.2 ms"
note "  across both; the search bound moved 64x after a kernel change. NEITHER"
note "  number bounds this drive's cache (fork lap 15 D2)."
note "it then rips the whole disc (ETA 1h 3m) and leaves the drive held, so this"
note "harness no longer runs it. Returns when the fork's -x exits after measuring."
note "This is a recorded omission, not a skipped check: see docs/dependency-contracts.md."

# 5b. -j / --diagnostics. Never written by a rip from a physical drive.
#
# `timeout -k 60 1800`, and BOTH numbers were wrong before (2026-08-23 rig run:
# this step produced a 0-byte artifact, no exit line, and no MANIFEST, because the
# session never got past it).
#
#   * `-k` is not optional here. Plain `timeout` sends SIGTERM and then waits —
#     forever — for a process that may never take it. This step rips a track from
#     a physical drive, so the child can be inside a drive ioctl in
#     uninterruptible sleep, which is precisely the case `CLAUDE.md` names: "bound
#     the post-SIGKILL wait too". Without `-k` the timeout that exists to stop a
#     hang IS the hang.
#   * 600 s could not cover the work even when it did not wedge. `-l 1` rips
#     track 1 in full, and the measured rate on this rig is 0.5x — track 1 of the
#     reference disc (3:13) took 405.74 s elapsed. That is a 3-minute track: a
#     10-minute track 1 is ~20 minutes of wall clock before drive spin-up, TOC
#     read and the AccurateRip lookup. The old bound sat inside the healthy range
#     for any disc whose first track runs past ~4 minutes, so it would have killed
#     a working step and reported it as a finding. (`docs/testing.md` §5.ao — the
#     population I measured was one disc's short opener.) 1800 s covers any real
#     single track with margin; the `-k 60` is what makes the ceiling reachable.
# 5a2. THE BARE OFFSET REFUSAL — the control for 5b, and the whole reason C1 can
# be narrowed rather than just observed.
#
# 5b hits the no-`-s` offset refusal *with* `-j -D -o -u`. This runs the SAME
# refusal with none of them. Two measurements, one variable group:
#
#   both fast          → the hang did not reproduce this session
#   bare fast, -j slow → the hang is NOT the offset refusal; it is in -j/-D/-o/-u
#   both slow          → the refusal path itself, whatever the extra flags do
#
# The middle row is the valuable one and it is already half-observed: the
# acceptance script's section P2 runs exactly this argv and exited 1 in about two
# seconds on 2026-08-25, in the same session where 5b needed a SIGKILL after
# thirty minutes. Measuring both *here*, back to back on one drive state, turns
# that from two runs compared by hand into one controlled pair.
#
# Bounded at 120 s, not 1800: if the bare refusal is slow, that is itself the
# finding and there is no reason to spend half an hour confirming it.
run "5a2 the bare offset refusal (control for 5b)" "04-bare-refusal.txt" \
    timeout -k 10 120 "$RIPPER" -N -l 1
C1_BARE_SECS=$LAST_SECS
C1_BARE_RC=$LAST_RC

run "5b  their diagnostics record (-j)" "05-minus-j.txt" \
    timeout -k 60 1800 "$RIPPER" -j "$OUT/scratch/diag.json" -D "$OUT/scratch" \
                -o flac -N -l 1 -u "platterpus/rig-session"
C1_DIAG_SECS=$LAST_SECS
C1_DIAG_RC=$LAST_RC
# 124 = SIGTERM'd at the deadline, 137 = SIGKILL'd 60 s later because SIGTERM did
# not land. Say which: they are different findings about the drive, and "exit: 137"
# alone reads as a crash.
# 124 = SIGTERM'd at the deadline, 137 = SIGKILL'd 60 s later. Say which — but
# NOT what we used to say about 137.
#
# **The old line here read: "SIGTERM did not land, which means the reader was
# wedged, not merely slow." That inference is false and this harness printed it
# to the operator as a finding.** The fork disclosed the mechanism in round 14
# lap 11 §D1, `[MEASURED]` from their source: cyanrip has caught SIGTERM since
# `+platterpus.7` — the handler sets a flag and returns — and once the rip loop
# is behind it, nothing reads that flag again. **A single SIGTERM has not been
# able to terminate cyanrip since that release**, so exit 137 is the EXPECTED
# outcome for any cyanrip past its rip loop and carries no information about
# whether the drive was wedged.
#
# It is also a cost of a fix we asked them for: before `+platterpus.7` a kill
# took the default disposition and the program died where it stood, losing the
# log footer and the `-j` record. We asked them to stop doing that. This is the
# other side of it.
case "$(tail -n 2 "$SUMMARY" | grep -o 'exit: [0-9]*' | tail -n 1)" in
  "exit: 124") note "!! timed out at 1800s and exited on SIGTERM" ;;
  "exit: 137") note "!! timed out at 1800s and needed SIGKILL. This does NOT mean"
               note "   the reader was wedged: cyanrip's SIGTERM handler only sets"
               note "   a flag, and nothing reads it once the rip loop is past, so"
               note "   SIGKILL is the expected terminator. The finding is the"
               note "   1800s, not the signal." ;;
esac
if [ -s "$OUT/scratch/diag.json" ]; then
  note "diag.json written: $(wc -c <"$OUT/scratch/diag.json") bytes"
else
  note "!! diag.json NOT written — say so; absence is the finding"
fi

# THE CAPTURE AND THE -j RECORD ARE DIFFERENT CHANNELS, so disagreement between
# them is a fact about the channel and must never read as a fact about cyanrip.
#
# 2026-08-25: this step's artifact was 0 bytes while `diag.json` held 3469 bytes
# and four messages. The fork read the empty capture and reasoned about what
# cyanrip had printed; their §C then established from the tarball's own mtimes
# that the file was stamped the second the step BEGAN and never written again —
# so it did not receive what cyanrip sent, rather than cyanrip having sent
# nothing. Same defect class as the `break` that ate the ripper's dying line.
#
# **What neither side had said out loud: `$RIPPER` is the host-exported Distrobox
# wrapper, not cyanrip.** The real ripper runs inside the `ripping` container, so
# between its fd 1 and this redirect there is a container runtime forwarding
# stdio — while `-j` is written straight to a bind-mounted host path and never
# touches that forwarding. Two channels, one of which has a container in it. Why
# the forwarding lost the bytes is NOT DETERMINED and is not guessed at here.
#
# So the contradiction is surfaced as its own finding, because an empty capture
# beside a populated record is the one shape that must never be read as silence.
if [ ! -s "$OUT/05-minus-j.txt" ] && [ -s "$OUT/scratch/diag.json" ]; then
  note "!! CAPTURE/RECORD DISAGREEMENT: 05-minus-j.txt is EMPTY but diag.json"
  note "   has content. cyanrip spoke and this file did not receive it. Read the"
  note "   empty capture as a fact about the CAPTURE PATH (a Distrobox wrapper"
  note "   and a container runtime sit between cyanrip's fd 1 and this file),"
  note "   NEVER as evidence that cyanrip was silent."
fi

# ------------------------------------------------------------ A25 screening ---
# The discriminating string is the SOURCE line, not the LSN line. Corrected
# 2026-08-04: cyanrip reads pre-gaps from the sub-channel now, so "Pregap LSN"
# != none hits on almost any disc and answers nothing.
say "1   A25 pre-gap screening (reads the app log; no rip)"
# The one folder of files Platterpus makes (TASKS R442), in the desktop's own
# Downloads folder; the app reads the same setting. "$HOME" is xdg-user-dir's way
# of saying "not set". Then the hidden folder a release before it kept its log in.
DOWNLOADS="$(xdg-user-dir DOWNLOAD 2>/dev/null || true)"
if [ -z "$DOWNLOADS" ] || [ "${DOWNLOADS%/}" = "$HOME" ]; then DOWNLOADS="$HOME/Downloads"; fi
APPLOG="$DOWNLOADS/output-platterpus/logs/log.txt"
[ -f "$APPLOG" ] || APPLOG="$HOME/.local/share/platterpus/log.txt"
LOGS=("$APPLOG" "$APPLOG".[0-9])
if ! grep -h "Pregap source:" "${LOGS[@]}" 2>/dev/null \
     | sed 's/.*Pregap source:/Pregap source:/' | sort | uniq -c | sort -rn \
     >"$OUT/06-pregap-sources.txt"; then
  note "no Pregap source: lines in the retained log — recorded, not skipped"
fi
# `grep -c` PRINTS "0" and EXITS 1 when it matches nothing, so `|| echo 0`
# appended a SECOND line and TOC_HITS became the two-line string "0\n0" — which
# the `[ ... -gt ]` below then rejected with "integer expected" (seen on the
# 2026-08-25 rig session). The conclusion it printed was right by luck: the
# failed comparison fell through to the same branch.
#
# grep's exit says which answer this is: 0 found, 1 found none, 2 or more could
# not look. The old `2>/dev/null || true` swallowed all three alike, so a grep
# that could not read the file printed "a REAL RESULT, not a gap", the one
# conclusion it had no evidence for (fixed 2026-10-12). Only exit 1 is "none".
TOC_STATUS=0
TOC_HITS=$(grep -c "Pregap source: TOC" "$OUT/06-pregap-sources.txt") || TOC_STATUS=$?
note "artifact: 06-pregap-sources.txt"
if [ "$TOC_STATUS" -gt 1 ]; then
  note "** COULD NOT COUNT the TOC-sourced pre-gaps (grep exit $TOC_STATUS) — NOT a result either way"
elif [ "${TOC_HITS:-0}" -gt 0 ]; then
  note "** A TOC-SOURCED PRE-GAP EXISTS — that is the C1 candidate. Name the disc."
else
  note "no TOC-sourced pre-gap in the retained log — a REAL RESULT, not a gap"
fi

# ------------------------------------------------------------ log snapshot ---
# Copy the logs BEFORE anything else rotates them. 1 MiB x 5 is a small window
# and using the app keeps consuming it; a rotated-out file is gone silently.
say "0   snapshot the app logs (do this early — rotation is silent)"
mkdir -p "$OUT/logs"
if ! cp -v "$APPLOG"* "$OUT/logs/" \
     >"$OUT/07-log-snapshot.txt" 2>&1; then
  note "!! could not copy the app logs — see 07-log-snapshot.txt"
fi
# Counted with find, one dot per file, so a log name holding a newline still
# counts once (ShellCheck SC2012: don't parse ls).
note "artifact: 07-log-snapshot.txt  ($(find "$OUT/logs" -mindepth 1 -maxdepth 1 -printf . | wc -c) files)"

# ---------------------------------------------------------------- the rips ---
# Anything already ripped under ~/Music gets audited and parity-checked. Run
# this AFTER the Police rip; re-running is harmless.
say "3   audit every rip found (no disc needed)"
run "    --audit-rips" "08-audit-rips.txt" "$APP" --audit-rips "$HOME/Music"

say "3   EAC parity — the anchor. Needs a checkout; skipped if absent."
BASE="output_reference/EAC_flac/eac_baseline_police_classics.log"
if [ -f "$BASE" ]; then
  mapfile -t CANDIDATES < <(find "$HOME/Music" -name '*.log' \
      -not -name '*EAC*compatible*' -newermt '-3 days' 2>/dev/null | head -20)
  if [ "${#CANDIDATES[@]}" -gt 0 ]; then
    run "    eac_parity.py" "09-eac-parity.txt" \
        python3 scripts/eac_parity.py "$BASE" "${CANDIDATES[@]}"
  else
    note "no candidate rip logs found under ~/Music from the last 3 days"
    echo "no candidates" >"$OUT/09-eac-parity.txt"
  fi
else
  note "not in a checkout ($BASE absent) — run this step from the repo later"
  echo "skipped: not in a checkout" >"$OUT/09-eac-parity.txt"
fi


# =============================================================================
# PART 2 — added for v0.6.4b7. Everything below needs no disc and no human.
#
# The maintainer's ask: *"emphasize automation, and give me files (macros, for
# example) and such to do this for you and complete as many tests as possible.
# Do this for both Platterpus and Cyanrip as much as possible so we can do a
# bunch at once."* So this half runs BOTH sides' checkable surfaces in one go.
# =============================================================================

say "10  ETA sanity — the 62-hour bug, checked against THIS rip's own trace"
# The b6 rip's report contained 383 ETA samples and one of them read 3715
# minutes. Every report on this machine is now swept for a repeat, so the fix is
# verified against real artifacts rather than only against the unit test.
python3 - "$HOME/Music" >"$OUT/10-eta-sweep.txt" 2>&1 <<'PY' || true
import json, pathlib, sys
roots = [pathlib.Path(sys.argv[1])] if len(sys.argv) > 1 else []
worst = []
checked = 0
for root in roots:
    for path in root.rglob("*.platterpus.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError) as exc:
            print(f"UNREADABLE {path}: {exc}")
            continue
        samples = (data.get("eta_trace") or {}).get("samples") or []
        if not samples:
            continue
        checked += 1
        peak = max((s.get("our_eta_seconds") or 0) for s in samples)
        worst.append((peak, len(samples), path.name))
        flag = "  <-- ABSURD" if peak > 24 * 3600 else ""
        print(f"{peak/3600:8.2f}h peak   {len(samples):5d} samples   {path.name}{flag}")
print()
print(f"reports with an ETA trace: {checked}")
if not checked:
    print("NO REPORTS WITH A TRACE FOUND — that is a real result, not a pass:")
    print("  either no rip has run under a version that records one, or ~/Music is elsewhere.")
else:
    absurd = [w for w in worst if w[0] > 24 * 3600]
    print(f"absurd (>24h) peaks: {len(absurd)}  <-- must be 0 from v0.6.4b7 on")
PY
note "artifact: 10-eta-sweep.txt"

say "11  report sizes — the 1.5 MB JSON, and whether retention is holding"
# EVERY command here is `|| true`-guarded. `ls` on a glob that matches nothing
# exits 2, and with errexit on that killed the entire script mid-step — found by
# actually running it, not by reading it. A step that finds nothing must record
# "nothing" and continue.
{
  echo "== per-album report sizes (81% of the b6 one was the embedded debug log) =="
  find "$HOME/Music" -name '*.platterpus.json' -printf '%10s  %p\n' 2>/dev/null \
      | sort -rn | head -12 || true
  echo
  echo "== app log retention (8 MiB x 10 from v0.6.4b7; was 1 MiB x 5) =="
  ls -la "$APPLOG"* 2>/dev/null \
      || echo "(no app logs found at that path — recorded, not skipped)"
  echo
  echo "A file at EXACTLY the max size is FULL, which is how the old 1 MiB window"
  echo "silently evicted the rip you were trying to diagnose."
} >"$OUT/11-sizes.txt" 2>&1
note "artifact: 11-sizes.txt"

say "12  the fork's own test suite, IN A CLEAN CLONE (their lap 25 §C1 lesson)"
# Their beta.3 note claimed "28/28 from a clean checkout" and it was false for
# anyone who cloned: `git clone` makes a local branch only for the remote HEAD,
# so `master` was unreachable and version_matrix failed. Verifying in the tree
# that produced the artifact is not verifying what a consumer gets — so this
# clones fresh rather than using any existing checkout.
if command -v git >/dev/null 2>&1; then
  CLONE="$OUT/scratch/cyanrip-clean"
  rm -rf "$CLONE"
  # Bounded for the same reason as the probe above: an unattended rig
  # session must not be able to sit on a stalled fetch. `-k` included,
  # because git spawns children that do not always take SIGTERM.
  # The comment sits ABOVE the call, never between its lines: a comment line
  # after a trailing backslash ends the command, so `run` received no command
  # and the clone ran outside it, where `set -e` turned an offline machine's
  # exit 128 into an abort of the whole session (found 2026-09-29, when a CI
  # runner could not reach GitHub).
  run "    clone the fork" "12-fork-clone.txt" \
      timeout -k 30 300 git clone --quiet https://github.com/rmccann-hub/cyanrip "$CLONE"
  if [ -d "$CLONE" ]; then
    ( cd "$CLONE" && git log --oneline -1 && git branch -a ) \
        >>"$OUT/12-fork-clone.txt" 2>&1 || true
    note "clone present — run their suite there per their beta note"
  else
    note "!! clone failed (no network, or the repo is private) — recorded, not skipped"
  fi
else
  note "git absent — cannot do the clean-clone check"
  echo "skipped: no git" >"$OUT/12-fork-clone.txt"
fi

say "13  our own gates, so a rig session also proves the app's build is sane"
if [ -f pyproject.toml ]; then
  run "    handshake status"  "13-handshake-status.txt" python3 scripts/handshake.py --status
  run "    doctor (no network)" "14-preflight.txt" python3 scripts/preflight.py --no-network
else
  note "not in a checkout — skipping the repo-side gates"
  # BOTH artifacts, not just the first. The script's own contract is that every step
  # writes a file even when it finds nothing, so a step that did not run is
  # distinguishable from one that passed — and this branch was writing 13 and
  # silently omitting 14. Found by the smoke test, which counts artifacts.
  echo "skipped: not in a checkout" >"$OUT/13-handshake-status.txt"
  echo "skipped: not in a checkout" >"$OUT/14-preflight.txt"
fi

# ------------------------------------------------- the rip that just happened --
#
# WHY THIS IS HERE RATHER THAN IN A CHECKLIST (maintainer, 2026-08-07: *"these
# types of things are for the testing script to automate and manage"*). The rip
# itself is done by a person in the GUI — that part is genuinely manual. But
# everything *after* it is mechanical: find the rip, audit it, collect the text
# artifacts, bundle them. Handing that back as a list of commands to type is
# exactly the work this script exists to absorb.
#
# NOTHING HERE NEEDS AN ARGUMENT. The newest rip is discovered, not named: a
# folder the operator has to type is a folder they can mistype, and the mistake
# is silent because auditing the *wrong* album still produces a clean-looking
# report.

say "15  the most recent rip, found rather than named"

# Where rips land. Read from the user's own config when it is there, so this
# follows a changed output folder instead of assuming the default. `grep` on one
# TOML line rather than a parser: the value is a quoted string on its own line,
# and a missing/odd config falls through to the defaults below.
CONFIG="$HOME/.config/platterpus/config.toml"
SEARCH_DIRS=()
if [ -f "$CONFIG" ]; then
  CONFIGURED="$(sed -n 's/^[[:space:]]*output_dir[[:space:]]*=[[:space:]]*"\(.*\)"[[:space:]]*$/\1/p' "$CONFIG" | head -n 1)"
  [ -n "${CONFIGURED:-}" ] && [ -d "$CONFIGURED" ] && SEARCH_DIRS+=("$CONFIGURED")
  LIBRARY="$(sed -n 's/^[[:space:]]*library_dir[[:space:]]*=[[:space:]]*"\(.*\)"[[:space:]]*$/\1/p' "$CONFIG" | head -n 1)"
  [ -n "${LIBRARY:-}" ] && [ -d "$LIBRARY" ] && SEARCH_DIRS+=("$LIBRARY")
fi
[ -d "$HOME/Music" ] && SEARCH_DIRS+=("$HOME/Music")
note "searching: ${SEARCH_DIRS[*]:-<none>}"

NEWEST_REPORT=""
if [ ${#SEARCH_DIRS[@]} -gt 0 ]; then
  # Newest by mtime. `-print0` + `sort -z` so a path with spaces or a newline in
  # an album title cannot split a filename in half — album titles are user data
  # and this project has already been bitten by a colon in one.
  NEWEST_REPORT="$(find "${SEARCH_DIRS[@]}" -name '*.platterpus.json' -type f -printf '%T@\t%p\0' 2>/dev/null \
    | sort -z -rn | head -z -n 1 | tr -d '\0' | cut -f2-)"
fi

if [ -z "${NEWEST_REPORT:-}" ]; then
  # A REAL RESULT, not a skip. If this script runs before any rip exists, saying
  # so is the honest answer; going quiet would look identical to a clean audit.
  note "!! no .platterpus.json found — either no rip has happened yet, or rips"
  note "   land somewhere none of the searched directories cover. NOT a pass."
  echo "no rip report found under: ${SEARCH_DIRS[*]:-<none>}" >"$OUT/15-newest-rip.txt"
  echo "skipped: no rip to audit" >"$OUT/16-audit.txt"
else
  ALBUM_DIR="$(dirname "$NEWEST_REPORT")"
  note "newest rip: $ALBUM_DIR"
  {
    echo "report:      $NEWEST_REPORT"
    echo "album dir:   $ALBUM_DIR"
    echo "modified:    $(date -u -r "$NEWEST_REPORT" +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || echo unknown)"
    echo
    echo "--- directory listing (audio sizes only; no audio is copied) ---"
    ls -la "$ALBUM_DIR"
  } >"$OUT/15-newest-rip.txt" 2>&1

  # The graded artifact checks — including the two the cyanrip fork asked for
  # (`handshake_note`, `checksum_inventory`). Runs through the app so an AppImage
  # user needs no checkout.
  if [ -x "$APP" ]; then
    run "    audit the rip" "16-audit.txt" "$APP" --audit-rips "$ALBUM_DIR"
  elif [ -f pyproject.toml ]; then
    run "    audit the rip" "16-audit.txt" python3 -m platterpus --audit-rips "$ALBUM_DIR"
  else
    note "!! no way to run the audit — neither the AppImage nor a checkout"
    echo "skipped: no runnable Platterpus" >"$OUT/16-audit.txt"
  fi

  # ---- a DOUBLE rip, if one happened ----------------------------------------
  #
  # Ripped the disc twice? Then the interesting artifact is not either rip, it is
  # the DIFF: which tracks came back byte-identical and which changed. That is
  # the finding the whole double-pass exercise exists to produce.
  #
  # No arguments. `--compare` with none discovers the newest rip and the best
  # earlier rip OF THE SAME DISC, which is the part worth getting right: pairing
  # by recency alone would diff two different albums and print a confident table
  # doing it. Exit 1 means "nothing to compare" -- a single rip, not a failure --
  # so it does not fail the session; the reason is recorded either way.
  say "17b the double-rip diff, if a second pass exists"
  if [ -x "$APP" ]; then
    run "    compare passes" "17b-compare.txt" "$APP" --compare
  elif [ -f pyproject.toml ]; then
    run "    compare passes" "17b-compare.txt" python3 -m platterpus --compare
  else
    note "!! no way to run the comparison — neither the AppImage nor a checkout"
    echo "skipped: no runnable Platterpus" >"$OUT/17b-compare.txt"
  fi

  # ---- the seam check, our half ---------------------------------------------
  #
  # The cyanrip fork's script writes into the SAME directory and appends to the
  # same MANIFEST.txt, so the two projects' evidence is one upload rather than
  # two piles a person has to reconcile. It is read-only; the heavy check inside
  # it composes a real rip's argv, runs it against a device that cannot open, and
  # reads the invocation back out of cyanrip's own -j record — which is the one
  # argv question that can be settled without spending a disc.
  say "17  the cyanrip seam check (our half; theirs appends to the same manifest)"
  if [ -x "$APP" ]; then
    run "    rig check" "17-rig-check.txt" \
        "$APP" --rig-check "$OUT/seam" --rig-check-album "$ALBUM_DIR"
  elif [ -f pyproject.toml ]; then
    run "    rig check" "17-rig-check.txt" \
        python3 -m platterpus --rig-check "$OUT/seam" --rig-check-album "$ALBUM_DIR"
  else
    note "!! no way to run the seam check — neither the AppImage nor a checkout"
    echo "skipped: no runnable Platterpus" >"$OUT/17-rig-check.txt"
  fi

  # ---- collect the TEXT artifacts, and only the text artifacts --------------
  #
  # CRITICAL RULE #8: no copyrighted media, ever, not even temporarily. The
  # evidence we need is entirely textual — the logs, the cue, the JSON reports —
  # and the CRCs inside them prove bit-perfection without the audio. The
  # extension list below is an ALLOW-list for exactly that reason: a deny-list of
  # audio extensions would silently start copying the first format we forgot.
  say "18  collect the rip's text artifacts (never the audio)"
  COLLECT="$OUT/rip-artifacts"
  mkdir -p "$COLLECT"
  COPIED=0
  while IFS= read -r -d '' f; do
    cp -- "$f" "$COLLECT/" 2>/dev/null && COPIED=$((COPIED + 1))
  done < <(find "$ALBUM_DIR" -maxdepth 1 -type f \
             \( -name '*.log' -o -name '*.cue' -o -name '*.txt' -o -name '*.json' \
                -o -name '*.md5' -o -name '*.sha256' \) -print0 2>/dev/null)
  note "copied $COPIED text artifact(s) — audio deliberately excluded"
  # Display only: the listing is shown to the operator and written to the
  # summary, never read back as a path.
  # shellcheck disable=SC2012
  ls -1 "$COLLECT" 2>/dev/null | sed 's/^/      /' | tee -a "$SUMMARY" || true
  if [ "$COPIED" -eq 0 ]; then
    note "!! zero artifacts copied from a rip folder that exists — that is a finding"
  fi
fi

# ------------------------------------------------------------------- done ----
say "COMPLETE"
note "artifacts:"
# Display only, as above.
# shellcheck disable=SC2012
ls -1 "$OUT" | sed 's/^/      /' | tee -a "$SUMMARY" || true
note ""
note "Every file matters, including the empty ones — an artifact that exists and"
note "is empty is a measurement; a missing artifact is a step that did not run,"
note "and only one of those is a result."

# ---- the short answers -----------------------------------------------------
#
# **A NEW FILE, and the homes it was weighed against.** `00-summary.txt` already
# holds every fact below — and that is precisely the problem the operator
# reported: *"the questions you asked me i cannot see easily… they might be in
# there, but not visible to me readily."* A 5 KB chronological log with seventeen
# sections is not a place to find four numbers. Appending a block to its end was
# the other candidate and is still done (a pointer, not a copy), but a file that
# is read by scrolling is not a file that answers a question.
#
# So: this file contains ONLY the answers, it is generated rather than written,
# and it is echoed to the terminal so the operator can copy it without opening
# anything at all. No fact lives here that is not derived from the run.
DIAG="$OUT/00-diagnosis.txt"
{
  echo "PLATTERPUS RIG SESSION — DIAGNOSIS"
  echo "generated $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo
  echo "-- versions ------------------------------------------------------------"
  echo "app:    $(head -n 1 "$OUT/01-app-version.txt" 2>/dev/null || echo '(not captured)')"
  echo "ripper: $(head -n 1 "$OUT/02-ripper-version.txt" 2>/dev/null || echo '(not captured)')"
  echo
  echo "-- C1: does a no-offset invocation hang the drive? ---------------------"
  if [ -z "$C1_BARE_SECS" ] || [ -z "$C1_DIAG_SECS" ]; then
    echo "NOT DETERMINED — one or both measurements did not complete."
    echo "  bare refusal (no -j): ${C1_BARE_SECS:-not measured}"
    echo "  with -j:             ${C1_DIAG_SECS:-not measured}"
  else
    echo "  bare refusal  cyanrip -N -l 1            : exit $C1_BARE_RC, ${C1_BARE_SECS}s"
    echo "  with -j -D -o -u (step 5b)               : exit $C1_DIAG_RC, ${C1_DIAG_SECS}s"
    echo
    # 60s is not a tuned threshold and is not pretending to be one: the observed
    # values are ~2s and ~1800s, so anything between them separates the two
    # populations. Stated so nobody reads it as a measurement.
    if [ "$C1_DIAG_SECS" -ge 60 ] && [ "$C1_BARE_SECS" -lt 60 ]; then
      echo "  VERDICT: REPRODUCED, AND NARROWED."
      echo "  The bare offset refusal returned promptly; the same refusal with"
      echo "  -j/-D/-o/-u did not. So the hang is NOT the offset refusal itself."
      echo "  -j is the standout: it registers the atexit handler that writes"
      echo "  diag.json, and the fork measured that record being written ~14s in"
      echo "  with the process then staying alive for ~30 more minutes."
    elif [ "$C1_DIAG_SECS" -ge 60 ] && [ "$C1_BARE_SECS" -ge 60 ]; then
      echo "  VERDICT: REPRODUCED, NOT NARROWED."
      echo "  Both invocations were slow, so the extra flags are not the variable."
      echo "  The refusal path itself is implicated."
    else
      echo "  VERDICT: DID NOT REPRODUCE this session."
      echo "  Both returned promptly. This is a real result, not an absence: the"
      echo "  hang is not unconditional on this drive and disc."
    fi
  fi
  echo
  echo "-- capture integrity ---------------------------------------------------"
  if [ ! -s "$OUT/05-minus-j.txt" ] && [ -s "$OUT/scratch/diag.json" ]; then
    echo "  DISAGREEMENT: the stdout capture is EMPTY but diag.json has content."
    echo "  cyanrip spoke and the capture did not receive it. Read the empty file"
    echo "  as a fact about the CAPTURE PATH (a Distrobox wrapper and a container"
    echo "  runtime sit between cyanrip's fd 1 and it), never as ripper silence."
  else
    echo "  OK — the stdout capture and the -j record agree about whether the"
    echo "  ripper produced output."
  fi
  echo
  echo "-- every step: exit code and duration ----------------------------------"
  grep -E "^=== |^    exit: " "$SUMMARY" 2>/dev/null | sed "s/^/  /" || true
  echo
  echo "-- what to send --------------------------------------------------------"
  echo "  the single .tar.gz named at the end of 00-summary.txt"
} >"$DIAG"

note ""
note "the short answers are in 00-diagnosis.txt (printed below; nothing to hunt for)"

# ---- one file to send ------------------------------------------------------
#
# The last manual step this script can remove. "Send the whole directory" means
# the operator selects, compresses and uploads N files, and a directory upload
# that silently drops one is indistinguishable from a step that never ran. One
# archive, named for itself, is one thing to attach.
#
# `tar` failing is not fatal: the directory is still there and still complete, so
# the fallback is to say so rather than to lose the session.
ARCHIVE="$OUT.tar.gz"
if command -v tar >/dev/null 2>&1; then
  if tar -czf "$ARCHIVE" -C "$(dirname "$OUT")" "$(basename "$OUT")" 2>/dev/null; then
    note ""
    note "SEND THIS ONE FILE:"
    note "    $ARCHIVE   ($(wc -c <"$ARCHIVE") bytes)"
    note ""
    note "It contains no audio — only logs, cue sheets and JSON reports."
  else
    note "!! could not build the archive; send the directory instead: $OUT"
  fi
else
  note "tar is absent; send the directory instead: $OUT"
fi

# ---- print the answers, so nothing has to be opened ------------------------
#
# The operator is watching a terminal. A file they must locate and open is one
# more step than a block they can select and paste, so the diagnosis is echoed
# here as the last thing the run does — after the archive line, so the two things
# worth copying sit together at the bottom of the scroll.
printf '\n'
printf '================= COPY FROM HERE =================\n'
cat "$DIAG"
printf '================== TO HERE ======================\n'
printf '\n'
printf 'Also saved as: %s\n' "$DIAG"
