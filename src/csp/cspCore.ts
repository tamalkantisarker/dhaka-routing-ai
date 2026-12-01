import type { RoadNetwork } from "./routing.ts";
import type {
  AllocationRow,
  CSPProblem,
  CSPVariable,
  DomainValue,
  Emergency,
  ResourceType,
  RouteInfo,
  Station,
  ValidationResult,
} from "./types.ts";

export function stationProvides(st: Station, r: ResourceType): boolean {
  return st.capacities[r] !== undefined;
}

export function stationCapacity(st: Station, r: ResourceType): number {
  return Math.max(0, Math.floor(st.capacities[r] ?? 0));
}

export function stationDispatchCost(st: Station, r: ResourceType, distKm: number): number {
  const base = st.baseCost[r] ?? 0;
  const perKm = st.costPerKm[r] ?? 0;
  return Number((base + distKm * perKm).toFixed(2));
}

export function buildCSP(
  stations: Station[],
  emergencies: Emergency[],
  routingTable: Map<string, RouteInfo>
): CSPProblem {
  const stationMap = new Map<string, Station>(stations.map((s) => [s.stationId, s]));
  const emergencyMap = new Map<string, Emergency>(emergencies.map((e) => [e.emergencyId, e]));

  const variables: CSPVariable[] = [];
  const varMap = new Map<string, CSPVariable>();
  const domains = new Map<string, DomainValue[]>();
  const domainLookup = new Map<string, DomainValue>();

  for (const em of emergencies) {
    for (const [rKey, qtyRaw] of Object.entries(em.requirements)) {
      const rtype = rKey as ResourceType;
      const qty = Math.max(0, Math.floor(qtyRaw ?? 0));
      for (let idx = 1; idx <= qty; idx++) {
        const varId = `${em.emergencyId}_${rtype.replace(/\s+/g, "")}_${idx}`;
        const v: CSPVariable = {
          varId,
          emergencyId: em.emergencyId,
          emergencyName: em.name,
          emergencyType: em.emergencyType,
          resourceType: rtype,
          unitIndex: idx,
          maxTimeMin: em.maxTimeMin,
          emergencyBudget: em.maxBudget,
        };
        variables.push(v);
        varMap.set(varId, v);

        const dVals: DomainValue[] = [];
        for (const st of stations) {
          if (!stationProvides(st, rtype)) continue;
          const rinfo = routingTable.get(`${st.stationId}::${em.emergencyId}`);
          const reachable = Boolean(rinfo && rinfo.reachable);
          const distKm = reachable ? rinfo!.distanceKm : Infinity;
          const tMin = reachable ? rinfo!.travelTimeMin : Infinity;
          const cost = reachable ? stationDispatchCost(st, rtype, distKm) : Infinity;

          const dv: DomainValue = {
            stationId: st.stationId,
            stationName: st.name,
            resourceType: rtype,
            reachable,
            distanceKm: distKm,
            travelTimeMin: tMin,
            dispatchCost: cost,
            edgeIndices: reachable ? [...rinfo!.edgeIndices] : [],
            nodePath: reachable ? [...rinfo!.nodePath] : [],
          };
          dVals.push(dv);
          domainLookup.set(`${varId}::${st.stationId}`, dv);
        }

        // Nearest-first value ordering heuristic (deterministic tie-break)
        dVals.sort(
          (a, b) =>
            a.travelTimeMin - b.travelTimeMin ||
            a.dispatchCost - b.dispatchCost ||
            a.stationId.localeCompare(b.stationId)
        );
        domains.set(varId, dVals);
      }
    }
  }

  const binaryNeighbors = new Map<string, Set<string>>();
  for (const v of variables) binaryNeighbors.set(v.varId, new Set());
  for (let i = 0; i < variables.length; i++) {
    const vi = variables[i];
    for (let j = i + 1; j < variables.length; j++) {
      const vj = variables[j];
      if (vi.resourceType === vj.resourceType || vi.emergencyId === vj.emergencyId) {
        binaryNeighbors.get(vi.varId)!.add(vj.varId);
        binaryNeighbors.get(vj.varId)!.add(vi.varId);
      }
    }
  }

  return {
    variables,
    varMap,
    domains,
    stations: stationMap,
    emergencies: emergencyMap,
    domainLookup,
    binaryNeighbors,
  };
}

