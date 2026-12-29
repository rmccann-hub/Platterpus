"""A lap that has been sent is frozen. Enforced by hash, not by intention.

Protocol v4 §4a: *"`SENT` is irreversible and is the whole reason the record is
append-only. A sent lap is never edited; a correction is a **new lap** that says
what it corrects."*

**We broke that rule and it took a cross-project checksum to notice.** Round 8
lap 10 was handed to the operator at `c125acd1…`, which is the value our own
transport manifest declared and the fork verified on receipt. Two commits later
we edited it — added a `HANDSHAKE-SHARED-HASHES` line to its header and appended a
whole section describing a protocol draft that has since been discarded — and it
became `2831e6fc…`. Nothing stopped it. Nothing even noticed, because *every*
check we had was about a file's **content** and none was about its **identity over
time**.

The fork found it in their round-9 lap 3 §C by comparing the hash we reported in
lap 2 against the bytes they held, and their diagnosis was exactly right in the
part that mattered: *"two and two match, which is the diagnosis"* — a
transport-level normalisation would have moved all three round-8 laps, and it
moved one. Their **hypothesis** about the cause (a botched revert probe) was
wrong, and the truth is worse: a deliberate edit to a sent file, by us, twice in
one commit.

**Why a pinned map and not a git check.** "Has this file changed since the commit
that sent it?" needs to know *which* commit sent it, and that is not derivable
from the tree — a lap is sent by an operator attaching it to a message, an event
git never sees. The hash is the only fact that crosses that boundary, so the hash
is what we pin.

**WHICH event, though — see `SEND_BOUNDARY` below.** "Handed to the operator" and
"delivered to the peer" are not the same moment, and pinning at the first one made
this map assert a send that never happened. Rows record the second.

**The map may grow and may never change an existing value.** Adding a row records
a new send; editing one would be the very thing this file forbids, performed on
the guard itself. **One exception, on the owner's word of 2026-12-19 (TASKS
R394):** the laps that named the owner's home folder were edited once, the folder
becoming ``~``, and their rows moved to the edited bytes. Each such row says so
and keeps the hash that was sent; the ledger of every edited record, before and
after, is ``docs/handshake/README.md`` → *The one edit*, and
``test_every_pin_of_a_redacted_lap_is_its_hash_after`` holds the two together.
"""

from __future__ import annotations

import hashlib
import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

REPO_ROOT: Path = Path(__file__).resolve().parent.parent

