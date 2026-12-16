# SPDX-License-Identifier: GPL-3.0-only
"""The ``parity`` value of a CTDB submission: CUETools' ``Syndrome2Parity`` (TASKS R43).

**What it is for.** A CTDB submission (``ctdb/submission.py``) carries, beside the
CRCs, a short sample of the disc's recovery data: the 8 parity words of the first
column, base64 (``form.Add("parity", Convert.ToBase64String(ParityToSyndrome.
Syndrome2Parity(verify.AR.GetSyndrome(8, 1, offset))))``,
``gchudov/cuetools.net@f2ec33486c23:CUETools.CTDB/CUEToolsDB.cs:384``). The server
stores it and, for a confirmation, refuses one whose value differs from the
entry's stored one (``parity mismatch``, the CTDB server's ``submit2.php:141-142``).
We hold the syndromes already (:mod:`platterpus.ctdb.syndromes`); this module turns
a column's syndromes into that parity form. It is the one new piece of arithmetic
submission needs.

**What the two forms are.** For one column, the ``npar`` syndromes ``S_x`` and the
``npar`` parity words ``p_j`` describe the same thing, related by (CUETools'
``Parity2Syndrome``, ``CUETools.Parity/Parity2Syndrome.cs:90-117``)::

    S_x = sum over j of  p_j * alpha**(-(j + 1) * x)      for x = 0 .. npar-1

:func:`parity_to_syndromes` is that sum. :func:`syndromes_to_parity` solves it the
other way: CUETools treats the ``npar`` parity positions as known erasures and runs
Forney's formula over them (``Parity2Syndrome.cs:22-40`` builds the erasure locator
and its derivative once per ``npar``; ``:119-189`` is the per-column solve). It is
ported here step for step, in the field of :mod:`platterpus.ctdb.gf16` (CUETools'
``Galois16``, polynomial ``0x1100B``, ``CUETools.Parity/Galois.cs:550-559``), with
CUETools' helpers named where they are used:

* ``mulExp(a, b) = a * alpha**b`` (``Galois.cs:121-124``);
* ``toLog`` maps 0 to -1, the log of "nothing" (``:164-178``);
* ``gfdiff`` is the formal derivative in characteristic 2: odd powers kept, even
  powers dropped (``:206-221``);
* ``gfsubstitute(p, v, n)`` evaluates a log-form polynomial at ``alpha**v``
  (``:238-249``);
* ``gfconv(a, b, n)`` multiplies two log-form polynomials, keeping ``n`` terms
  (``:256-276``).

Every exponent is reduced modulo 65535, which is what CUETools' ``(pow & max) +
(pow >> 16)`` fold and its doubled ``ExpTbl`` do (``Galois.cs:23-36``).

**How we know it is right.** Three independent checks in
``tests/test_ctdb_syndrome_parity.py``: CUETools' own published test vectors
(``CUETools/CUETools.TestParity/CDRepairDecodeTest.cs:71-76,120-128``, ``encodeSyndrome``
to ``encodeParity[8]`` and ``[16]``, byte for byte); the round trip through
:func:`parity_to_syndromes`, which is the definition above and shares no code
with the solve; and a never-raises property. CTDB's own stored ``parity`` for a
real entry could not be read to compare with: the live ``lookup2.php`` refuses
``version=1`` (``Invalid version``, 2026-12-16), the only version that returns it
(``lookup2.php:134`` in the 2016 server source), and the older ``lookup.php`` is
gone (404). The first real confirmation is where the server compares it (TASKS
R43's acceptance, step 4).

Pure Python, no numpy, no I/O: a submission needs one column, 8 words. Raises
only ``ValueError``, for an input that is not 1 to 16 words of 16 bits.
"""

from __future__ import annotations

from collections.abc import Sequence
from functools import lru_cache
from typing import Final

from platterpus.ctdb.gf16 import EXP, LOG, ORDER

#: CUETools' ``AccurateRipVerify.maxNpar`` (``CUETools.AccurateRip/AccurateRip.cs:16``):
#: the most syndromes a column has.
MAX_NPAR: Final[int] = 16

#: The log of zero in CUETools' log-form polynomials (``Galois.cs:168``).
_NONE: Final[int] = -1


def _mul_exp(value: int, power: int) -> int:
    """``value * alpha**power`` (CUETools' ``mulExp``)."""
    return 0 if value == 0 else EXP[(LOG[value] + power) % ORDER]


def _to_log(values: Sequence[int]) -> list[int]:
    """Each value's log, -1 for zero (CUETools' ``toLog``)."""
    return [_NONE if v == 0 else LOG[v] for v in values]


def _derivative(poly: Sequence[int]) -> list[int]:
    """The formal derivative of a log-form polynomial (CUETools' ``gfdiff``).

    In characteristic 2, ``d/dx x**k`` is ``x**(k-1)`` for odd ``k`` and 0 for
    even ``k``, so the coefficient of ``x**i`` in the result is the input's
    ``x**(i+1)`` coefficient when ``i`` is even, and nothing when it is odd.
    """
    return [poly[i + 1] if i % 2 == 0 else _NONE for i in range(len(poly) - 1)]