export function cloneCSP(csp: CSPProblem): CSPProblem {
  const domains = new Map<string, DomainValue[]>();
  for (const [k, vals] of csp.domains.entries()) {
    domains.set(k, vals.map((dv) => ({ ...dv, edgeIndices: [...dv.edgeIndices], nodePath: [...dv.nodePath] })));
  }
  const binaryNeighbors = new Map<string, Set<string>>();
  for (const [k, s] of csp.binaryNeighbors.entries()) {
    binaryNeighbors.set(k, new Set(s));
  }
  return {
    variables: csp.variables,
    varMap: csp.varMap,
    domains,
    stations: csp.stations,
    emergencies: csp.emergencies,
    domainLookup: csp.domainLookup,
    binaryNeighbors,
  };
}

export function binaryPairConsistent(
  csp: CSPProblem,
  varI: string,
  stI: string,
  varJ: string,
  stJ: string
): { ok: boolean; reason: string } {
  const vi = csp.varMap.get(varI)!;
  const vj = csp.varMap.get(varJ)!;

  if (vi.resourceType === vj.resourceType && stI === stJ) {
    const cap = stationCapacity(csp.stations.get(stI)!, vi.resourceType);
    if (cap < 2) {
      return { ok: false, reason: `Capacity conflict at ${stI} (cap=${cap} < 2 for ${vi.resourceType})` };
    }
  }

  if (vi.emergencyId === vj.emergencyId) {
    const dvi = csp.domainLookup.get(`${varI}::${stI}`)!;
    const dvj = csp.domainLookup.get(`${varJ}::${stJ}`)!;
    if (dvi.dispatchCost + dvj.dispatchCost > vi.emergencyBudget + 1e-6) {
      return {
        ok: false,
        reason: `Pairwise cost (${Math.round(dvi.dispatchCost)} + ${Math.round(dvj.dispatchCost)}) > budget (${Math.round(vi.emergencyBudget)})`,
      };
    }
  }

  return { ok: true, reason: "" };
}

export function checkAssignmentConsistency(
  csp: CSPProblem,
  varId: string,
  stationId: string,
  partial: Record<string, string>
): { ok: boolean; culprits: Set<string>; reason: string } {
  const v = csp.varMap.get(varId)!;
  const dv = csp.domainLookup.get(`${varId}::${stationId}`);
  const st = csp.stations.get(stationId);

  if (!dv || !st || !stationProvides(st, v.resourceType)) {
    return { ok: false, culprits: new Set(), reason: `${stationId} does not provide ${v.resourceType}` };
  }
  if (!dv.reachable) {
    return { ok: false, culprits: new Set(), reason: `${stationId} unreachable (blocked road)` };
  }
  if (dv.travelTimeMin > v.maxTimeMin + 1e-6) {
    return { ok: false, culprits: new Set(), reason: `Time ${dv.travelTimeMin.toFixed(1)}m > deadline ${v.maxTimeMin.toFixed(1)}m` };
  }

  // Global Capacity (C4)
  const cap = stationCapacity(st, v.resourceType);
  const sameStationVars = new Set<string>();
  for (const [otherVid, otherSid] of Object.entries(partial)) {
    if (otherVid === varId) continue;
    if (otherSid === stationId && csp.varMap.get(otherVid)!.resourceType === v.resourceType) {
      sameStationVars.add(otherVid);
    }
  }
  if (sameStationVars.size + 1 > cap) {
    return {
      ok: false,
      culprits: sameStationVars,
      reason: `Capacity exceeded at ${st.name} (${v.resourceType}: ${sameStationVars.size + 1}/${cap})`,
    };
  }

  // Cumulative Emergency Budget (C5)
  const sameEmgVars = new Set<string>();
  let spent = dv.dispatchCost;
  for (const [otherVid, otherSid] of Object.entries(partial)) {
    if (otherVid === varId) continue;
    if (csp.varMap.get(otherVid)!.emergencyId === v.emergencyId) {
      sameEmgVars.add(otherVid);
      spent += csp.domainLookup.get(`${otherVid}::${otherSid}`)!.dispatchCost;
    }
  }
  if (spent > v.emergencyBudget + 1e-6) {
    return {
      ok: false,
      culprits: sameEmgVars,
      reason: `Budget exceeded for ${v.emergencyName} (${Math.round(spent)} > ${Math.round(v.emergencyBudget)})`,
    };
  }

  return { ok: true, culprits: new Set(), reason: "" };
}

