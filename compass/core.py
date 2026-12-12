"""Compass Protocol core: gradient-following routing on a signal terrain.

Simulation / research example. This is not a network protocol and makes
no claim about real networks; it models one idea on a grid:

    Direction, not destination. A compass router never learns where the
    destination is. It only reads a local signal (lower is better --
    think latency, cost, or staleness) in its 8-neighbourhood, estimates
    the downhill bearing, and steps that way. Two failure modes are
    modelled explicitly:

    * Magnetic declination -- the perceived bearing is systematically
      rotated by a fixed angle, so every step is biased the same way.
    * Local minima -- traps where every neighbour reads worse, so a
      pure gradient follower stops short of the global minimum.

The addressed baseline knows the destination cell and routes a shortest
path to it, ignoring the signal entirely. It wins when the address is
known and current, and fails when the address is wrong, stale, or the
destination has moved -- the cases a compass does not care about,
because it never had an address.

Everything is Python stdlib only and deterministic per seed: the same
seed always produces the same terrain, the same noisy readings, and the
same escape walks. Randomness is drawn only through ``random.Random``
seeded from explicit seeds, using ``random()`` (whose sequence is stable
across Python versions) rather than higher-level helpers.
"""

from __future__ import annotations

import heapq
import math
import random
from dataclasses import dataclass, field

Cell = tuple[int, int]


# ---------------------------------------------------------------------------
# Terrain
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Well:
    """One signal well: a dip in the field centred at ``(x, y)``.

    ``depth`` is how far the well pulls the signal down at its centre and
    ``sigma`` is its width in cells. The single deepest, widest well is
    the global one; the shallower, narrower wells are local traps.
    """

    x: int
    y: int
    depth: float
    sigma: float
    is_global: bool = False


@dataclass
class Terrain:
    """A rectangular signal grid. Lower values are better.

    ``values`` is row-major: ``values[y][x]`` is the signal at ``(x, y)``.
    ``global_min`` is the cell holding the global minimum; for convenience
    a plain float (the global minimum *value*) is also accepted, in which
    case the cell is found by scanning the grid. ``wells`` and ``seed``
    record how a generated terrain was built (empty / ``None`` for a
    hand-built grid) and let the simulation rebuild the same field with
    the global well moved.
    """

    width: int
    height: int
    values: tuple[tuple[float, ...], ...]
    global_min: Cell
    wells: tuple[Well, ...] = ()
    seed: int | None = None
    # Per-cell noise added at generation time, kept so a rebuilt terrain
    # (e.g. global well moved) carries the identical noise field.
    _noise: tuple[tuple[float, ...], ...] | None = field(
        default=None, repr=False, compare=False
    )

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("terrain width and height must be positive")
        rows = tuple(tuple(float(v) for v in row) for row in self.values)
        if len(rows) != self.height or any(len(r) != self.width for r in rows):
            raise ValueError(
                f"values must be {self.height} rows of {self.width} numbers"
            )
        self.values = rows
        if isinstance(self.global_min, (int, float)):
            # Caller supplied the minimum value; locate its cell.
            best = min(
                ((rows[y][x], x, y) for y in range(self.height)
                 for x in range(self.width)),
            )
            self.global_min = (best[1], best[2])
        else:
            gx, gy = self.global_min
            self.global_min = (int(gx), int(gy))
            if not self.in_bounds(*self.global_min):
                raise ValueError(f"global_min {self.global_min} out of bounds")

    # -- basic access -------------------------------------------------------

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def value(self, x: int, y: int) -> float:
        if not self.in_bounds(x, y):
            raise IndexError(f"cell ({x}, {y}) out of bounds")
        return self.values[y][x]

    def neighbours(self, x: int, y: int) -> list[Cell]:
        """In-bounds 8-neighbourhood of ``(x, y)``, in a fixed order."""
        if not self.in_bounds(x, y):
            raise IndexError(f"cell ({x}, {y}) out of bounds")
        out: list[Cell] = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = x + dx, y + dy
                if self.in_bounds(nx, ny):
                    out.append((nx, ny))
        return out

    @property
    def global_min_value(self) -> float:
        return self.value(*self.global_min)

    # Alias: the destination cell, for readers who think in those terms.
    @property
    def global_cell(self) -> Cell:
        return self.global_min

    def local_minima(self) -> list[Cell]:
        """Cells with no strictly better neighbour (the global cell included).

        A plateau cell counts: if no neighbour is strictly lower, a
        gradient follower standing there has nowhere downhill to go.
        """
        minima: list[Cell] = []
        for y in range(self.height):
            for x in range(self.width):
                v = self.values[y][x]
                if all(self.values[ny][nx] >= v for nx, ny in self.neighbours(x, y)):
                    minima.append((x, y))
        return minima

    def with_global_moved(self, new_x: int, new_y: int) -> "Terrain":
        """Same field, but the global well now sits at ``(new_x, new_y)``.

        Local wells and any generation noise are preserved, so this models
        the destination *moving* mid-route rather than a new terrain.
        Only meaningful for terrains built by :func:`make_terrain`.
        """
        if not self.wells:
            raise ValueError("with_global_moved needs a generated terrain (no wells)")
        if not self.in_bounds(new_x, new_y):
            raise ValueError(f"cell ({new_x}, {new_y}) out of bounds")
        wells = tuple(
            Well(new_x, new_y, w.depth, w.sigma, True) if w.is_global else w
            for w in self.wells
        )
        return _terrain_from_wells(
            self.width, self.height, wells, seed=self.seed, noise_grid=self._noise
        )