#: Every lap we have handed over, with the sha256 of the exact bytes sent.
#:
#: **Recorded at send time, from the bytes that left.** A value here is a claim
#: the other side can check against its own copy, and both projects now do.
#:
#: `round-08-lap-10.md` is the row that cost something: the value below is what we
#: sent and what the fork holds; the file in this repository drifted from it and
#: has been restored. It is first in the map for that reason.
SENT_LAPS: dict[str, str] = {
    # Round 23 lap 4 — **the lap that closed round 23**, peer-confirmed in their
    # lap 5. Their closing lap declares `HANDSHAKE-PEER-VERDICT: GO` off this
    # file and reproduces the round digest over it.
    #
    # **Its citation is the first one anchored on the HASH rather than a commit.**
    # Their lap 5 adopts the round-24 proposal early: the sha256 is the anchor and
    # the commit is a fetch hint. That is what this row has always been — the
    # difference is that both sides now say so, so a pruned ref degrades a
    # citation from *fetchable* to *verifiable* rather than to nothing.
    #
    # The proposal exists because the hazard fired: PR #237 squash-merged, the
    # branch was deleted, and `b5af9bec`/`19c8ad20` were briefly unreachable on
    # the remote. Recovered from this session's clone before GitHub ran `gc`.
    "outbound/round-23-lap-04.md": "5ba5cea7665d0dc49409bae6732d73d3448aab3b47ac1521347c7ce8368936fe",
    # Round 24 lap 2 — our `GO` on `3e01bb3`, released on the maintainer's word
    # 2026-09-23. Pinned at release, before the peer has read it, because the
    # bytes they will cite are these; the held version (`c60a3a58…`) differed only
    # in its `HANDSHAKE-READY-TO-READ` line and was never released.
    "outbound/round-24-lap-02.md": "222a658f49a6aa4bba2e19d8dbf1dfa584efa642708f2925f1449b9a56f40568",
    # Round 25 lap 2: GO, landing PROTOCOL v6 / OWNERSHIP v3 / seam-rules v6;
    # released on the maintainer's word 2026-09-23.
    "outbound/round-25-lap-02.md": "3ae11ad1d4e3f7f2a18d83f329409c05c81a38a8cdec428b8ce117d8c64f852c",
    # Round 25 lap 4: GO, landing the merged v6 (05abdfde…) and naming 0.6.54 as
    # our candidate; released on the maintainer's word 2026-09-23, after checking
    # their branch held no newer round-25 lap (the K1 lesson of our lap 2).
    "outbound/round-25-lap-04.md": "f6d18230a52f47cebb6ff5b0c1722fa6586b49468bb3f3e451f6c8849464b3df",
    # Round 26 lap 2: OPEN — moves PIN_UNDER_REVIEW to df91ae7, names 0.6.54 as the
    # release that carries it, records the operator's §6b override for v0.6.54;
    # released on the maintainer's word 2026-09-23, after checking their branch held
    # no round-26 lap after their lap 1.
    "outbound/round-26-lap-02.md": "8485afc7f2a7b7e9e7e52733a38234d8d57210c56bf16ca6181ae80620ded0ff",
    # Round 26 lap 3: OPEN — our 0.6.54's section A refused .15 (our defect), the
    # fix, and the operator's §6b override for v0.6.55; released on the maintainer's
    # word 2026-09-24, after checking their branch held no round-26 lap after lap 1.
    "outbound/round-26-lap-03.md": "ba57e7bdbafc10bd67d000572124e2faf752c23d3ced8fc13fe343f3c90be26b",
    # Round 26 lap 5 — our `GO` on `df91ae7` from the real test, released on the
    # maintainer's word 2026-09-24 ("release the next lap"). Its release closes round
    # 26 on our gate, and the same commit rolls `FORK_PIN`.
    "outbound/round-26-lap-05.md": "8c7df540f9d3569c5e438de60a7c7d869db941f7131a8e17810859a2b00f9097",
    # Round 27 lap 2: OPEN — moves PIN_UNDER_REVIEW to 221a1df, names 0.6.59 as the
    # release that carries it, records the operator's §6b override for v0.6.59, and
    # corrects the round-26 "outside both programs"; released on the maintainer's
    # word 2026-09-24 ("Yes, release 0.6.59"). Answers their lap 1 as released
    # (f44de648...), which they have since returned to held and revised.
    "outbound/round-27-lap-02.md": "8ed9d7c2e5aaca88e510d6a3540d4df131ac4a868302e11ecfe261bcaac61ea6",
    # Round 27 lap 3: OPEN — 0.6.59 swapped `.16` out (our defect), 0.6.60 is the fix
    # and the release the real test runs on, under the operator's §6b override;
    # files their re-released lap 1 (c3a7a2a4...). Released on the maintainer's word
    # 2026-09-25 ("no i want this fixed and in a new release").
    "outbound/round-27-lap-03.md": "f4af4c8caeafd582f31395487f48b1e768f683fa69f61538db0a3db970032f58",
    # Round 27 lap 5 — our `GO` on `221a1df` from the quick run, released on the
    # maintainer's word 2026-09-26 ("release the lap when ready"). Its release closes
    # round 27 on our gate, and the same commit rolls `FORK_PIN`.
    "outbound/round-27-lap-05.md": "33ab7dacfaa44aa2e8235a97c27e6cfbc7d1d8269715fdee3c5d4ebf57e9e98b",
    # Round 28 lap 2: OPEN, accepting their lap 1's close conditions, correcting
    # our round 27 lap 5's §6b claim, and carrying the operator's §6b override for
    # v0.6.61. Released on the maintainer's word 2026-09-27.
    "outbound/round-28-lap-02.md": "c1b8d15d29d200a7a453a31ff9a78ad2f483ae2309114ade8c0e5897e890d380",
    # Round 28 lap 4: OPEN, acting on their lap 3 before the Full run (.17's
    # contract filed, `Partial files:` claimed, LSL 2 read). Released on the
    # maintainer's word 2026-09-27.
    "outbound/round-28-lap-04.md": "9719aabb05767320b75f4dd9c6b83b9a65ee2e672ba1718285910b52f3f9bd47",
    # Round 28 lap 6: OPEN, checking their lap 5, declaring protocol 6 as C29 then
    # required, and carrying the operator's §6b override for v0.6.62 and R1 override
    # moving the Full run to 0.6.62. Released on the maintainer's word 2026-09-28.
    "outbound/round-28-lap-06.md": "8bb706794f2f0a3bd7136566542494b172d9bddf10fc4ec6d3dfb76f189240b2",
    # Round 28 lap 7: OPEN, our answers to the operator's seam-automation proposal,
    # every item for round 29. Released with lap 6 on the maintainer's word 2026-09-28.
    "outbound/round-28-lap-07.md": "bb35415bb6a035508b7e7fbaf44e416f6dc6d2c3caec68e963c2ddc1f6dd9b31",
    # Round 28 lap 9 — our `GO` on `e0471f4` from the Full run on 0.6.61, released on
    # the maintainer's word 2026-09-28 ("release the lap when ready"). Its release
    # closes round 28 on our gate, and the same commit rolls `FORK_PIN`.
    "outbound/round-28-lap-09.md": "2c16d819227d0a7d11423cb0efd83e9ebf753cb3f3236a7ef2b7d7686fd0e671",
    # Round 29 lap 2 — our `OPEN` answer to their lap 1, carrying the operator's §6b
    # override for v0.6.63, released on the maintainer's word 2026-09-28 ("Announce
    # when ready"). The release gate reads v0.6.63's override from it.
    "outbound/round-29-lap-02.md": "fa50847a3f53eb181cb784bc1a286a195728ee31c40bd256a698187b31e15c1c",
    # Round 29 lap 4 — our `GO` on `51cc789` from the Full run on 0.6.63, released on
    # the maintainer's word 2026-09-29 ("Announce"). Its release closes round 29 on our
    # gate, and the same commit rolls `FORK_PIN`.
    "outbound/round-29-lap-04.md": "67c4167d4ed0e7ac71b673f97f0777f9a4743b455929fbecc45942dfe62aac8c",
    # Round 30 lap 2 — our `OPEN` answer to their lap 1, questioning it and carrying
    # the operator's §6b override for v0.6.65, released on the maintainer's word
    # 2026-09-30 ("include my override if needed"). The release gate reads it.
    "outbound/round-30-lap-02.md": "85fdb6081cc6890dd12c3442bb0fdb0406e873470014db31855ffe9f877086aa",
    # Round 30 lap 4 — our `OPEN` reading of the Full run on `.19`, our answers to
    # D1-D10 and our operator's rulings on O1-O4, released on the maintainer's word
    # 2026-09-30 ("if there is nothing else, then announce the new lap").
    "outbound/round-30-lap-04.md": "5db48a297957db5244b33566869713f72f1741188fb68ac87b67e2ad918232e6",
    # Round 30 lap 6 — our `OPEN` amendment of the proposed v7 texts (four, one
    # blocking), our answers to their lap 5's S17 and S24, and the pre-commit of
    # GO for our lap 8; released on the maintainer's word 2026-09-30 ("announce").
    "outbound/round-30-lap-06.md": "c5669248128ba75d24d9853cafa062bdc7015e09e93cc781dbb86df99869983d",
    # Round 30 lap 8 — our `OPEN` lap under the operator's override of R1, eight
    # fixes since lap 6, `.20` read and the data register; released on the
    # maintainer's word 2026-10-05 ("Release"). Their lap 9 holds it, at these bytes.
    "outbound/round-30-lap-08.md": "ef9b1dbbb80d366e3e93e395c26c9db3948e650c7866d7292b6b41a1b1ee1946",
    # Round 30 lap 10 — our `OPEN` answer to their lap 9: S13/S16/S39/S3 answered,
    # our lap 8 S28 withdrawn, fourteen fixes, and their lap 9's R6 miss; released on
    # the maintainer's word 2026-10-05 ("Fix what you can then release the next lap").
    "outbound/round-30-lap-10.md": "20e17e55a37c3691a8d367dc7154fac189fabf11e0e310ecca6b14793f91b20a",
    # Our round 30 lap 12, OPEN: the fork's lap 11 read, S16's text landed, S10's arm
    # taken, the operator's answer to S15; released on the maintainer's word 2026-10-06
    # ("When ready release the next lap").
    "outbound/round-30-lap-12.md": "c95d6ac212cd789d1237f225c92f51bcb56abb1c756ceffd501d2a9473b8ac0e",
    # Our round 30 lap 14, OPEN: 0.6.66b1 released and the closing run read; released on
    # the maintainer's word 2026-10-06 ("release") at `f5162fba`. The fork's lap 15
    # holds it byte-identical: its HANDSHAKE-INBOUND-HELD names this sha256 and its
    # 21,014 bytes, and `cyanrip@5e75eac:docs/handshake/inbound/round-30-lap-14.md`
    # hashes the same.
    "outbound/round-30-lap-14.md": "5f21d95741f49a83bfda9170900192feb4ea3c25dc5f81be5ce73b69ac496aa3",
    # Our round 30 lap 16, GO: their lap 15 read, S9 and S10 accepted for round 31, and
    # the ask for their lap 17 with the agreed-change ledger; released on the
    # maintainer's word 2026-10-07 ("you can release when ready"), 25,793 bytes.
    "outbound/round-30-lap-16.md": "55ebea2351869446591597c3c128e4d503c2478c1b449e05f29a3b5f87986e90",
    # Our round 31 lap 2, OPEN: E1 to E9 accepted, both wordings accepted, the run read,
    # and the §6b override for v0.7.101; released on the maintainer's word 2026-10-07
    # ("for my decisions, do what you recommend, then release the lap"), 15,934 bytes.
    "outbound/round-31-lap-02.md": "786dc0ecdb82ba16471ec9ffa6740223c3fc924cb158696b8e28b8d3cafb4e7e",
    # Our round 31 lap 3, OPEN, sent ahead of theirs: -W declared, the track 5
    # correction, the overread question and the round-32 asks, and the §6b override
    # for v0.7.102; released on the maintainer's word 2026-10-07 ("release both at
    # once"), 13,226 bytes.
    "outbound/round-31-lap-03.md": "0fe4408059a3a2d885036d9f4f742486180a286fb70f18d642f9312cd6602610",
    # Our round 31 lap 5, GO, closing round 31: v8 landed, our gate at 8, the
    # fixes and the open concerns since; released on the maintainer's word
    # 2026-10-11 ("release lap 5 with all concerns and fears"), 16,730 bytes.
    "outbound/round-31-lap-05.md": "f66f696015cf8372cb02b13b265db219f935b4b3461f0b37c19273849656183b",
    # Our round 32 lap 2, OPEN: the pair amended to 0.7.104, S10's fields and S13
    # accepted; released on the maintainer's word 2026-10-12 ("go and then release
    # your lap"), 18,326 bytes. Their lap 3 confirms holding it at this hash.
    "outbound/round-32-lap-02.md": "e2833eccaaea416a31a2b8a37cfce12196d631eed5b73c9192cbd9b35c0a9222",
    "outbound/round-32-lap-04.md": "93a085f123b9867ede857bf814f789b1cc17169f936a48f23e178235eec4b4be",
    # Our round 32 lap 6, OPEN: declares protocol 8 and owns lap 4's 7 (C29),
    # asks for C29 to refuse the file not the round, reports their lap 5's C46,
    # and lands `--diagnostics`; released on the maintainer's word 2026-10-13
    # ("Release"), 15,365 bytes.
    "outbound/round-32-lap-06.md": "9bf380d029f800b0cb0883c03adf9d34141e69e78593b31c4bbfc0d74663d71d",
    # Our round 32 lap 8, GO: reads round 32's Full run (0.7.104 with .22,
    # 424 pass, full-green) and finds nothing of the fork's to fix; released on
    # the maintainer's word 2026-10-13 ("Release it"), 14,243 bytes.
    "outbound/round-32-lap-08.md": "987f5d96edfe82c54413a74dea024f4484509677dbceb8a121fcf0610b8b0618",
    # Our round 33 lap 2, OPEN: our gate at 9, the v9 hash, our move built at
    # round 33 lap 1's instant (`c737fb6b…`); released on the operator's word
    # 2026-10-14, 17,715 bytes, the sha256 their round 33 lap 3 quotes back.
    "outbound/round-33-lap-02.md": "f8a5babee15c5731913ed0ed2af775250ae90c9957ebb366aadee5dbe8475a9f",
    "outbound/round-33-lap-04.md": "2c3cf43d24f0d95d95fe900e72a001548387783932fd8cee6fd0938acb5758b3",
    "outbound/round-33-lap-06.md": "5d26b7345afd1dafed2fc7a77fc3cdd92e46d723bf52be58531bc4c13432213f",
    # Released 2026-10-16 on the operator's word, 17,543 bytes.
    "outbound/round-34-lap-02.md": "214f084eb2f4edb9653097c1a3da17d24b6c54fd05cc9ab2e1a2e66baa666ebc",
    # Released 2026-10-16 on the operator's standing word for round 35, 19,504 bytes.
    "outbound/round-35-lap-02.md": "d77d18e43e5f8284ea7b7b2d661d76b39553e04749abf5aee61442bd1e96775d",
    # Released 2026-10-17 on the operator's standing word for round 35, 18,660 bytes.
    "outbound/round-35-lap-06.md": "fddc9b67ad420311a56f820fb77e7359c4a7605dfe4e82a359ce42f5346ecc8f",
    "outbound/round-35-lap-08.md": "7ff8699fb61f472adf5daf8652a4da784220e6ae7d76f0f4a22b94d1eff26f31",
    # Released 2026-10-19 on the operator's standing word for round 35, 12,458
    # bytes; the fork's lap 12 quotes this sha256 back in its INBOUND-HELD.
    "outbound/round-35-lap-11.md": "068e2517373b6ee82cfb8b5ff1b341c333861154d6766a61c4373711348253a6",
    # Released 2026-10-19 on the standing word, 11,147 bytes; byte-identical to the
    # copy the fork filed at cyanrip@024c7fbd.
    "outbound/round-35-lap-13.md": "7d2a1156bce717c6873e8eba0d16a0964324555f8928684a0d001675b31aedcc",
    # Released 2026-10-19 on the standing word, 10,255 bytes; the fork's lap 15
    # quotes this sha256 back in its INBOUND-HELD.
    "outbound/round-35-lap-14.md": "87a95aa72abff030f6cbeb9fbe0c8651472df3bfa8d0dfad40eb49fb1f981af0",
    # Released 2026-10-20 on the standing word, 12,685 bytes; the fork's lap 17
    # quotes this sha256 back in its INBOUND-HELD.
    "outbound/round-35-lap-16.md": "a147a3027a9a32d9c7994ddd1adae9df85f921b73d9075bfa5960108199bbc81",
    # Released 2026-10-21 on the owner's standing word for round 36, 11,527 bytes;
    # the fork's lap 4 quotes this sha256 back in its INBOUND-HELD, and their copy
    # filed at cyanrip@059a022 is byte-identical.
    "outbound/round-36-lap-02.md": "8bfcfd16aaacd77b076cc2cf760d0ea355745360dbf0b9035a9ea164fe374f0c",
    # Released 2026-10-21 on the owner's standing word for round 36, 14,229 bytes.
    "outbound/round-36-lap-03.md": "056d10f8f8d76b7f4a3a6e7e469f0c1ae2e4521cc50af915db598f71bf167d01",
    # Released 2026-10-21 on the owner's standing word for round 36, 10,108 bytes.
    "outbound/round-36-lap-06.md": "d961150058bb28cd7d802f0b8f6bf80c13cce5b2dafb6b191bba3bce5a5de1d7",
    # Released 2026-10-26 on the owner's standing word for round 36, 16,729 bytes;
    # the fork's lap 10 quotes this sha256 back in its INBOUND-HELD, and their copy
    # filed at cyanrip@056e468 is byte-identical.
    "outbound/round-36-lap-09.md": "df688e56bda1e9ae8a5444c6a8bf651710914078a715ae5d529dabdb0e63a5b7",
    # Released 2026-10-26 on the owner's word ("when ready release the next lap"), 13,602 bytes.
    "outbound/round-36-lap-11.md": "70af470498f8e5a22804a2f0a5c5f331394249686d83db53717b044b574a6a5a",
    # Released 2026-10-27 on the owner's word ("release lap 13"), 11,278 bytes.
    "outbound/round-36-lap-13.md": "0580591ee6782b64422645dc00f0b7322b9422e8a9d4b37db6ef448afca40278",
    # Released 2026-10-28 on the owner's word ("Laps resume as usual: answer the
    # fork's lap 14 when it arrives"), 13,709 bytes.
    "outbound/round-36-lap-15.md": "a820ab56fd55b24b2082be4be97698b930188544d01ba8a345a7a9205cfde6f6",
    # Released 2026-10-28 on the owner's word ("if you can release after this,
    # do it"), 14,993 bytes.
    "outbound/round-36-lap-17.md": "365e5f9ab4d541060095d3ef43b43c56fc82dc4792763369f4e0ba253bf0fef9",
    # Released 2026-10-29 on the owner's word ("any downside to releasing both?
    # if not, do it"), 10,539 bytes.
    "outbound/round-37-lap-02.md": "e5f4e1d3baac1a507fb7a2f31256a45f97eaa599f855ba1aa8575a3688663218",
    # Released 2026-11-03 on the owner's word ("Release lap 4 now"), answering
    # the fork's round 37 lap 3 S9, which .28's publication waited on; 11,184 bytes.
    "outbound/round-37-lap-04.md": "11647f4de471fa759b37dfb71f8987564a288697b0a54caeb1a0ffc57738e29b",
    # Released 2026-11-03 on the owner's word ("might as well release then"):
    # 0.7.117 names .28, and our lap 4 crossed theirs; 11,230 bytes.
    "outbound/round-37-lap-05.md": "c8a4c277f5716f7bb8a698380e40d0a44e3f4a1255a81bf09dd4acb86b260781",
    # Released 2026-11-03 on the owner's word ("Do 1 and 3", the first being
    # "approve .28 and release lap 6"): our GO on .28; 23,527 bytes.
    "outbound/round-37-lap-06.md": "e5447aca2f821410c99321e32e8b424d6f6f44d32aceedc63b491511a20ab09b",
    # Released 2026-11-04 on the owner's word ("Release"), answering the fork's
    # round 38 lap 1 S5 to S12; 14,221 bytes.
    "outbound/round-38-lap-02.md": "e7e2378d6399834d6a0e341a94d9d5a2f5371173b8b3792f8be202cb23b5f1d0",
    # Released 2026-11-04 on the owner's word ("Read their lap if you haven't
    # then release lap 4"), answering the fork's round 38 lap 3; 12,203 bytes.
    "outbound/round-38-lap-04.md": "916d9559cab97686ab35bcc67e4e63eadae37a78e2acef0138085d3871c8fcf2",
    # Released 2026-11-04 on the owner's word ("Send it"), telling the fork
    # 0.7.120 names .29; 8,836 bytes.
    "outbound/round-38-lap-06.md": "581ffb30bd8c154b320ecb0713ad6a1581b6d56f8f6b18ec2fde9020cf637abe",
    # Released 2026-11-05 on the owner's word ("do it, release it"): the run on
    # .29 read, CTDB repair built, the test plan for tracks 3 and 5 proposed for
    # the fork's agreement, with the owner's words of 2026-11-05, our assumptions
    # and four questions added before it was carried (S37); 28,696 bytes.
    "outbound/round-38-lap-07.md": "4fbefba13824ff58df5541543fda33c942963141365c57775d132db92e097a17",
    # Released 2026-11-05 on the owner's word ("finish all laps between you two
    # that you can", "make it all merged"): the fork's lap 8 corrections folded
    # into the drive test, A1 refuted by both; 13,178 bytes.
    "outbound/round-38-lap-09.md": "29fffd1b1abca1de1eed6d04c0a5a2ed7aea32053bd0a29ae36182719b3e7633",
    # Released 2026-11-05 on the owner's word ("Yes do this", to the vendor
    # read): relays that answer, corrects our lap 9 counts; 9,114 bytes.
    "outbound/round-38-lap-11.md": "4055cb431e408ef62b37842dac92c10c432a40bb77f4ec7a606402946a10a8cf",
    # Released 2026-11-05 on the owner's word ("finish all laps between you two
    # that you can"; "don't wait for me make it all merged"): 0.7.121 names .30;
    # 11,399 bytes.
    "outbound/round-38-lap-13.md": "7ad6ac0bfaab9291888c0d797d1c1a7e9fe5806ad84633935a6eb1d162051baa",
    "outbound/round-38-lap-15.md": "ea1894f168c2aeb28b707f8ebf48b7a77d8af899dd49cb85d91ced8f54734fe5",
    "outbound/round-38-lap-17.md": "e57a60278125f7e16843a2fc8fdf6577ea2b66f240bb7d366bdf09d9837f6847",
    "outbound/round-39-lap-02.md": "853bf0caf9aac7ec56d8bdaf3f1860ba9661bce95d11e4fbb2a407f870c3518c",
    "outbound/round-39-lap-04.md": "1462fd544a26edcf461840e4e9e3acce2d400c5a37567fa1a1747b800626adeb",
    "outbound/round-39-lap-06.md": "fafc1d073f528d6034d157ca52137632655cf441eb0edead638d92aec1087219",
    "outbound/round-40-lap-02.md": "7ece3f8d4de8fe5bb793257482fb79214d4ec4f0caa3ad3a7117af6060fb0c1d",
    "outbound/round-40-lap-04.md": "bf0ecbb096f01d33e8fc195e5bfb04ca7487a9b555eb1d06f814b0e565c7fdf4",
    "outbound/round-41-lap-02.md": "e9b23899de81dbb5225fca17fda8b9a589cf3dff2f3a387860ed160251406b39",
    "outbound/round-41-lap-04.md": "6e907a4feda5e72c2be38d36e53e65d03ae8201fbf5443151b2e3f9f05a48346",
    "outbound/round-41-lap-06.md": "0c598faba2d49ccb85527f53611b58f1976af281da40ef88d0c5ff0ce9c42368",
    "outbound/round-42-lap-02.md": "99406eb1c0d0d715a622e6db86545632cded87b3aea96cba24c82502df451f08",
    "outbound/round-42-lap-04.md": "d3abffe104cfb92ca47aaee57786bbe140f7ea9d3f62dcef21e82df263dece61",
    "outbound/round-42-lap-06.md": "37705f65012b200e83a39ed3bedbd117df942a50152a04c02a53bb9ece9185b1",
    "outbound/round-43-lap-02.md": "63ca00bc8c06aaf272c61a488f1f0bf1014184e51ec11357dac879b2c783c02d",
    "outbound/round-43-lap-04.md": "ce1d6e8a96c8ede6531420654f9f17204d109a05aa43d13570893c9b478259f9",
    "outbound/round-43-lap-06.md": "2c07107281c88a7c9977a78bdedb15445a80d9e8abc6970e98903ebc0823568b",
    "outbound/round-44-lap-02.md": "4f18c34d9b921cdf5d40c9a8e6b9d33bc23c8d586c0c7af6d432144042a3b330",
    "outbound/round-44-lap-04.md": "0b7ecea47b7ea388dff7f0e2583d822a18bf41d6d2ad63a77515a59ef77391b3",
    "outbound/round-44-lap-06.md": "b3c432e1a4bccf3b272043e0874d5737936253dcda188482ef7f9f024c8175c7",
    "outbound/round-44-lap-08.md": "af6f8e363519e15877dd72d9ded62b3e8e57a176dae5f040d7fa90d16630c6e5",
    "outbound/round-44-lap-10.md": "079bf16fcd0b002096298427321cb902255533d5ed1cf5fbf2d14233b0114db7",
    "outbound/round-45-lap-02.md": "428bdeb1683b120514aacf1c0651edf3bc653d500978555109072dc0c64ae72f",
    "outbound/round-45-lap-04.md": "25536deb2501209c9982c99569aba1b608fe7d21362b4c8901fa3896141d3af3",
    "outbound/round-45-lap-06.md": "018442927bf9198b908aee6a87f5f9e0cc30ef5333a51d684553d7640f543eb3",
    "outbound/round-45-lap-08.md": "786b32cdbd1ea6a7dee8c55719447d4f77f115a1bb40e920d98aa40919d6a7db",
    "outbound/round-45-lap-10.md": "bc657ccb2cb47c436f7ae379fc9c01ccaa8cb0f70ef389d1a3622a9449a7d935",
    # Round 46 lap 2: the fork's lap 3 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@efa61592`), declaring this sha256 and 24,557 bytes.
    "outbound/round-46-lap-02.md": "f901b973c94e1f060240b676859b5c6a56d8d666f126868a01d0e7c442098111",
    # Round 46 lap 4: the fork's lap 5 holds it (its S2, filed byte for byte at
    # `cyanrip@288f94e2`), declaring this sha256 and 17,858 bytes.
    "outbound/round-46-lap-04.md": "748880f8f4e13fee522fba4a752c8145472de73afde1571e6bf8467cbf330ad0",
    # Round 46 lap 6: the fork's lap 7 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@115c969b`), declaring this sha256 and 13,697 bytes.
    "outbound/round-46-lap-06.md": "7dbe93a45917ee8c4b72c29ad269c7e74eaae4967f86771e85af2327fe3ec425",
    # Round 46 lap 8: the fork's lap 9 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@ed15f867`), declaring this sha256 and 43,266 bytes.
    "outbound/round-46-lap-08.md": "262501c05ca6fa641342719a478177b690ee46b735e208bd85ea727364432f0e",
    # Round 46 lap 10: the fork's lap 11 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@f372a152`), declaring this sha256 and 16,276 bytes.
    "outbound/round-46-lap-10.md": "c5b88ff3d408dd19892ed72af6f8b617765cd16d0d64cabd0389c6d4f39fbca3",
    # Round 46 lap 12: the fork's lap 13 holds it (its HANDSHAKE-PEER-VERDICT-SOURCE,
    # filed byte for byte at `cyanrip@1818bece`), declaring this sha256 and 25,236 bytes.
    "outbound/round-46-lap-12.md": "f61419836d8d8d2056c101945bc60b6f7d532e3d0f25b806f14ccf0388a2448c",
    # Round 47 lap 2: the fork's lap 3 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@2fd2b43e`), declaring this sha256 and 16,794 bytes.
    "outbound/round-47-lap-02.md": "e1e62110bbaceb95efa8c1d825003a451e47d9d3ea88a098ca7428a6e9ced682",
    # Round 47 lap 4: the fork filed it byte for byte at `cyanrip@8f181c76`
    # (2026-12-26T16:18:54Z); this is the sha256 of their copy, 26,447 bytes.
    "outbound/round-47-lap-04.md": "fe8bc589a31785d709374002d3d1f9e2710f5e1c404928e6772b34de32de6d89",
    # Round 48 lap 2: the fork's lap 3 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@0e16bd65`), declaring this sha256 and 36,297 bytes.
    "outbound/round-48-lap-02.md": "daee7b61c6e080151ec7938f73d78f7374bd3fc1fda287fa3ecd1c842dcb67a3",
    # Round 48 lap 4: the fork's lap 5 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@f104de6a`), declaring this sha256 and 20,469 bytes.
    "outbound/round-48-lap-04.md": "8f49176df0674e8bbb68be63172f6f1e01f1de50a05cbc15425e2f1d37887d8c",
    # Round 48 lap 6: the fork's lap 7 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte in its tree), declaring this sha256 and 36,066 bytes.
    "outbound/round-48-lap-06.md": "9150e572b0435574c0980068ebff814c0335847788df6af582a31fb2ff555f03",
    # Round 48 lap 8: the fork's lap 9 holds it (HANDSHAKE-INBOUND-HELD, filed
    # byte for byte at `cyanrip@f8ed89ea`), declaring this sha256 and 35,334 bytes.
    "outbound/round-48-lap-08.md": "0a954f0bf3165168cd1683cd8c62254baf9b435c01b01ed906e13af0f192f30b",
    "outbound/round-48-lap-10.md": "949ef13b593481ab6b3ed2028c570d9a24bd7f1ddf5ec38ded27d884a99a895e",
    "outbound/round-49-lap-02.md": "0e8751320f88cb4c3de0b6d6116960fb53af9fff9bf56959161a70983ffee8d6",
    # **Eighteen rows graduated from `PEER_CONFIRMED_UNPINNED` on 2026-09-27**
    # (TASKS row C8). Each value is the sha256 of our copy, and each was MEASURED
    # equal to the fork's own filed copy in their committed tree, at
    # `cyanrip@fd05b12:docs/handshake/inbound/<same name>`. A byte-identical copy
    # in the peer's tree is a measurement of what they received, the same standing
    # as a digest their lap declares, and it needed no request: their tree is
    # public, and where their source is reachable we derive rather than ask.
    # The nineteenth, round 14 lap 18, did NOT match, and stays in the ratchet with
    # the reason beside it.
    "verified/round-09-lap-08.md": "7a3b86d7316ea0f6d4126620173b5d00a7b1ba9e52ab0914e2e67ec769131ab3",
    "verified/round-09-lap-10.md": "763005ad675dc09c9f8f100058da1108ee62b10789ff6d9584a3737f0a8309ad",
    "verified/round-10-lap-02.md": "582787cb9c7883a2881b6e8933a4a6f63f9a1e2fb6e47599ab32296a61be7a8e",
    "verified/round-10-lap-04.md": "dea443d1e871506d55bc8a152641a1ca0cf194cce2842f3bb2338f180708deb5",
    "verified/round-11-lap-02.md": "6ea4fb1015196bc0a0cf11c26a486576181adfbd6610398538c800649d7873f0",
    "verified/round-12-lap-02.md": "5d00aa0a9648f4a5c5411d830458ee745e477e515708fa861f1b27a96e270b16",
    "verified/round-12-lap-04.md": "cfdea32539205b18aa5a0ebe4fe94e842adc4d4bad086423755937f405f0b9e6",
    "outbound/round-13-lap-02.md": "75bae407cb28dfeb6997f2c66bdfe1699553d87b7524e8cf9c24b5abf8d01f20",
    "outbound/round-13-lap-05.md": "aaa764a5dc77c1498af85ae74141b59a220efb5b3105ca58b1c3bc858c3e79c9",
    "verified/round-13-lap-07.md": "2eaa9b83c6f1c04ab7f82a4af6f819e89ef9ed39c8fec529fe765ed837d59276",
    "outbound/round-14-lap-02.md": "25b187c969f449c143c2f867f8f95da82da60d1bf82391d6649eace0786b288b",
    "outbound/round-14-lap-06.md": "5f9bda218273fdda4cb9d6cd4d28ae1f04f5cd86301500ed3738dcffc5ded01e",
    "outbound/round-14-lap-08.md": "8bfef77d61c956dfa30b07f5279082e0d95353cd563609ce93144a662f8eb98b",
    "outbound/round-14-lap-10.md": "96c5546864c6e749d9eafe006405dffece2441be940a6cd7bc8d4a24da063525",
    "outbound/round-14-lap-12.md": "e7343272f72caf81f2a0fc3183eb8f75bd0c58403e9c62ffff609c2d5de393cd",
    "outbound/round-14-lap-13.md": "eecafaf7057e5c5594994207eab95a3e93e947d05767dbfe3905c24549e5e1d7",
    "outbound/round-14-lap-16.md": "de58b0dce37bdd35e8eb254a6300d9ce37fa2e438f9e0915f26b1fb74b345319",
    "outbound/round-15-lap-02.md": "80c86fd4608f19afa9414860c6281b48898e336904988729be6176f5de5393fb",
    # The nineteenth, round 14 lap 18, RESTORED 2026-09-28 to the bytes we sent (the
    # maintainer's choice): ours had been revised in place at `43a33b47`, and the
    # fork's filed copy is our `2cba3912`. Every removed line is kept verbatim in
    # `docs/archive/session-log-to-2026-10-15.md` (its 2026-09-28 entry), as round 8 lap 10 was restored.
    "outbound/round-14-lap-18.md": "74635eff8f350bb1d43218d6372ea6d513aeaccce6382a6a7b11d842fe67bfe6",
    # Round 23 lap 2. **Peer-confirmed in their lap 3's `HANDSHAKE-INBOUND-HELD`**,
    # which names it at sha256 `4d1fd006...f38b8`, 18,686 bytes, read at
    # `platterpus@b5af9bec` — and their §D2 says they fetched the branch and
    # reproduced both figures rather than taking the declaration. So this file is
    # cited by two immutable records now: their lap 3 and, indirectly, ours.
    #
    # Frozen at the bytes that were SENT. As with round 20 lap 2 above, the file
    # was edited between being written and being released — the announce moved
    # HANDSHAKE-READY-TO-READ — and that is legal exactly because an unannounced
    # lap has not been sent. This row is what makes the immutability true rather
    # than stated.
    #
    # **This is also why `claude/session-omka9f` was kept** (their §D2, recorded in
    # TASKS.md): we squash-merged, so the commit they cite never became an ancestor
    # of `main`, and a branch delete plus routine `gc` would have destroyed it.
    # Since 2026-09-26 the branch is merged into `main` with a merge commit, so
    # the commit is on `main` and `tests/test_cited_commits_are_reachable.py`
    # keeps it there.
    "outbound/round-23-lap-02.md": "4d1fd006ee5dff274c32b9f715e4d2e8e95020d3699b08e81740356a66ef38b8",
    # Round 20 lap 2. **The closing lap of round 20, peer-confirmed with a git
    # blob as well as a digest.** Their lap 3 names it at sha256/16
    # `84fb47ab6b160ed0`, 17,483 bytes, and additionally quotes the blob
    # `7ff5ce4af53faf3336a85aef883783d722cfb1ea` — a second, independent identity
    # for the same bytes, which is stronger than either alone. Both re-derive here.
    #
    # Frozen at the bytes that were SENT, which is the point of this file: the lap
    # was edited once between being written and being released (the announce, which
    # moved HANDSHAKE-READY-TO-READ and finalised HANDSHAKE-FROM-COMMIT), and that
    # is legal precisely because an unannounced lap has not been sent. After the
    # flip it is immutable, and this row is what makes that true rather than said.
    "outbound/round-20-lap-02.md": "84fb47ab6b160ed0181b65db7b0e602273f7740dec7a353aa1908a1588442ca6",
    # Round 21 lap 2. Their lap 3's `HANDSHAKE-INBOUND-HELD` says they filed it
    # byte-exact, and their §0 quotes it back, so it is immutable from that moment
    # and this row is what enforces it. The bytes are the RELEASED ones, at
    # `platterpus@5aeffe9`: the announce moved three cells (the release-state
    # declaration, its note, and HANDSHAKE-FROM-COMMIT) and that is legal only
    # while a lap is unannounced. 19,968 bytes.
    #
    # **This gate caught the omission rather than a reviewer**, on the run right
    # after their lap 3 was filed: the obligation is created by THEIR file, not by
    # anything we do, so there is no step of ours that would naturally prompt it.
    # A pin that had to be remembered when the peer happens to confirm is a pin
    # that eventually is not added.
    "outbound/round-21-lap-02.md": "f6fbc01fe61efea288b1144c0f29508078164e17a2fa57a041b6aec1a5c02774",
    # Round 21 lap 4. **The closing lap of our side**, released 2026-09-18 and
    # confirmed by their lap 5 at sha256 `a0b1719d…`, blob `f1714da1…`, **52,821
    # bytes**, *"read at your `5ea3d2c` on `main`"* and re-derived on their filed
    # copy rather than taken from our message. All three values reproduce here.
    #
    # **It was revised five times while held and is frozen from the release
    # commit**, which is the whole point of the release cell: an unannounced lap has
    # not been sent, so its bytes are not yet anything anyone relies on. Their own
    # `-OBSERVED-HISTORY` records two of those intermediate readings, and the first
    # of them is what would have failed their filing had we not flagged it.
    "outbound/round-21-lap-04.md": "a0b1719db336dbcc74bd5ef4be24ee614ebb257619c14919bd0a52be274e88a6",
    # Round 22 lap 2, confirmed held by their lap 3 at this sha256, 19,775 bytes,
    # read at our `67aa051`. **The lap their §H1 is about** — it declared `yes` in
    # its header and `HELD` in its §F, because `--announce` rewrites the declaration
    # and not the prose. Frozen as sent, defect and all: a sent lap is a record of
    # what was said, and correcting it here would erase the evidence for a finding
    # we accepted. The tool now refuses that shape at release time instead.
    "outbound/round-22-lap-02.md": "206be6e101abb47188e2567460c3afd65e80e7553122adad596dd9bb8d352906",
    # Round 22 lap 4. **The closing lap, and the peer confirms holding it.** Their
    # round-22 lap 5 enumerates it in `HANDSHAKE-INBOUND-HELD` and quotes its §F
    # and "Explicitly not asking" verbatim while explaining that our close-gate
    # question did NOT reach them in it — so the bytes are cited evidence for a
    # finding on the record, in both directions. 15,283 bytes.
    "outbound/round-22-lap-04.md": "614c6115cb5a8601f746f32b579f40b3cdf717d9b542b448db71b4f7a8400e91",
    # Round 16 lap 16. **The closing lap, peer-confirmed twice over.** Their lap 17
    # names it in both line 11 (`HANDSHAKE-PEER-VERDICT-SOURCE`) and line 25
    # (`HANDSHAKE-INBOUND-HELD`) at sha256/16 `18cd6588321002ac`, 14,032 bytes,
    # *"extracted with your published reader and byte-identical to the raw copy"*.
    # Both numbers re-derive here.
    #
    # It is also the lap that closed round 16: with it filed, `--status` moved
    # round-16 to CLOSED and every one of the sixteen rounds is now shut.
    # Round 17 lap 2. **Peer-confirmed, delivered unedited, and it is the lap that
    # earned their GO.** Their lap 3 names it in both line 11
    # (`HANDSHAKE-PEER-VERDICT-SOURCE`) and line 25 (`HANDSHAKE-INBOUND-HELD`) at
    # sha256/16 `404f07b58fec5c98`, 10,785 bytes, *"extracted with your published
    # reader and byte-identical to the raw copy"*. Both numbers re-derive here, and
    # the emitter reported the same pair when it packed the envelope.
    #
    # The round closed on it at three laps: their §5 pre-commit made their lap 3 a
    # GO unless this lap reported a breaking row unhandled or named a defect in
    # `fe4d2c4`, and it did neither. A lap a peer resolves a pre-commit against is
    # one whose bytes must not move afterwards.
    # Round 18 lap 2. **Peer-confirmed twice over, and the confirmation carries the
    # byte COUNT as well as the hash — which in this round is the load-bearing half.**
    # Their lap 3 names it in line 11 (`HANDSHAKE-PEER-VERDICT-SOURCE`) and line 25
    # (`HANDSHAKE-INBOUND-HELD`) at sha256/16 `9ed8d8e4fc6e6aee`, 30,287 bytes,
    # *"extracted from the transport envelope with your published reader"*. Both
    # numbers re-derive here.
    #
    # **Why the count matters here specifically.** Round 18 turned on the difference
    # between the lap and the envelope that carries it: their §4b nearly filed the
    # envelope as the lap, which would have made their digest cover
    # `4135f0bcf1d599e6` / 31,949 bytes where ours covers these. Two sides holding
    # demonstrably different bytes under one lap number is the failure the digest
    # exists to surface, and it was caught by the size disagreeing — a hash alone
    # says *different*, a size says *different and here is roughly how*.
    #
    # It is also the lap that closed the round: their §5 declared GO and asked
    # nothing further. A lap a peer resolves a verdict against is one whose bytes
    # must not move afterwards.
    # Round 19 lap 2. **Peer-confirmed twice over, and this one was fetched from our
    # tree rather than handed over.** Their lap 3 names it in line 11
    # (`HANDSHAKE-PEER-VERDICT-SOURCE`) and line 25 (`HANDSHAKE-INBOUND-HELD`) at
    # sha256/16 `8bc901ae58b5ec6c`, 35,243 bytes, *"fetched from
    # `platterpus@87be510:docs/handshake/outbound/round-19-lap-02.md`"*. Both
    # numbers re-derive here.
    #
    # **First lap either side confirmed holding by GIT FETCH rather than by
    # transport**, which is what the 2026-09-13 rule changed — and it makes the pin
    # matter more, not less. Under hand transport the peer held a copy we could not
    # alter; under git they hold a *reference into our tree*, so an edit here would
    # silently change the artifact their verdict was cast against. The bytes are
    # frozen at what `87be510` published.
    #
    # It is also the lap their lap 3 resolved a pre-commit against: our §I said GO
    # unless they amended the tier-4 spec, and their §0 records that they did not.
    "outbound/round-19-lap-02.md": (
        "8bc901ae58b5ec6ccfb3fbdf97fceb3217541fe476aad159732c85ef6a98fd52"
    ),
    "outbound/round-18-lap-02.md": (
        "9ed8d8e4fc6e6aee70e2dc1f38bf27b70afc89b4431d6ae7ee5001fbf5b7121e"
    ),
    "outbound/round-17-lap-02.md": (
        "404f07b58fec5c982e18f8b5ef803a11c538ed0344870a2986ef72de79fdb15e"
    ),
    "outbound/round-16-lap-16.md": (
        "18cd6588321002ace694176901e6a1706bdfdf2ff7dc626bd245cd51d4515cc9"
    ),
    # Round 16 lap 14. **Peer-confirmed, delivered unedited, and the lap it
    # confirms is the one that closes the round.** Their lap 15 line 24 declares
    # holding it at sha256/16 `2503184660c83ad0`, 17,199 bytes, *"extracted with
    # your published reader and byte-identical to the raw copy"*, and their line
    # 11 quotes its `HANDSHAKE-VERDICT`. Both numbers re-derive here.
    #
    # It is also the lap their §2 leans on: our §A2 pre-authorised taking a grader
    # SHA as they name it, and they moved the grader to `9ec722e` and cited that
    # sentence back. A lap that gets acted on by the peer is one whose bytes must
    # not move afterwards.
    "outbound/round-16-lap-14.md": (
        "2503184660c83ad0f73cc3d93d6f2529f9b6464de2f2fed1e32ac0f2932fe0f2"
    ),
    # Round 16 lap 12. **Peer-confirmed, delivered unedited, and confirmed by
    # the byte COUNT as well as the hash.** Their lap 13 line 24 declares holding
    # it at sha256/16 `4a69990fac889b83`, *"extracted from your envelope with your
    # own published reader and byte-identical to the raw copy, 24,150 bytes"*, and
    # their line 11 quotes its `HANDSHAKE-VERDICT`. The file here is 24,150 bytes
    # and hashes to that value, so three independent constructions agree: their
    # reader's output, their raw upload, and this tree.
    #
    # Fourth consecutive round-16 lap of ours that went out and stayed put.
    "outbound/round-16-lap-12.md": (
        "4a69990fac889b83bc68d92232f69e7f571edb53772e19cd8ad8a7a1791aff7b"
    ),
    # Round 16 lap 10. **Peer-confirmed, and confirmed by a route no previous row
    # had.** Their lap 11 line 24 declares holding it at sha256/16
    # `c5ab86e5fedfc33c` — and says they ran **our** published reader over the
    # transport envelope and that the part it produced is byte-identical to the
    # raw upload, 44,559 bytes, *"so the filed copy is the reader's output and not
    # a hand-picked one"*.
    #
    # That is the envelope's reader validating itself from the far side, which is
    # the only place it can be validated: we can round-trip it here all day and
    # only prove our own two implementations agree. Their line 11 also quotes its
    # `HANDSHAKE-VERDICT`, so the document is confirmed twice by two constructions.
    #
    # **Redacted 2026-12-19 on the owner's word (TASKS R394)**: seven paths naming
    # the owner's home folder became `~`. Sent, held by the peer and confirmed as
    # `c5ab86e5fedfc33c7e69c7e56d112ec180e74c122bbbaf9f4ab3f9a18e233d39`; both
    # hashes are in `docs/handshake/README.md` → *The one edit*.
    "outbound/round-16-lap-10.md": (
        "744857a0903d32baaf8800b0dd65e6cfb5e8eb285f3a2e6a42296a209f613f8e"
    ),
    # Round 16 lap 7. **Peer-confirmed, delivered unedited.** Their lap 8 line 24
    # declares holding it at sha256/16 `990bb6bb7d25ee4b`, *"split with your
    # reader and its part hash verified against your manifest before filing"*, and
    # line 11 quotes its `HANDSHAKE-VERDICT`. Second consecutive round-16 lap of
    # ours that went out and stayed put.
    "outbound/round-16-lap-07.md": (
        "990bb6bb7d25ee4bc74004e54a84a62f565c9ceee28dc065a903f8cd93bd04b0"
    ),
    # Round 16 lap 5. **Peer-confirmed, and delivered without an edit** — the
    # first round-16 lap of ours that can be said of. Their lap 6 line 24 declares
    # holding it at sha256/16 `ad77e1346fd47218`, *"split with your reader and its
    # part hash verified against your manifest before filing"*, and line 11 quotes
    # its `HANDSHAKE-VERDICT`. Their lap 6 digest row 5 carries the same value, so
    # it is confirmed twice by two constructions in one document.
    #
    # This is the row lap 3's failure was supposed to buy: the lap went out, the
    # peer vouched for the bytes, and the file here still hashes to them.
    "outbound/round-16-lap-05.md": (
        "ad77e1346fd4721811a3415c3be0b303e732dcbe1986bb274f6e19ff4c792a98"
    ),
    # Round 16 lap 3. **Recorded from the PEER'S declaration, and it caught an
    # edit I had already made.** Their lap 4 line 11 quotes our lap 3 at
    # sha256/16 `47368738c317f930`; the file in this repository had moved to
    # `5ac4edf670675f0b` because I revised it TWICE after handing it over — the
    # §D4 answer, then the 0.6.42 references. §4a says a sent lap is never
    # edited, and this is the FOURTH time this project has done it.
    #
    # Restored byte-exact from `6576d14`, which is the tree whose lap 3 hashes to
    # the value they hold. Everything I had added afterwards belongs in a NEW lap
    # and is going into lap 5.
    #
    # `test_every_lap_the_peer_confirms_holding_is_pinned_or_ratcheted` found this
    # on its own, off their enumeration, before I had finished reading their lap.
    #
    # **Redacted 2026-12-19 on the owner's word (TASKS R394)**: one path naming the
    # owner's home folder became `~`. Sent, and restored, as
    # `47368738c317f9302adcc7f4f67734965f88c26a04cb71aaadd07ae7d1f69330`; both
    # hashes are in `docs/handshake/README.md` → *The one edit*.
    "outbound/round-16-lap-03.md": (
        "6bb4ae474ccfcfd8d317ef6f91862111989044651d98f5238b7e71e8ac2baf5a"
    ),
    "verified/round-08-lap-10.md": (
        "c125acd1c8a5bd2c5a2db47827998da24f6554fdab5e5937a3d5b49ea51d0898"
    ),
    "outbound/round-08-lap-02.md": (
        "e4406ff1baca686d70d5cb38c20e0a3bf56d405ff5a3e3ab74cd33f2d2fe21c5"
    ),
    "verified/round-08-lap-08.md": (
        "a2e37bcacbfaea53ffb00c4cdfc2d5c2d6c698ed79bfc0e8d262211f4915734d"
    ),
    # Round 9. Both **confirmed by the peer** rather than only recorded here:
    # cyanrip's lap 5 publishes lap 2's hash in its own digest lines and reports
    # verifying lap 4 against our envelope manifest. A pinned value the other side
    # has independently quoted is the strongest form this row takes.
    "verified/round-09-lap-02.md": (
        "e1499e25f2df98a635567285e115cefd01854b2f09270f43224bfc567697e0b0"
    ),
    "verified/round-09-lap-04.md": (
        "fb25fce0b2eb6bfe103fd505bb2c5b5329e36549842eb79f9dce13be86d95a0b"
    ),
    # **Peer-confirmed.** cyanrip's round-9 lap 7 quotes this exact value back:
    # *"your lap 6's bytes verify against the sha256 relayed in its covering
    # message: f2a866416afcc837…"*. A row the other side has independently
    # published is the strongest form this map takes.
    "verified/round-09-lap-06.md": (
        "f2a866416afcc837942dac4b94b0594107421a36da04bb6147c7aa191d28194d"
    ),
    # Round 11's closing lap, and the round-8 lap their §6 asked for, sent
    # together as one envelope (sha256 7a82572bdb9a7d17…) — the two-part shape
    # their own `make-envelope.py` fix made possible on both sides.
    #
    # `round-08-lap-18.md` is the unusual row: written 2026-08-16, never sent,
    # and sent unmodified two rounds later. It is pinned from the bytes that
    # left, which are the bytes it has always had — sending a file late does not
    # make it a new file, and back-dating or "refreshing" it would have been the
    # edit this map exists to prevent.
    "verified/round-11-lap-04.md": (
        "8688d9bbc34d6cfa1eba24d1faebbe68df174132c6c1ece638737ce8e82e6d1f"
    ),
    "verified/round-08-lap-18.md": (
        "a45d5dfd01cecac4d5841c759627ad4437782463a172d9e2cc942b4d1fadf117"
    ),
    # Round 15, laps 4-7, delivered together inside `round15lap07platterpus.md`
    # on 2026-09-04. **Peer-confirmed, and this is the map's strongest form**:
    # the fork's lap 8 `HANDSHAKE-INBOUND-HELD` states it filed all four "verified
    # against the envelope's own manifest on size and hash before anything was
    # read". Each value below is the per-part `sha256=` the envelope itself
    # carries, and the tree bytes still hash to it. (That envelope was retired from
    # the tree on 2026-10-06. `8ebabf20` last wrote it, and
    # `docs/handshake/README.md` → *Retired transport envelopes* records it.)
    #
    # **These rows are the first round-14-or-later entries in this map, and their
    # absence was not neutral.** Our lap 7 §A1 had to tell the fork that our own
    # send-record could not distinguish *written* from *sent* — because a map with
    # no rows for a round is SILENT, not negative, and silence is not "no". Three
    # laps sat unsent for two days behind that silence. Recording a send the moment
    # it is confirmed is the cheap half of the fix; `test_no_lap_is_left_unsent.py`
    # is the half that fails.
    "outbound/round-15-lap-04.md": (
        "fe2fce5ccac09ae5596851535eae5d41e3ffe9983399d861895bd9bf3d38dfef"
    ),
    "outbound/round-15-lap-05.md": (
        "6d9b7b487191b4293d446cc8e7c2a5720d953ef5b858ea40da89e4164574ff6b"
    ),
    "outbound/round-15-lap-06.md": (
        "02d31e5d29bc5d2cc012d085e383aa4a1ea7dc28c9c4f939b8c927390a239c3a"
    ),
    "outbound/round-15-lap-07.md": (
        "b8dc1c9fe828cb02b440077a4e9cc863f9f66c79e2c367847b3e8521a50d6df3"
    ),
    # Round 15 lap 9, sent BARE (no envelope — it carried no artifacts) and
    # **peer-confirmed by their lap 10**, which is the strongest form this map
    # takes: `HANDSHAKE-INBOUND-HELD: Your lap 9 … Nothing outstanding`, plus they
    # quote `HANDSHAKE-VERDICT: OPEN` from its line 6, reproduce its digest
    # `35b861f25abfa69c over 8`, and answer its §E1 at length. A lap the other side
    # has read *back* to us is delivered by any reading.
    #
    # **It sat unrecorded for a full lap, which is the defect this map exists for
    # arriving through the door marked *we fixed that*.** The rows above were added
    # on 2026-09-04 with a comment saying "recording a send the moment it is
    # confirmed is the cheap half of the fix" — and then lap 9's own confirmation
    # arrived in the very next inbound file and was not recorded. Confirmation is an
    # event in a document we file, so **reading an inbound lap is the moment to check
    # what it confirms about our outbound**, not a thing to remember later.
    "outbound/round-15-lap-09.md": (
        "a5ac94148952fc50b4f7c73d571f918497b9e83f747d371ad4c76bd98de2d6b5"
    ),
    # Round 15 lap 11, sent bare and **peer-confirmed by their lap 12**:
    # `HANDSHAKE-INBOUND-HELD: Your lap 11 ... Nothing outstanding`, and their §5
    # reproduces its digest `f685729d41cf7f5b over 10`.
    #
    # **Recorded in the same commit that read the lap confirming it**, which is
    # the rule the lap-9 row above had to be added a lap late to learn. The
    # mechanism works: this row exists because reading lap 12 included asking
    # what lap 12 confirms about our outbound.
    "outbound/round-15-lap-11.md": (
        "5273610e96f14802e3df569db78b84bc31e8ffc2c8ac146ca4561057fa78a03c"
    ),
    # Round 15 lap 13 — **the second time we edited a sent lap, and the file whose
    # docstring opens with the first time.** Sent at the value below; two commits
    # later `784543d` rewrote a paragraph of it in place (an `[INFERRED]` label
    # corrected to `[MEASURED]`) and it became `a9e53304…`, 23,602 B. Restored.
    #
    # The correction was right and the method was wrong: protocol v4 §4a says a
    # correction is a NEW LAP, and the substance survives in
    # `scripts/revert_probe.py`, this suite's docstrings and the changelog, so
    # restoring the wire bytes loses nothing but the retro-edit.
    #
    # **The value is the fork's, not ours.** Their lap 14 declares
    # `7adffe7dc8f11983…` for the copy they hold; substituting it for our drifted
    # row reproduced their whole-round digest `6044c992bfe49c41` exactly, which is
    # how the drift was found. A hash we assert about our own file proves nothing
    # about what was sent; one the peer declares does.
    "outbound/round-15-lap-13.md": (
        "7adffe7dc8f119834699962fbabde12507b22cb70bc4f4b752d209dc89d396ae"
    ),
    # Round 15 lap 15 — **the THIRD lap the unpinned window has claimed, and it was
    # caught inside the hour rather than a round later.** Recorded the moment the
    # operator said "I've sent 15", which is precisely the `SEND_BOUNDARY` event
    # below: delivery to the peer, an external fact we are told and cannot observe.
    #
    # It was already being edited when that arrived. The lap promised a fix for the
    # fork's §5 item 7 and the fix had since been made, so a revision looked
    # obviously right — §310 does permit revising an *unsent* lap, and nothing in
    # this repository knew it had gone. Restored to the bytes above before anything
    # else, and the new material became a NEW LAP (round 15, lap 16), which is what
    # v4 §4a required all along.
    #
    # The window is the same one lap 13 fell through and §A1 of lap 15 describes:
    # a hand-populated map cannot close a gap between "sent" and "somebody told us
    # it was sent". The peer-declared-hash gate added alongside it does not help
    # here either — they have not yet published a hash for this lap. What ended it
    # was being told, which is the one signal the protocol says only the operator
    # has.
    #
    # The abandoned revision survived only inside the round 15 lap 15 envelope,
    # which had been regenerated mid-edit and was committed in `eeaebd6d` carrying
    # it. When envelopes were retired from the tree (2026-10-06) it was kept, byte
    # for byte, at `outbound/superseded/round-15-lap-15-abandoned-revision.md`,
    # out of the lap sequence. The row below is unaffected: it pins the SENT bytes.
    "outbound/round-15-lap-15.md": (
        "6f201fb75568f53a352d767cf9a1223418e735eba570df25eef2518c7b38dba4"
    ),
    # Round 15 lap 16 — **the first row in this map recorded from the PEER's
    # declaration rather than from being told.** Their round-16 lap 1 opens
    # `HANDSHAKE-INBOUND-HELD: your lap 16 … sha256/16 32b393f458c4edec`, which is
    # a fact about delivery that neither of our trees can produce: they cannot hold
    # a file they were not sent.
    #
    # So the three-failure sequence above ends differently here. Laps 13 and 15 were
    # caught by a digest mismatch and by the operator saying so; this one was pinned
    # *because the peer said they had it*, and the value below is theirs, verified
    # byte-for-byte against ours rather than assumed to agree. That is the strongest
    # form of evidence this protocol has for "sent" — and it is still retrospective,
    # which is the whole of their round-16 §B and our §G question.
    "outbound/round-15-lap-16.md": (
        "32b393f458c4edeca455ef10acab7fff4c55246dd8092c1a93bd9ce0a9bd1ad6"
    ),
}

