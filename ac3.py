"""
ac3.py — Genuine Constraint Preprocessing:
  Stage A: Unary / Node Consistency Filtering
  Stage B: Binary Arc Consistency using Queue-Based AC-3 (REVISE)
  Stage C: Global Feasibility Lower-Bound Checks (distinct from binary AC-3)

All removed domain values are recorded with exact stage and reason.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from typing import Dict, List, Set, Tuple

from csp_core import binary_pair_consistent
from models import CSPProblem, DomainValue, PreprocessingResult, PrunedEntry


def run_preprocessing(csp: CSPProblem) -> PreprocessingResult:
    """
    Run Stage A (Unary), Stage B (AC-3), and Stage C (Global Feasibility Check)
    in-place on `csp.domains` and return a detailed PreprocessingResult.
    """
    t0 = time.perf_counter()

    original_domains: Dict[str, List[str]] = {
        v.var_id: [dv.station_id for dv in csp.domains[v.var_id]]
        for v in csp.variables
    }
    orig_count = sum(len(lst) for lst in original_domains.values())

    pruned: List[PrunedEntry] = []
    infeasible = False
    infeasible_reason = ""

    # ----------------------------------------------------------------------- #
    # Stage A: Node Consistency / Unary Constraint Filtering
    # ----------------------------------------------------------------------- #
    for var in csp.variables:
        kept: List[DomainValue] = []
        for dv in csp.domains[var.var_id]:
            st = csp.stations.get(dv.station_id)
            reason = None
            if st is None or not st.provides(var.resource_type):
                reason = f"Station does not provide {var.resource_type}"
            elif st.capacity_of(var.resource_type) <= 0:
                reason = f"Station has 0 available capacity for {var.resource_type}"
            elif not dv.reachable:
                reason = "Unreachable (blocked road or disconnected)"
            elif dv.travel_time_min > var.max_time_min + 1e-6:
                reason = f"Travel time {dv.travel_time_min:.1f}m > deadline {var.max_time_min:.1f}m"
            elif dv.dispatch_cost > var.emergency_budget + 1e-6:
                reason = f"Single dispatch cost {dv.dispatch_cost:.0f} > emergency budget {var.emergency_budget:.0f}"

            if reason is not None:
                pruned.append(
                    PrunedEntry(
                        var_id=var.var_id,
                        station_id=dv.station_id,
                        station_name=dv.station_name,
                        stage="Unary (Node Consistency)",
                        reason=reason,
                    )
                )
            else:
                kept.append(dv)

        csp.domains[var.var_id] = kept
        if not kept and not infeasible:
            infeasible = True
            infeasible_reason = (
                f"Unary filtering emptied domain of {var.var_id} "
                f"({var.emergency_name} — {var.resource_type})."
            )

    after_unary_domains: Dict[str, List[str]] = {
        v.var_id: [dv.station_id for dv in csp.domains[v.var_id]]
        for v in csp.variables
    }

    # ----------------------------------------------------------------------- #
    # Stage B: Genuine Queue-Based AC-3 (Binary Arc Consistency)
    # ----------------------------------------------------------------------- #
    arcs_processed = 0
    revise_calls = 0

    if not infeasible:
        queue: deque[Tuple[str, str]] = deque()
        in_queue: Set[Tuple[str, str]] = set()
        for xi, neighbors in csp.binary_neighbors.items():
            for xj in sorted(neighbors):
                arc = (xi, xj)
                queue.append(arc)
                in_queue.add(arc)

        while queue:
            xi, xj = queue.popleft()
            in_queue.discard((xi, xj))
            arcs_processed += 1
            revise_calls += 1

            revised, removed_reasons = _revise(csp, xi, xj)
            if revised:
                for dv_rem, why in removed_reasons:
                    pruned.append(
                        PrunedEntry(
                            var_id=xi,
                            station_id=dv_rem.station_id,
                            station_name=dv_rem.station_name,
                            stage="AC-3 (Binary Arc)",
                            reason=f"Arc ({xi}, {xj}): {why}",
                        )
                    )
                if not csp.domains[xi]:
                    infeasible = True
                    infeasible_reason = (
                        f"AC-3 emptied domain of {xi} while revising arc ({xi}, {xj})."
                    )
                    break
                for xk in sorted(csp.binary_neighbors[xi]):
                    if xk != xj:
                        arc = (xk, xi)
                        if arc not in in_queue:
                            queue.append(arc)
                            in_queue.add(arc)

    # ----------------------------------------------------------------------- #
    # Stage C: Global Feasibility Checks (Clearly separated from binary AC-3)
    # ----------------------------------------------------------------------- #
    global_warnings: List[str] = []
    if not infeasible:
        # C4 Global Capacity Lower-Bound: total required units per resource type
        # vs total available capacity across reachable stations
        demand_by_res: Dict[str, int] = defaultdict(int)
        for v in csp.variables:
            demand_by_res[v.resource_type] += 1

        supply_by_res: Dict[str, int] = defaultdict(int)
        for st in csp.stations.values():
            for rtype, cap in st.capacities.items():
                supply_by_res[rtype] += max(0, int(cap))

        for rtype, dem in demand_by_res.items():
            sup = supply_by_res.get(rtype, 0)
            if dem > sup:
                msg = (
                    f"Global Capacity Check: {dem} units of {rtype} required, "
                    f"but only {sup} total units exist across all stations."
                )
                global_warnings.append(msg)
                infeasible = True
                if not infeasible_reason:
                    infeasible_reason = msg

        # C5 Global Budget Lower-Bound: sum of minimum possible costs per emergency
        emg_vars: Dict[str, List[str]] = defaultdict(list)
        for v in csp.variables:
            emg_vars[v.emergency_id].append(v.var_id)

        for eid, vids in emg_vars.items():
            em = csp.emergencies[eid]
            min_total = 0.0
            for vid in vids:
                if csp.domains[vid]:
                    min_total += min(dv.dispatch_cost for dv in csp.domains[vid])
            if min_total > em.max_budget + 1e-6:
                msg = (
                    f"Global Budget Lower-Bound: minimum possible cost for {em.name} "
                    f"is {min_total:.0f} > budget {em.max_budget:.0f}."
                )
                global_warnings.append(msg)
                infeasible = True
                if not infeasible_reason:
                    infeasible_reason = msg

    final_domains: Dict[str, List[str]] = {
        v.var_id: [dv.station_id for dv in csp.domains[v.var_id]]
        for v in csp.variables
    }
    final_count = sum(len(lst) for lst in final_domains.values())
    values_removed = max(0, orig_count - final_count)
    reduction_pct = round((values_removed / orig_count) * 100.0, 1) if orig_count > 0 else 0.0
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    return PreprocessingResult(
        original_domains=original_domains,
        after_unary_domains=after_unary_domains,
        final_domains=final_domains,
        pruned_entries=pruned,
        arcs_processed=arcs_processed,
        revise_calls=revise_calls,
        values_removed=values_removed,
        original_value_count=orig_count,
        final_value_count=final_count,
        reduction_pct=reduction_pct,
        elapsed_ms=elapsed_ms,
        infeasible=infeasible,
        infeasible_reason=infeasible_reason,
        global_warnings=global_warnings,
    )


def _revise(
    csp: CSPProblem,
    xi: str,
    xj: str,
) -> Tuple[bool, List[Tuple[DomainValue, str]]]:
    """
    Standard AC-3 REVISE(Xi, Xj):
    Remove every value `vi` in D(Xi) that has NO consistent support `vj` in D(Xj).
    """
    dom_i = csp.domains[xi]
    dom_j = csp.domains[xj]
    if not dom_i:
        return False, []

    kept: List[DomainValue] = []
    removed: List[Tuple[DomainValue, str]] = []

    for dvi in dom_i:
        supported = False
        last_reason = "No consistent support in neighbor domain"
        for dvj in dom_j:
            ok, why = binary_pair_consistent(csp, xi, dvi.station_id, xj, dvj.station_id)
            if ok:
                supported = True
                break
            if why:
                last_reason = why
        if supported:
            kept.append(dvi)
        else:
            removed.append((dvi, last_reason))

    if removed:
        csp.domains[xi] = kept
        return True, removed
    return False, []