_BASE_LEVEL = 110.0


def _terrain_from_wells(
    width: int,
    height: int,
    wells: tuple[Well, ...],
    seed: int | None,
    noise_grid: tuple[tuple[float, ...], ...] | None,
) -> Terrain:
    # Sum of Gaussian dips below a base level. Each Gaussian is separable
    # (exp(-dx^2/2s^2) * exp(-dy^2/2s^2)), so per well only width+height
    # exponentials are needed instead of width*height.
    grid = [[_BASE_LEVEL] * width for _ in range(height)]
    for w in wells:
        denom = 2.0 * w.sigma * w.sigma
        fx = [math.exp(-((x - w.x) ** 2) / denom) for x in range(width)]
        fy = [math.exp(-((y - w.y) ** 2) / denom) for y in range(height)]
        for y in range(height):
            row = grid[y]
            depth_y = w.depth * fy[y]
            for x in range(width):
                row[x] -= depth_y * fx[x]
    if noise_grid:
        for y in range(height):
            row = grid[y]
            noise_row = noise_grid[y]
            for x in range(width):
                row[x] += noise_row[x]
    values = tuple(tuple(row) for row in grid)
    gx, gy = min(
        ((values[y][x], x, y) for y in range(height) for x in range(width))
    )[1:]
    return Terrain(
        width=width,
        height=height,
        values=values,
        global_min=(gx, gy),
        wells=wells,
        seed=seed,
        _noise=noise_grid,
    )


def _gauss(rng: random.Random) -> float:
    """Standard-normal draw via Box-Muller on ``rng.random()`` only.

    ``Random.gauss`` is not guaranteed stable across Python versions;
    ``random()`` is, so noise fields stay reproducible per seed.
    """
    u1 = max(rng.random(), 1e-12)
    u2 = rng.random()
    return math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)


def make_terrain(
    seed: int,
    width: int = 40,
    height: int = 40,
    wells: int = 6,
    noise: float = 0.0,
) -> Terrain:
    """Build a seeded sum-of-wells signal field.

    One deep, wide global well (depth 90, sigma ~45% of the larger side)
    gives a broad downhill pull across the whole grid; the remaining
    ``wells - 1`` wells are shallower (depth 7-14) and narrower
    (sigma 2.5-4 cells). The stronger of them hold a genuine local
    minimum that traps a gradient follower passing close by; the weaker
    are mere dimples the global pull overrides. ``noise`` adds per-cell
    Gaussian noise with that standard deviation to the *terrain itself*
    (distinct from a router's ``signal_noise``, which corrupts readings).

    Deterministic: the same arguments always produce identical values.
    """
    if width < 5 or height < 5:
        raise ValueError("terrain must be at least 5x5")
    if wells < 1:
        raise ValueError("wells must be >= 1")
    if noise < 0:
        raise ValueError("noise must be >= 0")
    rng = random.Random(f"compass-terrain:{seed}:{width}x{height}:w{wells}")

    margin = 4
    placed: list[Well] = []

    def sample_cell(min_sep: float) -> Cell:
        best: Cell | None = None
        best_sep = -1.0
        for _ in range(200):
            x = margin + int(rng.random() * (width - 2 * margin))
            y = margin + int(rng.random() * (height - 2 * margin))
            sep = min(
                (math.hypot(x - w.x, y - w.y) for w in placed), default=1e9
            )
            if sep >= min_sep:
                return (x, y)
            if sep > best_sep:
                best, best_sep = (x, y), sep
        assert best is not None
        return best

    gx, gy = sample_cell(0)
    placed.append(
        Well(gx, gy, depth=90.0, sigma=max(width, height) / 2.2, is_global=True)
    )
    for _ in range(wells - 1):
        x, y = sample_cell(min_sep=8.0)
        depth = 7.0 + 7.0 * rng.random()
        sigma = 2.5 + 1.5 * rng.random()
        placed.append(Well(x, y, depth=depth, sigma=sigma, is_global=False))

    noise_grid = None
    if noise > 0:
        noise_grid = tuple(
            tuple(_gauss(rng) * noise for _ in range(width)) for _ in range(height)
        )
    return _terrain_from_wells(width, height, tuple(placed), seed=seed,
                               noise_grid=noise_grid)


