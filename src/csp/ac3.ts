import { binaryPairConsistent, stationCapacity, stationProvides } from "./cspCore.ts";
import type {
  CSPProblem,
  DomainValue,
  PreprocessingResult,
  PrunedEntry,
  ResourceType,
} from "./types.ts";

export function runPreprocessing(csp: CSPProblem): PreprocessingResult {
  const t0 = performance.now();

  const originalDomains: Record<string, string[]> = {};
  let origCount = 0;
  for (const v of csp.variables) {
    const ids = (csp.domains.get(v.varId) ?? []).map((dv) => dv.stationId);
    originalDomains[v.varId] = ids;
    origCount += ids.length;
  }

  const pruned: PrunedEntry[] = [];
  let infeasible = false;
  let infeasibleReason = "";

  // Stage A: Node Consistency (Unary Filtering)
  for (const v of csp.variables) {
    const kept: DomainValue[] = [];
    for (const dv of csp.domains.get(v.varId) ?? []) {
      const st = csp.stations.get(dv.stationId);
      let reason: string | null = null;
      if (!st || !stationProvides(st, v.resourceType)) {
        reason = `Station does not provide ${v.resourceType}`;
      } else if (stationCapacity(st, v.resourceType) <= 0) {
        reason = `Station has 0 available capacity for ${v.resourceType}`;
      } else if (!dv.reachable) {
        reason = "Unreachable (blocked road or outside active box)";
      } else if (dv.travelTimeMin > v.maxTimeMin + 1e-6) {
        reason = `Travel time ${dv.travelTimeMin.toFixed(1)}m > deadline ${v.maxTimeMin.toFixed(1)}m`;
      } else if (dv.dispatchCost > v.emergencyBudget + 1e-6) {
        reason = `Single dispatch cost ${Math.round(dv.dispatchCost)} > budget ${Math.round(v.emergencyBudget)}`;
      }

      if (reason !== null) {
        pruned.push({
          varId: v.varId,
          stationId: dv.stationId,
          stationName: dv.stationName,
          stage: "Unary (Node Consistency)",
          reason,
        });
      } else {
        kept.push(dv);
      }
    }

    csp.domains.set(v.varId, kept);
    if (kept.length === 0 && !infeasible) {
      infeasible = true;
      infeasibleReason = `Unary filtering emptied domain of ${v.varId} (${v.emergencyName} — ${v.resourceType}).`;
    }
  }

  const afterUnaryDomains: Record<string, string[]> = {};
  for (const v of csp.variables) {
    afterUnaryDomains[v.varId] = (csp.domains.get(v.varId) ?? []).map((dv) => dv.stationId);
  }

  // Stage B: Genuine Queue-Based Binary AC-3 (REVISE)
  let arcsProcessed = 0;
  let reviseCalls = 0;

  if (!infeasible) {
    const queue: [string, string][] = [];
    const inQueue = new Set<string>();
    for (const [xi, neighbors] of csp.binaryNeighbors.entries()) {
      for (const xj of [...neighbors].sort()) {
        const key = `${xi}->${xj}`;
        queue.push([xi, xj]);
        inQueue.add(key);
      }
    }

    let head = 0;
    while (head < queue.length) {
      const [xi, xj] = queue[head++];
      inQueue.delete(`${xi}->${xj}`);
      arcsProcessed++;
      reviseCalls++;

      const { revised, removed } = revise(csp, xi, xj);
      if (revised) {
        for (const [dvRem, why] of removed) {
          pruned.push({
            varId: xi,
            stationId: dvRem.stationId,
            stationName: dvRem.stationName,
            stage: "AC-3 (Binary Arc)",
            reason: `Arc (${xi}, ${xj}): ${why}`,
          });
        }
        if ((csp.domains.get(xi) ?? []).length === 0) {
          infeasible = true;
          infeasibleReason = `AC-3 emptied domain of ${xi} while revising arc (${xi}, ${xj}).`;
          break;
        }
        for (const xk of [...(csp.binaryNeighbors.get(xi) ?? [])].sort()) {
          if (xk !== xj) {
            const key = `${xk}->${xi}`;
            if (!inQueue.has(key)) {
              queue.push([xk, xi]);
              inQueue.add(key);
            }
          }
        }
      }
    }
  }

  // Stage C: Global Feasibility Checks (explicitly separated from binary AC-3)
  const globalWarnings: string[] = [];
  if (!infeasible) {
    const demand = new Map<ResourceType, number>();
    for (const v of csp.variables) {
      demand.set(v.resourceType, (demand.get(v.resourceType) ?? 0) + 1);
    }
    const supply = new Map<ResourceType, number>();
    for (const st of csp.stations.values()) {
      for (const [r, cap] of Object.entries(st.capacities)) {
        const rt = r as ResourceType;
        supply.set(rt, (supply.get(rt) ?? 0) + Math.max(0, Math.floor(cap ?? 0)));
      }
    }
    for (const [rt, dem] of demand.entries()) {
      const sup = supply.get(rt) ?? 0;
      if (dem > sup) {
        const msg = `Global Capacity Check: ${dem} units of ${rt} required, but only ${sup} total units exist.`;
        globalWarnings.push(msg);
        infeasible = true;
        if (!infeasibleReason) infeasibleReason = msg;
      }
    }

    const emgVars = new Map<string, string[]>();
    for (const v of csp.variables) {
      const arr = emgVars.get(v.emergencyId) ?? [];
      arr.push(v.varId);
      emgVars.set(v.emergencyId, arr);
    }
    for (const [eid, vids] of emgVars.entries()) {
      const em = csp.emergencies.get(eid)!;
      let minTotal = 0;
      for (const vid of vids) {
        const dom = csp.domains.get(vid) ?? [];
        if (dom.length > 0) {
          minTotal += Math.min(...dom.map((d) => d.dispatchCost));
        }
      }
      if (minTotal > em.maxBudget + 1e-6) {
        const msg = `Global Budget Lower-Bound: minimum cost for ${em.name} is ${Math.round(minTotal)} > budget ${Math.round(em.maxBudget)}.`;
        globalWarnings.push(msg);
        infeasible = true;
        if (!infeasibleReason) infeasibleReason = msg;
      }
    }
  }

  const finalDomains: Record<string, string[]> = {};
  let finalCount = 0;
  for (const v of csp.variables) {
    const ids = (csp.domains.get(v.varId) ?? []).map((dv) => dv.stationId);
    finalDomains[v.varId] = ids;
    finalCount += ids.length;
  }

  const valuesRemoved = Math.max(0, origCount - finalCount);
  const reductionPct = origCount > 0 ? Number(((valuesRemoved / origCount) * 100).toFixed(1)) : 0;
  const elapsedMs = Number((performance.now() - t0).toFixed(3));

  return {
    originalDomains,
    afterUnaryDomains,
    finalDomains,
    prunedEntries: pruned,
    arcsProcessed,
    reviseCalls,
    valuesRemoved,
    originalValueCount: origCount,
    finalValueCount: finalCount,
    reductionPct,
    elapsedMs,
    infeasible,
    infeasibleReason,
    globalWarnings,
  };
}

function revise(
  csp: CSPProblem,
  xi: string,
  xj: string
): { revised: boolean; removed: [DomainValue, string][] } {
  const domI = csp.domains.get(xi) ?? [];
  const domJ = csp.domains.get(xj) ?? [];
  if (domI.length === 0) return { revised: false, removed: [] };

  const kept: DomainValue[] = [];
  const removed: [DomainValue, string][] = [];

  for (const dvi of domI) {
    let supported = false;
    let lastReason = "No consistent support in neighbor domain";
    for (const dvj of domJ) {
      const res = binaryPairConsistent(csp, xi, dvi.stationId, xj, dvj.stationId);
      if (res.ok) {
        supported = true;
        break;
      }
      if (res.reason) lastReason = res.reason;
    }
    if (supported) kept.push(dvi);
    else removed.push([dvi, lastReason]);
  }

  if (removed.length > 0) {
    csp.domains.set(xi, kept);
    return { revised: true, removed };
  }
  return { revised: false, removed: [] };
}
