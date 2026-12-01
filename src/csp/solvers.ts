import { runPreprocessing } from "./ac3.ts";
import {
  buildAllocationRows,
  buildCSP,
  checkAssignmentConsistency,
  cloneCSP,
  evaluateCompleteConflicts,
  validateSolution,
} from "./cspCore.ts";
import type { RoadNetwork } from "./routing.ts";
import type {
  CSPProblem,
  Emergency,
  PreprocessingResult,
  RouteInfo,
  SolverResult,
  Station,
  TraceEvent,
} from "./types.ts";

/** Mulberry32 deterministic seeded PRNG for reproducible Local Search */
function createRNG(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function variableOrder(csp: CSPProblem, useMRV: boolean): string[] {
  if (useMRV) {
    return [...csp.variables]
      .sort(
        (a, b) =>
          (csp.domains.get(a.varId)?.length ?? 0) - (csp.domains.get(b.varId)?.length ?? 0) ||
          a.varId.localeCompare(b.varId)
      )
      .map((v) => v.varId);
  }
  return csp.variables.map((v) => v.varId);
}

// --------------------------------------------------------------------------- //
// Solver 1: Recursive Chronological Backtracking Search
// --------------------------------------------------------------------------- //
export function solveBacktracking(
  csp: CSPProblem,
  net: RoadNetwork,
  stations: Station[],
  emergencies: Emergency[],
  blockedEdges: Set<number>,
  speedKmh: number,
  opts: { useMRV?: boolean; nodeLimit?: number; recordTrace?: boolean } = {}
): SolverResult {
  const useMRV = opts.useMRV ?? false;
  const nodeLimit = opts.nodeLimit ?? 200_000;
  const recordTrace = opts.recordTrace ?? true;

  if (csp.variables.length === 0) {
    return {
      algorithm: "Backtracking",
      status: "Invalid Scenario",
      assignment: {},
      allocations: [],
      validation: null,
      elapsedMs: 0,
      constraintChecks: 0,
      searchNodes: 0,
      backtracks: 0,
      backjumps: null,
      jumpDistances: [],
      conflictSetUpdates: null,
      iterations: null,
      restarts: null,
      initialConflicts: null,
      finalConflicts: null,
      trace: [],
      diagnostic: "No active emergencies.",
    };
  }

  const order = variableOrder(csp, useMRV);
  const assignment: Record<string, string> = {};
  const trace: TraceEvent[] = [];
  let searchNodes = 0;
  let constraintChecks = 0;
  let backtracks = 0;
  let limitHit = false;

  const log = (ev: TraceEvent) => {
    if (recordTrace && trace.length < 400) trace.push(ev);
  };

  function bt(idx: number): boolean {
    if (idx === order.length) return true;
    if (searchNodes >= nodeLimit) {
      limitHit = true;
      return false;
    }
    const varId = order[idx];
    for (const dv of csp.domains.get(varId) ?? []) {
      if (searchNodes >= nodeLimit) {
        limitHit = true;
        return false;
      }
      searchNodes++;
      constraintChecks++;
      const res = checkAssignmentConsistency(csp, varId, dv.stationId, assignment);
      if (res.ok) {
        assignment[varId] = dv.stationId;
        log({
          step: searchNodes,
          action: "Assign",
          variable: varId,
          station: dv.stationId,
          detail: `t=${dv.travelTimeMin.toFixed(1)}m, cost=${Math.round(dv.dispatchCost)}`,
        });
        if (bt(idx + 1)) return true;
        if (limitHit) return false;
        delete assignment[varId];
        backtracks++;
        log({
          step: searchNodes,
          action: "Backtrack",
          variable: varId,
          station: dv.stationId,
          detail: `Dead end downstream; undoing ${varId}=${dv.stationId}`,
        });
      } else {
        log({
          step: searchNodes,
          action: "Conflict",
          variable: varId,
          station: dv.stationId,
          detail: res.reason,
        });
      }
    }
    return false;
  }

  const t0 = performance.now();
  const emptyVars = csp.variables.filter((v) => (csp.domains.get(v.varId)?.length ?? 0) === 0);
  const found = emptyVars.length === 0 ? bt(0) : false;
  const elapsedMs = Number((performance.now() - t0).toFixed(3));

  if (found) {
    const validation = validateSolution(net, stations, emergencies, blockedEdges, speedKmh, csp, assignment);
    return {
      algorithm: "Backtracking",
      status: validation.valid ? "Feasible Solution Found" : "Invalid Scenario",
      assignment: { ...assignment },
      allocations: buildAllocationRows(csp, assignment),
      validation,
      elapsedMs,
      constraintChecks,
      searchNodes,
      backtracks,
      backjumps: null,
      jumpDistances: [],
      conflictSetUpdates: null,
      iterations: null,
      restarts: null,
      initialConflicts: null,
      finalConflicts: null,
      trace,
      diagnostic: validation.valid ? "Independently verified by Solution Validator." : validation.errors.join("; "),
    };
  }

  return {
    algorithm: "Backtracking",
    status: limitHit ? "Search Limit Reached" : "Proven Infeasible",
    assignment: {},
    allocations: [],
    validation: null,
    elapsedMs,
    constraintChecks,
    searchNodes,
    backtracks,
    backjumps: null,
    jumpDistances: [],
    conflictSetUpdates: null,
    iterations: null,
    restarts: null,
    initialConflicts: null,
    finalConflicts: null,
    trace,
    diagnostic: limitHit
      ? `Search node limit (${nodeLimit.toLocaleString()}) reached.`
      : emptyVars.length > 0
        ? `Empty domain for ${emptyVars[0].varId}.`
        : "Exhaustive backtracking proved no feasible allocation exists.",
  };
}

// --------------------------------------------------------------------------- //
// Solver 2: Conflict-Directed Backjumping (CBJ)
// --------------------------------------------------------------------------- //
export function solveBackjumping(
  csp: CSPProblem,
  net: RoadNetwork,
  stations: Station[],
  emergencies: Emergency[],
  blockedEdges: Set<number>,
  speedKmh: number,
  opts: { useMRV?: boolean; nodeLimit?: number; recordTrace?: boolean } = {}
): SolverResult {
  const useMRV = opts.useMRV ?? false;
  const nodeLimit = opts.nodeLimit ?? 200_000;
  const recordTrace = opts.recordTrace ?? true;

  if (csp.variables.length === 0) {
    return {
      algorithm: "Backjumping (CBJ)",
      status: "Invalid Scenario",
      assignment: {},
      allocations: [],
      validation: null,
      elapsedMs: 0,
      constraintChecks: 0,
      searchNodes: 0,
      backtracks: 0,
      backjumps: 0,
      jumpDistances: [],
      conflictSetUpdates: 0,
      iterations: null,
      restarts: null,
      initialConflicts: null,
      finalConflicts: null,
      trace: [],
      diagnostic: "No active emergencies.",
    };
  }

  const order = variableOrder(csp, useMRV);
  const posOf = new Map<string, number>(order.map((v, i) => [v, i]));
  const n = order.length;
  const assignment: Record<string, string> = {};
  const conf: Set<number>[] = Array.from({ length: n }, () => new Set<number>());
  const trace: TraceEvent[] = [];

  let searchNodes = 0;
  let constraintChecks = 0;
  let backtracks = 0;
  let backjumps = 0;
  const jumpDistances: number[] = [];
  let conflictSetUpdates = 0;
  let limitHit = false;

  const log = (ev: TraceEvent) => {
    if (recordTrace && trace.length < 400) trace.push(ev);
  };

  // Returns: null -> solved, -1 -> proven infeasible, -2 -> limit hit, h>=0 -> jump target level
  function cbj(idx: number): number | null {
    if (idx === n) return null;
    if (searchNodes >= nodeLimit) {
      limitHit = true;
      return -2;
    }
    const varId = order[idx];
    conf[idx].clear();

    for (const dv of csp.domains.get(varId) ?? []) {
      if (searchNodes >= nodeLimit) {
        limitHit = true;
        return -2;
      }
      searchNodes++;
      constraintChecks++;
      const res = checkAssignmentConsistency(csp, varId, dv.stationId, assignment);
      if (res.ok) {
        assignment[varId] = dv.stationId;
        log({
          step: searchNodes,
          action: "Assign",
          variable: varId,
          station: dv.stationId,
          detail: `t=${dv.travelTimeMin.toFixed(1)}m, cost=${Math.round(dv.dispatchCost)}`,
        });
        const child = cbj(idx + 1);
        if (child === null) return null;
        if (child === -2) return -2;
        delete assignment[varId];
        if (child < idx) return child; // Skip this variable and jump higher!
      } else {
        let added = false;
        for (const cv of res.culprits) {
          const p = posOf.get(cv);
          if (p !== undefined && p < idx) {
            conf[idx].add(p);
            added = true;
          }
        }
        if (added) conflictSetUpdates++;
        log({
          step: searchNodes,
          action: "Conflict",
          variable: varId,
          station: dv.stationId,
          detail: `${res.reason} | conflict_set=[${[...conf[idx]].sort((a, b) => a - b).map((k) => order[k]).join(", ")}]`,
        });
      }
    }

    if (conf[idx].size === 0) return -1;
    let target = -1;
    for (const k of conf[idx]) if (k > target) target = k;

    let merged = false;
    for (const k of conf[idx]) {
      if (k !== target) {
        conf[target].add(k);
        merged = true;
      }
    }
    if (merged) conflictSetUpdates++;

    const dist = idx - target;
    if (dist > 1) {
      backjumps++;
      jumpDistances.push(dist);
      const skipped = order.slice(target + 1, idx);
      log({
        step: searchNodes,
        action: "Backjump",
        variable: varId,
        station: `→ ${order[target]}`,
        detail: `Jumped ${dist} levels to ${order[target]}, skipped [${skipped.join(", ")}]`,
      });
    } else {
      backtracks++;
      log({
        step: searchNodes,
        action: "Backtrack",
        variable: varId,
        station: `→ ${order[target]}`,
        detail: `Chronological step to ${order[target]}`,
      });
    }
    return target;
  }

  const t0 = performance.now();
  const emptyVars = csp.variables.filter((v) => (csp.domains.get(v.varId)?.length ?? 0) === 0);
  const outcome = emptyVars.length > 0 ? -1 : cbj(0);
  const elapsedMs = Number((performance.now() - t0).toFixed(3));

  if (outcome === null) {
    const validation = validateSolution(net, stations, emergencies, blockedEdges, speedKmh, csp, assignment);
    return {
      algorithm: "Backjumping (CBJ)",
      status: validation.valid ? "Feasible Solution Found" : "Invalid Scenario",
      assignment: { ...assignment },
      allocations: buildAllocationRows(csp, assignment),
      validation,
      elapsedMs,
      constraintChecks,
      searchNodes,
      backtracks,
      backjumps,
      jumpDistances,
      conflictSetUpdates,
      iterations: null,
      restarts: null,
      initialConflicts: null,
      finalConflicts: null,
      trace,
      diagnostic: validation.valid ? "Independently verified by Solution Validator." : validation.errors.join("; "),
    };
  }

  return {
    algorithm: "Backjumping (CBJ)",
    status: outcome === -2 || limitHit ? "Search Limit Reached" : "Proven Infeasible",
    assignment: {},
    allocations: [],
    validation: null,
    elapsedMs,
    constraintChecks,
    searchNodes,
    backtracks,
    backjumps,
    jumpDistances,
    conflictSetUpdates,
    iterations: null,
    restarts: null,
    initialConflicts: null,
    finalConflicts: null,
    trace,
    diagnostic:
      outcome === -2 || limitHit
        ? `Search node limit (${nodeLimit.toLocaleString()}) reached.`
        : emptyVars.length > 0
          ? `Empty domain for ${emptyVars[0].varId}.`
          : "CBJ proved no feasible allocation exists.",
  };
}

// --------------------------------------------------------------------------- //
// Solver 3: Local Search — Min-Conflicts
// --------------------------------------------------------------------------- //
export function solveMinConflicts(
  csp: CSPProblem,
  net: RoadNetwork,
  stations: Station[],
  emergencies: Emergency[],
  blockedEdges: Set<number>,
  speedKmh: number,
  opts: { maxIterations?: number; maxRestarts?: number; seed?: number; recordTrace?: boolean } = {}
): SolverResult {
  const maxIterations = opts.maxIterations ?? 1000;
  const maxRestarts = opts.maxRestarts ?? 10;
  const seed = opts.seed ?? 1234;
  const recordTrace = opts.recordTrace ?? true;

  if (csp.variables.length === 0) {
    return {
      algorithm: "Local Search (Min-Conflicts)",
      status: "Invalid Scenario",
      assignment: {},
      allocations: [],
      validation: null,
      elapsedMs: 0,
      constraintChecks: 0,
      searchNodes: null,
      backtracks: null,
      backjumps: null,
      jumpDistances: [],
      conflictSetUpdates: null,
      iterations: 0,
      restarts: 0,
      initialConflicts: 0,
      finalConflicts: 0,
      trace: [],
      diagnostic: "No active emergencies.",
    };
  }

  const emptyVars = csp.variables.filter((v) => (csp.domains.get(v.varId)?.length ?? 0) === 0);
  if (emptyVars.length > 0) {
    return {
      algorithm: "Local Search (Min-Conflicts)",
      status: "No Feasible Solution Found Within Limit",
      assignment: {},
      allocations: [],
      validation: null,
      elapsedMs: 0,
      constraintChecks: 0,
      searchNodes: null,
      backtracks: null,
      backjumps: null,
      jumpDistances: [],
      conflictSetUpdates: null,
      iterations: 0,
      restarts: 0,
      initialConflicts: emptyVars.length,
      finalConflicts: emptyVars.length,
      trace: [],
      diagnostic: `Cannot build initial complete assignment: empty domain for ${emptyVars[0].varId}.`,
    };
  }

  const rng = createRNG(seed);
  const trace: TraceEvent[] = [];
  let constraintChecks = 0;
  let totalIters = 0;
  let restartsUsed = 0;
  let initialConflicts: number | null = null;
  let bestConflicts = Infinity;

  const log = (ev: TraceEvent) => {
    if (recordTrace && trace.length < 400) trace.push(ev);
  };

  const t0 = performance.now();
  const itersPerRestart = Math.max(1, Math.floor(maxIterations / Math.max(1, maxRestarts + 1)));

  for (let r = 0; r <= maxRestarts; r++) {
    if (r > 0) restartsUsed++;
    const assignment: Record<string, string> = {};
    for (const v of csp.variables) {
      const dom = csp.domains.get(v.varId)!;
      assignment[v.varId] = r === 0 ? dom[0].stationId : dom[Math.floor(rng() * dom.length)].stationId;
    }

    let { score, conflicted } = evaluateCompleteConflicts(csp, assignment);
    constraintChecks++;
    if (initialConflicts === null) initialConflicts = score;
    if (score < bestConflicts) bestConflicts = score;

    log({
      step: totalIters,
      action: r === 0 ? "Init" : "Restart",
      variable: "-",
      station: "-",
      detail: `Restart #${r} | conflict_score=${score} | conflicted_vars=${conflicted.size}`,
    });

    if (score === 0) {
      const elapsedMs = Number((performance.now() - t0).toFixed(3));
      const validation = validateSolution(net, stations, emergencies, blockedEdges, speedKmh, csp, assignment);
      return {
        algorithm: "Local Search (Min-Conflicts)",
        status: validation.valid ? "Feasible Solution Found" : "Invalid Scenario",
        assignment: { ...assignment },
        allocations: buildAllocationRows(csp, assignment),
        validation,
        elapsedMs,
        constraintChecks,
        searchNodes: null,
        backtracks: null,
        backjumps: null,
        jumpDistances: [],
        conflictSetUpdates: null,
        iterations: totalIters,
        restarts: restartsUsed,
        initialConflicts,
        finalConflicts: 0,
        trace,
        diagnostic: "Independently verified by Solution Validator.",
      };
    }

    let stagnant = 0;
    for (let step = 0; step < itersPerRestart && totalIters < maxIterations; step++) {
      totalIters++;
      const confArr = [...conflicted].sort();
      const varId = confArr[Math.floor(rng() * confArr.length)];
      const curSid = assignment[varId];
      const dom = csp.domains.get(varId)!;

      let bestValScore = Infinity;
      let bestCands: string[] = [];
      for (const dv of dom) {
        assignment[varId] = dv.stationId;
        const evalRes = evaluateCompleteConflicts(csp, assignment);
        constraintChecks++;
        if (evalRes.score < bestValScore) {
          bestValScore = evalRes.score;
          bestCands = [dv.stationId];
        } else if (evalRes.score === bestValScore) {
          bestCands.push(dv.stationId);
        }
      }

      const nonCur = bestCands.filter((s) => s !== curSid);
      const chosen = nonCur.length > 0 ? nonCur[Math.floor(rng() * nonCur.length)] : bestCands[Math.floor(rng() * bestCands.length)];
      assignment[varId] = chosen;

      const nextEval = evaluateCompleteConflicts(csp, assignment);
      constraintChecks++;
      if (nextEval.score < bestConflicts) bestConflicts = nextEval.score;
      stagnant = nextEval.score < score ? 0 : stagnant + 1;
      score = nextEval.score;
      conflicted = nextEval.conflicted;

      log({
        step: totalIters,
        action: "Repair",
        variable: varId,
        station: `${curSid} → ${chosen}`,
        detail: `conflict_score=${score} | remaining_conflicted=${conflicted.size}`,
      });

      if (score === 0) {
        const elapsedMs = Number((performance.now() - t0).toFixed(3));
        const validation = validateSolution(net, stations, emergencies, blockedEdges, speedKmh, csp, assignment);
        return {
          algorithm: "Local Search (Min-Conflicts)",
          status: validation.valid ? "Feasible Solution Found" : "Invalid Scenario",
          assignment: { ...assignment },
          allocations: buildAllocationRows(csp, assignment),
          validation,
          elapsedMs,
          constraintChecks,
          searchNodes: null,
          backtracks: null,
          backjumps: null,
          jumpDistances: [],
          conflictSetUpdates: null,
          iterations: totalIters,
          restarts: restartsUsed,
          initialConflicts,
          finalConflicts: 0,
          trace,
          diagnostic: "Independently verified by Solution Validator.",
        };
      }

      if (stagnant >= Math.max(15, csp.variables.length * 3)) break;
    }

    if (totalIters >= maxIterations) break;
  }

  const elapsedMs = Number((performance.now() - t0).toFixed(3));
  return {
    algorithm: "Local Search (Min-Conflicts)",
    status: "No Feasible Solution Found Within Limit",
    assignment: {},
    allocations: [],
    validation: null,
    elapsedMs,
    constraintChecks,
    searchNodes: null,
    backtracks: null,
    backjumps: null,
    jumpDistances: [],
    conflictSetUpdates: null,
    iterations: totalIters,
    restarts: restartsUsed,
    initialConflicts: initialConflicts ?? 0,
    finalConflicts: bestConflicts,
    trace,
    diagnostic: `No feasible solution found within ${totalIters} iterations and ${restartsUsed} restarts (lowest conflict score: ${bestConflicts}). Local Search is incomplete and does not prove infeasibility.`,
  };
}

// --------------------------------------------------------------------------- //
// Fair Isolated "Run All & Compare"
// --------------------------------------------------------------------------- //
export function runAllAndCompare(
  net: RoadNetwork,
  stations: Station[],
  emergencies: Emergency[],
  routingTable: Map<string, RouteInfo>,
  blockedEdges: Set<number>,
  speedKmh: number,
  opts: { useMRV?: boolean; maxIterations?: number; maxRestarts?: number; seed?: number } = {}
): { csp: CSPProblem; prep: PreprocessingResult; results: Record<string, SolverResult> } {
  const baseCSP = buildCSP(stations, emergencies, routingTable);
  const prep = runPreprocessing(baseCSP);

  const btClean = solveBacktracking(cloneCSP(baseCSP), net, stations, emergencies, blockedEdges, speedKmh, {
    useMRV: opts.useMRV,
    recordTrace: false,
  });
  btClean.trace = solveBacktracking(cloneCSP(baseCSP), net, stations, emergencies, blockedEdges, speedKmh, {
    useMRV: opts.useMRV,
    recordTrace: true,
  }).trace;

  const cbjClean = solveBackjumping(cloneCSP(baseCSP), net, stations, emergencies, blockedEdges, speedKmh, {
    useMRV: opts.useMRV,
    recordTrace: false,
  });
  cbjClean.trace = solveBackjumping(cloneCSP(baseCSP), net, stations, emergencies, blockedEdges, speedKmh, {
    useMRV: opts.useMRV,
    recordTrace: true,
  }).trace;

  const lsClean = solveMinConflicts(cloneCSP(baseCSP), net, stations, emergencies, blockedEdges, speedKmh, {
    maxIterations: opts.maxIterations,
    maxRestarts: opts.maxRestarts,
    seed: opts.seed,
    recordTrace: false,
  });
  lsClean.trace = solveMinConflicts(cloneCSP(baseCSP), net, stations, emergencies, blockedEdges, speedKmh, {
    maxIterations: opts.maxIterations,
    maxRestarts: opts.maxRestarts,
    seed: opts.seed,
    recordTrace: true,
  }).trace;

  return {
    csp: baseCSP,
    prep,
    results: {
      "Backtracking": btClean,
      "Backjumping (CBJ)": cbjClean,
      "Local Search (Min-Conflicts)": lsClean,
    },
  };
}
