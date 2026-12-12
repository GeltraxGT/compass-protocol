# Compass Protocol — Specification

```text
Independent simulation specification
Category: Experimental (simulation / research example)
Status:   Not an IETF document. Not an Internet Standard.
          This document borrows RFC layout only; it has no IETF
          standing, no RFC number, and no IANA assignments.
```

## Abstract

The Compass Protocol is a simulation of routing by direction rather
than destination. A router does not know where the destination is. It
repeatedly reads a scalar signal at neighbouring positions — latency,
cost, staleness, or any quantity where lower is better — estimates the
downhill bearing of that signal, and steps in that direction. Two
failure modes are first-class citizens: *declination*, a systematic
bias in the perceived bearing (the magnetic-compass error, borrowed
as a metaphor), and *local minima*, traps where every neighbour looks
worse even though a better region exists elsewhere.

This is a synthetic grid simulation. Nothing here is a measurement of
a real network, and no claim of optimality is made. The honest
comparison throughout is against an *addressed* router that knows the
destination cell exactly: that router is expected to win when the
destination is known and static, and the interesting questions are
what happens when the address is unknown, stale, or the gradient
itself moves.

## 1. Introduction

Addressed routing answers "how do I get to cell X?" Compass routing
answers a weaker question: "which way is better from here?" That
weaker question is sometimes the only one available — the destination
may be unnamed, may have moved, or may be defined only by a quality
("the freshest replica", "the cheapest capacity", "the lowest-latency
endpoint") rather than by an identity.

The price of asking the weaker question is that gradient following
can be fooled: by a biased bearing sensor (declination), by noise in
the signal, and by local minima. This specification defines the
signal model, the routing loop, the escape behaviour, and the
security considerations that follow from trusting a signal anyone
might be able to paint.

### 1.1. Requirements language

The key words "MUST", "MUST NOT", "SHOULD", "SHOULD NOT", and "MAY"
in this document are to be interpreted as described in RFC 2119 /
RFC 8174, as a matter of writing convention only. This document is
not published by the IETF and the convention carries no standards
authority here.

### 1.2. Simulation labelling

Every artefact of this project — benchmark output, CLI output, and
the browser demo — MUST be labelled as a simulation. Synthetic
terrain values MUST NOT be presented as measurements of any real
system.

## 2. Terminology

- **Terrain**: a rectangular grid of cells, each holding a scalar
  signal value. Lower is better.
- **Signal**: the scalar at a cell (latency / cost / freshness in the
  motivating examples; unitless in the simulation).
- **Well**: a basin in the terrain around a low cell. The deepest
  well contains the **global minimum**; shallower wells contain
  **local minima**.
- **Bearing**: a direction on the compass, estimated from the signal
  values around the current cell.
- **Declination**: a systematic, constant angular bias applied to
  the perceived bearing, in degrees. Named for magnetic declination,
  the angle between magnetic north and true north.
- **Trapped**: a route that stops at a local minimum that is not
  (within tolerance of) the global minimum.
- **Regret**: final signal value minus the global-minimum value.
  Zero is perfect; positive regret is how much worse than the best
  cell the router settled for.
- **Escape**: a bounded excursion out of a local minimum — uphill
  steps or a short random walk — after which gradient following
  resumes.
- **Addressed router**: the baseline that knows the destination cell
  and routes to it by shortest path, ignoring the signal.

## 3. Signal model

The reference terrain is a `width × height` grid (40×40 by default)
generated deterministically from a seed as a sum of wells: one deep
global well plus shallower local wells, with optional additive noise.
The same seed MUST produce identical values, so that routers can be
compared on identical terrain and identical starts.

Properties the model assumes, and which a real deployment would have
to re-examine:

1. The signal is a single scalar with a total order: lower is
   better, everywhere, for everyone.
2. The signal is readable at the current cell and its eight
   neighbours (the 8-neighbourhood, clipped at grid edges) before
   each step.
3. The signal is mostly smooth: wells have slopes a router can
   descend. Pure white-noise terrain has no usable bearing.
4. Reading the signal is free and instantaneous. Probing cost,
   staleness of the reading itself, and partial observability are
   out of scope (see Section 10).

## 4. Bearing estimation and the routing loop

At each step the compass router:

1. Reads the signal at the current cell and its neighbours.
2. Estimates the downhill bearing from those neighbour values. The
   exact estimator is a local policy choice — for example, weighting
   each neighbour direction by how much better that neighbour is, or
   taking the direction of the single best neighbour — but an
   implementation MUST document which estimator it uses, because
   estimator choice changes behaviour under noise and declination.
3. Rotates the estimated bearing by the configured declination
   (Section 5) to obtain the perceived bearing.
4. Steps to the neighbour most aligned with the perceived bearing.
5. Repeats, re-reading the signal at every step. The router MUST NOT
   cache a destination or a plan; re-reading is what lets it follow
   a shifting gradient (Section 7).

Additional rules:

- A router MUST NOT revisit a cell during ordinary gradient
  following; revisits are permitted only as part of an escape
  (Section 6). This prevents two-cell oscillation when the perceived
  bearing points back the way the router came.
- A route MUST terminate within a bounded number of steps
  (`max_steps`, 500 by default), whatever the terrain does.
- Termination at a cell with no better neighbour is a local
  minimum. The route is a **success** if that cell is the global
  minimum cell or within a stated tolerance of the global-minimum
  value; otherwise the router is **trapped** and MUST report so,
  with its regret, rather than reporting success.

A route result reports: the path taken, success/trapped status, step
count, final and global values, regret, number of escapes used, and
a human-readable reason for termination.

## 5. Declination

Declination is a constant angular bias between the true downhill
bearing and the bearing the router perceives, configured in degrees
(`declination_deg`). Positive declination rotates the perceived
bearing clockwise in the usual bearing convention (clockwise from
north); an implementation mapping bearings onto grid coordinates
MUST document how its y-axis orientation affects the sign.

Declination models systematically biased signal bearings: a sensor
calibration error, a consistently skewed cost estimate, a stale
geographic prior. Unlike noise, it does not average out over steps —
every step is deflected the same way, so routes curve, overshoot
wells sideways, and can orbit or settle on a well's flank. The
benchmark measures declination at 15, 30, and 60 degrees to show the
degradation curve rather than a single anecdote; whatever those
numbers say is what gets published (Section 9).

Mitigations, in increasing order of machinery: calibrate the bias
out if it can be measured against a known reference; widen the
acceptance cone so small deflections still step downhill; or treat
persistent sideways drift (signal not improving while steps
accumulate) as a declination symptom and re-estimate the bias
online. The reference simulation implements none of these; it
measures the damage.

## 6. Local minima and escape

A local minimum is a cell whose neighbours are all worse, while a
better cell exists elsewhere. Gradient following alone cannot leave
one: every legal step looks like a mistake. Terrains with many wells
are trap-dense, and a router without escape will report trapped
routes there. That is correct, honest behaviour — not a bug to hide.

With escape enabled, a trapped router MAY make a bounded number of
escape attempts (`max_escapes`, 3 by default): a short uphill or
random walk away from the minimum, after which gradient following
resumes from wherever it landed. Escapes MUST be counted and
reported in the route result, MUST be bounded (an unbounded random
walk is not routing), and MUST respect the overall step bound.
Whether escape actually helps — success rate gained versus steps
spent — is an empirical question the benchmark answers per scenario
(`local_minima_many` runs escape on and off on the same terrains);
this specification does not prejudge it.

## 7. Shifting gradients

The signal field can change under the router: in the benchmark's
`shifting_gradient` scenario the global well moves mid-route. The
compass router, re-reading the signal each step and holding no
destination, follows the new gradient. The addressed router, holding
the old destination cell, faithfully arrives at where the answer
used to be. This is the scenario compass routing exists for, and the
mirror image of `known_static`, where the addressed router's exact
knowledge should beat gradient following. Both results belong in the
published numbers.

Implementations MUST NOT smuggle destination knowledge into the
compass router to win the shifting scenario (for example by peeking
at the post-shift global minimum); the only information available at
each step is the signal around the current cell.

## 8. Comparison with addressed routing

| Property                  | Compass router              | Addressed router            |
|---------------------------|-----------------------------|-----------------------------|
| Needs destination identity| No                          | Yes, exact cell             |
| Needs signal readings     | Yes, every step             | No                          |
| Known static destination  | Indirect; may trap          | Shortest path; should win   |
| Unknown destination       | Routes by quality           | Cannot start / wrong target |
| Stale/wrong address       | Unaffected (no address)     | Arrives at the wrong cell   |
| Gradient shifts mid-route | Re-reads and follows        | Goes to the old cell        |
| Failure mode              | Local minima, declination   | Stale data, confidently     |
| Optimality guarantee      | None                        | Shortest path (BFS)         |

The addressed baseline routes by breadth-first / Manhattan shortest
path ignoring the signal. A stale destination is modelled by handing
it the old cell. Neither router is "better" in general; they fail in
opposite directions, which is the point of measuring both.

## 9. Benchmark methodology

`bench/bench.py` runs the simulation benchmark
(`sim.run_benchmark`) over seeded scenarios, with identical terrains
and starts across routers, and writes `bench/results.json`:

- `known_static` — addressed with the exact destination vs compass.
- `unknown_destination` — addressed with a wrong/stale address vs
  compass.
- `shifting_gradient` — global well moves mid-route (Section 7).
- `declination_15`, `declination_30`, `declination_60` — compass
  under increasing bearing bias.
- `local_minima_many` — many wells (14), escape on vs off.
- `noisy_signal` — compass reading a noisy signal.

Metrics per router: success rate, mean steps, mean regret, trapped
rate. The benchmark MUST refuse to run — exit code 2, writing
nothing — if the core simulation is absent. Fabricated or
placeholder results MUST NOT be written under any circumstances;
`bench/results.json` exists only when a real run produced it.

## 10. Security considerations

Compass routing trusts a signal. Anything that can paint the signal
can steer the router, and the failure modes are worth naming:

- **Signal spoofing (false north).** An attacker who can advertise
  artificially low signal values — a fake "freshest replica", a
  forged low-latency claim — becomes magnetic north: every compass
  router in earshot turns toward them. Addressed routing with
  authenticated identities does not have this exact hole; compass
  routing MUST therefore authenticate signal sources wherever the
  signal crosses a trust boundary, or treat unauthenticated signal
  as advisory only.
- **Gradient poisoning.** Subtler than spoofing: nudging values to
  bend bearings rather than win outright — deflecting traffic past a
  observer, away from a competitor, or into a congested region.
  Because declination already bends every bearing, small poisoning
  can hide inside expected bias. Defences: bound plausible signal
  change per step, cross-check independent signal sources, and
  alarm on systematic bearing drift.
- **Trap farming.** Deliberately digging local minima — regions that
  look locally optimal — to capture gradient-following routers and
  hold them (or charge them to leave). Escape budgets bound the
  damage a single trap can do, but a farmed field of traps can
  exhaust `max_escapes`. Routers SHOULD treat repeated trapping as a
  signal about the terrain's trustworthiness, not just bad luck.
- **Declination as an attack.** If an attacker can bias the bearing
  estimate itself (compromised sensor, skewed cost feed), the router
  curves predictably. Calibration against an independent reference
  is the mitigation; uncalibrated compass routing over adversarial
  signal is steering by whoever shouts the smoothest lie.
- **Location and intent inference.** A router probing neighbours
  reveals where it is and what quality it seeks. In the simulation
  this is free; in a real system, probing patterns leak.
- **Resource exhaustion.** Escapes and long routes cost steps.
  `max_steps` and `max_escapes` MUST be enforced so a hostile
  terrain cannot keep a router walking forever.

None of these defences are implemented in the simulation; they are
recorded here because a protocol that follows signals inherits the
signal's threat model.

## 11. Honest limits

- This is a **simulation**: a synthetic grid, sum-of-wells terrain,
  seeded randomness. It demonstrates dynamics, not deployment
  readiness. No real network, latency, or cost was measured.
- Gradient following has **no optimality guarantee**. It traps in
  local minima, curves under declination, and jitters under noise.
  The addressed router wins the known-static case and this document
  says so plainly.
- The signal model is generous: scalar, smooth, free to read,
  readable at all eight neighbours, identical for every router.
  Real signals are vector-valued, stale, expensive to probe, and
  observer-dependent.
- Terrain structure drives results. Well count, depth ratios, grid
  size, start position, tolerance, and seed set all move the
  numbers; benchmark figures are properties of the stated scenarios,
  not of "compass routing" in the abstract.
- Escape is a heuristic with a budget, not a completeness result.
  Some terrains will trap every bounded-escape router.
- The browser demo mirrors the core rules at smaller scale in
  JavaScript; it is illustrative and not byte-identical to the
  Python core.
- Security mitigations in Section 10 are specified, not
  implemented. Do not route anything real by unauthenticated signal
  on the strength of this document.

## 12. Command-line interface

`bin/compass` provides three subcommands:

- `demo` — run compass and addressed routers on one seeded terrain
  and print both results, labelled as simulation.
- `route` — run a single compass route (seed, start, declination,
  escape, step bound configurable) and print the result.
- `bench` — run the benchmark of Section 9 and write
  `bench/results.json`.

Exit codes: `0` success; `2` usage error or missing core simulation
(the CLI refuses rather than fabricating output); `1` runtime error.
A trapped route is a result, not a CLI error, and exits `0`.

## 13. IANA considerations

None. This document is not an IETF publication and requests no
assignments.

## 14. References

No normative references. Informative background, in prose only:
gradient descent and local minima (optimisation), magnetic
declination (navigation), and breadth-first search (graph routing).
The binding build contract for this repository is `CONTRACT.md`.
