"""Tests for the Optimal engine, its data model, and the FIFO/LRU baselines."""

from __future__ import annotations

import random

import pytest

from src.baselines import fifo_faults, lru_faults, simulate_fifo, simulate_lru
from src.optimal import (
    FAULT,
    HIT,
    SimulationResult,
    choose_optimal_victim,
    simulate_optimal,
)

CLASSIC = [7, 0, 1, 2, 0, 3, 0, 4, 2, 3, 0, 3, 2]
BELADY_STRING = [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5]


def after(result: SimulationResult) -> list[tuple[int | None, ...]]:
    return [step.frames_after for step in result.steps]


# ---------------------------------------------------------------------------
# Core semantics
# ---------------------------------------------------------------------------

def test_classic_textbook_summary() -> None:
    result = simulate_optimal(CLASSIC, 3)

    assert result.algorithm == "Optimal (Belady's MIN)"
    assert result.frame_count == 3
    assert result.summary.total_requests == 13
    assert result.summary.hits == 6
    assert result.summary.page_faults == 7
    assert result.summary.faults == 7
    assert result.summary.hit_ratio == pytest.approx(6 / 13 * 100)
    assert result.summary.fault_ratio == pytest.approx(7 / 13 * 100)
    assert result.hits + result.faults == result.total_requests


def test_classic_exact_memory_states() -> None:
    expected_states = [
        (7, None, None),
        (7, 0, None),
        (7, 0, 1),
        (2, 0, 1),
        (2, 0, 1),
        (2, 0, 3),
        (2, 0, 3),
        (2, 4, 3),
        (2, 4, 3),
        (2, 4, 3),
        (2, 0, 3),
        (2, 0, 3),
        (2, 0, 3),
    ]
    result = simulate_optimal(CLASSIC, 3)
    assert after(result) == expected_states

    statuses = [step.status for step in result.steps]
    assert statuses == [
        FAULT, FAULT, FAULT, FAULT, HIT, FAULT, HIT,
        FAULT, HIT, HIT, FAULT, HIT, HIT,
    ]
    assert [step.evicted_page for step in result.steps if step.evicted_page is not None] == [7, 1, 0, 4]
    assert [step.target_frame_index for step in result.steps] == [0, 1, 2, 0, 1, 2, 1, 1, 0, 2, 1, 2, 0]


def test_hits_keep_frames_and_touch_existing_frame() -> None:
    result = simulate_optimal(CLASSIC, 3)
    hit = result.steps[4]

    assert hit.status == HIT
    assert hit.is_hit and not hit.is_fault
    assert hit.requested_page == 0
    assert hit.frames_before == (2, 0, 1)
    assert hit.frames_before == hit.frames_after
    assert hit.evicted_page is None
    assert hit.target_frame_index == 1


def test_first_free_frame_is_used_in_order() -> None:
    result = simulate_optimal([5, 6, 7, 8], 3)

    assert [step.target_frame_index for step in result.steps[:3]] == [0, 1, 2]
    assert all(step.evicted_page is None for step in result.steps[:3])
    assert after(result)[:3] == [(5, None, None), (5, 6, None), (5, 6, 7)]
    assert result.steps[3].frames_before == (5, 6, 7)
    assert result.steps[3].evicted_page == 5


def test_tie_break_uses_lowest_frame_index() -> None:
    # At step 3 both 7 and 1 are never referenced again; frame 0 must win.
    result = simulate_optimal(CLASSIC, 3)
    step = result.steps[3]

    assert step.lookahead_info == {7: None, 0: 4, 1: None}
    assert step.evicted_page == 7
    assert step.target_frame_index == 0


def test_all_never_used_pages_evict_lowest_frame() -> None:
    result = simulate_optimal([0, 1, 2, 3], 3)
    step = result.steps[3]

    assert step.lookahead_info == {0: None, 1: None, 2: None}
    assert step.evicted_page == 0
    assert step.target_frame_index == 0
    assert step.frames_after == (3, 1, 2)


