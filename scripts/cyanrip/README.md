# cyanrip contribution kit

The paste-ready text for the one prepared change still to be offered **upstream to
cyanrip**: full FLAC (libavcodec) encoder arguments. The *rationale, the design and
the re-merge discipline* live in [`docs/cyanrip-fork.md`](../../docs/cyanrip-fork.md)
Part B (the strategy is its Part A, the ranked asks Part C, the PR roadmap Part D).

> **The colon kit was retired on 2026-12-14 (TASKS R241).** It held the fork-setup
> script (the former `setup-fork.sh`), the colon-fix patcher and its tests (the
> former `apply-colon-fix.py`), the container build script (the former `build.sh`),
> the colon issue and pull-request bodies (the former `issue-colon.md` and
> `pr-colon.md`) and the colon fix's proof harness (the former
> `verify-meta-colon.c`). Two reasons, either enough:
>
> - **The colon contribution was superseded before it was filed.** Upstream
>   `master` already fixed the bug (`append_missing_keys` moved to `src/naming.c`
>   and minds `\:` / `\=` escapes; `docs/cyanrip-fork.md` Part B §2, the scope
>   correction of 2026-07-31), so the patcher found a drifted source there and
>   aborted, as designed. Platterpus stopped substituting U+2236 in round 7 lap 31:
>   `_escape_meta_value` (`src/platterpus/adapters/cyanrip_backend.py`) sends a
>   backslash-escaped colon.
> - **The setup wizard builds the fork.** `platterpus --install-ripper` and the
>   wizard's step engine clone the fork at its pin, build it in the `ripping`
>   container and export it to `~/.local/bin/cyanrip` (`src/platterpus/deps/fork_source.py`,
>   `src/platterpus/deps/host_setup.py`), which is what the setup and build scripts
>   did by hand.
>
> All six files are in git history. The upstream repository's address, which the
> bill of materials used to read out of the setup script, is
> `UPSTREAM_REPO_URL` in `src/platterpus/deps/fork_source.py`.

> **Why this runs elsewhere.** The Platterpus cloud session is scoped to this repo:
> it cannot open issues or pull requests on cyanrip. Paste the issue from a browser,
> or from a Claude session **seeded with the `cyanrip` fork**.

## Files

| File | What it is |
|------|--------------|
| `issue-encoder-opts.md` | Copy-paste issue for the full-FLAC-encoder-args request. Sanity-check the flag name with the maintainer first: `-O` is already cyanrip's overread flag, so the proposal is `--enc-opt key=value` (`docs/cyanrip-fork.md` Part C §2.7). |

The issue body carries no *Last updated* footer on purpose: a Platterpus footer
would be pasted into cyanrip's issue tracker with it (`docs/README.md` → *Doc
version stamps*).

## The encoder-args contribution

Ask the maintainer about the flag name first, then follow Part B §1's layout: a
`feat/encoder-opts` topic branch off upstream `master`, one focused commit, the
issue before the pull request. The wiring is more invasive than a guard (getopt or
genopt, the settings structs, `--help`); see the runbook §3.

## After a pull request merges upstream

Delete the topic branch, fast-forward `master`, drop the patch from
`platterpus-fork`, and only then remove any Platterpus-side workaround the patch
made unnecessary, behind a cyanrip-version guard where older builds still need it
(the runbook §5).

---

*Last updated for Platterpus v0.7.137.*
