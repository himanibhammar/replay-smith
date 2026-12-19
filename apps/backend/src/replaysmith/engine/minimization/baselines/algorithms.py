"""Generic delta-debugging baselines over an abstract failure oracle.

All three operate on a list of opaque element ids (workflow interaction ids, in order) and an async
``test(retained: list) -> bool`` that returns True iff the candidate still reproduces the target failure.
Counting of oracle executions, caching and invalidity accounting live in the harness, not here, so that every
algorithm (including ReplayDD) is measured by exactly the same rules.

IMPORTANT, honesty notes (see docs/research/PREREG_minimization_comparison.md):
* ``ddmin`` follows Zeller and Hildebrandt's textbook algorithm (subsets, complements, granularity doubling).
* ``probdd`` is MY re-implementation of the idea in Wang et al., "Probabilistic Delta Debugging" (ESEC/FSE 2021),
  written from my understanding of the algorithm, NOT the authors' reference implementation. Deviations are
  listed in its docstring. Do not cite results as "ProbDD" results without that caveat.
* ``cdd_lite`` is a dependency-aware but state-unaware baseline inspired by coverage/dependency-guided reduction.
  It is NOT the published CDD tool.
"""
from __future__ import annotations

import math
import random
from typing import Awaitable, Callable, Dict, Iterable, List, Optional, Sequence, Set

Test = Callable[[List[str]], Awaitable[bool]]


def _split(ids: Sequence[str], n: int) -> List[List[str]]:
    k, m = divmod(len(ids), n)
    out, start = [], 0
    for i in range(n):
        end = start + k + (1 if i < m else 0)
        if end > start:
            out.append(list(ids[start:end]))
        start = end
    return out


async def ddmin(ids: Sequence[str], test: Test, max_tests: Optional[int] = None) -> List[str]:
    """Classic ddmin: reduce to subset, else to complement, else double granularity. Returns a failing sublist.

    ``test`` must be True for the full input. Stops early (returning the best failing list so far) if the
    number of calls reaches ``max_tests`` (the harness enforces the same cap; this is a belt-and-braces guard).
    """
    current = list(ids)
    n = 2
    calls = 0
    while len(current) >= 2:
        parts = _split(current, n)
        reduced = False
        for part in parts:                                              # 1. reduce to a failing subset
            if max_tests is not None and calls >= max_tests:
                return current
            calls += 1
            if await test(part):
                current, n, reduced = part, 2, True
                break
        if reduced:
            continue
        for part in parts:                                              # 2. reduce to a failing complement
            comp = [x for x in current if x not in set(part)]
            if not comp or len(comp) == len(current):
                continue
            if max_tests is not None and calls >= max_tests:
                return current
            calls += 1
            if await test(comp):
                current, n, reduced = comp, max(n - 1, 2), True
                break
        if reduced:
            continue
        if n >= len(current):                                           # 3. cannot split further: 1-minimal
            break
        n = min(len(current), 2 * n)                                    # increase granularity
    return current


async def ddmin_pinned(ids: Sequence[str], test: Test, pinned: Iterable[str], max_tests: Optional[int] = None) -> List[str]:
    """Control arm (Prompt 32): ddmin over everything except the pinned element(s), which every candidate always keeps.

    ReplayDD always keeps the failing request; plain ddmin does not. This arm gives ddmin the same knowledge so that a difference
    between them cannot be explained by pinning alone.
    """
    pin = set(pinned)
    rest = [i for i in ids if i not in pin]

    async def t(sub: List[str]) -> bool:
        keep = set(sub) | pin
        return await test([i for i in ids if i in keep])
    out = await ddmin(rest, t, max_tests)
    keep = set(out) | pin
    return [i for i in ids if i in keep]


