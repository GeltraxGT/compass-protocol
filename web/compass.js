"use strict";
/*
 * Compass Protocol demo — in-browser simulation.
 * Mirrors the Python core rules at a smaller scale (36x36 grid):
 * seeded sum-of-wells terrain, downhill-bearing estimation from the
 * 8-neighbourhood, declination rotation, step to the unvisited neighbour
 * most aligned with the perceived bearing, stop at a local minimum,
 * bounded escapes, addressed (Manhattan shortest path) baseline, and a
 * mid-route gradient shift. Not byte-identical to the core; numbers will
 * differ from the benchmark. Zero external resources.
 */

var W = 36, H = 36;
var TOLERANCE = 2.5;      // value units within global min counts as success
var MAX_STEPS = 500;
var MAX_ESCAPES = 3;
var ESCAPE_WALK = 6;      // uphill/random steps per escape
var SHIFT_STEP = 5;       // step at which the global well moves, if enabled

/* ---------- seeded RNG (mulberry32) ---------- */
function makeRng(seed) {
  var a = (seed >>> 0) || 1;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    var t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/* ---------- terrain: sum of wells, lower is better ---------- */
function makeWells(seed, wellCount) {
  var rng = makeRng(seed * 2654435761 + 97);
  var wells = [];
  // One deep global well.
  wells.push({
    x: 5 + rng() * (W - 10), y: 5 + rng() * (H - 10),
    depth: 92, sigma: 5.5, global: true
  });
  // Shallower local wells, kept apart where possible.
  var tries = 0;
  while (wells.length < wellCount && tries < 400) {
    tries++;
    var cand = {
      x: 3 + rng() * (W - 6), y: 3 + rng() * (H - 6),
      depth: 40 + rng() * 26, sigma: 3 + rng() * 1.6, global: false
    };
    var ok = true;
    for (var i = 0; i < wells.length; i++) {
      var dx = cand.x - wells[i].x, dy = cand.y - wells[i].y;
      if (dx * dx + dy * dy < 64) { ok = false; break; }
    }
    if (ok || tries > 300) wells.push(cand);
  }
  return wells;
}

function shiftedWells(wells, seed, start) {
  // Move only the global well, to a seeded spot far from its old home.
  var rng = makeRng(seed * 40503 + 12345);
  var old = wells[0], best = null, bestScore = -1;
  for (var i = 0; i < 60; i++) {
    var cand = { x: 5 + rng() * (W - 10), y: 5 + rng() * (H - 10) };
    var dOld = Math.hypot(cand.x - old.x, cand.y - old.y);
    var dStart = Math.hypot(cand.x - start.x, cand.y - start.y);
    var score = Math.min(dOld, dStart);
    if (score > bestScore) { bestScore = score; best = cand; }
  }
  var copy = wells.map(function (w) {
    return { x: w.x, y: w.y, depth: w.depth, sigma: w.sigma, global: w.global };
  });
  copy[0].x = best.x; copy[0].y = best.y;
  return copy;
}

function gridFromWells(wells) {
  var grid = new Float64Array(W * H);
  for (var y = 0; y < H; y++) {
    for (var x = 0; x < W; x++) {
      var pull = 0;
      for (var i = 0; i < wells.length; i++) {
        var w = wells[i];
        var dx = x - w.x, dy = y - w.y;
        pull += w.depth * Math.exp(-(dx * dx + dy * dy) / (2 * w.sigma * w.sigma));
      }
      // Soft floor: signal stays in (5, 100] even where wells overlap.
      grid[y * W + x] = 100 - 95 * Math.tanh(pull / 95);
    }
  }
  return grid;
}

function analyseGrid(grid) {
  var minIdx = 0, i;
  for (i = 1; i < grid.length; i++) if (grid[i] < grid[minIdx]) minIdx = i;
  var localMinima = [];
  for (var y = 0; y < H; y++) {
    for (var x = 0; x < W; x++) {
      var v = grid[y * W + x], isMin = true;
      neighbours(x, y).forEach(function (n) {
        if (grid[n.y * W + n.x] < v - 1e-12) isMin = false;
      });
      if (isMin && !(x === minIdx % W && y === Math.floor(minIdx / W))) {
        localMinima.push({ x: x, y: y });
      }
    }
  }
  return {
    globalCell: { x: minIdx % W, y: Math.floor(minIdx / W) },
    globalValue: grid[minIdx],
    localMinima: localMinima
  };
}

function neighbours(x, y) {
  var out = [];
  for (var dy = -1; dy <= 1; dy++) {
    for (var dx = -1; dx <= 1; dx++) {
      if (dx === 0 && dy === 0) continue;
      var nx = x + dx, ny = y + dy;
      if (nx >= 0 && nx < W && ny >= 0 && ny < H) out.push({ x: nx, y: ny, dx: dx, dy: dy });
    }
  }
  return out;
}

/* Downhill bearing estimated from neighbour values (weighted vector sum).
   Angle in screen coordinates: 0 = east, +90deg = south (y grows downward). */
function downhillBearing(grid, x, y) {
  var cur = grid[y * W + x], vx = 0, vy = 0;
  neighbours(x, y).forEach(function (n) {
    var drop = cur - grid[n.y * W + n.x];
    var len = Math.hypot(n.dx, n.dy);
    vx += drop * (n.dx / len);
    vy += drop * (n.dy / len);
  });
  if (Math.abs(vx) < 1e-12 && Math.abs(vy) < 1e-12) return null;
  return Math.atan2(vy, vx);
}

/* ---------- compass router (mirrors core rules) ---------- */
function routeCompass(phases, start, declinationDeg, escapeEnabled, seed) {
  var rng = makeRng(seed * 7919 + 13);
  var decl = declinationDeg * Math.PI / 180;
  var frames = [];
  var pos = { x: start.x, y: start.y };
  var visited = {};
  visited[pos.x + "," + pos.y] = true;
  var escapes = 0, escapeLeft = 0, phaseIdx = 0, shifted = false;
  var status = "Running";

  function phase() { return phases[phaseIdx]; }
  function frame() {
    var g = phase().grid;
    var bearing = downhillBearing(g, pos.x, pos.y);
    frames.push({
      x: pos.x, y: pos.y, phase: phaseIdx, escapes: escapes,
      value: g[pos.y * W + pos.x],
      globalValue: phase().info.globalValue,
      trueBearing: bearing,
      perceivedBearing: bearing === null ? null : bearing + decl
    });
  }
  frame();

  for (var step = 0; step < MAX_STEPS; step++) {
    if (phases.length > 1 && phaseIdx === 0 && frames.length - 1 >= SHIFT_STEP) {
      phaseIdx = 1; shifted = true;
      var lastFrame = frames[frames.length - 1];
      lastFrame.phase = 1;
      lastFrame.value = phase().grid[pos.y * W + pos.x];
      lastFrame.globalValue = phase().info.globalValue;
      lastFrame.trueBearing = downhillBearing(phase().grid, pos.x, pos.y);
      lastFrame.perceivedBearing =
        lastFrame.trueBearing === null ? null : lastFrame.trueBearing + decl;
    }
    var grid = phase().grid;
    var cur = grid[pos.y * W + pos.x];
    var nbrs = neighbours(pos.x, pos.y);
    var hasBetter = nbrs.some(function (n) { return grid[n.y * W + n.x] < cur - 1e-12; });

    if (escapeLeft > 0) {
      // Bounded uphill/random walk out of a trap; revisits allowed.
      var pick = nbrs[Math.floor(rng() * nbrs.length)];
      pos = { x: pick.x, y: pick.y };
      visited[pos.x + "," + pos.y] = true;
      escapeLeft--;
      frame();
      continue;
    }

    if (!hasBetter) {
      var regretHere = cur - phase().info.globalValue;
      if (regretHere <= TOLERANCE) { status = "Success — reached the global minimum"; break; }
      if (escapeEnabled && escapes < MAX_ESCAPES) {
        escapes++; escapeLeft = ESCAPE_WALK;
        continue;
      }
      status = "Trapped in a local minimum";
      break;
    }

    var bearing = downhillBearing(grid, pos.x, pos.y);
    var perceived = (bearing === null ? 0 : bearing) + decl;
    var ranked = nbrs
      .filter(function (n) { return !visited[n.x + "," + n.y]; })
      .map(function (n) {
        var ang = Math.atan2(n.dy, n.dx);
        return { n: n, align: Math.cos(ang - perceived) };
      })
      .sort(function (a, b) { return b.align - a.align; });
    if (ranked.length === 0) {
      status = (cur - phase().info.globalValue <= TOLERANCE)
        ? "Success — reached the global minimum"
        : "Trapped — every neighbour already visited";
      break;
    }
    pos = { x: ranked[0].n.x, y: ranked[0].n.y };
    visited[pos.x + "," + pos.y] = true;
    frame();
  }
  if (status === "Running") status = "Stopped — step limit reached";
  return finish(frames, status, escapes, shifted, phases.length > 1);
}

/* ---------- addressed router: Manhattan shortest path, signal-blind ---------- */
function routeAddressed(phases, start, destination) {
  var frames = [];
  var pos = { x: start.x, y: start.y };
  var phaseIdx = 0, shifted = false;
  function push() {
    var p = phases[phaseIdx];
    frames.push({
      x: pos.x, y: pos.y, phase: phaseIdx, escapes: 0,
      value: p.grid[pos.y * W + pos.x],
      globalValue: p.info.globalValue,
      trueBearing: downhillBearing(p.grid, pos.x, pos.y),
      perceivedBearing: downhillBearing(p.grid, pos.x, pos.y)
    });
  }
  push();
  var guard = 0;
  while ((pos.x !== destination.x || pos.y !== destination.y) && guard < MAX_STEPS) {
    guard++;
    if (phases.length > 1 && phaseIdx === 0 && frames.length - 1 >= SHIFT_STEP) {
      phaseIdx = 1; shifted = true;
      frames[frames.length - 1].phase = 1;
      frames[frames.length - 1].value = phases[1].grid[pos.y * W + pos.x];
      frames[frames.length - 1].globalValue = phases[1].info.globalValue;
    }
    // BFS/Manhattan: step along the axis with the larger remaining distance.
    if (Math.abs(destination.x - pos.x) >= Math.abs(destination.y - pos.y) && pos.x !== destination.x) {
      pos = { x: pos.x + Math.sign(destination.x - pos.x), y: pos.y };
    } else if (pos.y !== destination.y) {
      pos = { x: pos.x, y: pos.y + Math.sign(destination.y - pos.y) };
    } else {
      pos = { x: pos.x + Math.sign(destination.x - pos.x), y: pos.y };
    }
    push();
  }
  var last = frames[frames.length - 1];
  var regret = last.value - last.globalValue;
  var status;
  if (regret <= TOLERANCE) status = "Success — arrived at the destination (global minimum)";
  else if (shifted) status = "Arrived at a stale address — the gradient shifted";
  else status = "Arrived at the destination";
  return finish(frames, status, 0, shifted, phases.length > 1);
}

function finish(frames, status, escapes, shifted, shiftEnabled) {
  var last = frames[frames.length - 1];
  return {
    frames: frames,
    status: status,
    steps: frames.length - 1,
    finalValue: last.value,
    globalValue: last.globalValue,
    regret: last.value - last.globalValue,
    escapes: escapes,
    shifted: shifted,
    shiftEnabled: shiftEnabled
  };
}

/* ---------- page state ---------- */
var els = {};
["terrain", "needle", "loading", "declination", "declination-output", "wells",
 "wells-output", "seed", "shift", "escape", "play", "step", "run-end", "reset",
 "new-terrain", "status-line", "true-bearing", "perceived-bearing",
 "declination-readout"].forEach(function (id) { els[id] = document.getElementById(id); });

var reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
var sim = null;       // { phases, start, compass, addressed, mode }
var reveal = 0;       // frames revealed so far (shared clock for both routers)
var timer = null;

function currentMode() {
  var checked = document.querySelector('input[name="mode"]:checked');
  return checked ? checked.value : "compass";
}

function buildSim() {
  var seed = Math.max(0, parseInt(els.seed.value, 10) || 0);
  var wellCount = parseInt(els.wells.value, 10);
  var declination = parseInt(els.declination.value, 10);
  var wells = makeWells(seed, wellCount);
  var startRng = makeRng(seed * 31 + 7);
  var start = {
    x: 2 + Math.floor(startRng() * 8),
    y: 2 + Math.floor(startRng() * (H - 4))
  };
  var phases = [{ wells: wells, grid: gridFromWells(wells) }];
  phases[0].info = analyseGrid(phases[0].grid);
  if (els.shift.checked) {
    var moved = shiftedWells(wells, seed, start);
    var phase2 = { wells: moved, grid: gridFromWells(moved) };
    phase2.info = analyseGrid(phase2.grid);
    phases.push(phase2);
  }
  sim = {
    seed: seed, declination: declination, phases: phases, start: start,
    mode: currentMode(),
    compass: routeCompass(phases, start, declination, els.escape.checked, seed),
    addressed: routeAddressed(phases, start, phases[0].info.globalCell)
  };
  reveal = 0;
  stopTimer();
  draw();
  updateCounters();
  setStatus(readyMessage());
}

function readyMessage() {
  var parts = [];
  if (sim.mode !== "addressed") {
    parts.push("Compass route ready (" + sim.compass.steps + " steps).");
  }
  if (sim.mode !== "compass") {
    parts.push("Addressed route ready (" + sim.addressed.steps + " steps).");
  }
  if (els.shift.checked) {
    parts.push("Gradient shift armed at step " + SHIFT_STEP + ".");
  }
  parts.push("Press Play, or Step to walk one cell at a time.");
  return parts.join(" ");
}

function maxReveal() {
  var m = 0;
  if (sim.mode !== "addressed") m = Math.max(m, sim.compass.frames.length - 1);
  if (sim.mode !== "compass") m = Math.max(m, sim.addressed.frames.length - 1);
  return m;
}

function setStatus(text) { els["status-line"].textContent = text; }

/* ---------- drawing ---------- */
function colourFor(t) {
  // t: 0 = lowest (best, deep teal), 1 = highest (pale sand). Colour is a
  // aid only; markers, line styles and word counters carry the meaning.
  var stops = [
    [0.0, 18, 63, 61], [0.35, 32, 110, 102], [0.6, 122, 168, 140],
    [0.82, 214, 205, 160], [1.0, 239, 230, 207]
  ];
  for (var i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      var a = stops[i - 1], b = stops[i];
      var f = (t - a[0]) / (b[0] - a[0]);
      var r = Math.round(a[1] + f * (b[1] - a[1]));
      var g = Math.round(a[2] + f * (b[2] - a[2]));
      var bl = Math.round(a[3] + f * (b[3] - a[3]));
      return "rgb(" + r + "," + g + "," + bl + ")";
    }
  }
  return "rgb(239,230,207)";
}

