# CONTRACT — Compass Protocol (binding)

Direction, not destination: route by following a signal gradient
(latency / cost / freshness — lower is better) without knowing where
the destination is. Magnetic declination = systematically biased
signal bearings. Local minima = traps where every neighbour looks worse.

Python 3.10+ stdlib only. Deterministic per seed. Simulation, labelled
everywhere. GeltraxGT only. No credentials, no backdating.

## Slice A — core + simulation (`compass/core.py`, `compass/sim.py`, `compass/__init__.py`, `tests/test_core.py`)
- `Terrain(width, height, values, global_min, ...)` grid; `value(x,y)`,
  `neighbours(x,y)` (8-neighbourhood, in bounds), `local_minima()` list.
- `make_terrain(seed, width=40, height=40, wells=6, noise=0.0)` seeded
  sum-of-wells field: one deep global well + shallower local wells.
  Deterministic; same seed -> identical values.
- `CompassRouter(declination_deg=0.0, signal_noise=0.0, escape=False,
  max_escapes=3, seed=0)` with
  `route(terrain, start, max_steps=500) -> RouteResult`.
  Gradient following: estimate downhill bearing from neighbour values,
  rotate bearing by declination, step to the neighbour most aligned
  with the perceived bearing. Never revisit a cell unless escaping.
  Stop at a cell with no better neighbour (local minimum): success if
  it is the global minimum cell (or within `tolerance` value of global
  min), else trapped. With `escape=True`, bounded uphill/random-walk
  escapes from local minima, counted.
- `AddressedRouter` baseline: knows the destination cell, routes by
  BFS/Manhattan shortest path ignoring signal. `route(terrain, start,
  destination, max_steps=500) -> RouteResult`. A stale/wrong
  destination is modelled by passing the old cell.
- `RouteResult` dataclass: `path` (list of (x,y)), `success` bool,
  `steps` int, `final_value`, `global_value`, `regret`
  (final-global), `trapped` bool, `escapes` int, `reason` str.
- `sim.run_benchmark(seeds=range(20)) -> dict` scenarios, identical
  seeded terrains/starts across routers:
  `known_static` (addressed exact vs compass), `unknown_destination`
  (addressed given a wrong/stale address vs compass),
  `shifting_gradient` (global well moves mid-route: compass re-reads
  signal; addressed goes to the old cell), `declination_15/30/60`,
  `local_minima_many` (wells=14, escape on/off), `noisy_signal`.
  Metrics per router: success_rate, mean_steps, mean_regret,
  trapped_rate. Honest: addressed should win known_static; publish
  whatever the numbers say.
- Tests: determinism, gradient reaches global min on single-well
  field, local-minimum trap detected, declination degrades or is
  reported, addressed shortest path, escape helps or is reported,
  shifting scenario runs, benchmark shape.

## Slice B — SPEC + bench + CLI (`SPEC.md`, `bench/bench.py`, `bin/compass`, `tests/test_bench_cli.py`)
- RFC-style SPEC (explicitly not IETF): signal model, bearing
  estimation, declination, local minima/escape, shifting gradients,
  addressed comparison, security (signal spoofing = false north,
  gradient poisoning, trap farming), honest limits.
- `bench/bench.py`: imports core, runs `sim.run_benchmark`, writes
  `bench/results.json`; if core absent, exit 2 and write nothing
  (never fabricate). Do not commit results.json in slice PR if core
  not yet merged; integration generates it.
- `bin/compass demo|bench|route` exit 0 ok / 2 usage-or-missing-core
  / 1 error. Executable bit.
- Tests must pass without core (skip/refusal paths) and with it.

## Slice C — demo (`web/index.html`, `web/compass.js`, `web/style.css` or inline, `tests/test_demo.py`)
- Self-contained, zero external resources. Canvas terrain heatmap,
  compass needle showing perceived vs true bearing, route trace,
  declination slider, wells/shift controls, counters in words
  (steps, trapped/success, regret), addressed-vs-compass toggle.
- Labelled in-browser simulation, loading state, keyboard +
  reduced-motion support, status in words not colour alone.
- JS mirrors core rules at smaller scale; not byte-identical, say so.
- Tests: files exist, no external URLs, required labels/controls.

## Integration (coordinator)
Merge PRs only after green CI (3.10+3.12). Real benchmark ->
bench/results.json, screenshots/GIF headless Chromium, full README
with honest losses, exec-bit fix if API push drops it, fresh-clone
verification, Pages 200.
