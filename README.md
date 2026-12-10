# Optimal Page Replacement — Belady's MIN Visualizer

A native Python desktop application that implements and visualizes the
**Optimal (Belady's MIN)** page-replacement algorithm, with FIFO and LRU
baselines for comparison. Built with `tkinter` and custom `Canvas` diagrams —
no third-party runtime dependencies.

![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue)
![Tkinter](https://img.shields.io/badge/GUI-tkinter-38bdf8)
![Tests](https://img.shields.io/badge/tests-35%20passing-4ade80)

## Run

```powershell
python main.py
```

Requirements: Python 3.10+ with the standard Tk installation (included with the
official Windows and macOS Python installers). On Linux, install `python3-tk`
if it is not already present.

## Features

- **Playback**: Play/Pause, Step Backward/Forward, Reset, and an animation-speed
  slider driven by `root.after()`.
- **Keyboard shortcuts**: `←` / `→` step through the trace, `Space` toggles
  playback. Shortcuts are suspended while a text field has focus so typing and
  caret movement still work.
- **Reference ribbon**: a horizontally scrollable strip showing processed pages,
  the active request, and future occurrences of pages currently in memory.
- **Physical memory panel**: color-coded frame cards for hits (green), loads
  (amber), and evictions (red).
- **Lookahead inspector**: a plain-language explanation of every decision. On a
  full-memory fault it lists every resident page with its next-use distance, or
  `Never -> Evicted`, and explains the tie-break.
- **Textbook step matrix**: a scrollable steps-as-columns table with one row per
  frame and an H/F result row. Click any column to jump to that step.
- **Live metrics**: current and total hits, faults, and ratios, plus full-run
  fault counts for **Optimal vs LRU vs FIFO**.
- **Presets and randomizer**: the classic textbook sequence, the Belady-anomaly
  sequence, two warm-up sequences, and a random trace generator.
- **Input validation**: integer page IDs (comma- or space-separated), frame count
  1–10, with friendly error dialogs.

## Architecture

| Path | Purpose |
| --- | --- |
| `src/optimal.py` | Pure algorithm engine, trace data models, summary statistics, shared lookahead helpers |
| `src/baselines.py` | FIFO and LRU simulators with the same `SimulationResult` API |
| `src/ui.py` | Tkinter/ttk desktop interface and custom Canvas rendering |
| `main.py` | Application entry point |
| `tests/test_optimal.py` | 35 pytest tests covering algorithm semantics, textbook cases, edge cases, and baselines |

## Algorithm notes

### Trace model

Each `TraceStep` records:

- `step_index` and `requested_page`
- `frames_before` / `frames_after`
- `status` (`"HIT"` or `"FAULT"`)
- `evicted_page` (or `None`)
- `target_frame_index` (the frame touched by the step)
- `lookahead_info`: resident page → absolute index of its next occurrence after
  the current request, or `None` when it is never used again.

### Tie-break rule

On a fault with all frames occupied, the page whose next use is **farthest in
the future** is evicted; a page that is never used again is farthest of all.
When several resident pages tie at the farthest distance (including several
never-used pages), the page in the **lowest-numbered frame** is evicted. This
keeps the simulation fully deterministic and is also explained in the GUI.

The first empty frame is always filled first (lowest frame index).

### Metrics

`Summary.hit_ratio` and `Summary.fault_ratio` are percentages in `0..100`.
The GUI shows both the partial metrics for the displayed step and the final
totals for the whole reference string.

## Tests

```powershell
python -m pytest -q
```

The suite covers:

- The classic sequence `7, 0, 1, 2, 0, 3, 0, 4, 2, 3, 0, 3, 2` with 3 frames
  (7 faults / 6 hits) and its exact memory states and eviction order
- Deterministic tie-breaking with multiple never-used pages
- Lookahead index mapping, first-empty-frame loading, and hit semantics
- One frame; frames ≥ unique pages; all-identical requests; empty input
- Invalid frame counts and non-integer page IDs
- FIFO, LRU, and the Belady anomaly, plus 300 randomized optimality checks
  (`Optimal ≤ LRU`, `Optimal ≤ FIFO`)

## Project conventions

- No GUI imports in algorithm modules; the engine is independently testable.
- The UI derives all state from a completed `SimulationResult` trace, so stepping
  backward is just a change of the viewed index.
- Frame count is limited to 1–10 in the desktop UI; the engine itself accepts any
  frame count ≥ 1.
