"""CUETools' ``Syndrome2Parity``, ported for a CTDB submission's ``parity`` (TASKS R43).

**The oracles, and why each.** CTDB's own stored ``parity`` for an entry we hold
could not be read: the live ``lookup2.php`` answers ``Invalid version`` to
``version=1`` (2026-12-16), the only version whose answer carries it, and the old
``lookup.php`` is gone (404). So:

1. **CUETools' own test vectors** (``gchudov/cuetools.net@f2ec33486c23:
   CUETools/CUETools.TestParity/CDRepairDecodeTest.cs:71-76,120-128``): the
   syndromes of a generated image (``encodeSyndrome``, 16 syndromes for its first
   4 columns) and the first 64 bytes of ``Syndrome2Parity`` of them at npar 8 and
   16 (``encodeParity[8]``, ``[16]``). Byte for byte.
2. **The definition, written without the solve**: ``parity_to_syndromes`` is
   CUETools' ``Parity2Syndrome`` sum, so ``parity -> syndromes`` must give back the
   syndromes the parity came from, for any column.
3. **A pre-registered prediction** for the real submission: the ``parity`` a
   confirmation of entry 32115 must carry, from the entry's own ``syndrome``
   attribute (``tests/fixtures/ctdb_lookup_police_classics.xml``). CTDB compares
   it with its stored value (``submit2.php:141-142``) at the owner's real
   submission, R43's acceptance step 4.
"""

from __future__ import annotations

import base64
import struct
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.adapters.ctdb_client import parse_lookup_response
from platterpus.ctdb.syndrome_parity import (
    MAX_NPAR,
    parity_to_syndromes,
    syndromes_to_parity,
)

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"

#: CDRepairDecodeTest.cs:71, the first 4 columns' 16 syndromes, row by row.
_ENCODE_SYNDROME: Final[str] = (
    "DP5e7sS+kHjtAEb/o599As2tA3puoW+wuWA5hT1cZxCBRs0bU7Ow3jyLb97/pW1Yjt6H3pph7zKa"
    "+hFsT6Wct1r7IciaQ8QUhvzxCof3sJEnJZERL/LnLGrfbjkmdw6wZ0PJjSD5cmwGKFvLpslT/OYw"
    "c5M3fbmmFmVDJWRvQdE="
)
#: CDRepairDecodeTest.cs:75-76.
_ENCODE_PARITY: Final[dict[int, str]] = {
    8: "jvR9QJ1cSWpqbyP0I0tBrBkQRjCDTDDQkttZGj14ROvsXyg+AnnxVKxL7gwLZbrQmTw5ZPps1Q3744g94qaOOQ==",
    16: "gwln1GxlYWH/Jn74PreMLv4aFF2glkScSWVFlxMBx94v5D3/3wPx+2guRLquED0s9tOFikPLiSnAv0Xq8aIQ6Q==",
}


def _columns() -> list[list[int]]:
    """``Syndrome2Bytes`` of a [4, 16] array is npar-major: word ``i*4 + j``."""
    words = struct.unpack("<64H", base64.b64decode(_ENCODE_SYNDROME))
    return [[words[i * 4 + j] for i in range(16)] for j in range(4)]


@pytest.mark.parametrize(("npar", "columns"), [(8, 4), (16, 2)])
def test_cuetools_own_vectors_byte_for_byte(npar: int, columns: int) -> None:
    """``Convert.ToBase64String(Syndrome2Parity(GetSyndrome(n)), 0, 64)``: the first
    64 bytes are ``columns`` whole columns of ``npar`` parity words each."""
    out = b"".join(
        struct.pack(f"<{npar}H", *syndromes_to_parity(column[:npar]))
        for column in _columns()[:columns]
    )
    assert len(out) == 64, "floor: the comparison covers all 64 bytes"
    assert base64.b64encode(out).decode() == _ENCODE_PARITY[npar]


@given(st.lists(st.integers(0, 0xFFFF), min_size=1, max_size=MAX_NPAR))
def test_parity_gives_back_the_syndromes_it_came_from(syndromes: list[int]) -> None:
    parity = syndromes_to_parity(syndromes)
    assert len(parity) == len(syndromes)
    assert parity_to_syndromes(parity, len(syndromes)) == tuple(syndromes)


def test_all_zero_syndromes_are_all_zero_parity() -> None:
    """A column with nothing to correct: every Forney numerator is zero."""
    assert syndromes_to_parity([0] * 8) == (0,) * 8


@given(
    st.lists(st.one_of(st.integers(), st.booleans(), st.none(), st.text()), max_size=20)
)
def test_it_raises_only_value_error_and_only_for_a_bad_column(
    values: list[object],
) -> None:
    try:
        syndromes_to_parity(values)  # type: ignore[arg-type]  # the property feeds anything
    except ValueError:
        good = 1 <= len(values) <= MAX_NPAR and all(
            type(v) is int and 0 <= v <= 0xFFFF for v in values
        )
        assert not good, values


def test_the_parity_a_confirmation_of_entry_32115_must_carry() -> None:
    """Pre-registered (TASKS R43, step 4): CTDB stores entry 32115's ``parity``
    beside its ``syndrome`` from the same submission (``submit2.php:201,215``),
    and a confirmation's must equal it. Ours is the entry's own first 8 syndromes
    through the port; only the real submission can check it against CTDB's."""
    lookup = parse_lookup_response(
        (_FIXTURES / "ctdb_lookup_police_classics.xml").read_bytes()
    )
    (entry,) = [e for e in lookup.entries if e.entry_id == "32115"]
    assert len(entry.syndrome) == 16, "floor: the entry's 16 syndromes were read"
    parity = syndromes_to_parity(entry.syndrome[:8])
    sample = base64.b64encode(struct.pack("<8H", *parity)).decode()
    assert sample == "mqsC0EWeKyMa4BDljeNiig=="
