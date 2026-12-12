"""Tests for Compass Protocol slice A: core router, terrain, benchmark.

Simulation only -- these tests pin the model's behaviour (determinism,
traps, declination damage, escape benefit, honest benchmark shape), not
any claim about real networks.
"""

import json
import unittest

from compass import (
    AddressedRouter,
    CompassRouter,
    Terrain,
    make_terrain,
    run_benchmark,
)
from compass.sim import run_benchmark as sim_run_benchmark


def trap_terrain() -> Terrain:
    """5x5 hand-built field: global min at (0,0), trap local min at (3,3)."""
    values = (
        (0.0, 5.0, 9.0, 9.0, 9.0),
        (5.0, 6.0, 8.0, 8.0, 8.0),
        (9.0, 8.0, 7.0, 6.0, 7.0),
        (9.0, 8.0, 6.0, 3.0, 6.0),
        (9.0, 8.0, 7.0, 6.0, 7.0),
    )
    return Terrain(width=5, height=5, values=values, global_min=(0, 0))


def assert_contiguous(case: unittest.TestCase, path) -> None:
    for (x1, y1), (x2, y2) in zip(path, path[1:]):
        case.assertLessEqual(max(abs(x2 - x1), abs(y2 - y1)), 1)
        case.assertNotEqual((x1, y1), (x2, y2))


class TerrainTests(unittest.TestCase):
    def test_make_terrain_deterministic(self):
        a = make_terrain(7)
        b = make_terrain(7)
        self.assertEqual(a.values, b.values)
        self.assertEqual(a.global_min, b.global_min)
        self.assertNotEqual(a.values, make_terrain(8).values)

    def test_make_terrain_with_noise_deterministic(self):
        a = make_terrain(3, noise=0.5)
        b = make_terrain(3, noise=0.5)
        self.assertEqual(a.values, b.values)
        self.assertNotEqual(a.values, make_terrain(3).values)

    def test_global_min_is_true_minimum(self):
        terrain = make_terrain(11)
        flat_min = min(min(row) for row in terrain.values)
        self.assertAlmostEqual(terrain.global_min_value, flat_min)
        self.assertIn(terrain.global_min, terrain.local_minima())

    def test_neighbours_counts_and_bounds(self):
        terrain = trap_terrain()
        self.assertEqual(len(terrain.neighbours(0, 0)), 3)   # corner
        self.assertEqual(len(terrain.neighbours(2, 0)), 5)   # edge
        self.assertEqual(len(terrain.neighbours(2, 2)), 8)   # interior
        for x, y in terrain.neighbours(0, 0):
            self.assertTrue(terrain.in_bounds(x, y))
        with self.assertRaises(IndexError):
            terrain.neighbours(5, 0)
        with self.assertRaises(IndexError):
            terrain.value(-1, 0)

    def test_local_minima_hand_built(self):
        minima = trap_terrain().local_minima()
        self.assertIn((0, 0), minima)   # global
        self.assertIn((3, 3), minima)   # trap

    def test_terrain_validation(self):
        with self.assertRaises(ValueError):
            Terrain(width=2, height=2, values=((1.0, 2.0),), global_min=(0, 0))
        with self.assertRaises(ValueError):
            make_terrain(0, wells=0)
        with self.assertRaises(ValueError):
            make_terrain(0, noise=-1.0)

    def test_global_min_accepts_value(self):
        terrain = Terrain(
            width=2, height=2,
            values=((3.0, 1.0), (2.0, 4.0)),
            global_min=1.0,
        )
        self.assertEqual(terrain.global_min, (1, 0))

    def test_with_global_moved(self):
        terrain = make_terrain(5)
        moved = terrain.with_global_moved(35, 35)
        self.assertNotEqual(moved.global_min, terrain.global_min)
        self.assertLessEqual(
            max(abs(moved.global_min[0] - 35), abs(moved.global_min[1] - 35)), 2
        )
        # Local wells preserved; only the global well relocated.
        self.assertEqual(
            [w for w in moved.wells if not w.is_global],
            [w for w in terrain.wells if not w.is_global],
        )