# ---------------------------------------------------------------------------
# Route result
# ---------------------------------------------------------------------------


@dataclass
class RouteResult:
    """Outcome of one route. ``regret`` is how much worse than the global
    minimum the router ended (0.0 on a perfect arrival)."""

    path: list[Cell]
    success: bool
    steps: int
    final_value: float
    global_value: float
    regret: float
    trapped: bool
    escapes: int
    reason: str


def _result(
    terrain: Terrain,
    path: list[Cell],
    *,
    success: bool,
    trapped: bool,
    escapes: int,
    reason: str,
) -> RouteResult:
    final = terrain.value(*path[-1])
    global_value = terrain.global_min_value
    return RouteResult(
        path=list(path),
        success=success,
        steps=len(path) - 1,
        final_value=final,
        global_value=global_value,
        regret=final - global_value,
        trapped=trapped,
        escapes=escapes,
        reason=reason,
    )


def _check_route_args(terrain: Terrain, start: Cell, max_steps: int) -> Cell:
    start = (int(start[0]), int(start[1]))
    if not terrain.in_bounds(*start):
        raise ValueError(f"start {start} out of bounds")
    if max_steps < 0:
        raise ValueError("max_steps must be >= 0")
    return start


# ---------------------------------------------------------------------------
# Compass router
# ---------------------------------------------------------------------------


