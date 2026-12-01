"""
csp_core.py — Formal CSP model, shared constraint checks, conflict scoring,
and independent solution validator.

All three CSP solvers (Backtracking, CBJ, Min-Conflicts) and AC-3 operate on
the exact same CSPProblem definition and constraint rules here.
"""

from __future__ import annotations

import copy
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

from graph_data import RoadGraph
from models import (
    AllocationRow,
    CSPProblem,
    CSPVariable,
    DomainValue,
    Emergency,
    RouteInfo,
    Station,
    ValidationResult,
)


def build_csp(
    stations: List[Station],
    emergencies: List[Emergency],
    routing_table: Dict[Tuple[str, str], RouteInfo],
) -> CSPProblem:
    """
    Formulate the simultaneous emergency allocation problem as CSP = (X, D, C).

    - Variables X: One variable per individual required resource unit across all
      active emergencies.
    - Domains D: All stations providing that resource type, ordered by
      (travel_time_min, dispatch_cost, station_id) — nearest-first heuristic with
      deterministic tie-breaking.
    - Binary neighbors: Pairs of variables sharing a meaningful binary constraint
      (same resource type competing for a station, or same emergency sharing a budget).
    """
    station_map: Dict[str, Station] = {s.station_id: s for s in stations}
    emergency_map: Dict[str, Emergency] = {e.emergency_id: e for e in emergencies}

    variables: List[CSPVariable] = []
    var_map: Dict[str, CSPVariable] = {}
    domains: Dict[str, List[DomainValue]] = {}
    domain_lookup: Dict[Tuple[str, str], DomainValue] = {}

    for em in emergencies:
        for res_type, qty in em.requirements.items():
            count = max(0, int(qty))
            for idx in range(1, count + 1):
                var_id = f"{em.emergency_id}_{res_type.replace(' ', '')}_{idx}"
                var = CSPVariable(
                    var_id=var_id,
                    emergency_id=em.emergency_id,
                    emergency_name=em.name,
                    emergency_type=em.emergency_type,
                    resource_type=res_type,
                    unit_index=idx,
                    max_time_min=float(em.max_time_min),
                    emergency_budget=float(em.max_budget),
                )
                variables.append(var)
                var_map[var_id] = var

                # Initial domain: all stations that provide this resource type
                d_vals: List[DomainValue] = []
                for st in stations:
                    if not st.provides(res_type):
                        continue
                    rinfo = routing_table.get((st.station_id, em.emergency_id))
                    reachable = bool(rinfo and rinfo.reachable)
                    dist_km = rinfo.distance_km if reachable else float("inf")
                    t_min = rinfo.travel_time_min if reachable else float("inf")
                    cost = st.dispatch_cost(res_type, dist_km) if reachable else float("inf")
                    dv = DomainValue(
                        station_id=st.station_id,
                        station_name=st.name,
                        resource_type=res_type,
                        reachable=reachable,
                        distance_km=dist_km,
                        travel_time_min=t_min,
                        dispatch_cost=cost,
                        edge_ids=list(rinfo.edge_ids) if reachable else [],
                        node_path=list(rinfo.node_path) if reachable else [],
                    )
                    d_vals.append(dv)
                    domain_lookup[(var_id, st.station_id)] = dv

                # Nearest-first value ordering (heuristic, deterministic tie-break)
                d_vals.sort(key=lambda dv: (dv.travel_time_min, dv.dispatch_cost, dv.station_id))
                domains[var_id] = d_vals

    # Build binary constraint neighbor graph (only where a binary constraint exists)
    binary_neighbors: Dict[str, Set[str]] = {v.var_id: set() for v in variables}
    n = len(variables)
    for i in range(n):
        vi = variables[i]
        for j in range(i + 1, n):
            vj = variables[j]
            same_resource = vi.resource_type == vj.resource_type
            same_emergency = vi.emergency_id == vj.emergency_id
            if same_resource or same_emergency:
                binary_neighbors[vi.var_id].add(vj.var_id)
                binary_neighbors[vj.var_id].add(vi.var_id)

    return CSPProblem(
        variables=variables,
        var_map=var_map,
        domains=domains,
        stations=station_map,
        emergencies=emergency_map,
        domain_lookup=domain_lookup,
        binary_neighbors=binary_neighbors,
    )