class CompassRouterTests(unittest.TestCase):
    def test_single_well_reaches_global_minimum(self):
        for seed in range(5):
            terrain = make_terrain(seed, wells=1)
            start = (2, 2) if terrain.global_min[0] > 20 else (37, 37)
            result = CompassRouter(seed=seed).route(terrain, start)
            self.assertTrue(result.success, result.reason)
            self.assertFalse(result.trapped)
            self.assertEqual(result.path[-1], terrain.global_min)
            self.assertAlmostEqual(result.regret, 0.0)
            self.assertEqual(result.steps, len(result.path) - 1)
            assert_contiguous(self, result.path)
            # No cell is ever revisited on a clean descent.
            self.assertEqual(len(set(result.path)), len(result.path))

    def test_local_minimum_trap_detected(self):
        terrain = trap_terrain()
        result = CompassRouter().route(terrain, (4, 4))
        self.assertFalse(result.success)
        self.assertTrue(result.trapped)
        self.assertEqual(result.path[-1], (3, 3))
        self.assertAlmostEqual(result.final_value, 3.0)
        self.assertAlmostEqual(result.global_value, 0.0)
        self.assertAlmostEqual(result.regret, 3.0)
        self.assertEqual(result.escapes, 0)

    def test_escape_attempts_are_counted_and_bounded(self):
        terrain = trap_terrain()
        result = CompassRouter(escape=True, max_escapes=2, seed=1).route(
            terrain, (4, 4)
        )
        self.assertGreaterEqual(result.escapes, 1)
        self.assertLessEqual(result.escapes, 2)
        assert_contiguous(self, result.path)

    def test_noisy_route_deterministic_per_seed(self):
        terrain = make_terrain(9)
        router = CompassRouter(signal_noise=0.4, escape=True, seed=42)
        first = router.route(terrain, (2, 2))
        second = router.route(terrain, (2, 2))
        self.assertEqual(first.path, second.path)
        self.assertEqual(first.success, second.success)

    def test_max_steps_respected(self):
        terrain = make_terrain(2, wells=1)
        result = CompassRouter().route(terrain, (2, 2), max_steps=2)
        self.assertEqual(result.steps, 2)
        self.assertFalse(result.success)
        self.assertIn("max_steps", result.reason)

    def test_router_validation(self):
        with self.assertRaises(ValueError):
            CompassRouter(signal_noise=-0.1)
        with self.assertRaises(ValueError):
            CompassRouter(max_escapes=-1)
        terrain = trap_terrain()
        with self.assertRaises(ValueError):
            CompassRouter().route(terrain, (9, 9))


class AddressedRouterTests(unittest.TestCase):
    def flat_terrain(self) -> Terrain:
        values = tuple(
            tuple(float(x + y) for x in range(10)) for y in range(10)
        )
        return Terrain(width=10, height=10, values=values, global_min=(0, 0))

    def test_shortest_path_steps(self):
        terrain = self.flat_terrain()
        result = AddressedRouter().route(terrain, (0, 0), (3, 2))
        # Chebyshev distance: diagonal moves make this 3 steps, not 5.
        self.assertEqual(result.steps, 3)
        self.assertEqual(result.path[0], (0, 0))
        self.assertEqual(result.path[-1], (3, 2))
        assert_contiguous(self, result.path)

    def test_exact_destination_succeeds_wrong_destination_fails(self):
        terrain = make_terrain(4)
        router = AddressedRouter()
        exact = router.route(terrain, (2, 2), terrain.global_min)
        self.assertTrue(exact.success)
        self.assertAlmostEqual(exact.regret, 0.0)

        wrong_cell = (2, 37) if terrain.global_min != (2, 37) else (37, 2)
        wrong = router.route(terrain, (2, 2), wrong_cell)
        self.assertFalse(wrong.success)
        self.assertFalse(wrong.trapped)
        self.assertEqual(wrong.path[-1], wrong_cell)
        self.assertGreater(wrong.regret, 0.5)
        self.assertIn("stale", wrong.reason)

    def test_max_steps_truncates(self):
        terrain = self.flat_terrain()
        result = AddressedRouter().route(terrain, (0, 0), (9, 9), max_steps=4)
        self.assertEqual(result.steps, 4)
        self.assertFalse(result.success)


class BenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bench = run_benchmark()  # default seeds=range(20)

    def scenario(self, name):
        return self.bench["scenarios"][name]["routers"]

    def test_benchmark_shape(self):
        bench = sim_run_benchmark(seeds=range(3))
        self.assertTrue(bench["simulation"])
        self.assertEqual(bench["seeds"], [0, 1, 2])
        self.assertEqual(
            set(bench["scenario_names"]),
            {
                "known_static", "unknown_destination", "shifting_gradient",
                "declination_15", "declination_30", "declination_60",
                "local_minima_many", "noisy_signal",
            },
        )
        for scenario in bench["scenarios"].values():
            self.assertIn("description", scenario)
            for metrics in scenario["routers"].values():
                self.assertEqual(metrics["n"], 3)
                for key in ("success_rate", "mean_steps",
                            "mean_regret", "trapped_rate"):
                    self.assertIn(key, metrics)
                self.assertGreaterEqual(metrics["success_rate"], 0.0)
                self.assertLessEqual(metrics["success_rate"], 1.0)
                self.assertGreaterEqual(metrics["trapped_rate"], 0.0)
                self.assertLessEqual(metrics["trapped_rate"], 1.0)
        json.dumps(bench)  # must be JSON-serialisable for bench/results.json

    def test_addressed_wins_known_static(self):
        routers = self.scenario("known_static")
        self.assertGreaterEqual(
            routers["addressed"]["success_rate"],
            routers["compass"]["success_rate"],
        )
        self.assertLess(
            routers["addressed"]["mean_steps"],
            routers["compass"]["mean_steps"],
        )

    def test_compass_wins_unknown_and_shifting(self):
        for name in ("unknown_destination", "shifting_gradient"):
            routers = self.scenario(name)
            self.assertGreater(
                routers["compass"]["success_rate"],
                routers["addressed"]["success_rate"],
                name,
            )
            self.assertLess(
                routers["compass"]["mean_regret"],
                routers["addressed"]["mean_regret"],
                name,
            )

    def test_declination_degrades(self):
        # Moderate declination costs success; severe declination makes the
        # router spiral, costing far more steps even when it arrives.
        clean = self.scenario("declination_30")["compass_clean"]
        biased30 = self.scenario("declination_30")["compass"]
        self.assertLess(biased30["success_rate"], clean["success_rate"])
        self.assertGreater(biased30["mean_steps"], clean["mean_steps"])

        biased60 = self.scenario("declination_60")["compass"]
        self.assertGreater(biased60["mean_steps"], 1.5 * clean["mean_steps"])

    def test_escape_helps_with_many_local_minima(self):
        routers = self.scenario("local_minima_many")
        self.assertGreater(
            routers["compass_escape"]["success_rate"],
            routers["compass_no_escape"]["success_rate"],
        )
        self.assertLess(
            routers["compass_escape"]["trapped_rate"],
            routers["compass_no_escape"]["trapped_rate"],
        )

    def test_noisy_signal_degrades(self):
        routers = self.scenario("noisy_signal")
        self.assertLess(
            routers["compass"]["success_rate"],
            routers["compass_clean"]["success_rate"],
        )
        self.assertGreater(
            routers["compass"]["mean_regret"],
            routers["compass_clean"]["mean_regret"],
        )


if __name__ == "__main__":
    unittest.main()