class CompassRouter:
    """Gradient-following router that never learns the destination.

    Each step it reads the signal at its cell and its 8 neighbours
    (corrupted by ``signal_noise`` if set: Gaussian noise with that
    standard deviation, in signal units, redrawn per reading), estimates
    the downhill bearing by least-squares fitting a plane to the
    neighbour readings, rotates that bearing by ``declination_deg``
    (positive = clockwise in grid coordinates, where y grows downwards --
    a systematically biased compass), and steps to the unvisited
    neighbour most aligned with the perceived bearing. That neighbour is
    not required to read better than the current cell: with a biased or
    noisy bearing the most-aligned step can be sideways or even uphill,
    which is exactly how declination does its damage.

    It stops at a cell with no better-reading neighbour. That is success
    if the cell is the global minimum (or within ``tolerance`` of its
    value -- default 0.5 signal units, so a noisy router stopping a cell
    or two short of the bottom still counts as having arrived); otherwise
    the router is trapped in a local minimum. Cells
    are never revisited, except during an escape: with ``escape=True`` a
    trapped router makes a bounded, persistent random-bearing walk
    (slightly favouring uphill steps, lengthening on each attempt) to
    leave the trap's basin, then resumes gradient following. At most
    ``max_escapes`` escapes are attempted and they are counted.

    ``seed`` drives signal noise and escape bearings; it is reset at the
    start of every :meth:`route` call, so routing the same terrain from
    the same start with the same router is fully reproducible.
    """

    def __init__(
        self,
        declination_deg: float = 0.0,
        signal_noise: float = 0.0,
        escape: bool = False,
        max_escapes: int = 3,
        seed: int = 0,
        tolerance: float = 0.5,
    ) -> None:
        if signal_noise < 0:
            raise ValueError("signal_noise must be >= 0")
        if max_escapes < 0:
            raise ValueError("max_escapes must be >= 0")
        if tolerance < 0:
            raise ValueError("tolerance must be >= 0")
        self.declination_deg = float(declination_deg)
        self.signal_noise = float(signal_noise)
        self.escape = bool(escape)
        self.max_escapes = int(max_escapes)
        self.seed = seed
        self.tolerance = float(tolerance)

    # -- internals ----------------------------------------------------------

    def _read(self, terrain: Terrain, cell: Cell, rng: random.Random) -> float:
        v = terrain.value(*cell)
        if self.signal_noise > 0:
            v += _gauss(rng) * self.signal_noise
        return v

    @staticmethod
    def _downhill_bearing(
        current: Cell,
        readings: dict[Cell, float],
        current_reading: float,
    ) -> tuple[float, float] | None:
        """Unit downhill vector from a least-squares plane fit, or None.

        For neighbour displacements d_i with reading deltas, the fitted
        gradient g solves (sum d_i d_i^T) g = sum delta_i d_i. Downhill
        is -g. Returns None when the fitted gradient is ~zero (flat or
        perfectly symmetric readings), leaving the caller to fall back.
        """
        a_xx = a_xy = a_yy = b_x = b_y = 0.0
        for (nx, ny), reading in readings.items():
            dx, dy = nx - current[0], ny - current[1]
            delta = reading - current_reading
            a_xx += dx * dx
            a_xy += dx * dy
            a_yy += dy * dy
            b_x += delta * dx
            b_y += delta * dy
        det = a_xx * a_yy - a_xy * a_xy
        if abs(det) < 1e-12:
            return None
        gx = (b_x * a_yy - b_y * a_xy) / det
        gy = (a_xx * b_y - a_xy * b_x) / det
        norm = math.hypot(gx, gy)
        if norm < 1e-12:
            return None
        return (-gx / norm, -gy / norm)

    # -- routing ------------------------------------------------------------

    def route(
        self, terrain: Terrain, start: Cell, max_steps: int = 500
    ) -> RouteResult:
        start = _check_route_args(terrain, start, max_steps)
        rng = random.Random(f"compass-router:{self.seed}")
        path: list[Cell] = [start]
        visited: set[Cell] = {start}
        escapes = 0
        escape_remaining = 0
        escape_bearing: tuple[float, float] = (1.0, 0.0)

        while True:
            current = path[-1]
            neighbours = terrain.neighbours(*current)
            current_reading = self._read(terrain, current, rng)
            readings = {c: self._read(terrain, c, rng) for c in neighbours}
            no_better = all(r >= current_reading for r in readings.values())

            if no_better and escape_remaining == 0:
                # A (perceived) local minimum: classify by true value.
                if terrain.value(*current) <= terrain.global_min_value + self.tolerance:
                    return _result(
                        terrain, path, success=True, trapped=False,
                        escapes=escapes,
                        reason="reached global minimum" if current == terrain.global_min
                        else "reached within tolerance of global minimum",
                    )
                if self.escape and escapes < self.max_escapes \
                        and len(path) - 1 < max_steps:
                    escapes += 1
                    # Persistent random bearing, longer each attempt: a
                    # diffusing random walk mostly falls back into the
                    # same basin, a committed heading leaves it.
                    angle = rng.random() * 2.0 * math.pi
                    escape_bearing = (math.cos(angle), math.sin(angle))
                    escape_remaining = 6 + 6 * escapes
                else:
                    return _result(
                        terrain, path, success=False, trapped=True,
                        escapes=escapes,
                        reason="trapped in local minimum"
                        if not self.escape or escapes >= self.max_escapes
                        else "trapped in local minimum (step budget exhausted)",
                    )

            if len(path) - 1 >= max_steps:
                return _result(
                    terrain, path, success=False, trapped=False,
                    escapes=escapes, reason="max_steps exhausted",
                )

            if escape_remaining > 0:
                # Escape walk: revisits allowed, heading committed, with a
                # slight preference for uphill (out of the basin).
                def escape_score(cell: Cell) -> tuple[float, float, int, int]:
                    dx, dy = cell[0] - current[0], cell[1] - current[1]
                    norm = math.hypot(dx, dy)
                    alignment = (dx * escape_bearing[0]
                                 + dy * escape_bearing[1]) / norm
                    uphill = readings[cell] - current_reading
                    return (alignment + 0.01 * uphill, uphill, -cell[1], -cell[0])

                nxt = max(neighbours, key=escape_score)
                escape_remaining -= 1
            else:
                bearing = self._downhill_bearing(current, readings, current_reading)
                if bearing is None:
                    # Flat/symmetric readings but some neighbour reads
                    # better: head straight at the best-reading one.
                    best = min(neighbours, key=lambda c: (readings[c], c[1], c[0]))
                    dx, dy = best[0] - current[0], best[1] - current[1]
                    norm = math.hypot(dx, dy)
                    bearing = (dx / norm, dy / norm)
                if self.declination_deg:
                    theta = math.radians(self.declination_deg)
                    cos_t, sin_t = math.cos(theta), math.sin(theta)
                    bearing = (
                        bearing[0] * cos_t - bearing[1] * sin_t,
                        bearing[0] * sin_t + bearing[1] * cos_t,
                    )
                candidates = [c for c in neighbours if c not in visited]
                if not candidates:
                    return _result(
                        terrain, path, success=False, trapped=True,
                        escapes=escapes,
                        reason="trapped: every neighbour already visited",
                    )

                def step_score(cell: Cell) -> tuple[float, float, int, int]:
                    dx, dy = cell[0] - current[0], cell[1] - current[1]
                    norm = math.hypot(dx, dy)
                    alignment = (dx * bearing[0] + dy * bearing[1]) / norm
                    # Most aligned wins; ties break toward the better
                    # reading, then deterministically by position.
                    return (alignment, -readings[cell], -cell[1], -cell[0])

                nxt = max(candidates, key=step_score)

            path.append(nxt)
            visited.add(nxt)