export function evaluateCompleteConflicts(
  csp: CSPProblem,
  assignment: Record<string, string>
): { score: number; conflicted: Set<string> } {
  let score = 0;
  const conflicted = new Set<string>();
  const usage = new Map<string, string[]>();
  const emgSpend = new Map<string, number>();
  const emgVars = new Map<string, string[]>();

  for (const v of csp.variables) {
    const sid = assignment[v.varId];
    const dv = sid ? csp.domainLookup.get(`${v.varId}::${sid}`) : undefined;
    const st = sid ? csp.stations.get(sid) : undefined;
    if (!dv || !st || !stationProvides(st, v.resourceType) || !dv.reachable || dv.travelTimeMin > v.maxTimeMin + 1e-6) {
      score += 1;
      conflicted.add(v.varId);
      continue;
    }
    const uKey = `${sid}::${v.resourceType}`;
    const arr = usage.get(uKey) ?? [];
    arr.push(v.varId);
    usage.set(uKey, arr);

    emgSpend.set(v.emergencyId, (emgSpend.get(v.emergencyId) ?? 0) + dv.dispatchCost);
    const ev = emgVars.get(v.emergencyId) ?? [];
    ev.push(v.varId);
    emgVars.set(v.emergencyId, ev);
  }

  for (const [uKey, vids] of usage.entries()) {
    const [sid, rtype] = uKey.split("::") as [string, ResourceType];
    const cap = stationCapacity(csp.stations.get(sid)!, rtype);
    if (vids.length > cap) {
      score += vids.length - cap;
      for (const vid of vids) conflicted.add(vid);
    }
  }

  for (const [eid, spent] of emgSpend.entries()) {
    const budget = csp.emergencies.get(eid)!.maxBudget;
    if (spent > budget + 1e-6) {
      score += 1;
      for (const vid of emgVars.get(eid) ?? []) conflicted.add(vid);
    }
  }

  return { score, conflicted };
}

export function buildAllocationRows(csp: CSPProblem, assignment: Record<string, string>): AllocationRow[] {
  const rows: AllocationRow[] = [];
  for (const v of csp.variables) {
    const sid = assignment[v.varId];
    if (!sid) continue;
    const dv = csp.domainLookup.get(`${v.varId}::${sid}`);
    if (!dv) continue;
    rows.push({
      varId: v.varId,
      emergencyId: v.emergencyId,
      emergencyName: v.emergencyName,
      emergencyType: v.emergencyType,
      resourceType: v.resourceType,
      stationId: sid,
      stationName: dv.stationName,
      distanceKm: dv.distanceKm,
      travelTimeMin: dv.travelTimeMin,
      dispatchCost: dv.dispatchCost,
      edgeIndices: [...dv.edgeIndices],
      nodePath: [...dv.nodePath],
    });
  }
  return rows;
}

