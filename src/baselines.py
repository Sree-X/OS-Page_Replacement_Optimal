"""FIFO and LRU baselines used to compare against Belady's Optimal algorithm.

Both simulators expose the same :class:`~src.optimal.SimulationResult` shape as
``simulate_optimal`` so the UI can compare total fault counts consistently.
"""

from __future__ import annotations

from typing import Iterable, Optional

from .optimal import (
    FAULT,
    HIT,
    FrameState,
    SimulationResult,
    TraceStep,
    build_step,
    make_summary,
    normalize_reference,
    validate_frame_count,
)


def simulate_fifo(
    reference_string: Iterable[int],
    frame_count: int,
) -> SimulationResult:
    """Simulate First-In-First-Out page replacement."""

    pages = normalize_reference(reference_string)
    frame_count = validate_frame_count(frame_count)

    frames: list[Optional[int]] = [None] * frame_count
    load_order: list[int] = []  # resident pages, oldest first
    steps: list[TraceStep] = []

    for step_index, requested in enumerate(pages):
        frames_before: FrameState = tuple(frames)
        evicted: Optional[int] = None

        if requested in frames_before:
            target = frames_before.index(requested)
            status = HIT
        else:
            status = FAULT
            if None in frames_before:
                target = frames_before.index(None)
            else:
                evicted = load_order.pop(0)
                target = frames_before.index(evicted)
            frames[target] = requested
            load_order.append(requested)

        steps.append(
            build_step(
                step_index,
                requested,
                frames_before,
                tuple(frames),
                status,
                evicted,
                target,
                pages,
            )
        )

    return SimulationResult(
        algorithm="FIFO",
        reference_string=pages,
        frame_count=frame_count,
        steps=tuple(steps),
        summary=make_summary(steps),
    )


def simulate_lru(
    reference_string: Iterable[int],
    frame_count: int,
) -> SimulationResult:
    """Simulate Least-Recently-Used page replacement."""

    pages = normalize_reference(reference_string)
    frame_count = validate_frame_count(frame_count)

    frames: list[Optional[int]] = [None] * frame_count
    last_used: dict[int, int] = {}
    steps: list[TraceStep] = []

    for step_index, requested in enumerate(pages):
        frames_before: FrameState = tuple(frames)
        evicted: Optional[int] = None

        if requested in frames_before:
            target = frames_before.index(requested)
            status = HIT
        else:
            status = FAULT
            if None in frames_before:
                target = frames_before.index(None)
            else:
                # Least recent access wins; ties (not normally possible) go
                # to the lowest frame index via the index in the key.
                target = min(
                    range(len(frames_before)),
                    key=lambda idx: (last_used[frames_before[idx]], idx),  # type: ignore[index]
                )
                evicted = frames_before[target]
                if evicted is not None:
                    last_used.pop(evicted, None)
            frames[target] = requested
        last_used[requested] = step_index

        steps.append(
            build_step(
                step_index,
                requested,
                frames_before,
                tuple(frames),
                status,
                evicted,
                target,
                pages,
            )
        )

    return SimulationResult(
        algorithm="LRU",
        reference_string=pages,
        frame_count=frame_count,
        steps=tuple(steps),
        summary=make_summary(steps),
    )


def fifo_faults(reference_string: Iterable[int], frame_count: int) -> int:
    """Total FIFO faults (shorthand for the comparison bar)."""

    return simulate_fifo(reference_string, frame_count).summary.page_faults


def lru_faults(reference_string: Iterable[int], frame_count: int) -> int:
    """Total LRU faults (shorthand for the comparison bar)."""

    return simulate_lru(reference_string, frame_count).summary.page_faults


__all__ = [
    "fifo_faults",
    "lru_faults",
    "simulate_fifo",
    "simulate_lru",
]