def clone_csp(csp: CSPProblem) -> CSPProblem:
    """Return an isolated deep copy of a CSPProblem for fair solver runs."""
    return copy.deepcopy(csp)


def binary_pair_consistent(
    csp: CSPProblem,
    var_i: str,
    st_i: str,
    var_j: str,
    st_j: str,
) -> Tuple[bool, str]:
    """
    Check binary consistency between (var_i = st_i) and (var_j = st_j):
      1. Capacity-1 binary rule: If var_i and var_j require the same resource
         and both select the same station s with capacity(s, r) < 2, conflict!
      2. Pairwise budget rule: If var_i and var_j belong to the same emergency e,
         cost(var_i, st_i) + cost(var_j, st_j) <= max_budget(e).
    """
    vi = csp.var_map[var_i]
    vj = csp.var_map[var_j]

    # Rule 1: Same resource type competing for a station with capacity < 2
    if vi.resource_type == vj.resource_type and st_i == st_j:
        cap = csp.stations[st_i].capacity_of(vi.resource_type)
        if cap < 2:
            return False, f"Capacity conflict at {st_i} (capacity={cap} < 2 for {vi.resource_type})"

    # Rule 2: Same emergency pairwise cumulative budget
    if vi.emergency_id == vj.emergency_id:
        dvi = csp.domain_lookup[(var_i, st_i)]
        dvj = csp.domain_lookup[(var_j, st_j)]
        if dvi.dispatch_cost + dvj.dispatch_cost > vi.emergency_budget + 1e-6:
            return (
                False,
                f"Pairwise cost ({dvi.dispatch_cost:.0f} + {dvj.dispatch_cost:.0f}) "
                f"> budget ({vi.emergency_budget:.0f})",
            )

    return True, ""


def check_assignment_consistency(
    csp: CSPProblem,
    var_id: str,
    station_id: str,
    partial_assignment: Dict[str, str],
) -> Tuple[bool, Set[str], str]:
    """
    Shared hard-constraint checker for assigning `var_id = station_id` given
    `partial_assignment`.

    Returns:
        (is_consistent, conflicting_var_ids, reason_string)
    Used by both Backtracking and Conflict-Directed Backjumping (CBJ).
    """
    var = csp.var_map[var_id]
    dv = csp.domain_lookup.get((var_id, station_id))
    station = csp.stations.get(station_id)

    if dv is None or station is None or not station.provides(var.resource_type):
        return False, set(), f"{station_id} does not provide {var.resource_type}"
    if not dv.reachable:
        return False, set(), f"{station_id} unreachable (blocked road)"
    if dv.travel_time_min > var.max_time_min + 1e-6:
        return False, set(), f"Travel time {dv.travel_time_min:.1f}m > limit {var.max_time_min:.1f}m"

    # Check shared resource capacity (Global C4)
    cap = station.capacity_of(var.resource_type)
    same_station_vars: Set[str] = set()
    for other_vid, other_sid in partial_assignment.items():
        if other_vid == var_id:
            continue
        if other_sid == station_id and csp.var_map[other_vid].resource_type == var.resource_type:
            same_station_vars.add(other_vid)

    if len(same_station_vars) + 1 > cap:
        return (
            False,
            same_station_vars,
            f"Capacity exceeded at {station.name} ({var.resource_type}: {len(same_station_vars)+1}/{cap})",
        )

    # Check cumulative emergency budget (Global C5)
    same_emg_vars: Set[str] = set()
    spent = dv.dispatch_cost
    for other_vid, other_sid in partial_assignment.items():
        if other_vid == var_id:
            continue
        if csp.var_map[other_vid].emergency_id == var.emergency_id:
            same_emg_vars.add(other_vid)
            spent += csp.domain_lookup[(other_vid, other_sid)].dispatch_cost

    if spent > var.emergency_budget + 1e-6:
        return (
            False,
            same_emg_vars,
            f"Budget exceeded for {var.emergency_name} ({spent:.0f} > {var.emergency_budget:.0f})",
        )

    return True, set(), ""