def test_choose_victim_prefers_farthest_and_breaks_ties_low() -> None:
    frames = (10, 20, 30)
    lookahead = {10: 9, 20: 14, 30: 12}
    assert choose_optimal_victim(frames, lookahead) == 1

    # 10 and 30 are both never used again -> lowest frame wins.
    lookahead = {10: None, 20: 4, 30: None}
    assert choose_optimal_victim(frames, lookahead) == 0


def test_lookahead_info_holds_next_absolute_indices() -> None:
    result = simulate_optimal(CLASSIC, 3)

    assert result.steps[0].lookahead_info == {}
    assert result.steps[2].lookahead_info == {7: None, 0: 4}
    assert result.steps[6].lookahead_info == {2: 8, 0: 10, 3: 9}
    assert result.steps[7].lookahead_info == {2: 8, 0: 10, 3: 9}
    assert result.steps[10].lookahead_info == {2: 12, 4: None, 3: 11}
    assert result.steps[-1].lookahead_info == {2: None, 0: None, 3: None}


def test_partial_summary_and_frames_at() -> None:
    result = simulate_optimal(CLASSIC, 3)

    assert result.frames_at(-1) == (None, None, None)
    assert result.frames_at(0) == (7, None, None)
    assert result.frames_at(999) == result.steps[-1].frames_after
    empty = result.partial_summary(-1)
    assert (empty.total_requests, empty.hits, empty.page_faults) == (0, 0, 0)
    assert empty.hit_ratio == 0.0 and empty.fault_ratio == 0.0
    first_five = result.partial_summary(4)
    assert (first_five.total_requests, first_five.hits, first_five.page_faults) == (5, 1, 4)


def test_deterministic_repeated_runs() -> None:
    first = simulate_optimal(CLASSIC, 3)
    second = simulate_optimal(tuple(CLASSIC), 3)
    assert first == second


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

def test_single_frame() -> None:
    result = simulate_optimal([1, 1, 2, 1, 3], 1)
    assert [step.status for step in result.steps] == [FAULT, HIT, FAULT, FAULT, FAULT]
    assert [step.frames_after for step in result.steps] == [(1,), (1,), (2,), (1,), (3,)]
    assert result.page_faults == 4


def test_more_frames_than_unique_pages_never_evicts() -> None:
    result = simulate_optimal([1, 2, 1, 3, 2, 1], 10)

    assert result.page_faults == 3
    assert result.hits == 3
    assert all(step.evicted_page is None for step in result.steps)
    assert set(result.frames_at(-1)) == {None}


def test_frames_equal_unique_pages() -> None:
    result = simulate_optimal([3, 1, 2, 3, 1, 2], 3)
    assert result.page_faults == 3
    assert result.hits == 3
    assert all(step.evicted_page is None for step in result.steps)


def test_every_request_same_page() -> None:
    result = simulate_optimal([4] * 20, 2)
    assert result.page_faults == 1
    assert result.hits == 19


def test_empty_reference_string() -> None:
    result = simulate_optimal([], 3)
    assert isinstance(result, SimulationResult)
    assert result.steps == ()
    assert result.summary.total_requests == 0
    assert result.hit_ratio == 0.0
    assert result.fault_ratio == 0.0
    assert result.frames_at(-1) == (None, None, None)


@pytest.mark.parametrize("bad_frames", [0, -1, -99])
def test_invalid_frame_counts(bad_frames: int) -> None:
    with pytest.raises(ValueError):
        simulate_optimal([1, 2, 3], bad_frames)


@pytest.mark.parametrize("bad_frames", [1.5, "3", None, True])
def test_non_integer_frame_counts(bad_frames: object) -> None:
    with pytest.raises(ValueError):
        simulate_optimal([1, 2, 3], bad_frames)  # type: ignore[arg-type]


@pytest.mark.parametrize("bad_page", [1.2, "1", None])
def test_non_integer_pages_are_rejected(bad_page: object) -> None:
    with pytest.raises(TypeError):
        simulate_optimal([1, bad_page, 2], 2)  # type: ignore[list-item]