function activePhaseIndex() {
  // Terrain switches to the shifted phase as soon as any shown route
  // has crossed the shift step.
  var phaseIdx = 0;
  [sim.compass, sim.addressed].forEach(function (route, i) {
    var shown = i === 0 ? sim.mode !== "addressed" : sim.mode !== "compass";
    if (!shown) return;
    var idx = Math.min(reveal, route.frames.length - 1);
    phaseIdx = Math.max(phaseIdx, route.frames[idx].phase);
  });
  return phaseIdx;
}

function draw() {
  var canvas = els.terrain, ctx = canvas.getContext("2d");
  var cell = canvas.width / W;
  var phaseIdx = activePhaseIndex();
  var phase = sim.phases[phaseIdx];
  var grid = phase.grid;
  var min = Infinity, max = -Infinity, i;
  for (i = 0; i < grid.length; i++) {
    if (grid[i] < min) min = grid[i];
    if (grid[i] > max) max = grid[i];
  }
  for (var y = 0; y < H; y++) {
    for (var x = 0; x < W; x++) {
      ctx.fillStyle = colourFor((grid[y * W + x] - min) / Math.max(1e-9, max - min));
      ctx.fillRect(x * cell, y * cell, Math.ceil(cell), Math.ceil(cell));
    }
  }

  // Local minima dots.
  ctx.fillStyle = "rgba(29,35,33,0.75)";
  phase.info.localMinima.forEach(function (m) {
    ctx.beginPath();
    ctx.arc((m.x + 0.5) * cell, (m.y + 0.5) * cell, cell * 0.14, 0, Math.PI * 2);
    ctx.fill();
  });

  function trace(route, style, dashed) {
    var upto = Math.min(reveal, route.frames.length - 1);
    if (upto < 1) return;
    ctx.strokeStyle = style;
    ctx.lineWidth = Math.max(2.5, cell * 0.22);
    ctx.lineJoin = "round"; ctx.lineCap = "round";
    ctx.setLineDash(dashed ? [cell * 0.55, cell * 0.4] : []);
    ctx.beginPath();
    for (var k = 0; k <= upto; k++) {
      var f = route.frames[k];
      var px = (f.x + 0.5) * cell, py = (f.y + 0.5) * cell;
      if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.stroke();
    ctx.setLineDash([]);
    var head = route.frames[upto];
    ctx.fillStyle = style;
    ctx.strokeStyle = "#fffdf6"; ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc((head.x + 0.5) * cell, (head.y + 0.5) * cell, cell * 0.34, 0, Math.PI * 2);
    ctx.fill(); ctx.stroke();
  }
  if (sim.mode !== "compass") trace(sim.addressed, "#274b73", true);
  if (sim.mode !== "addressed") trace(sim.compass, "#a44a24", false);

  function marker(cellPos, letter, fill) {
    var cx = (cellPos.x + 0.5) * cell, cy = (cellPos.y + 0.5) * cell;
    ctx.fillStyle = fill;
    ctx.strokeStyle = "#1d2321"; ctx.lineWidth = 1.5;
    ctx.beginPath(); ctx.arc(cx, cy, cell * 0.52, 0, Math.PI * 2);
    ctx.fill(); ctx.stroke();
    ctx.fillStyle = "#1d2321";
    ctx.font = "bold " + Math.round(cell * 0.72) + "px system-ui, sans-serif";
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText(letter, cx, cy + 1);
  }
  if (phaseIdx === 1) marker(sim.phases[0].info.globalCell, "O", "#e8dcc0");
  marker(phase.info.globalCell, "G", "#f2c14e");
  marker(sim.start, "S", "#fffdf6");

  drawNeedle();
}

function bearingWords(angle) {
  if (angle === null || angle === undefined) return "none — no downhill neighbour (local minimum)";
  var deg = angle * 180 / Math.PI;           // 0 east, +90 south, 180/-180 west, -90 north
  var compassDeg = ((deg + 90) % 360 + 360) % 360;  // 0 north, clockwise
  var names = ["north", "north-east", "east", "south-east",
               "south", "south-west", "west", "north-west"];
  var name = names[Math.round(compassDeg / 45) % 8];
  return Math.round(compassDeg) + "° (" + name + ")";
}

function currentCompassFrame() {
  var idx = Math.min(reveal, sim.compass.frames.length - 1);
  return sim.compass.frames[idx];
}

function drawNeedle() {
  var canvas = els.needle, ctx = canvas.getContext("2d");
  var cx = canvas.width / 2, cy = canvas.height / 2, r = canvas.width / 2 - 26;
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = "#5a625e"; ctx.lineWidth = 1.5;
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = "#1d2321";
  ctx.font = "bold 15px system-ui, sans-serif";
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  ctx.fillText("N", cx, cy - r - 13);
  ctx.fillText("S", cx, cy + r + 13);
  ctx.fillText("E", cx + r + 13, cy);
  ctx.fillText("W", cx - r - 13, cy);
  // Tick marks every 30 degrees.
  ctx.strokeStyle = "#b9b29c"; ctx.lineWidth = 1;
  for (var d = 0; d < 360; d += 30) {
    var a = d * Math.PI / 180;
    ctx.beginPath();
    ctx.moveTo(cx + Math.cos(a) * (r - 7), cy + Math.sin(a) * (r - 7));
    ctx.lineTo(cx + Math.cos(a) * r, cy + Math.sin(a) * r);
    ctx.stroke();
  }

  var frame = currentCompassFrame();
  function arrow(angle, style, dashed, letter) {
    if (angle === null || angle === undefined) return;
    var tipX = cx + Math.cos(angle) * (r - 16);
    var tipY = cy + Math.sin(angle) * (r - 16);
    ctx.strokeStyle = style; ctx.fillStyle = style;
    ctx.lineWidth = 3.5; ctx.lineCap = "round";
    ctx.setLineDash(dashed ? [7, 5] : []);
    ctx.beginPath(); ctx.moveTo(cx, cy); ctx.lineTo(tipX, tipY); ctx.stroke();
    ctx.setLineDash([]);
    var headA = 0.42, headL = 13;
    ctx.beginPath();
    ctx.moveTo(tipX, tipY);
    ctx.lineTo(tipX - headL * Math.cos(angle - headA), tipY - headL * Math.sin(angle - headA));
    ctx.lineTo(tipX - headL * Math.cos(angle + headA), tipY - headL * Math.sin(angle + headA));
    ctx.closePath(); ctx.fill();
    ctx.font = "bold 14px system-ui, sans-serif";
    ctx.fillText(letter,
      cx + Math.cos(angle) * (r - 34), cy + Math.sin(angle) * (r - 34));
  }
  arrow(frame.trueBearing, "#0f5e5c", false, "T");
  arrow(frame.perceivedBearing, "#a44a24", true, "P");
  ctx.fillStyle = "#1d2321";
  ctx.beginPath(); ctx.arc(cx, cy, 4, 0, Math.PI * 2); ctx.fill();

  els["true-bearing"].textContent = bearingWords(frame.trueBearing);
  els["perceived-bearing"].textContent = bearingWords(frame.perceivedBearing);
  els["declination-readout"].textContent =
    (sim.declination > 0 ? "+" : "") + sim.declination + "°";
}

/* ---------- counters in words ---------- */
function fmt(v) { return v === null || v === undefined ? "—" : v.toFixed(2); }

function updateCard(prefix, route, active) {
  var card = document.getElementById(prefix + "-counters");
  card.style.opacity = active ? "1" : "0.45";
  var idx = Math.min(reveal, route.frames.length - 1);
  var frame = route.frames[idx];
  var done = reveal >= route.frames.length - 1;
  document.getElementById(prefix + "-steps").textContent =
    idx + " of " + route.steps;
  document.getElementById(prefix + "-status").textContent = !active
    ? "Not shown in this mode"
    : done ? route.status
    : reveal === 0 ? "Not started" : "Running — step " + idx;
  document.getElementById(prefix + "-final").textContent = fmt(frame.value);
  document.getElementById(prefix + "-global").textContent = fmt(frame.globalValue);
  document.getElementById(prefix + "-regret").textContent =
    fmt(frame.value - frame.globalValue);
  document.getElementById(prefix + "-escapes").textContent = String(frame.escapes);
}

function updateCounters() {
  updateCard("compass", sim.compass, sim.mode !== "addressed");
  updateCard("addressed", sim.addressed, sim.mode !== "compass");
}

function finishMessage() {
  var parts = [];
  function describe(name, route) {
    var text = name + ": " + route.status + " after " + route.steps +
      " steps, regret " + fmt(route.regret) + " (final " + fmt(route.finalValue) +
      " vs global " + fmt(route.globalValue) + ")";
    if (route.escapes) text += ", " + route.escapes + " escape(s) used";
    if (route.shiftEnabled && !route.shifted) {
      text += "; the shift never happened because the route ended before step " + SHIFT_STEP;
    }
    return text + ".";
  }
  if (sim.mode !== "addressed") parts.push(describe("Compass", sim.compass));
  if (sim.mode !== "compass") parts.push(describe("Addressed", sim.addressed));
  return parts.join(" ");
}

/* ---------- playback ---------- */
function stopTimer() {
  if (timer !== null) { clearInterval(timer); timer = null; }
  els.play.textContent = "Play";
}

function advance(to) {
  reveal = Math.max(0, Math.min(to, maxReveal()));
  draw();
  updateCounters();
  if (reveal >= maxReveal()) {
    stopTimer();
    setStatus(finishMessage());
  }
}

function play() {
  if (timer !== null) { stopTimer(); setStatus("Paused at step " + reveal + "."); return; }
  if (reveal >= maxReveal()) reveal = 0;
  if (reducedMotion.matches) {
    // Reduced motion: no animation, jump to the finished route.
    advance(maxReveal());
    return;
  }
  els.play.textContent = "Pause";
  setStatus("Running…");
  timer = setInterval(function () { advance(reveal + 1); }, 130);
}

/* ---------- wiring ---------- */
function syncOutputs() {
  var d = parseInt(els.declination.value, 10);
  els["declination-output"].textContent = (d > 0 ? "+" : "") + d + "°";
  els["wells-output"].textContent = els.wells.value;
}

["declination", "wells", "seed", "shift", "escape"].forEach(function (id) {
  els[id].addEventListener("input", function () { syncOutputs(); buildSim(); });
  els[id].addEventListener("change", function () { syncOutputs(); buildSim(); });
});
document.querySelectorAll('input[name="mode"]').forEach(function (radio) {
  radio.addEventListener("change", buildSim);
});
els.play.addEventListener("click", play);
els.step.addEventListener("click", function () {
  stopTimer();
  if (reveal >= maxReveal()) { reveal = 0; draw(); updateCounters(); setStatus(readyMessage()); return; }
  advance(reveal + 1);
  if (reveal < maxReveal()) setStatus("Stepped to step " + reveal + " of " + maxReveal() + ".");
});
els["run-end"].addEventListener("click", function () { stopTimer(); advance(maxReveal()); });
els.reset.addEventListener("click", function () {
  stopTimer(); reveal = 0; draw(); updateCounters(); setStatus(readyMessage());
});
els["new-terrain"].addEventListener("click", function () {
  els.seed.value = String(Math.floor(Math.random() * 100000));
  buildSim();
});

document.addEventListener("keydown", function (event) {
  var tag = (event.target && event.target.tagName) || "";
  if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || tag === "BUTTON") return;
  if (event.metaKey || event.ctrlKey || event.altKey) return;
  var key = event.key.toLowerCase();
  if (key === " ") { event.preventDefault(); play(); }
  else if (key === "s") { els.step.click(); }
  else if (key === "r") { els.reset.click(); }
  else if (key === "n") { els["new-terrain"].click(); }
});

/* ---------- init (loading state clears once the first frame is drawn) ---------- */
syncOutputs();
buildSim();
requestAnimationFrame(function () {
  els.loading.hidden = true;
});