export function validateSolution(
  net: RoadNetwork,
  stations: Station[],
  emergencies: Emergency[],
  blockedEdges: Set<number>,
  speedKmh: number,
  csp: CSPProblem,
  assignment: Record<string, string>
): ValidationResult {
  const errors: string[] = [];
  const stMap = new Map(stations.map((s) => [s.stationId, s]));
  const emMap = new Map(emergencies.map((e) => [e.emergencyId, e]));
  const safeSpeed = Math.max(1, speedKmh);

  const usedCap: Record<string, Partial<Record<ResourceType, number>>> = {};
  for (const s of stations) {
    usedCap[s.stationId] = {};
    for (const r of Object.keys(s.capacities) as ResourceType[]) {
      usedCap[s.stationId][r] = 0;
    }
  }
  const emgCost: Record<string, number> = {};
  for (const e of emergencies) emgCost[e.emergencyId] = 0;

  let totalCost = 0;
  const times: number[] = [];

  for (const v of csp.variables) {
    const sid = assignment[v.varId];
    if (!sid) {
      errors.push(`Unassigned required variable: ${v.varId}`);
      continue;
    }
    const st = stMap.get(sid);
    const em = emMap.get(v.emergencyId);
    if (!st || !em) {
      errors.push(`${v.varId}: unknown station or emergency.`);
      continue;
    }
    if (!stationProvides(st, v.resourceType)) {
      errors.push(`${v.varId}: station ${st.name} does not provide ${v.resourceType}.`);
      continue;
    }
    const dv = csp.domainLookup.get(`${v.varId}::${sid}`);
    if (!dv || !dv.reachable) {
      errors.push(`${v.varId}: station ${st.name} has no reachable path to ${em.name}.`);
      continue;
    }

    // Independently verify every edge is valid, connected, and unblocked
    let cur = st.nodeIdx;
    let dist = 0;
    let pathOk = true;
    for (const eIdx of dv.edgeIndices) {
      if (blockedEdges.has(eIdx)) {
        errors.push(`${v.varId}: route uses blocked edge #${eIdx}.`);
        pathOk = false;
        break;
      }
      const edge = net.edges[eIdx];
      if (!edge || edge.u !== cur) {
        errors.push(`${v.varId}: disconnected edge #${eIdx} in route.`);
        pathOk = false;
        break;
      }
      dist += edge.lengthKm;
      cur = edge.v;
    }
    if (pathOk && cur !== em.nodeIdx) {
      errors.push(`${v.varId}: route ended at node ${cur}, expected ${em.nodeIdx}.`);
    }

    const tMin = Number(((dist / safeSpeed) * 60).toFixed(2));
    const cost = stationDispatchCost(st, v.resourceType, Number(dist.toFixed(4)));
    if (tMin > em.maxTimeMin + 1e-6) {
      errors.push(`${v.varId}: travel time ${tMin.toFixed(2)}m > deadline ${em.maxTimeMin.toFixed(2)}m.`);
    }

    usedCap[sid][v.resourceType] = (usedCap[sid][v.resourceType] ?? 0) + 1;
    emgCost[em.emergencyId] += cost;
    totalCost += cost;
    times.push(tMin);
  }

  const remainingCapacities: Record<string, Partial<Record<ResourceType, number>>> = {};
  for (const s of stations) {
    remainingCapacities[s.stationId] = {};
    for (const r of Object.keys(s.capacities) as ResourceType[]) {
      const cap = stationCapacity(s, r);
      const used = usedCap[s.stationId][r] ?? 0;
      if (used > cap) {
        errors.push(`Station ${s.name} (${r}): allocated ${used} > capacity ${cap}.`);
      }
      remainingCapacities[s.stationId][r] = cap - used;
    }
  }

  for (const em of emergencies) {
    if ((emgCost[em.emergencyId] ?? 0) > em.maxBudget + 1e-6) {
      errors.push(`Emergency ${em.name}: cost ${emgCost[em.emergencyId].toFixed(0)} > budget ${em.maxBudget.toFixed(0)}.`);
    }
  }

  const avgResponseTime = times.length ? Number((times.reduce((a, b) => a + b, 0) / times.length).toFixed(2)) : 0;
  const maxResponseTime = times.length ? Number(Math.max(...times).toFixed(2)) : 0;

  return {
    valid: errors.length === 0 && csp.variables.length > 0,
    errors,
    totalCost: Number(totalCost.toFixed(2)),
    avgResponseTime,
    maxResponseTime,
    remainingCapacities,
  };
}