# ---------------------------------------------------------------------------
# Addressed baseline
# ---------------------------------------------------------------------------


class AddressedRouter:
    """Baseline that knows the destination cell and ignores the signal.

    Routes a shortest path (A* search with a Chebyshev-distance
    heuristic over the same 8-neighbourhood the compass uses, so step
    counts are comparable) to the given destination. Success is still
    judged against the terrain's
    true global minimum: hand it a wrong or stale address and it will
    arrive there efficiently and fail anyway -- that is the point of the
    comparison.
    """

    def __init__(self, tolerance: float = 0.5) -> None:
        if tolerance < 0:
            raise ValueError("tolerance must be >= 0")
        self.tolerance = float(tolerance)

    def route(
        self,
        terrain: Terrain,
        start: Cell,
        destination: Cell,
        max_steps: int = 500,
    ) -> RouteResult:
        start = _check_route_args(terrain, start, max_steps)
        destination = (int(destination[0]), int(destination[1]))
        if not terrain.in_bounds(*destination):
            raise ValueError(f"destination {destination} out of bounds")

        # A* with the Chebyshev distance as heuristic: admissible for
        # unit-cost 8-neighbour moves, so the path found is a shortest
        # one, while only cells near the route are expanded. Ties break
        # deterministically by position.
        def heuristic(cell: Cell) -> int:
            return max(abs(cell[0] - destination[0]),
                       abs(cell[1] - destination[1]))

        parent: dict[Cell, Cell | None] = {start: None}
        g_score: dict[Cell, int] = {start: 0}
        frontier: list[tuple[int, int, int, int, Cell]] = [
            (heuristic(start), heuristic(start), start[1], start[0], start)
        ]
        settled: set[Cell] = set()
        while frontier:
            _, _, _, _, cell = heapq.heappop(frontier)
            if cell in settled:
                continue
            settled.add(cell)
            if cell == destination:
                break
            for nxt in terrain.neighbours(*cell):
                tentative = g_score[cell] + 1
                if tentative < g_score.get(nxt, 1 << 30):
                    g_score[nxt] = tentative
                    parent[nxt] = cell
                    h = heuristic(nxt)
                    heapq.heappush(
                        frontier, (tentative + h, h, nxt[1], nxt[0], nxt))

        if destination not in parent:  # unreachable; impossible on an open grid
            return _result(
                terrain, [start], success=False, trapped=False, escapes=0,
                reason="destination unreachable",
            )

        path: list[Cell] = []
        cell: Cell | None = destination
        while cell is not None:
            path.append(cell)
            cell = parent[cell]
        path.reverse()

        if len(path) - 1 > max_steps:
            path = path[: max_steps + 1]
            return _result(
                terrain, path, success=False, trapped=False, escapes=0,
                reason="max_steps exhausted before reaching destination",
            )
        if terrain.value(*destination) <= terrain.global_min_value + self.tolerance:
            return _result(
                terrain, path, success=True, trapped=False, escapes=0,
                reason="reached destination (global minimum)",
            )
        return _result(
            terrain, path, success=False, trapped=False, escapes=0,
            reason="reached destination, but it is not the global minimum "
                   "(wrong or stale address)",
        )