#: **The boundary this map records, and it was wrong in both directions in 48 hours.**
#:
#: The docstring above used to say a row is recorded *"at the moment we hand the file
#: to the operator"*. That is the wrong event, and both failures are on the record:
#:
#: * **Lap 6** — treated as not-yet-sent and edited in place. It *had* gone. The fix
#:   was a correction lap (round-9 lap 8 §E), not an edit, and the edit had already
#:   happened by then.
#: * **Lap 8** — pinned at hand-over, so this map asserted the fork held bytes they
#:   had never seen. The row was removed rather than corrected: it was never a send,
#:   so there was nothing to freeze. Its absence here is not an oversight.
#:
#: The concept neither spec has: **"handed to the operator" and "delivered to the
#: peer" are different events, and only the operator can tell them apart.** v4 §4a
#: makes `RECEIVED` claimable only by the recipient for exactly this reason, then
#: leaves `SENT` to the sender — the one party who cannot observe it.
#:
#: So: **a row goes in when the operator confirms the file has gone to the peer**,
#: not when we hand it over. That is an external fact we are told, never a judgement
#: we make — which is what separates this from the fork's round-9 §A, where a
#: convenient definition of `SENT` was invented in the very file about to break the
#: rule. Ours was unexamined rather than invented; it produced the same false record.
SEND_BOUNDARY: str = "operator-confirmed delivery to the peer, not hand-over"

