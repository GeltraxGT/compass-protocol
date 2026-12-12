"""Compass Protocol: direction, not destination.

Gradient-following routing on a simulated signal terrain, with magnetic
declination (biased bearings) and local-minima traps measured against an
addressed shortest-path baseline. Simulation / research example.
"""

from .core import (
    AddressedRouter,
    Cell,
    CompassRouter,
    RouteResult,
    Terrain,
    Well,
    make_terrain,
)
from .sim import run_benchmark

__version__ = "0.1.0"

__all__ = [
    "AddressedRouter",
    "Cell",
    "CompassRouter",
    "RouteResult",
    "Terrain",
    "Well",
    "make_terrain",
    "run_benchmark",
    "__version__",
]
