"""Slice B tests: SPEC, bench/bench.py, bin/compass.

Must pass without the core simulation (refusal paths: exit 2, nothing
written, nothing fabricated) and with it (real runs). Where a run is
needed before the core lands, a minimal fake core is put on
PYTHONPATH; once the real core is merged it shadows the fake (the CLI
puts the repo root first on sys.path) and the same generic assertions
apply to the real output.
"""

import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "compass"
BENCH = ROOT / "bench" / "bench.py"
RESULTS = ROOT / "bench" / "results.json"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
CORE_PRESENT = importlib.util.find_spec("compass") is not None


def load_module(name, path):
    # bin/compass has no .py suffix, so name the loader explicitly.
    from importlib.machinery import SourceFileLoader

    loader = SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def run_cli(*args, env_extra=None):
    env = dict(os.environ)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True, text=True, env=env, timeout=120,
    )


FAKE_CORE = '''
class _Result:
    def __init__(self, path):
        self.path = path
        self.success = True
        self.steps = max(0, len(path) - 1)
        self.final_value = 0.0
        self.global_value = 0.0
        self.regret = 0.0
        self.trapped = False
        self.escapes = 0
        self.reason = "fake core: reached global minimum"


class Terrain:
    def __init__(self, width, height, values, global_min):
        self.width = width
        self.height = height
        self.values = values
        self.global_min = global_min

    def value(self, x, y):
        return self.values[y][x]

    def neighbours(self, x, y):
        cells = []
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = x + dx, y + dy
                if 0 <= nx < self.width and 0 <= ny < self.height:
                    cells.append((nx, ny))
        return cells

    def local_minima(self):
        return [self.global_min]


def make_terrain(seed, width=40, height=40, wells=6, noise=0.0):
    values = [[float(x + y) for x in range(width)] for y in range(height)]
    return Terrain(width, height, values, (0, 0))


class CompassRouter:
    def __init__(self, declination_deg=0.0, signal_noise=0.0,
                 escape=False, max_escapes=3, seed=0):
        self.declination_deg = declination_deg
        self.escape = escape

    def route(self, terrain, start, max_steps=500):
        return _Result([tuple(start), (0, 0)])


class AddressedRouter:
    def route(self, terrain, start, destination, max_steps=500):
        return _Result([tuple(start), tuple(destination)])
'''

FAKE_SIM = '''
def run_benchmark(seeds=range(20)):
    seeds = list(seeds)
    metrics = {"success_rate": 1.0, "mean_steps": 1.0,
               "mean_regret": 0.0, "trapped_rate": 0.0}
    return {"fake_scenario": {"compass": dict(metrics),
                              "addressed": dict(metrics),
                              "seeds": len(seeds)}}
'''


def make_fake_core(directory):
    package = Path(directory) / "compass"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (package / "core.py").write_text(FAKE_CORE)
    (package / "sim.py").write_text(FAKE_SIM)
    return {"PYTHONPATH": str(directory)}


class SpecTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = (ROOT / "SPEC.md").read_text(encoding="utf-8")
        cls.lower = cls.spec.lower()

    def test_spec_exists_and_is_not_ietf(self):
        self.assertIn("not an ietf", self.lower)
        self.assertIn("simulation", self.lower)

    def test_spec_covers_contract_topics(self):
        for topic in (
            "signal model",
            "bearing",
            "declination",
            "local minima",
            "escape",
            "shifting",
            "addressed",
            "signal spoofing",
            "false north",
            "gradient poisoning",
            "trap farming",
            "honest limits",
        ):
            self.assertIn(topic, self.lower, topic)

    def test_spec_states_exit_codes_and_no_fabrication(self):
        self.assertIn("exit", self.lower)
        self.assertIn("fabricat", self.lower)


class CliShapeTests(unittest.TestCase):
    def test_cli_is_executable(self):
        self.assertTrue(CLI.exists())
        mode = CLI.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR, "bin/compass must be executable")
        self.assertTrue(os.access(CLI, os.X_OK))

    def test_no_args_is_usage_error(self):
        result = run_cli()
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_unknown_command_is_usage_error(self):
        result = run_cli("teleport")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_help_exits_zero_and_lists_commands(self):
        result = run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("demo", "bench", "route"):
            self.assertIn(command, result.stdout)

    def test_bad_start_is_usage_error(self):
        result = run_cli("route", "--start", "north")
        self.assertEqual(result.returncode, 2, result.stderr)