#: Rows whose full hash we do not hold — only the 16-char prefix a manifest
#: published.
#:
#: **Empty, and that is the goal state.** It held two rows for one lap, recorded
#: from prefixes rather than left unguarded, because a prefix is still a check and
#: refusing to record one would have left the file unguarded entirely. Both were
#: promoted the moment the full values were computed. Keep it empty.
PREFIX_ONLY: frozenset[str] = frozenset()

HANDSHAKE: Path = REPO_ROOT / "docs" / "handshake"


def _digest(relative: str) -> str:
    return hashlib.sha256((HANDSHAKE / relative).read_bytes()).hexdigest()


def _round_digest() -> ModuleType:
    """`scripts/round_digest.py`, by path: it holds the one reader of the ledger."""
    name = "round_digest"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(
        name, REPO_ROOT / "scripts" / "round_digest.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses needs it importable
    spec.loader.exec_module(module)
    return module


def _as_exchanged(relative: str, actual: str) -> set[str]:
    """The hashes `relative`'s bytes stand for: its own, and, for a record the
    2026-12-19 redaction edited that is still exactly the edited file, the hash
    it had before, which is what was sent and what the peer holds or held."""
    before, after = _round_digest().redactions().get(relative, ("", ""))
    return {actual, before} if before and actual == after else {actual}


#: The records the 2026-12-19 redaction edited, measured that day: twelve.
MIN_REDACTED_RECORDS: Final[int] = 12


def test_every_redacted_record_is_still_exactly_its_edit() -> None:
    """A ledger row is honoured only while the file hashes to its hash after.
    So this is the immutability check for every edited record, ours and theirs
    alike, and the floor keeps an unread ledger from passing it."""
    ledger = _round_digest().redactions()
    assert len(ledger) >= MIN_REDACTED_RECORDS, (
        f"the ledger in docs/handshake/README.md reads {len(ledger)} rows; the "
        f"redaction of 2026-12-19 edited {MIN_REDACTED_RECORDS}"
    )
    for relative, (before, after) in sorted(ledger.items()):
        assert before != after, relative
        assert _digest(relative) == after, (
            f"{relative} was redacted to {after[:16]}… and now hashes to "
            f"{_digest(relative)[:16]}…: an edit after the redaction (protocol v4 §4a)"
        )


def test_every_pin_of_a_redacted_lap_is_its_hash_after() -> None:
    """A redacted lap of ours keeps one pin, at the edited bytes; the sent bytes'
    hash lives in the ledger, so the two cannot drift apart unnoticed."""
    ledger = _round_digest().redactions()
    pinned = sorted(set(SENT_LAPS) & set(ledger))
    assert pinned, "no pinned lap is in the ledger; two were on 2026-12-19"
    for relative in pinned:
        assert SENT_LAPS[relative] == ledger[relative][1], relative


def test_there_are_sent_laps_to_check() -> None:
    """Floor. An empty map passes every assertion below by having nothing to do."""
    assert len(SENT_LAPS) >= 5, f"only {len(SENT_LAPS)} sent lap(s) pinned"


@pytest.mark.parametrize("relative", sorted(SENT_LAPS))
def test_a_sent_lap_still_hashes_to_what_was_sent(relative: str) -> None:
    """The whole file, in one line per lap.

    A failure here means one of two things and both need a person: either the file
    was edited after it was sent — which is the v4 §4a violation — or the pinned
    value is wrong, which is the same problem wearing the other hat. **Neither is
    fixed by updating the constant**; the fix is to restore the file, and to issue
    a *new lap* saying what it corrects.
    """
    path = HANDSHAKE / relative
    assert path.exists(), f"{relative} is pinned as sent but is not in the tree"

    actual = _digest(relative)
    expected = SENT_LAPS[relative]
    if relative in PREFIX_ONLY:
        assert actual.startswith(expected[:16]), (
            f"{relative} was sent as {expected[:16]}… and now hashes to "
            f"{actual[:16]}… — a sent lap is frozen (protocol v4 §4a). Restore it "
            "and issue a new lap that says what it corrects; do NOT edit this "
            "constant."
        )
        return
    assert actual == expected, (
        f"{relative} was sent as {expected[:16]}… and now hashes to {actual[:16]}… "
        "— a sent lap is frozen (protocol v4 §4a). Restore it and issue a new lap "
        "that says what it corrects; do NOT edit this constant."
    )


def test_the_restored_lap_10_is_the_copy_the_fork_verified() -> None:
    """Named separately because it is the incident, not just a row.

    The fork holds `c125acd1…`; their round-9 lap 3 §C asked us to restore rather
    than re-issue, *"since re-issuing changes which bytes are canonical"*. This
    asserts the restore landed and stays landed — the same discipline as proving a
    revert applied before believing the test run that follows it.
    """
    assert (
        _digest("verified/round-08-lap-10.md")
        == SENT_LAPS["verified/round-08-lap-10.md"]
    )


def test_no_pinned_lap_is_missing_its_prefix_marker() -> None:
    """The `PREFIX_ONLY` set must name real rows, or it is silently weakening one.

    A stale name here would let a full-hash row degrade to a prefix comparison
    without anyone choosing that — the exemption list quietly widening, which is
    the failure mode every allowlist in this repository is written against.
    """
    unknown = PREFIX_ONLY - set(SENT_LAPS)
    assert not unknown, f"PREFIX_ONLY names rows that are not pinned: {sorted(unknown)}"
    for relative in PREFIX_ONLY:
        assert len(SENT_LAPS[relative]) >= 16, relative


# ---------------------------------------------------------------------------
# WHAT THE PEER SAYS IT HOLDS — the half `SENT_LAPS` could not see.
#
# `SENT_LAPS` is populated by hand when we learn a lap went out, and we usually
# learn that from the peer's NEXT lap. That leaves a window in which a sent lap
# is unpinned and editable, and on 2026-09-06 a lap was edited inside it: round 15
# lap 13, sent at `7adffe7d…`, rewritten two commits later, caught only because
# the fork's lap 14 declared the hash they hold and our whole-round digest came
# out `1e91b168…` against their `6044c992…` — SAME COUNT, DIFFERENT HASH, over
# thirteen laps that were otherwise identical.
#
# So the obligation is DERIVED from the inbound artifacts instead of remembered:
# a peer lap that names one of our laps in `HANDSHAKE-INBOUND-HELD` or
# `HANDSHAKE-PEER-VERDICT-SOURCE` is the operator-independent evidence of the very
# event `SEND_BOUNDARY` describes, and it is sitting in this repository already.
# ---------------------------------------------------------------------------

#: The two header fields that describe **our** laps from the peer's side. Scoped to
#: these rather than to the whole document on purpose: body prose cites laps in both
#: directions, and a match there would attribute their laps to us.
_PEER_FIELDS: Final[tuple[str, ...]] = (
    "HANDSHAKE-INBOUND-HELD",
    "HANDSHAKE-PEER-VERDICT-SOURCE",
)

#: `round-15-lap-13.md`, and the brace form their lap 8 uses for a run of ours
#: (`round-15-lap-0{4,5,6,7}.md`). The brace form is not decoration — it names four
#: laps, and a plain-only parser would silently see none of them.
_LAP_REF: Final[re.Pattern[str]] = re.compile(r"round-(\d{1,2})-lap-(\d{1,2})\.md")
_LAP_BRACE: Final[re.Pattern[str]] = re.compile(
    r"round-(\d{1,2})-lap-(\d*)\{([\d,]+)\}\.md"
)

#: A 16-to-64 character hex run: the peer publishes both truncated and full digests.
_HEX: Final[re.Pattern[str]] = re.compile(r"\b([0-9a-f]{16,64})\b")


def _our_lap_path(name: str) -> Path | None:
    """Where one of our laps lives, or ``None`` if we hold no such file.

    Ours land in `outbound/` or `verified/` depending on the round; where a lap is
    filed is local bookkeeping, so both are searched (the same reasoning
    `handshake.round_status` gives for reading our verdict across both).
    """
    for prefix in ("outbound", "verified"):
        candidate = HANDSHAKE / prefix / name
        if candidate.is_file():
            return candidate
    return None


def _peer_references() -> list[tuple[str, str, list[str]]]:
    """``(inbound lap, our lap filename, hashes declared FOR THAT LAP on that line)``.

    One entry per (peer lap, lap of ours it names). The hash list is usually empty —
    most laps name what they hold without publishing a digest for it.

    **Hashes are scoped POSITIONALLY to the lap they follow, and that is the whole
    substance of this function.** The first version collected every hex run on the
    line and handed the same list to every lap the line mentioned, with a comment
    arguing it was safe: *"ANY, not ALL: a line may carry digests for several
    artifacts, so the question is whether ours is among them."* That reasoning holds
    while a field names **one** lap of ours plus unrelated files. It breaks the
    moment a field names **two of our laps and publishes a digest for only one**.

    Round 21 lap 5 did exactly that, correctly and unambiguously, in two fields:
    ``HANDSHAKE-PEER-VERDICT-SOURCE`` cites our lap 4 as the live source and then
    explains that the **superseded** source was our lap 2, quoting lap 2's sha256.
    All-to-all pairing therefore claimed the peer declared lap 2's digest *for our
    lap 4*, and the test failed with *"either the file was edited after it was sent
    … or the peer is holding different bytes"* — **about a file neither side had
    touched.**

    Two reasons this mattered more than a red suite. The failure is a **false
    alarm on an immutability gate**, and its own message instructs a destructive
    remedy — *"restore ours from the commit that sent it"* — so following it would
    have overwritten a correct lap. And it is the same shape the fork had just
    fixed on their side of the same field: **one field carrying two subjects, read
    by something that cannot tell which value belongs to which.** Theirs was in the
    writer; ours is in the reader.

    Scoping rule: a hash belongs to the nearest lap reference **at or before** it.
    Hashes preceding every reference are attributed to nothing, which is correct —
    an unattributed digest is not evidence about any particular lap. A line naming
    exactly one lap is unchanged by this, so the lap-14 case (our lap plus a digest
    for ``fullacceptance.txt``) still works the way its comment describes.
    """
    out: list[tuple[str, str, list[str]]] = []
    for path in sorted(HANDSHAKE.glob("inbound/round-*-lap-*.md")):
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.split(":", 1)[0] not in _PEER_FIELDS:
                continue
            out += [(path.name, name, hashes) for name, hashes in _on_line(line)]
    return out


def _on_line(line: str) -> list[tuple[str, list[str]]]:
    """``(our lap filename, hashes declared for it)`` for one field line.

    **A repeated mention of the SAME lap is one subject, not two** (round 25,
    2026-09-23). The fork's round 25 lap 3 wrote `round-25-lap-02.md` — `GO`,
    sha256 `3ae11ad1…`, …, *filed byte-exact as*
    `docs/handshake/inbound/round-25-lap-02.md`. *We also hold your standing
    status … (sha256 `f7510382…`)*. The second mention is where they filed their
    copy. Positional scoping read it as a new subject and gave it the standing
    status's hash, and the immutability gate then reported our untouched lap 2 as
    edited after sending, and told the reader to restore it. That is the false
    alarm the docstring above describes, through a new door. The fork fixed the
    same shape in their own audit in the same lap (their lap 3 §F): a dash read as
    the end of a clause. So hashes stay scoped to the nearest reference before
    them, and every mention of one lap POOLS its hashes. An unrelated hash in the
    pool cannot make a wrong declaration pass: the check needs one declared hash
    to equal our bytes, and only our lap's own digest can.
    """
    # (start offset, our-lap filename) for every reference, in line order.
    spans: list[tuple[int, str]] = [
        (m.start(), f"round-{int(m.group(1)):02d}-lap-{int(m.group(2)):02d}.md")
        for m in _LAP_REF.finditer(line)
    ]
    for m in _LAP_BRACE.finditer(line):
        rnd, stem, group = m.group(1), m.group(2), m.group(3)
        spans += [
            (m.start(), f"round-{int(rnd):02d}-lap-{int(stem + d):02d}.md")
            for d in group.split(",")
        ]
    spans.sort()
    hits = [(m.start(), m.group(1)) for m in _HEX.finditer(line)]
    pooled: dict[str, list[str]] = {}
    for index, (start, name) in enumerate(spans):
        end = spans[index + 1][0] if index + 1 < len(spans) else len(line)
        pooled.setdefault(name, []).extend(h for at, h in hits if start <= at < end)
    return list(pooled.items())


def test_a_repeated_mention_of_one_lap_is_one_subject() -> None:
    """Round 25 lap 3's shape: our lap named, then named again as their filing
    path, then a different artifact's hash. The lap's own hash must be among the
    ones attributed to it, and the line must yield ONE entry for it."""
    ours = "3ae11ad1d4e3f7f2a18d83f329409c05c81a38a8cdec428b8ce117d8c64f852c"
    line = (
        "HANDSHAKE-INBOUND-HELD: `round-25-lap-02.md` — `GO`, sha256 "
        f"`{ours}`, 15,042 bytes, filed byte-exact as "
        "`docs/handshake/inbound/round-25-lap-02.md`. We also hold your standing "
        "status (sha256 `f7510382dab187f0…`, 43,724 bytes)."
    )
    entries = _on_line(line)
    assert [name for name, _ in entries] == ["round-25-lap-02.md"], entries
    assert ours in entries[0][1], entries
    # And different laps on one line still keep their own hashes apart.
    two = (
        "HANDSHAKE-PEER-VERDICT-SOURCE: `round-21-lap-04.md`, and the superseded "
        "`round-21-lap-02.md` at sha256 `aaaaaaaaaaaaaaaa`"
    )
    by_name = dict(_on_line(two))
    assert by_name["round-21-lap-04.md"] == [] and by_name["round-21-lap-02.md"] == [
        "aaaaaaaaaaaaaaaa"
    ]


#: Laps the peer says it holds whose sent bytes were never independently attested.
#:
#: **A ratchet, and deliberately not a set of `SENT_LAPS` rows.** Pinning today's
#: bytes for these would assert a byte-identity nobody measured — the same objection
#: `SENT_OUTSIDE_THE_ENVELOPE` states in its own docstring, and asserting it here
#: would put the unmeasured claim inside the guard that exists to refuse them.
#:
#: A row leaves this set the moment a peer lap declares a digest for it, which is a
#: measurement rather than an assertion; that is exactly how lap 13 graduated. The
#: set may SHRINK and must never grow: a new send is pinned in `SENT_LAPS` when the
#: operator confirms it, and if it reaches this set instead, the window it names has
#: claimed another lap.
#: EMPTY since 2026-09-28: all nineteen graduated, eighteen by measurement against
#: the fork's filed copies and round 14 lap 18 by restoring the bytes we sent.
PEER_CONFIRMED_UNPINNED: Final[frozenset[str]] = frozenset()


def test_a_hash_the_peer_DECLARES_for_our_lap_matches_our_copy() -> None:
    """The strongest check available, and it costs nothing: they already published it.

    A hash we compute over our own file proves the file is internally consistent and
    says nothing about what was sent. A hash the **peer** declares for the copy they
    hold is an independent witness, and seven of them are sitting in `inbound/`.

    This is the check that would have caught the lap-13 drift the moment lap 14
    arrived, instead of when someone thought to recompute a whole-round digest.
    """
    checked = 0
    for source, name, hashes in _peer_references():
        if not hashes:
            continue
        path = _our_lap_path(name)
        if path is None:
            continue  # a lap of theirs, or one we never filed — not our identity
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        # The peer declared the hash of the bytes they received; for a lap the
        # 2026-12-19 redaction edited, that is the ledger's hash before.
        held = _as_exchanged(f"{path.parent.name}/{name}", actual)
        # ANY, not ALL: a line may carry digests for several artifacts (lap 14
        # publishes one for our lap and one for `fullacceptance.txt`), so the
        # question is whether ours is among them.
        assert any(mine.startswith(h) for mine in held for h in hashes), (
            f"{source} declares {hashes} for our {name}, and our copy hashes to "
            f"{actual[:16]}…. Either the file was edited after it was sent — which "
            "protocol v4 §4a forbids, a correction being a NEW LAP — or the peer is "
            "holding different bytes. Restore ours from the commit that sent it "
            "before deciding it is theirs."
        )
        checked += 1
    # FLOOR. Every clause above is skippable, so a parser that stopped matching
    # would pass this test by examining nothing — the failure mode this suite is
    # built around.
    assert checked >= 5, (
        f"only {checked} peer-declared hash(es) checked; the inbound record carried "
        "seven when this was written, so the extractor has probably stopped matching"
    )


def test_every_lap_the_peer_confirms_holding_is_pinned_or_ratcheted() -> None:
    """No lap of ours is both known-sent and silently unguarded.

    The peer naming our lap is evidence of delivery that does not depend on anyone
    remembering to record it — which is what makes it a gate rather than a habit.
    """
    named = {
        f"{path.parent.name}/{name}"
        for _, name, _ in _peer_references()
        if (path := _our_lap_path(name)) is not None
    }
    assert len(named) >= 20, (
        f"only {len(named)} lap(s) of ours found in the peer's held/verdict fields; "
        "33 resolved when this was written, so the extractor has probably broken"
    )
    unguarded = sorted(named - set(SENT_LAPS) - PEER_CONFIRMED_UNPINNED)
    assert not unguarded, (
        "the peer says it holds these laps of ours and nothing freezes them: "
        f"{unguarded}. Pin each in SENT_LAPS at the bytes that were sent. Do NOT "
        "add them to PEER_CONFIRMED_UNPINNED — that set is a ratchet over laps "
        "predating this check and may only shrink."
    )


def test_the_unpinned_ratchet_names_only_real_unpinned_laps() -> None:
    """A ratchet that names a pinned or non-existent lap is quietly weakening itself.

    Both directions matter: a row that no longer exists is dead weight that makes the
    set look larger than the debt, and a row also in `SENT_LAPS` is an exemption for
    something already guarded — which would let the real row be deleted unnoticed.
    """
    for relative in sorted(PEER_CONFIRMED_UNPINNED):
        assert (HANDSHAKE / relative).is_file(), (
            f"{relative} is ratcheted as unpinned but no such file exists"
        )
        assert relative not in SENT_LAPS, (
            f"{relative} is BOTH pinned and ratcheted as unpinned — remove it from "
            "PEER_CONFIRMED_UNPINNED; the ratchet shrinks, and this is a shrink"
        )
