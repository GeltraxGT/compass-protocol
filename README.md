# Compass Protocol

Direction, not destination: route by following a signal gradient
(latency / cost / freshness — lower is better) without ever learning
where the destination is. Magnetic declination biases every bearing;
local minima are traps where every neighbour looks worse.

**Live demo:** https://geltraxgt.github.io/compass-protocol/
**Spec:** [SPEC.md](SPEC.md) (RFC-style, explicitly not IETF)

![Demo](docs/screenshots/demo.png)
![Route trace, then declination trap](docs/screenshots/route.gif)

Simulation / research example throughout: synthetic seeded terrains,
not a real network measurement.

## How it works

- **Terrain** (`compass/core.py`): seeded sum-of-wells signal field —
  one deep global well, shallower local wells that hold real local
  minima. Deterministic per seed.
- **Compass router**: least-squares plane fit over the 8 neighbour
  readings estimates the downhill bearing; the bearing is rotated by
  the declination angle; the router steps to the most-aligned
  unvisited neighbour, even if it reads worse — that is how a biased
  compass does damage. It stops at a perceived local minimum: success
  within tolerance of the global value, otherwise trapped. Optional
  bounded escapes (persistent random-bearing walks) climb out.
- **Addressed baseline**: knows the destination cell, routes by
  shortest path (A*, Chebyshev) ignoring the signal. A wrong or stale
  address arrives efficiently and fails.
- **CLI**: `./bin/compass demo|bench|route` (exit 0/2/1; refuses to
  fabricate without the core). Demo is a labelled in-browser
  simulation mirroring the rules, not byte-identical to the core.

## Benchmark (real run, `bench/results.json`, 20 seeds, 40×40)

| scenario | compass success | compass steps | addressed success | addressed steps |
|---|---:|---:|---:|---:|
| known static | 1.00 | 33.2 | **1.00** | **21.8** |
| unknown destination | **1.00** | 33.2 | 0.00 | 13.3 |
| shifting gradient | **1.00** | 32.2 | 0.00 | 21.8 |
| declination 15° (escape off) | 0.70 | 21.6 | 1.00 | 21.8 |
| declination 30° (escape off) | 0.70 | 23.4 | 1.00 | 21.8 |
| declination 60° (escape off) | 0.80 | 47.8 | 1.00 | 21.8 |
| many local minima (escape on/off) | **1.00 / 0.60** | 34.0 / 21.1 | 1.00 | 20.9 |
| noisy signal σ=0.4 (escape off) | 0.50 | 20.0 | 1.00 | 21.8 |

Clean-compass reference (escape off): 0.75 success, 21.1 steps —
without escapes, one route in four ends in a trap even with a perfect
compass. Escapes are what buy the 1.00 rows above, at ~50% more steps.

Honest reading:

- **Addressed routing wins whenever the address is known and static**
  — same success, a third fewer steps. If you can run a directory,
  run the directory. The compass only earns its keep when the
  destination is unknown or the gradient shifts under it (addressed
  regret 31.6 / 37.0 there; compass ~0).
- **Declination mainly costs steps, not always success.** At 60° the
  biased router spirals (47.8 steps, 2.3× clean) and sometimes avoids
  traps by wandering — success 0.80 vs clean 0.75, published as
  measured, not spun. At 15–30° it is simply worse (0.70).
- **Noise is the quiet killer**: σ=0.4 halves success to 0.50.
- The CLI demo seed traps in 6 steps without escapes; that is the
  mechanism working as specified, not a bug.

## Honest limits

Toy 2-D grid, synthetic wells, exact neighbour readings except where
noise is modelled; no congestion, no multi-router interaction, no
transport/auth. Signal spoofing (false north) and gradient poisoning
are discussed in the SPEC, not solved. Declination is a constant
rotation; real bias fields vary by position. Step counts compare
mechanisms, not deployments.

## Run it

```sh
git clone https://github.com/GeltraxGT/compass-protocol.git
cd compass-protocol
python3 -m unittest discover -s tests -v
./bin/compass demo
./bin/compass bench
./bin/compass route --seed 1 --declination 30 --escape
```

## Future work

Position-varying declination fields with calibration landmarks,
momentum/annealing escapes, multi-router congestion on shared
gradients, signal authentication, second implementation against SPEC.

MIT licence.