class MissingCoreRefusalTests(unittest.TestCase):
    """Refusal paths must hold even once the real core is merged."""

    def test_bench_refuses_and_writes_nothing_without_core(self):
        bench = load_module("compass_bench_refusal", BENCH)
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results.json"
            with mock.patch.object(
                bench, "_load_run_benchmark",
                side_effect=ModuleNotFoundError(
                    "No module named 'compass'", name="compass"),
            ):
                code = bench.main(["--output", str(output)])
            self.assertEqual(code, 2)
            self.assertFalse(output.exists())

    def test_cli_refuses_without_core(self):
        cli = load_module("compass_cli_refusal", CLI)
        missing = ModuleNotFoundError(
            "No module named 'compass'", name="compass")
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "results.json"
            with mock.patch.object(cli, "_load_core", side_effect=missing):
                self.assertEqual(cli.main(["demo"]), 2)
                self.assertEqual(cli.main(["route"]), 2)
                self.assertEqual(
                    cli.main(["bench", "--output", str(output)]), 2)
            self.assertFalse(output.exists())

    @unittest.skipIf(CORE_PRESENT, "core merged; subprocess refusal N/A")
    def test_subprocess_refusal_when_core_absent(self):
        before = RESULTS.read_bytes() if RESULTS.exists() else None
        for args in (("demo",), ("route",), ("bench",)):
            result = run_cli(*args)
            self.assertEqual(result.returncode, 2, (args, result.stdout))
            self.assertIn("core", result.stderr.lower())
            self.assertIn("refusing to fabricate", result.stderr.lower())
        bench_run = subprocess.run(
            [sys.executable, str(BENCH)],
            capture_output=True, text=True, timeout=60)
        self.assertEqual(bench_run.returncode, 2, bench_run.stdout)
        self.assertIn("refusing to fabricate", bench_run.stderr.lower())
        after = RESULTS.read_bytes() if RESULTS.exists() else None
        self.assertEqual(before, after, "refusal must not write results.json")


class WithCoreTests(unittest.TestCase):
    """Real core if merged, otherwise the fake core on PYTHONPATH."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.env = make_fake_core(Path(self._tmp.name) / "fake")

    def test_demo_runs_and_is_labelled_simulation(self):
        result = run_cli("demo", "--seed", "1", env_extra=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Simulation", result.stdout)
        self.assertIn("Compass router", result.stdout)
        self.assertIn("regret", result.stdout)
        self.assertTrue(
            "success" in result.stdout or "trapped" in result.stdout)

    def test_route_runs(self):
        result = run_cli(
            "route", "--seed", "1", "--start", "39,39",
            "--declination", "15", "--escape", env_extra=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Simulation", result.stdout)
        self.assertIn("regret", result.stdout)

    def test_cli_bench_writes_labelled_results(self):
        output = Path(self._tmp.name) / "cli-results.json"
        result = run_cli(
            "bench", "--seeds", "2", "--output", str(output),
            env_extra=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertTrue(payload["simulation"])
        self.assertIsInstance(payload["scenarios"], dict)
        self.assertTrue(payload["scenarios"])
        if not CORE_PRESENT:
            self.assertIn("fake_scenario", payload["scenarios"])

    def test_bench_script_writes_labelled_results(self):
        output = Path(self._tmp.name) / "bench-results.json"
        env = dict(os.environ)
        env.update(self.env)
        result = subprocess.run(
            [sys.executable, str(BENCH), "--seeds", "2",
             "--output", str(output)],
            capture_output=True, text=True, env=env, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Simulation", result.stdout)
        payload = json.loads(output.read_text(encoding="utf-8"))
        self.assertTrue(payload["simulation"])
        self.assertTrue(payload["scenarios"])
        if not CORE_PRESENT:
            self.assertIn("fake_scenario", payload["scenarios"])


if __name__ == "__main__":
    unittest.main()