def evaluate_complete_conflicts(
    csp: CSPProblem,
    assignment: Dict[str, str],
) -> Tuple[int, Set[str]]:
    """
    Nonnegative conflict function for Min-Conflicts Local Search.

    Conflict score == 0 if and only if ALL hard constraints (C1-C6) hold:
      - Unary violations (reachability, compatibility, deadline)
      - Shared resource capacity violations across all simultaneous emergencies
      - Cumulative emergency budget violations
    """
    total_conflicts = 0
    conflicted_vars: Set[str] = set()

    # Track capacity usage: (station_id, resource_type) -> list of var_ids
    usage: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    # Track emergency spend: emergency_id -> (total_cost, list of var_ids)
    emg_spend: Dict[str, float] = defaultdict(float)
    emg_vars: Dict[str, List[str]] = defaultdict(list)

    for v in csp.variables:
        sid = assignment.get(v.var_id)
        if sid is None or (v.var_id, sid) not in csp.domain_lookup:
            total_conflicts += 1
            conflicted_vars.add(v.var_id)
            continue
        dv = csp.domain_lookup[(v.var_id, sid)]
        st = csp.stations[sid]
        if (not st.provides(v.resource_type)) or (not dv.reachable) or (dv.travel_time_min > v.max_time_min + 1e-6):
            total_conflicts += 1
            conflicted_vars.add(v.var_id)

        usage[(sid, v.resource_type)].append(v.var_id)
        emg_spend[v.emergency_id] += dv.dispatch_cost
        emg_vars[v.emergency_id].append(v.var_id)

    # Global Capacity conflicts
    for (sid, rtype), vids in usage.items():
        cap = csp.stations[sid].capacity_of(rtype)
        if len(vids) > cap:
            total_conflicts += (len(vids) - cap)
            conflicted_vars.update(vids)

    # Global Cumulative Budget conflicts
    for eid, spent in emg_spend.items():
        budget = csp.emergencies[eid].max_budget
        if spent > budget + 1e-6:
            # Penalize budget violation strongly enough to guide local search
            total_conflicts += 1
            conflicted_vars.update(emg_vars[eid])

    return total_conflicts, conflicted_vars


def build_allocation_rows(
    csp: CSPProblem,
    assignment: Dict[str, str],
) -> List[AllocationRow]:
    """Convert a var_id -> station_id assignment into structured AllocationRows."""
    rows: List[AllocationRow] = []
    for v in csp.variables:
        sid = assignment.get(v.var_id)
        if sid is None:
            continue
        dv = csp.domain_lookup.get((v.var_id, sid))
        if dv is None:
            continue
        rows.append(
            AllocationRow(
                var_id=v.var_id,
                emergency_id=v.emergency_id,
                emergency_name=v.emergency_name,
                emergency_type=v.emergency_type,
                resource_type=v.resource_type,
                station_id=sid,
                station_name=dv.station_name,
                distance_km=dv.distance_km,
                travel_time_min=dv.travel_time_min,
                dispatch_cost=dv.dispatch_cost,
                edge_ids=list(dv.edge_ids),
                node_path=list(dv.node_path),
            )
        )
    return rows


