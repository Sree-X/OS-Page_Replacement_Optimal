"""Pure engine for the Optimal (Belady's MIN) page-replacement algorithm.

The Optimal algorithm assumes complete knowledge of the future reference
string.  On a fault with all frames occupied it evicts the resident page
whose *next* use occurs farthest in the future (a page that is never used
again is preferred over every page that is used again).

Tie-break rule
--------------
When two or more resident pages share the farthest next use -- including
several pages that are never referenced again -- the page held in the
lowest-numbered frame is evicted.  This makes every trace deterministic.

This module contains no GUI code.
"""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Dict, Iterable, Optional, Sequence, Tuple

HIT = "HIT"
FAULT = "FAULT"

Page = int
FrameState = Tuple[Optional[int], ...]


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_reference(reference_string: Iterable[int]) -> Tuple[int, ...]:
    """Return the reference string as a tuple of integers.

    Page numbers may be any integers; a non-integer entry raises TypeError.
    An empty reference string is legal and produces an empty trace.
    """

    pages = tuple(reference_string)
    for page in pages:
        if isinstance(page, bool) or not isinstance(page, int):
            raise TypeError("reference string entries must be integers")
    return pages


def validate_frame_count(frame_count: int) -> int:
    """Validate a physical-memory size (must be an integer >= 1)."""

    if (
        isinstance(frame_count, bool)
        or not isinstance(frame_count, int)
        or frame_count < 1
    ):
        raise ValueError("frame_count must be an integer greater than or equal to 1")
    return frame_count


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TraceStep:
    """One request in the simulation trace.

    Attributes
    ----------
    step_index:
        0-based position of this request in the reference string.
    requested_page:
        The page requested on this step.
    frames_before / frames_after:
        Physical frames immediately before and after handling the request.
        ``None`` denotes an empty frame.
    status:
        ``"HIT"`` or ``"FAULT"``.
    evicted_page:
        Page removed on a fault, or ``None`` when nothing was evicted.
    target_frame_index:
        Frame touched by this step: the hit frame, the frame that was
        filled, or the frame where a replacement happened.
    lookahead_info:
        For each page resident before the step, the absolute 0-based index
        of its next occurrence strictly after this request, or ``None`` when
        it is never referenced again.  Empty frames are omitted.
    """

    step_index: int
    requested_page: int
    frames_before: FrameState
    frames_after: FrameState
    status: str
    evicted_page: Optional[int]
    target_frame_index: int
    lookahead_info: Dict[int, Optional[int]] = field(default_factory=dict)

    @property
    def is_hit(self) -> bool:
        return self.status == HIT

    @property
    def is_fault(self) -> bool:
        return self.status == FAULT

    @property
    def frame_count(self) -> int:
        return len(self.frames_before)


@dataclass(frozen=True)
class Summary:
    """Aggregate statistics.  Ratios are percentages in the range 0..100."""

    total_requests: int
    hits: int
    page_faults: int
    hit_ratio: float
    fault_ratio: float

    @property
    def faults(self) -> int:
        """Alias for ``page_faults``."""
        return self.page_faults

    def as_dict(self) -> Dict[str, float]:
        return {
            "total_requests": self.total_requests,
            "hits": self.hits,
            "page_faults": self.page_faults,
            "hit_ratio": self.hit_ratio,
            "fault_ratio": self.fault_ratio,
        }


@dataclass(frozen=True)
class SimulationResult:
    """Complete deterministic trace plus a summary."""

    algorithm: str
    reference_string: Tuple[int, ...]
    frame_count: int
    steps: Tuple[TraceStep, ...]
    summary: Summary

    @property
    def step_count(self) -> int:
        return len(self.steps)

    @property
    def total_requests(self) -> int:
        return self.summary.total_requests

    @property
    def hits(self) -> int:
        return self.summary.hits

    @property
    def page_faults(self) -> int:
        return self.summary.page_faults

    @property
    def faults(self) -> int:
        return self.summary.page_faults

    @property
    def hit_ratio(self) -> float:
        return self.summary.hit_ratio

    @property
    def fault_ratio(self) -> float:
        return self.summary.fault_ratio

    def frames_at(self, step_index: int) -> FrameState:
        """Frames after ``step_index``; -1 means the initial empty state."""

        if step_index < 0 or not self.steps:
            return (None,) * self.frame_count
        index = min(step_index, len(self.steps) - 1)
        return self.steps[index].frames_after

    def partial_summary(self, step_index: int) -> Summary:
        """Summary of the trace up to and including ``step_index``.

        ``step_index`` of -1 yields an all-zero summary.
        """

        if step_index < 0:
            return make_summary(())
        return make_summary(self.steps[: step_index + 1])


