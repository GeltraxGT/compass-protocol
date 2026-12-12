"""Benchmark simulation for Compass Protocol.

Simulation only: seeded synthetic terrains, identical terrains and starts
for every router in a scenario, metrics reported whatever they say --
including the scenarios the compass loses. The addressed baseline is
expected to win ``known_static`` (it knows the exact destination); the
compass is expected to win where the address is wrong or the destination
moves, because it never had an address to go stale.

Scenarios:

* ``known_static`` -- addressed gets the exact global-minimum cell;
  compass (escape enabled) follows the signal.
* ``unknown_destination`` -- addressed is handed a wrong/stale address
  (offset from the true minimum); compass unchanged.
* ``shifting_gradient`` -- the global well moves after 6 steps of
  routing. The compass re-reads the signal on the shifted terrain and
  continues from wherever it had reached; the addressed router goes to
  the old cell. Compass path is the concatenation of the two phases.
* ``declination_15`` / ``declination_30`` / ``declination_60`` -- compass
  bearing systematically rotated by that many degrees, escape disabled
  so the bias is measured in isolation; addressed exact as reference.
* ``local_minima_many`` -- 14 wells: compass with escape vs without,
  plus the addressed reference.
* ``noisy_signal`` -- compass readings corrupted by Gaussian noise
  (sigma 0.4 signal units), escape disabled, against a clean compass
  on the same terrains and the addressed reference.

Metrics per router: ``success_rate``, ``mean_steps``, ``mean_regret``
(final value minus global value, averaged), ``trapped_rate``, and ``n``.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterable

from .core import (
    AddressedRouter,
    Cell,
    CompassRouter,
    RouteResult,
    Terrain,
    make_terrain,
)

_SHIFT_AFTER_STEPS = 6
_NOISE_SIGMA = 0.4


def _start_for(terrain: Terrain, seed: int) -> Cell:
    """Deterministic start, well away from the global minimum."""
    rng = random.Random(f"compass-start:{seed}")
    gx, gy = terrain.global_min
    best: Cell = (2, 2)
    best_dist = -1.0
    for _ in range(200):
        x = 2 + int(rng.random() * (terrain.width - 4))
        y = 2 + int(rng.random() * (terrain.height - 4))
        dist = math.hypot(x - gx, y - gy)
        if dist >= 18.0:
            return (x, y)
        if dist > best_dist:
            best, best_dist = (x, y), dist
    return best


def _offset_cell(terrain: Terrain) -> Cell:
    """A cell far from the global minimum: the wrong/stale/moved address.

    Offset toward the opposite side of the grid so the wrong address is
    unambiguously wrong (and a moved well is unambiguously moved).
    """
    gx, gy = terrain.global_min
    x = gx + (14 if gx < terrain.width // 2 else -14)
    y = gy + (12 if gy < terrain.height // 2 else -12)
    x = min(max(x, 3), terrain.width - 4)
    y = min(max(y, 3), terrain.height - 4)
    return (x, y)


def _metrics(results: list[RouteResult]) -> dict:
    n = len(results)
    if n == 0:
        return {
            "n": 0,
            "success_rate": 0.0,
            "mean_steps": 0.0,
            "mean_regret": 0.0,
            "trapped_rate": 0.0,
        }
    return {
        "n": n,
        "success_rate": sum(r.success for r in results) / n,
        "mean_steps": sum(r.steps for r in results) / n,
        "mean_regret": sum(r.regret for r in results) / n,
        "trapped_rate": sum(r.trapped for r in results) / n,
    }


def _shifting_compass(terrain: Terrain, start: Cell, seed: int) -> RouteResult:
    """Route 6 steps, move the global well, keep following the signal."""
    moved = terrain.with_global_moved(*_offset_cell(terrain))
    router = CompassRouter(escape=True, seed=seed)
    phase1 = router.route(terrain, start, max_steps=_SHIFT_AFTER_STEPS)
    phase2 = router.route(moved, phase1.path[-1])
    path = phase1.path + phase2.path[1:]
    final = moved.value(*path[-1])
    return RouteResult(
        path=path,
        success=phase2.success,
        steps=len(path) - 1,
        final_value=final,
        global_value=moved.global_min_value,
        regret=final - moved.global_min_value,
        trapped=phase2.trapped,
        escapes=phase1.escapes + phase2.escapes,
        reason=f"gradient shifted after {_SHIFT_AFTER_STEPS} steps; "
               f"then {phase2.reason}",
    )


def run_benchmark(
    seeds: Iterable[int] = range(20),
    width: int = 40,
    height: int = 40,
) -> dict:
    """Run every scenario over ``seeds`` and return a JSON-ready dict.

    Within a scenario every router sees the identical seeded terrain and
    start; only its knowledge (address, declination, noise, escape)
    differs.
    """
    seed_list = list(seeds)
    addressed = AddressedRouter()

    # Identical terrains/starts shared across scenarios and routers.
    standard: dict[int, tuple[Terrain, Cell]] = {}
    many_wells: dict[int, tuple[Terrain, Cell]] = {}
    for seed in seed_list:
        terrain = make_terrain(seed, width=width, height=height, wells=6)
        standard[seed] = (terrain, _start_for(terrain, seed))
        trap_terrain = make_terrain(seed, width=width, height=height, wells=14)
        many_wells[seed] = (trap_terrain, _start_for(trap_terrain, seed))

    def collect(fn) -> list[RouteResult]:
        return [fn(seed) for seed in seed_list]

    scenarios: dict[str, dict] = {}

    scenarios["known_static"] = {
        "description": "Addressed knows the exact destination; compass "
                       "(escape on) follows the signal. Addressed should win.",
        "routers": {
            "compass": _metrics(collect(lambda s: CompassRouter(
                escape=True, seed=s).route(*standard[s]))),
            "addressed": _metrics(collect(lambda s: addressed.route(
                standard[s][0], standard[s][1], standard[s][0].global_min))),
        },
    }

    scenarios["unknown_destination"] = {
        "description": "Addressed is handed a wrong/stale address offset "
                       "from the true minimum; compass unchanged.",
        "routers": {
            "compass": _metrics(collect(lambda s: CompassRouter(
                escape=True, seed=s).route(*standard[s]))),
            "addressed": _metrics(collect(lambda s: addressed.route(
                standard[s][0], standard[s][1],
                _offset_cell(standard[s][0])))),
        },
    }

    def shifting_addressed(seed: int) -> RouteResult:
        terrain, start = standard[seed]
        moved = terrain.with_global_moved(*_offset_cell(terrain))
        # The address it holds is the old global cell; it goes there.
        return addressed.route(moved, start, terrain.global_min)

    scenarios["shifting_gradient"] = {
        "description": f"Global well moves after {_SHIFT_AFTER_STEPS} steps. "
                       "Compass re-reads the signal; addressed goes to the "
                       "old cell.",
        "routers": {
            "compass": _metrics(collect(
                lambda s: _shifting_compass(*standard[s], s))),
            "addressed": _metrics(collect(shifting_addressed)),
        },
    }

    for degrees in (15, 30, 60):
        scenarios[f"declination_{degrees}"] = {
            "description": f"Compass bearing rotated {degrees} degrees "
                           "(systematic bias), escape off, against a clean "
                           "compass and the addressed reference.",
            "routers": {
                "compass": _metrics(collect(lambda s, d=degrees: CompassRouter(
                    declination_deg=d, escape=False, seed=s).route(*standard[s]))),
                "compass_clean": _metrics(collect(lambda s: CompassRouter(
                    escape=False, seed=s).route(*standard[s]))),
                "addressed": _metrics(collect(lambda s: addressed.route(
                    standard[s][0], standard[s][1],
                    standard[s][0].global_min))),
            },
        }

    scenarios["local_minima_many"] = {
        "description": "14 wells: many local-minimum traps. Compass escape "
                       "on vs off; addressed exact as reference.",
        "routers": {
            "compass_escape": _metrics(collect(lambda s: CompassRouter(
                escape=True, seed=s).route(*many_wells[s]))),
            "compass_no_escape": _metrics(collect(lambda s: CompassRouter(
                escape=False, seed=s).route(*many_wells[s]))),
            "addressed": _metrics(collect(lambda s: addressed.route(
                many_wells[s][0], many_wells[s][1],
                many_wells[s][0].global_min))),
        },
    }

    scenarios["noisy_signal"] = {
        "description": f"Compass readings carry Gaussian noise (sigma "
                       f"{_NOISE_SIGMA} signal units), escape off, against a "
                       "clean compass and the addressed reference.",
        "routers": {
            "compass": _metrics(collect(lambda s: CompassRouter(
                signal_noise=_NOISE_SIGMA, escape=False, seed=s,
            ).route(*standard[s]))),
            "compass_clean": _metrics(collect(lambda s: CompassRouter(
                escape=False, seed=s).route(*standard[s]))),
            "addressed": _metrics(collect(lambda s: addressed.route(
                standard[s][0], standard[s][1], standard[s][0].global_min))),
        },
    }

    return {
        "simulation": True,
        "label": "Compass Protocol benchmark (seeded simulation, "
                 "synthetic terrains; not a real network)",
        "seeds": seed_list,
        "width": width,
        "height": height,
        "scenario_names": list(scenarios),
        "scenarios": scenarios,
    }