def validate_solution(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    speed_kmh: float,
    csp: CSPProblem,
    assignment: Dict[str, str],
) -> ValidationResult:
    """
    Independent Solution Validator.

    Independently verifies:
      1. Every required variable is assigned exactly once.
      2. Resource types match and station exists.
      3. Routes use valid, connected, unblocked graph edges from station to emergency.
      4. Travel times satisfy every emergency deadline.
      5. Shared station capacities are not exceeded across all emergencies.
      6. Cumulative emergency budgets are not exceeded.
      7. Recomputes exact total cost, average response time, max response time,
         and remaining station capacities.
    """
    errors: List[str] = []
    station_map = {s.station_id: s for s in stations}
    emg_map = {e.emergency_id: e for e in emergencies}
    safe_speed = max(1.0, float(speed_kmh))

    used_cap: Dict[str, Dict[str, int]] = {
        s.station_id: {r: 0 for r in s.capacities} for s in stations
    }
    emg_cost: Dict[str, float] = {e.emergency_id: 0.0 for e in emergencies}

    total_cost = 0.0
    times: List[float] = []

    # 1. Completeness
    expected_vars = {v.var_id for v in csp.variables}
    assigned_vars = set(assignment.keys())
    missing = expected_vars - assigned_vars
    extra = assigned_vars - expected_vars
    if missing:
        errors.append(f"Unassigned required variables: {sorted(missing)}")
    if extra:
        errors.append(f"Unexpected extra variables in assignment: {sorted(extra)}")

    for v in csp.variables:
        if v.var_id not in assignment:
            continue
        sid = assignment[v.var_id]
        st = station_map.get(sid)
        em = emg_map.get(v.emergency_id)
        if st is None:
            errors.append(f"{v.var_id}: station '{sid}' does not exist.")
            continue
        if em is None:
            errors.append(f"{v.var_id}: emergency '{v.emergency_id}' does not exist.")
            continue

        # 2. Resource compatibility
        if not st.provides(v.resource_type):
            errors.append(f"{v.var_id}: station '{st.name}' does not provide '{v.resource_type}'.")
            continue

        dv = csp.domain_lookup.get((v.var_id, sid))
        if dv is None or not dv.reachable:
            errors.append(f"{v.var_id}: station '{st.name}' has no reachable route to '{em.name}'.")
            continue

        # 3. Verify path edges independently against graph & blocked_edges
        cur = st.node_id
        recomputed_dist = 0.0
        path_ok = True
        for eid in dv.edge_ids:
            if eid in blocked_edges:
                errors.append(f"{v.var_id}: route uses blocked edge {eid}.")
                path_ok = False
                break
            edge = graph.edges.get(eid)
            if edge is None or edge.u != cur:
                errors.append(f"{v.var_id}: invalid or disconnected edge {eid} in route.")
                path_ok = False
                break
            recomputed_dist += edge.length_km
            cur = edge.v
        if path_ok and cur != em.node_id:
            errors.append(f"{v.var_id}: route ends at node {cur}, expected {em.node_id}.")
            path_ok = False

        recomputed_time = round((recomputed_dist / safe_speed) * 60.0, 2)
        recomputed_cost = st.dispatch_cost(v.resource_type, round(recomputed_dist, 4))

        # 4. Deadline check
        if recomputed_time > em.max_time_min + 1e-6:
            errors.append(
                f"{v.var_id}: travel time {recomputed_time:.2f} min exceeds deadline {em.max_time_min:.2f} min."
            )

        used_cap[sid][v.resource_type] = used_cap[sid].get(v.resource_type, 0) + 1
        emg_cost[em.emergency_id] += recomputed_cost
        total_cost += recomputed_cost
        times.append(recomputed_time)

    # 5. Shared capacity check
    remaining_caps: Dict[str, Dict[str, int]] = {}
    for st in stations:
        remaining_caps[st.station_id] = {}
        for rtype, cap in st.capacities.items():
            used = used_cap[st.station_id].get(rtype, 0)
            if used > cap:
                errors.append(
                    f"Station '{st.name}' ({rtype}): allocated {used} > capacity {cap}."
                )
            remaining_caps[st.station_id][rtype] = cap - used

    # 6. Cumulative emergency budget check
    for em in emergencies:
        spent = emg_cost.get(em.emergency_id, 0.0)
        if spent > em.max_budget + 1e-6:
            errors.append(
                f"Emergency '{em.name}': total cost {spent:.2f} exceeds budget {em.max_budget:.2f}."
            )

    avg_time = round(sum(times) / len(times), 2) if times else 0.0
    max_time = round(max(times), 2) if times else 0.0

    return ValidationResult(
        valid=(len(errors) == 0 and len(csp.variables) > 0),
        errors=errors,
        total_cost=round(total_cost, 2),
        avg_response_time=avg_time,
        max_response_time=max_time,
        remaining_capacities=remaining_caps,
    )
