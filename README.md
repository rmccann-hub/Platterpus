# The `evidence` branch

Run evidence for Platterpus: the files an acceptance run, a rig session or the
cyanrip fork produced that nothing on `main` reads. Each commit adds one filing
and changes nothing already here (HR-2, `docs/cyanrip-handshake.md` §7.4b on
`main`); `docs/evidence-manifest.tsv` on `main` has one row per file, with its
size, its SHA-256 and the commit that added it.

## Rewritten once, on 2026-12-19, on the owner's word

On 2026-12-19 the owner chose to remove their home-folder name from this branch's
whole history (Platterpus TASKS R394, "Purge evidence, clean main"). This branch
is that rewrite. It is the only time this branch has been rewritten; HR-2 §3
otherwise forbids it, and `docs/cyanrip-handshake.md` §7.4c on `main` records the
exception.

**What was replaced.** In every file of every commit, as literal bytes and in this
order: `/var/home/<owner>` became `~`, then `/home/<owner>` became `~`, where
`<owner>` is the owner's local user name. `~` is the placeholder Platterpus's
export already writes (`export_redaction.PLACEHOLDER`). Nothing else changed:
the 38 commits keep their authors, committers, dates, parents (by their new IDs)
and file paths, and every changed file is exactly its old bytes with that
replacement made. 302 files changed; the other 6,614 are byte-identical. In one
commit message `git filter-repo` rewrote the abbreviated ID of the parent commit
to that parent's new ID, so the message still names the right commit.

**How.** `git filter-repo --replace-text` (git-filter-repo `a40bce548d2c`) on a
fresh single-branch clone of `evidence` at
`b2b68bd29000f28513a96e7c14dba7ec07956eb5`, whose tip became
`c5548474f9e76565eaca0b0baf1a4fdb7c1fd993`. The commit that adds this file and
the map is the only commit after it.

**Signed logs.** A cyanrip log is signed by its `Log FUN512:` line, and
`cyanrip --verify-log` checks every byte above it; an EAC-compatible log carries
Platterpus's own checksum footer over the text above it. A signed log that named
the folder inside its signed bytes no longer passes `cyanrip --verify-log` after
this rewrite, and it is not re-signed: re-signing would forge it. Measured before
and after with Platterpus's port of the check (`platterpus.fun512`) and its EAC
footer check: no signed log on this branch named the folder inside its signed
bytes, so none changed its result. The 101 cyanrip logs embedded in the changed
reports verify exactly as before, and no standalone signed log changed.

**Old commit IDs.** Every commit got a new ID. `commit-map-2026-12-19.txt`, beside
this file and at `docs/handshake/commit-map-2026-12-19.txt` on `main`, lists each
old ID and its new one in the shape HR-1.5 gives (`docs/cyanrip-handshake.md`
§7.4a on `main`). A lap that cites an old ID keeps it, because a sent lap is never
edited, and every checker resolves it through the map (HR-1.6).

**Pushed as `evidence-purged`, then swapped in for `evidence`** in GitHub's
settings by the owner. Until the swap, Platterpus's checkers read
`evidence-purged` as a second name for `evidence`; after it, `evidence` alone.
Nothing is filed between the push and the swap.