def test_negative_page_ids_are_technically_supported() -> None:
    result = simulate_optimal([-1, 2, -1], 2)
    assert result.page_faults == 2
    assert result.steps[2].status == HIT


def test_summary_as_dict() -> None:
    summary = simulate_optimal(CLASSIC, 3).summary
    data = summary.as_dict()
    assert data["total_requests"] == 13
    assert data["hits"] == summary.hits
    assert data["page_faults"] == summary.page_faults
    assert data["hit_ratio"] == pytest.approx(summary.hit_ratio)
    assert data["fault_ratio"] == pytest.approx(summary.fault_ratio)


# ---------------------------------------------------------------------------
# Baseline comparison
# ---------------------------------------------------------------------------

def test_classic_baseline_fault_counts() -> None:
    optimal = simulate_optimal(CLASSIC, 3)
    fifo = simulate_fifo(CLASSIC, 3)
    lru = simulate_lru(CLASSIC, 3)

    assert optimal.page_faults == 7
    assert fifo.page_faults == 10
    assert lru.page_faults == 9
    assert fifo_faults(CLASSIC, 3) == 10
    assert lru_faults(CLASSIC, 3) == 9
    assert optimal.page_faults <= min(lru.page_faults, fifo.page_faults)


def test_belady_anomaly_fifo() -> None:
    optimal = simulate_optimal(BELADY_STRING, 3)
    fifo_three = simulate_fifo(BELADY_STRING, 3)
    fifo_four = simulate_fifo(BELADY_STRING, 4)
    lru_three = simulate_lru(BELADY_STRING, 3)

    assert optimal.page_faults == 7
    assert fifo_three.page_faults == 9
    assert fifo_four.page_faults == 10  # more frames, more FIFO faults
    assert lru_three.page_faults == 10


def test_optimal_is_never_worse_than_baselines() -> None:
    rng = random.Random(20251210)
    for _ in range(300):
        length = rng.randint(1, 40)
        max_page = rng.randint(1, 10)
        reference = [rng.randint(0, max_page) for _ in range(length)]
        frames = rng.randint(1, 6)

        optimal = simulate_optimal(reference, frames).page_faults
        fifo = simulate_fifo(reference, frames).page_faults
        lru = simulate_lru(reference, frames).page_faults

        assert 1 <= optimal <= min(fifo, lru)
        if frames >= len(set(reference)):
            assert optimal == len(set(reference))


def test_baselines_single_frame_match_optimal() -> None:
    reference = [3, 3, 1, 4, 1, 5, 9, 2, 6, 5]
    optimal = simulate_optimal(reference, 1)
    fifo = simulate_fifo(reference, 1)
    lru = simulate_lru(reference, 1)

    assert fifo.page_faults == optimal.page_faults
    assert lru.page_faults == optimal.page_faults
    assert [s.frames_after for s in fifo.steps] == [s.frames_after for s in optimal.steps]


def test_baselines_with_plenty_of_frames() -> None:
    reference = [5, 1, 5, 2, 3, 2]
    for simulate in (simulate_optimal, simulate_fifo, simulate_lru):
        result = simulate(reference, 10)
        assert result.page_faults == len(set(reference))
        assert result.hits == len(reference) - len(set(reference))
        assert all(step.evicted_page is None for step in result.steps)


def test_baseline_trace_shape() -> None:
    fifo = simulate_fifo(CLASSIC, 3)
    lru = simulate_lru(CLASSIC, 3)
    for result in (fifo, lru):
        assert result.step_count == len(CLASSIC)
        assert result.summary.hits + result.summary.page_faults == len(CLASSIC)
        for step in result.steps:
            assert len(step.frames_before) == len(step.frames_after) == 3
            assert 0 <= step.target_frame_index < 3
            assert step.status in (HIT, FAULT)


@pytest.mark.parametrize("simulate", [simulate_fifo, simulate_lru])
def test_baselines_validate_frames(simulate) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError):
        simulate([1, 2, 3], 0)
    with pytest.raises(TypeError):
        simulate([1, "x"], 2)
