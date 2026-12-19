"""Baselines on toy oracles with known minimal answers (no network, no app)."""
import asyncio
import random

import pytest

from replaysmith.engine.minimization.baselines.algorithms import cdd_lite, ddmin, is_dependency_closed, one_minimality, probdd


def run(c):
    return asyncio.run(c)


def oracle(needed, calls=None):
    needed = set(needed)

    async def t(retained):
        if calls is not None:
            calls.append(list(retained))
        return needed <= set(retained)
    return t


IDS = [f"s{i}" for i in range(16)]


@pytest.mark.parametrize("needed", [["s3"], ["s0", "s15"], ["s2", "s3", "s9"], ["s1", "s2", "s3", "s4", "s5"], IDS[:2]])
def test_ddmin_finds_the_exact_minimal_set_for_monotone_oracles(needed):
    assert run(ddmin(IDS, oracle(needed))) == sorted(needed, key=IDS.index)


def test_ddmin_classic_single_failure_inducing_element_takes_logarithmic_calls():
    calls = []
    assert run(ddmin([str(i) for i in range(64)], oracle(["37"], calls))) == ["37"]
    assert len(calls) <= 2 * 6 + 2                                     # ~2 log2(64) tests


def test_ddmin_never_tests_the_empty_candidate_and_respects_the_cap():
    calls = []
    run(ddmin(IDS, oracle(["s5", "s6"], calls), max_tests=5))
    assert len(calls) <= 5 and all(calls)


@pytest.mark.parametrize("seed", [1, 2, 3])
@pytest.mark.parametrize("needed", [["s3"], ["s0", "s15"], ["s2", "s3", "s9"], ["s1", "s2", "s3", "s4", "s5", "s6", "s7"]])
def test_probdd_returns_a_failing_1_minimal_result(needed, seed):
    t = oracle(needed)
    out = run(probdd(IDS, t, random.Random(seed)))
    assert set(needed) <= set(out)                                      # still failing
    assert out == sorted(needed, key=IDS.index)                         # monotone oracle: the unique minimum
    assert run(one_minimality(out, t))


def test_probdd_is_deterministic_for_a_seed_and_never_tests_empty():
    calls1, calls2 = [], []
    a = run(probdd(IDS, oracle(["s4", "s5"], calls1), random.Random(7)))
    b = run(probdd(IDS, oracle(["s4", "s5"], calls2), random.Random(7)))
    assert a == b and calls1 == calls2 and all(calls1)


def test_probdd_non_monotone_oracle_still_returns_a_failing_set():
    async def t(r):                                                    # fails iff s2 present XOR-ish structure (non-monotone)
        return "s2" in r and ("s9" in r) != ("s10" in r)
    out = run(probdd(IDS, t, random.Random(0)))
    assert run(t(out))


PRODUCERS = {"s5": {"s1"}, "s6": {"s5"}, "s9": {"s1"}}                  # s1 -> s5 -> s6 ; s1 -> s9


@pytest.mark.parametrize("needed", [["s6"], ["s9", "s11"], ["s12"]])
def test_cdd_lite_never_executes_a_dependency_violating_candidate(needed):
    calls = []
    out = run(cdd_lite(IDS, oracle(needed, calls), PRODUCERS))
    assert calls and all(is_dependency_closed(c, PRODUCERS) for c in calls)
    assert is_dependency_closed(out, PRODUCERS) and set(needed) <= set(out)


def test_cdd_lite_keeps_producers_of_the_failing_element():
    out = run(cdd_lite(IDS, oracle(["s6"]), PRODUCERS))
    assert out == ["s1", "s5", "s6"]


def test_cdd_lite_without_dependencies_matches_ddmin_result():
    for needed in (["s3"], ["s2", "s9"], ["s0", "s1", "s2"]):
        assert run(cdd_lite(IDS, oracle(needed), {})) == run(ddmin(IDS, oracle(needed)))


def test_cdd_lite_executes_fewer_candidates_than_ddmin_when_dependencies_make_most_candidates_invalid():
    # an oracle that, like a real app, rejects candidates with an orphan consumer (a failing request for a removed producer)
    def strict(calls):
        async def t(r):
            calls.append(list(r))
            return is_dependency_closed(r, PRODUCERS) and "s6" in r
        return t
    c1, c2 = [], []
    run(ddmin(IDS, strict(c1)))
    run(cdd_lite(IDS, strict(c2), PRODUCERS))
    assert len(c2) <= len(c1) and all(is_dependency_closed(c, PRODUCERS) for c in c2)


def test_ddmin_pinned_always_keeps_the_pinned_element():
    import asyncio
    from replaysmith.engine.minimization.baselines.algorithms import ddmin_pinned
    ids = [f"s{i}" for i in range(10)]
    calls = []

    async def test(sub):
        calls.append(list(sub))
        return "s9" in sub and "s3" in sub                      # failure needs s3 and the last request
    out = asyncio.run(ddmin_pinned(ids, test, ["s9"]))
    assert out == ["s3", "s9"]
    assert all("s9" in c for c in calls)                         # the pinned request is in every candidate