# ---------------------------------------------------------------------------
# Shared helpers (also used by the baseline algorithms)
# ---------------------------------------------------------------------------

def make_summary(steps: Sequence[TraceStep]) -> Summary:
    """Build a :class:`Summary` from trace steps."""

    total = len(steps)
    hits = sum(1 for step in steps if step.status == HIT)
    faults = total - hits
    return Summary(
        total_requests=total,
        hits=hits,
        page_faults=faults,
        hit_ratio=(hits / total * 100.0) if total else 0.0,
        fault_ratio=(faults / total * 100.0) if total else 0.0,
    )


def next_use_map(
    reference_string: Sequence[int],
    step_index: int,
    frames: Sequence[Optional[int]],
) -> Dict[int, Optional[int]]:
    """Map every resident page to its next absolute index after the step.

    The returned dictionary preserves frame order.  A page that never occurs
    again maps to ``None``.
    """

    positions: Dict[int, list[int]] = {}
    for index, page in enumerate(reference_string):
        positions.setdefault(page, []).append(index)

    lookahead: Dict[int, Optional[int]] = {}
    for page in frames:
        if page is None or page in lookahead:
            continue
        occurrences = positions.get(page, [])
        pos = bisect_right(occurrences, step_index)
        lookahead[page] = occurrences[pos] if pos < len(occurrences) else None
    return lookahead


def build_step(
    step_index: int,
    requested_page: int,
    frames_before: FrameState,
    frames_after: FrameState,
    status: str,
    evicted_page: Optional[int],
    target_frame_index: int,
    reference_string: Sequence[int],
) -> TraceStep:
    """Create a :class:`TraceStep` with its lookahead snapshot."""

    return TraceStep(
        step_index=step_index,
        requested_page=requested_page,
        frames_before=tuple(frames_before),
        frames_after=tuple(frames_after),
        status=status,
        evicted_page=evicted_page,
        target_frame_index=target_frame_index,
        lookahead_info=next_use_map(reference_string, step_index, frames_before),
    )


# ---------------------------------------------------------------------------
# Optimal algorithm
# ---------------------------------------------------------------------------

def choose_optimal_victim(
    frames: Sequence[Optional[int]],
    lookahead_info: Dict[int, Optional[int]],
) -> int:
    """Return the frame index to evict.

    Farthest next use wins; a never-used page is farthest of all.  Ties are
    resolved in favour of the lowest frame index (see module docstring).
    """

    if not frames:
        raise ValueError("cannot choose a victim from an empty frame list")

    def distance(frame_index: int) -> tuple[float, int]:
        page = frames[frame_index]
        next_index = lookahead_info.get(page) if page is not None else None
        # +inf ranks a page that is never used again above every finite index.
        # The second tuple member breaks ties towards the lowest frame index.
        rank = float("inf") if next_index is None else float(next_index)
        return (rank, -frame_index)

    return max(range(len(frames)), key=distance)


def simulate_optimal(
    reference_string: Iterable[int],
    frame_count: int,
) -> SimulationResult:
    """Simulate Belady's Optimal page replacement and return the full trace."""

    pages = normalize_reference(reference_string)
    frame_count = validate_frame_count(frame_count)

    frames: list[Optional[int]] = [None] * frame_count
    steps: list[TraceStep] = []

    for step_index, requested in enumerate(pages):
        frames_before: FrameState = tuple(frames)
        lookahead = next_use_map(pages, step_index, frames_before)
        evicted_page: Optional[int] = None

        if requested in frames_before:
            # Page hit: no frame changes at all.
            target = frames_before.index(requested)
            status = HIT
        else:
            status = FAULT
            if None in frames_before:
                # First free slot is used first.
                target = frames_before.index(None)
            else:
                # All frames occupied: evict by the MIN lookahead rule.
                target = choose_optimal_victim(frames_before, lookahead)
                evicted_page = frames_before[target]
            frames[target] = requested

        steps.append(
            build_step(
                step_index=step_index,
                requested_page=requested,
                frames_before=frames_before,
                frames_after=tuple(frames),
                status=status,
                evicted_page=evicted_page,
                target_frame_index=target,
                reference_string=pages,
            )
        )

    return SimulationResult(
        algorithm="Optimal (Belady's MIN)",
        reference_string=pages,
        frame_count=frame_count,
        steps=tuple(steps),
        summary=make_summary(steps),
    )


__all__ = [
    "FAULT",
    "HIT",
    "SimulationResult",
    "Summary",
    "TraceStep",
    "build_step",
    "choose_optimal_victim",
    "make_summary",
    "next_use_map",
    "normalize_reference",
    "simulate_optimal",
    "validate_frame_count",
]