def _evaluate(poly: Sequence[int], point: int) -> int:
    """The log of ``poly(alpha**point)``, -1 for zero (CUETools' ``gfsubstitute``)."""
    total = 0
    if point != _NONE:
        for power, coefficient in enumerate(poly):
            if coefficient != _NONE:
                total ^= EXP[(coefficient + point * power) % ORDER]
    return _NONE if total == 0 else LOG[total]


def _multiply(a: Sequence[int], b: Sequence[int], terms: int) -> list[int]:
    """``a * b`` in log form, the first ``terms`` coefficients (CUETools' ``gfconv``)."""
    product = [0] * terms
    for i, log_a in enumerate(a):
        if log_a == _NONE:
            continue
        for j in range(min(len(b), terms - i)):
            if b[j] != _NONE:
                product[i + j] ^= EXP[(log_a + b[j]) % ORDER]
    return _to_log(product)


@lru_cache(maxsize=MAX_NPAR)
def _erasure_tables(npar: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """The erasure locator over positions ``0..npar-1``, and its derivative, in log
    form: CUETools' ``InitTables`` (``Parity2Syndrome.cs:22-40``), made once per
    ``npar``. The locator is ``prod over i of (1 + alpha**i * x)``."""
    locator = [0] * (npar + 1)
    locator[0] = 1
    for position in range(npar):
        for x in range(npar, 0, -1):
            locator[x] ^= _mul_exp(locator[x - 1], position)
    in_log = _to_log(locator)
    return tuple(in_log), tuple(_derivative(in_log))


def _checked(values: Sequence[int]) -> list[int]:
    """``values`` as a list of 16-bit words, or ``ValueError`` saying why not."""
    words = list(values)
    if not 1 <= len(words) <= MAX_NPAR:
        raise ValueError(f"a column has 1 to {MAX_NPAR} words, not {len(words)}")
    for word in words:
        if isinstance(word, bool) or not isinstance(word, int):
            raise ValueError(f"{word!r} is not a 16-bit word")
        if not 0 <= word <= 0xFFFF:
            raise ValueError(f"{word} is not a 16-bit word")
    return words


def syndromes_to_parity(syndromes: Sequence[int]) -> tuple[int, ...]:
    """One column's parity words from its ``npar`` syndromes (``Syndrome2Parity``).

    ``npar`` is ``len(syndromes)``; a submission's ``parity`` uses the first 8.
    Port of ``Parity2Syndrome.cs:119-189``: shift the syndromes by ``npar`` zero
    symbols, multiply by the erasure locator to get Forney's evaluator, then each
    erased position's value is the evaluator over the locator's derivative at that
    position (with CUETools' extra ``+ii`` for its syndrome convention, ``:183``).
    The result lands in reverse order, ``parity[npar - 1 - ii]`` (``:187``).
    ``ValueError`` for anything that is not 1 to 16 words of 16 bits.
    """
    words = _checked(syndromes)
    npar = len(words)
    locator, derivative = _erasure_tables(npar)
    # Advance the syndrome by npar zeroes, for the npar erased parity symbols
    # (`:121-133`): coefficient i+1 is S_i * alpha**(npar * i), 0 left as -1.
    shifted = [_NONE] * (npar + 1)
    for i, word in enumerate(words):
        if word != 0:
            shifted[i + 1] = (LOG[word] + npar * i) % ORDER
    evaluator = _multiply(locator, shifted, npar + 1)
    parity = [0] * npar
    for ii in range(npar):
        point = ORDER - ii  # alpha**-ii, the inverse of erased position ii
        denominator = _evaluate(derivative, point)
        numerator = _evaluate(evaluator, point)
        if numerator == _NONE:
            continue  # parity[npar - 1 - ii] stays 0
        power = numerator + ii + ii + ORDER - denominator
        parity[npar - 1 - ii] = EXP[power % ORDER]
    return tuple(parity)


def parity_to_syndromes(parity: Sequence[int], npar: int) -> tuple[int, ...]:
    """The first ``npar`` syndromes of a column's parity words (``Parity2Syndrome``).

    ``S_x = sum over j of p_j * alpha**(-(j + 1) * x)`` (``Parity2Syndrome.cs:
    99-114``, one column, no offset). The definition :func:`syndromes_to_parity`
    inverts, written without any of its machinery, so the round trip is a check
    of the solve and not of itself. ``ValueError`` as above, and for ``npar``
    outside 1 to 16.
    """
    words = _checked(parity)
    if not 1 <= npar <= MAX_NPAR:
        raise ValueError(f"npar is 1 to {MAX_NPAR}, not {npar}")
    syndromes = [0] * npar
    for j, word in enumerate(words):
        if word == 0:
            continue
        for x in range(npar):
            syndromes[x] ^= EXP[(LOG[word] - (j + 1) * x) % ORDER]
    return tuple(syndromes)
