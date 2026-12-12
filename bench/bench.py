#!/usr/bin/env python3
"""Compass Protocol benchmark runner (simulation).

Runs ``compass.sim.run_benchmark`` over seeded synthetic terrains and
writes ``bench/results.json``. If the core simulation is absent this
script refuses: exit code 2, and it writes nothing. Results are never
fabricated or placeholder-filled; results.json exists only when a
real benchmark run produced it.

Usage:
    python3 bench/bench.py [--seeds N] [--output PATH]

Exit codes: 0 ok, 2 usage error or missing core, 1 runtime error.
Python 3.10+ standard library only.
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "bench" / "results.json"
LABEL = (
    "Simulation benchmark: synthetic seeded terrains, "
    "not a real network measurement."
)


def _load_run_benchmark():
    """Import and return compass.sim.run_benchmark.

    Raises ImportError if the core simulation is absent or broken;
    callers distinguish "missing core" via _is_missing_core.
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from compass.sim import run_benchmark

    return run_benchmark


def _is_missing_core(exc):
    """True when the import failed because the compass core is absent."""
    name = getattr(exc, "name", None) or ""
    return isinstance(exc, ModuleNotFoundError) and (
        name == "compass" or name.startswith("compass.")
    )


def _write_results(output, payload):
    """Write payload as JSON to output, atomically where possible."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, sort_keys=True, default=str) + "\n"
    fd, tmp_name = tempfile.mkstemp(
        dir=str(output.parent), prefix=output.name + ".", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_name, output)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _print_summary(scenarios):
    """Print a compact per-scenario summary; tolerant of shape drift."""
    print(LABEL)
    if not isinstance(scenarios, dict):
        return
    for name in sorted(scenarios):
        entry = scenarios[name]
        print(f"  {name}:")
        if isinstance(entry, dict):
            for router in sorted(entry):
                metrics = entry[router]
                if isinstance(metrics, dict):
                    parts = ", ".join(
                        f"{key}={metrics[key]}" for key in sorted(metrics)
                    )
                    print(f"    {router}: {parts}")
                else:
                    print(f"    {router}: {metrics}")
        else:
            print(f"    {entry}")


def build_payload(scenarios, seeds):
    return {
        "simulation": True,
        "label": LABEL,
        "generated_by": "bench/bench.py",
        "seeds": list(seeds),
        "scenarios": scenarios,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="bench.py",
        description="Run the Compass Protocol simulation benchmark "
        "and write bench/results.json. Refuses (exit 2, writes "
        "nothing) if the core simulation is absent.",
    )
    parser.add_argument(
        "--seeds",
        type=int,
        default=20,
        help="number of seeds, starting at 0 (default: 20)",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT),
        help="where to write results JSON "
        "(default: bench/results.json)",
    )
    args = parser.parse_args(argv)
    if args.seeds < 1:
        parser.error("--seeds must be at least 1")

    try:
        run_benchmark = _load_run_benchmark()
    except ImportError as exc:
        if _is_missing_core(exc):
            print(
                "error: compass core simulation is not available "
                f"({exc}); refusing to fabricate benchmark results. "
                "Merge the core slice first, then re-run.",
                file=sys.stderr,
            )
            return 2
        print(f"error: could not import compass core: {exc}", file=sys.stderr)
        return 1

    seeds = range(args.seeds)
    try:
        scenarios = run_benchmark(seeds=seeds)
    except Exception as exc:  # benchmark itself failed: no output written
        print(f"error: benchmark run failed: {exc}", file=sys.stderr)
        return 1
    if not isinstance(scenarios, dict) or not scenarios:
        print(
            "error: benchmark returned no scenarios; writing nothing.",
            file=sys.stderr,
        )
        return 1

    try:
        _write_results(args.output, build_payload(scenarios, seeds))
    except OSError as exc:
        print(f"error: could not write results: {exc}", file=sys.stderr)
        return 1

    _print_summary(scenarios)
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