async def probdd(ids: Sequence[str], test: Test, rng: random.Random, p0: float = 0.1,
                 max_tests: Optional[int] = None) -> List[str]:
    """Probabilistic delta debugging (re-implementation; see module docstring).

    Each remaining element carries p_i = estimated probability that it is NEEDED (part of the minimal failing set),
    initialised to ``p0`` (0.1, my recollection of the paper's default; not verified against the paper).
    Each round: order elements by ascending p_i, choose the prefix S maximising the expected number of removed
    elements |S| * prod_{i in S}(1 - p_i), and test the candidate with S removed.
      * still failing  -> S is deleted for good;
      * not failing    -> Bayesian update p_i <- p_i / (1 - prod_{j in S}(1 - p_j)) for i in S (at least one of
                          them is needed). A singleton S that fails sets p_i = 1.
    Terminates when every remaining element has p_i = 1 (each was individually proven needed => 1-minimal).
    Deviations from the paper as I understand it: ties in p_i are broken by a seeded shuffle (the only source of
    randomness, so repetitions with different seeds differ); the prefix-gain rule is the plain expectation above.
    """
    current = list(ids)
    p: Dict[str, float] = {x: p0 for x in current}
    tie = {x: rng.random() for x in current}
    calls = 0
    while True:
        cand = [x for x in current if p[x] < 1.0]
        if not cand or len(current) <= 1:
            break
        if max_tests is not None and calls >= max_tests:
            break
        cand.sort(key=lambda x: (p[x], tie[x]))
        best_k, best_gain, prod = 1, -1.0, 1.0
        for k, x in enumerate(cand, start=1):
            prod *= (1.0 - p[x])
            gain = k * prod
            if gain > best_gain:
                best_gain, best_k = gain, k
        removed = cand[:best_k]
        rem = set(removed)
        retained = [x for x in current if x not in rem]
        if not retained:                                                # never test the empty candidate
            if best_k == 1:
                p[removed[0]] = 1.0
                continue
            best_k -= 1
            removed = cand[:best_k]
            rem = set(removed)
            retained = [x for x in current if x not in rem]
        calls += 1
        if await test(retained):
            current = retained
            for x in removed:
                p.pop(x, None)
        else:
            denom = 1.0 - math.prod(1.0 - p[x] for x in removed)
            for x in removed:
                p[x] = 1.0 if denom <= 1e-12 else min(1.0, p[x] / denom)
    return current


def _closure_keep(keep: Iterable[str], producers: Dict[str, Set[str]]) -> Set[str]:
    """Smallest superset of ``keep`` closed under 'a retained consumer needs its producers'."""
    out, stack = set(keep), list(keep)
    while stack:
        x = stack.pop()
        for q in producers.get(x, ()):
            if q not in out:
                out.add(q)
                stack.append(q)
    return out


def is_dependency_closed(retained: Iterable[str], producers: Dict[str, Set[str]]) -> bool:
    r = set(retained)
    return all(producers.get(x, set()) <= r for x in r)


async def cdd_lite(ids: Sequence[str], test: Test, producers: Dict[str, Set[str]],
                   max_tests: Optional[int] = None) -> List[str]:
    """Dependency-aware ddmin (re-implementation inspired by dependency-guided reduction; NOT the published CDD tool).

    Same subset/complement/granularity search as ``ddmin``, but every proposed candidate is first repaired to be
    closed under the explicit producer relation (ids/tokens extracted from earlier responses): a retained request
    always keeps its producers. A candidate that, after repair, equals the current input or one already tested is
    skipped without executing. It never executes a dependency-violating candidate and uses no state reasoning
    (it does not know that removing an add-then-delete pair changes nothing, or that the failing request must stay).
    """
    order = list(ids)
    pos = {x: i for i, x in enumerate(order)}
    current = list(order)
    seen: Set[frozenset] = {frozenset(current)}
    n = 2
    calls = 0

    def repaired(keep: Iterable[str]) -> List[str]:
        return sorted(_closure_keep(keep, producers), key=pos.__getitem__)

    while len(current) >= 2:
        parts = _split(current, n)
        reduced = False
        for part in parts:
            cand = repaired(part)
            key = frozenset(cand)
            if key in seen or len(cand) >= len(current):
                continue
            if max_tests is not None and calls >= max_tests:
                return current
            seen.add(key)
            calls += 1
            if await test(cand):
                current, n, reduced = cand, 2, True
                break
        if reduced:
            continue
        for part in parts:
            comp = repaired([x for x in current if x not in set(part)])
            key = frozenset(comp)
            if not comp or key in seen or len(comp) >= len(current):
                continue
            if max_tests is not None and calls >= max_tests:
                return current
            seen.add(key)
            calls += 1
            if await test(comp):
                current, n, reduced = comp, max(n - 1, 2), True
                break
        if reduced:
            continue
        if n >= len(current):
            break
        n = min(len(current), 2 * n)
    return current


async def one_minimality(final: Sequence[str], test: Test) -> bool:
    """Independent check: removing any single element must break the failure. Uses the same oracle (counted separately)."""
    for x in final:
        rest = [y for y in final if y != x]
        if rest and await test(rest):
            return False
    return True
