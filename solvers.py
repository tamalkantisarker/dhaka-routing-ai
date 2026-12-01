"""
solvers.py — Three genuinely independent CSP solvers + Fair Comparison runner:
  1. Backtracking Search (chronological)
  2. Conflict-Directed Backjumping (CBJ, non-chronological with conflict sets)
  3. Local Search using Min-Conflicts (complete assignment + random restarts)

All three solvers share the exact same CSPProblem model and constraint rules
from csp_core.py, and every reported solution is verified by the independent
solution validator.
"""

from __future__ import annotations

import random
import time
from typing import Dict, List, Optional, Set, Tuple

import config
from ac3 import run_preprocessing
from csp_core import (
    build_allocation_rows,
    build_csp,
    check_assignment_consistency,
    clone_csp,
    evaluate_complete_conflicts,
    validate_solution,
)
from graph_data import RoadGraph
from models import (
    CSPProblem,
    Emergency,
    PreprocessingResult,
    RouteInfo,
    SolverResult,
    SolverStatus,
    Station,
)


def _variable_order(csp: CSPProblem, use_mrv: bool = False) -> List[str]:
    """
    Return a deterministic variable ordering shared by Backtracking and CBJ
    so their comparison is strictly fair.
    """
    if use_mrv:
        return [
            v.var_id
            for v in sorted(
                csp.variables,
                key=lambda v: (len(csp.domains[v.var_id]), v.var_id),
            )
        ]
    return [v.var_id for v in csp.variables]


# --------------------------------------------------------------------------- #
# Solver 1: Recursive Chronological Backtracking Search
# --------------------------------------------------------------------------- #
def solve_backtracking(
    csp: CSPProblem,
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    speed_kmh: float,
    use_mrv: bool = False,
    node_limit: int = config.DEFAULT_SEARCH_NODE_LIMIT,
    record_trace: bool = True,
    max_trace_events: int = 400,
) -> SolverResult:
    """Genuine recursive chronological Backtracking Search."""
    if not csp.variables:
        return SolverResult(
            algorithm="Backtracking",
            status=SolverStatus.INVALID_SCENARIO,
            assignment={},
            allocations=[],
            validation=None,
            elapsed_ms=0.0,
            constraint_checks=0,
            search_nodes=0,
            backtracks=0,
            diagnostic="No active emergencies or required resources.",
        )

    order = _variable_order(csp, use_mrv=use_mrv)
    assignment: Dict[str, str] = {}
    trace: List[dict] = []

    search_nodes = 0
    constraint_checks = 0
    backtracks = 0
    limit_hit = False

    def log(event: dict) -> None:
        if record_trace and len(trace) < max_trace_events:
            trace.append(event)

    def backtrack(idx: int) -> bool:
        nonlocal search_nodes, constraint_checks, backtracks, limit_hit
        if idx == len(order):
            return True
        if search_nodes >= node_limit:
            limit_hit = True
            return False

        var_id = order[idx]
        for dv in csp.domains[var_id]:
            if search_nodes >= node_limit:
                limit_hit = True
                return False
            search_nodes += 1
            constraint_checks += 1
            ok, _, reason = check_assignment_consistency(csp, var_id, dv.station_id, assignment)
            if ok:
                assignment[var_id] = dv.station_id
                log({
                    "step": search_nodes,
                    "action": "Assign",
                    "variable": var_id,
                    "station": dv.station_id,
                    "detail": f"t={dv.travel_time_min:.1f}m, cost={dv.dispatch_cost:.0f}",
                })
                if backtrack(idx + 1):
                    return True
                if limit_hit:
                    return False
                del assignment[var_id]
                backtracks += 1
                log({
                    "step": search_nodes,
                    "action": "Backtrack",
                    "variable": var_id,
                    "station": dv.station_id,
                    "detail": f"Dead end downstream; undoing {var_id}={dv.station_id}",
                })
            else:
                log({
                    "step": search_nodes,
                    "action": "Conflict",
                    "variable": var_id,
                    "station": dv.station_id,
                    "detail": reason,
                })
        return False

    t0 = time.perf_counter()
    # Immediate empty-domain check
    empty_vars = [v.var_id for v in csp.variables if not csp.domains[v.var_id]]
    found = False if empty_vars else backtrack(0)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    if found:
        val_res = validate_solution(graph, stations, emergencies, blocked_edges, speed_kmh, csp, assignment)
        status = SolverStatus.SOLVED if val_res.valid else SolverStatus.INVALID_SCENARIO
        diag = "All hard constraints verified by independent validator." if val_res.valid else "; ".join(val_res.errors)
        return SolverResult(
            algorithm="Backtracking",
            status=status,
            assignment=dict(assignment),
            allocations=build_allocation_rows(csp, assignment),
            validation=val_res,
            elapsed_ms=elapsed_ms,
            constraint_checks=constraint_checks,
            search_nodes=search_nodes,
            backtracks=backtracks,
            trace=trace,
            diagnostic=diag,
        )

    if limit_hit:
        return SolverResult(
            algorithm="Backtracking",
            status=SolverStatus.SEARCH_LIMIT_REACHED,
            assignment={},
            allocations=[],
            validation=None,
            elapsed_ms=elapsed_ms,
            constraint_checks=constraint_checks,
            search_nodes=search_nodes,
            backtracks=backtracks,
            trace=trace,
            diagnostic=f"Search node limit ({node_limit:,}) reached.",
        )

    return SolverResult(
        algorithm="Backtracking",
        status=SolverStatus.PROVEN_INFEASIBLE,
        assignment={},
        allocations=[],
        validation=None,
        elapsed_ms=elapsed_ms,
        constraint_checks=constraint_checks,
        search_nodes=search_nodes,
        backtracks=backtracks,
        trace=trace,
        diagnostic=(
            f"Empty domain for {empty_vars[0]}." if empty_vars
            else "Exhaustive backtracking proved no feasible allocation exists."
        ),
    )


# --------------------------------------------------------------------------- #
# Solver 2: Conflict-Directed Backjumping (CBJ)
# --------------------------------------------------------------------------- #
def solve_backjumping(
    csp: CSPProblem,
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    speed_kmh: float,
    use_mrv: bool = False,
    node_limit: int = config.DEFAULT_SEARCH_NODE_LIMIT,
    record_trace: bool = True,
    max_trace_events: int = 400,
) -> SolverResult:
    """
    Genuine Conflict-Directed Backjumping (CBJ).

    Maintains a conflict set `conf[i]` for each variable level `i` recording
    which earlier variable levels (< i) caused constraint violations. When
    level `i` exhausts its domain, CBJ jumps directly to `h = max(conf[i])`,
    skipping all intermediate irrelevant variables (h < k < i), and merges
    `conf[i] - {h}` into `conf[h]` for soundness.
    """
    if not csp.variables:
        return SolverResult(
            algorithm="Conflict-Directed Backjumping (CBJ)",
            status=SolverStatus.INVALID_SCENARIO,
            assignment={},
            allocations=[],
            validation=None,
            elapsed_ms=0.0,
            constraint_checks=0,
            search_nodes=0,
            backtracks=0,
            backjumps=0,
            conflict_set_updates=0,
            diagnostic="No active emergencies or required resources.",
        )

    order = _variable_order(csp, use_mrv=use_mrv)
    pos_of: Dict[str, int] = {vid: idx for idx, vid in enumerate(order)}
    n = len(order)

    assignment: Dict[str, str] = {}
    conf: List[Set[int]] = [set() for _ in range(n)]
    trace: List[dict] = []

    search_nodes = 0
    constraint_checks = 0
    backtracks = 0
    backjumps = 0
    jump_distances: List[int] = []
    conflict_set_updates = 0
    limit_hit = False

    def log(event: dict) -> None:
        if record_trace and len(trace) < max_trace_events:
            trace.append(event)

    # Returns:
    #   None  -> complete valid solution found!
    #   -1    -> proven infeasible (conflict set empty)
    #   -2    -> search node limit reached
    #   h>=0  -> jump back to variable level h
    def cbj(idx: int) -> Optional[int]:
        nonlocal search_nodes, constraint_checks, backtracks, backjumps, conflict_set_updates, limit_hit

        if idx == n:
            return None
        if search_nodes >= node_limit:
            limit_hit = True
            return -2

        var_id = order[idx]
        conf[idx].clear()

        for dv in csp.domains[var_id]:
            if search_nodes >= node_limit:
                limit_hit = True
                return -2
            search_nodes += 1
            constraint_checks += 1
            ok, conflicting_vids, reason = check_assignment_consistency(
                csp, var_id, dv.station_id, assignment
            )
            if ok:
                assignment[var_id] = dv.station_id
                log({
                    "step": search_nodes,
                    "action": "Assign",
                    "variable": var_id,
                    "station": dv.station_id,
                    "detail": f"t={dv.travel_time_min:.1f}m, cost={dv.dispatch_cost:.0f}",
                })
                res = cbj(idx + 1)
                if res is None:
                    return None
                if res == -2:
                    return -2
                # Undo assignment
                del assignment[var_id]
                if res < idx:
                    # Propagate non-chronological jump upward, skipping this variable!
                    return res
                # res == idx: this variable is the target of a backtrack/backjump;
                # continue trying its remaining domain values.
            else:
                culprit_indices = {pos_of[cv] for cv in conflicting_vids if cv in pos_of and pos_of[cv] < idx}
                if culprit_indices:
                    conf[idx].update(culprit_indices)
                    conflict_set_updates += 1
                log({
                    "step": search_nodes,
                    "action": "Conflict",
                    "variable": var_id,
                    "station": dv.station_id,
                    "detail": f"{reason} | conflict_set={[order[k] for k in sorted(conf[idx])]}",
                })

        # Domain of `var_id` is exhausted -> compute jump destination
        if not conf[idx]:
            return -1

        target = max(conf[idx])
        merged = conf[idx] - {target}
        if merged:
            conf[target].update(merged)
            conflict_set_updates += 1

        jump_dist = idx - target
        if jump_dist > 1:
            backjumps += 1
            jump_distances.append(jump_dist)
            skipped = [order[k] for k in range(target + 1, idx)]
            log({
                "step": search_nodes,
                "action": "Backjump",
                "variable": var_id,
                "station": f"-> {order[target]}",
                "detail": f"Jumped {jump_dist} levels to {order[target]}, skipped {skipped} | conflict_set={[order[k] for k in sorted(conf[idx])]}",
            })
        else:
            backtracks += 1
            log({
                "step": search_nodes,
                "action": "Backtrack",
                "variable": var_id,
                "station": f"-> {order[target]}",
                "detail": f"Chronological step to {order[target]} | conflict_set={[order[k] for k in sorted(conf[idx])]}",
            })
        return target

    t0 = time.perf_counter()
    empty_vars = [v.var_id for v in csp.variables if not csp.domains[v.var_id]]
    outcome = -1 if empty_vars else cbj(0)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)

    if outcome is None:
        val_res = validate_solution(graph, stations, emergencies, blocked_edges, speed_kmh, csp, assignment)
        status = SolverStatus.SOLVED if val_res.valid else SolverStatus.INVALID_SCENARIO
        diag = "All hard constraints verified by independent validator." if val_res.valid else "; ".join(val_res.errors)
        return SolverResult(
            algorithm="Conflict-Directed Backjumping (CBJ)",
            status=status,
            assignment=dict(assignment),
            allocations=build_allocation_rows(csp, assignment),
            validation=val_res,
            elapsed_ms=elapsed_ms,
            constraint_checks=constraint_checks,
            search_nodes=search_nodes,
            backtracks=backtracks,
            backjumps=backjumps,
            jump_distances=jump_distances,
            conflict_set_updates=conflict_set_updates,
            trace=trace,
            diagnostic=diag,
        )

    if outcome == -2 or limit_hit:
        return SolverResult(
            algorithm="Conflict-Directed Backjumping (CBJ)",
            status=SolverStatus.SEARCH_LIMIT_REACHED,
            assignment={},
            allocations=[],
            validation=None,
            elapsed_ms=elapsed_ms,
            constraint_checks=constraint_checks,
            search_nodes=search_nodes,
            backtracks=backtracks,
            backjumps=backjumps,
            jump_distances=jump_distances,
            conflict_set_updates=conflict_set_updates,
            trace=trace,
            diagnostic=f"Search node limit ({node_limit:,}) reached.",
        )

    return SolverResult(
        algorithm="Conflict-Directed Backjumping (CBJ)",
        status=SolverStatus.PROVEN_INFEASIBLE,
        assignment={},
        allocations=[],
        validation=None,
        elapsed_ms=elapsed_ms,
        constraint_checks=constraint_checks,
        search_nodes=search_nodes,
        backtracks=backtracks,
        backjumps=backjumps,
        jump_distances=jump_distances,
        conflict_set_updates=conflict_set_updates,
        trace=trace,
        diagnostic=(
            f"Empty domain for {empty_vars[0]}." if empty_vars
            else "CBJ proved no feasible allocation exists."
        ),
    )


# --------------------------------------------------------------------------- #
# Solver 3: Local Search — Min-Conflicts
# --------------------------------------------------------------------------- #
def solve_min_conflicts(
    csp: CSPProblem,
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    speed_kmh: float,
    max_iterations: int = config.DEFAULT_MAX_LS_ITERATIONS,
    max_restarts: int = config.DEFAULT_MAX_LS_RESTARTS,
    seed: int = config.GLOBAL_SEED,
    record_trace: bool = True,
    max_trace_events: int = 400,
) -> SolverResult:
    """
    Genuine CSP Local Search using Min-Conflicts with random tie-breaking
    and random restarts.

    Never claims 'Proven Infeasible' when iteration/restart limits are reached.
    """
    if not csp.variables:
        return SolverResult(
            algorithm="Local Search (Min-Conflicts)",
            status=SolverStatus.INVALID_SCENARIO,
            assignment={},
            allocations=[],
            validation=None,
            elapsed_ms=0.0,
            constraint_checks=0,
            iterations=0,
            restarts=0,
            initial_conflicts=0,
            final_conflicts=0,
            diagnostic="No active emergencies or required resources.",
        )

    empty_vars = [v.var_id for v in csp.variables if not csp.domains[v.var_id]]
    if empty_vars:
        return SolverResult(
            algorithm="Local Search (Min-Conflicts)",
            status=SolverStatus.NO_SOLUTION_WITHIN_LIMIT,
            assignment={},
            allocations=[],
            validation=None,
            elapsed_ms=0.0,
            constraint_checks=0,
            iterations=0,
            restarts=0,
            initial_conflicts=len(empty_vars),
            final_conflicts=len(empty_vars),
            trace=[],
            diagnostic=f"Cannot construct initial complete assignment: empty domain for {empty_vars[0]}.",
        )

    rng = random.Random(seed)
    trace: List[dict] = []
    constraint_checks = 0
    total_iterations = 0
    restarts_used = 0
    initial_conflicts: Optional[int] = None
    best_conflicts = 10**9
    best_assignment: Dict[str, str] = {}

    def log(event: dict) -> None:
        if record_trace and len(trace) < max_trace_events:
            trace.append(event)

    t0 = time.perf_counter()

    iters_per_restart = max(1, max_iterations // max(1, max_restarts + 1))

    for restart_idx in range(max_restarts + 1):
        if restart_idx > 0:
            restarts_used += 1

        # Build complete initial candidate assignment
        assignment: Dict[str, str] = {}
        for v in csp.variables:
            dom = csp.domains[v.var_id]
            if restart_idx == 0:
                # Start nearest-first on initial attempt
                assignment[v.var_id] = dom[0].station_id
            else:
                assignment[v.var_id] = rng.choice(dom).station_id

        score, conflicted = evaluate_complete_conflicts(csp, assignment)
        constraint_checks += 1
        if initial_conflicts is None:
            initial_conflicts = score
        if score < best_conflicts:
            best_conflicts = score
            best_assignment = dict(assignment)

        log({
            "step": total_iterations,
            "action": "Init" if restart_idx == 0 else "Restart",
            "variable": "-",
            "station": "-",
            "detail": f"Restart #{restart_idx} | conflict_score={score} | conflicted_vars={len(conflicted)}",
        })

        if score == 0:
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
            val_res = validate_solution(graph, stations, emergencies, blocked_edges, speed_kmh, csp, assignment)
            return SolverResult(
                algorithm="Local Search (Min-Conflicts)",
                status=SolverStatus.SOLVED if val_res.valid else SolverStatus.INVALID_SCENARIO,
                assignment=dict(assignment),
                allocations=build_allocation_rows(csp, assignment),
                validation=val_res,
                elapsed_ms=elapsed_ms,
                constraint_checks=constraint_checks,
                iterations=total_iterations,
                restarts=restarts_used,
                initial_conflicts=initial_conflicts,
                final_conflicts=0,
                trace=trace,
                diagnostic="All hard constraints verified by independent validator.",
            )

        stagnant = 0
        for _ in range(iters_per_restart):
            if total_iterations >= max_iterations:
                break
            total_iterations += 1

            # Pick a conflicted variable uniformly at random
            var_id = rng.choice(sorted(conflicted))
            cur_sid = assignment[var_id]
            dom = csp.domains[var_id]

            best_val_score = 10**9
            best_candidates: List[Tuple[float, str]] = []

            for dv in dom:
                assignment[var_id] = dv.station_id
                cand_score, _ = evaluate_complete_conflicts(csp, assignment)
                constraint_checks += 1
                if cand_score < best_val_score:
                    best_val_score = cand_score
                    best_candidates = [(dv.travel_time_min, dv.station_id)]
                elif cand_score == best_val_score:
                    best_candidates.append((dv.travel_time_min, dv.station_id))

            # Random tie-breaking among minimum-conflict values (preferring a move if possible)
            non_current = [sid for _, sid in best_candidates if sid != cur_sid]
            if non_current:
                chosen_sid = rng.choice(non_current)
            else:
                chosen_sid = rng.choice([sid for _, sid in best_candidates])

            assignment[var_id] = chosen_sid
            new_score, conflicted = evaluate_complete_conflicts(csp, assignment)
            constraint_checks += 1

            if new_score < best_conflicts:
                best_conflicts = new_score
                best_assignment = dict(assignment)

            if new_score < score:
                stagnant = 0
            else:
                stagnant += 1
            score = new_score

            log({
                "step": total_iterations,
                "action": "Repair",
                "variable": var_id,
                "station": f"{cur_sid} -> {chosen_sid}",
                "detail": f"conflict_score={score} | remaining_conflicted={len(conflicted)}",
            })

            if score == 0:
                elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
                val_res = validate_solution(graph, stations, emergencies, blocked_edges, speed_kmh, csp, assignment)
                return SolverResult(
                    algorithm="Local Search (Min-Conflicts)",
                    status=SolverStatus.SOLVED if val_res.valid else SolverStatus.INVALID_SCENARIO,
                    assignment=dict(assignment),
                    allocations=build_allocation_rows(csp, assignment),
                    validation=val_res,
                    elapsed_ms=elapsed_ms,
                    constraint_checks=constraint_checks,
                    iterations=total_iterations,
                    restarts=restarts_used,
                    initial_conflicts=initial_conflicts,
                    final_conflicts=0,
                    trace=trace,
                    diagnostic="All hard constraints verified by independent validator.",
                )

            if stagnant >= max(15, len(csp.variables) * 3):
                break

        if total_iterations >= max_iterations:
            break

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
    return SolverResult(
        algorithm="Local Search (Min-Conflicts)",
        status=SolverStatus.NO_SOLUTION_WITHIN_LIMIT,
        assignment={},
        allocations=[],
        validation=None,
        elapsed_ms=elapsed_ms,
        constraint_checks=constraint_checks,
        iterations=total_iterations,
        restarts=restarts_used,
        initial_conflicts=initial_conflicts if initial_conflicts is not None else 0,
        final_conflicts=best_conflicts,
        trace=trace,
        diagnostic=(
            f"No feasible solution found within {total_iterations} iterations "
            f"and {restarts_used} restarts (lowest conflict score: {best_conflicts}). "
            "Local Search is incomplete and does not prove infeasibility."
        ),
    )


# --------------------------------------------------------------------------- #
# Fair "Run All & Compare" Orchestrator
# --------------------------------------------------------------------------- #
def run_all_and_compare(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    routing_table: Dict[Tuple[str, str], RouteInfo],
    blocked_edges: Set[int],
    speed_kmh: float,
    use_mrv: bool = False,
    max_ls_iterations: int = config.DEFAULT_MAX_LS_ITERATIONS,
    max_ls_restarts: int = config.DEFAULT_MAX_LS_RESTARTS,
    seed: int = config.GLOBAL_SEED,
) -> Tuple[CSPProblem, PreprocessingResult, Dict[str, SolverResult]]:
    """
    Fair comparison pipeline:
      1. Build one formal CSP from the immutable current scenario snapshot.
      2. Run AC-3 preprocessing once.
      3. Give each of the 3 solvers an isolated deep copy of the preprocessed CSP.
      4. Measure pure solver runtime (without trace overhead) and attach traces cleanly.
    """
    base_csp = build_csp(stations, emergencies, routing_table)
    prep = run_preprocessing(base_csp)

    results: Dict[str, SolverResult] = {}

    # 1. Backtracking (benchmark without trace overhead, then capture trace cleanly)
    bt_clean = solve_backtracking(
        clone_csp(base_csp), graph, stations, emergencies, blocked_edges, speed_kmh,
        use_mrv=use_mrv, record_trace=False,
    )
    bt_traced = solve_backtracking(
        clone_csp(base_csp), graph, stations, emergencies, blocked_edges, speed_kmh,
        use_mrv=use_mrv, record_trace=True,
    )
    bt_clean.trace = bt_traced.trace
    results["Backtracking"] = bt_clean

    # 2. Conflict-Directed Backjumping (CBJ)
    cbj_clean = solve_backjumping(
        clone_csp(base_csp), graph, stations, emergencies, blocked_edges, speed_kmh,
        use_mrv=use_mrv, record_trace=False,
    )
    cbj_traced = solve_backjumping(
        clone_csp(base_csp), graph, stations, emergencies, blocked_edges, speed_kmh,
        use_mrv=use_mrv, record_trace=True,
    )
    cbj_clean.trace = cbj_traced.trace
    results["Backjumping (CBJ)"] = cbj_clean

    # 3. Local Search (Min-Conflicts)
    ls_clean = solve_min_conflicts(
        clone_csp(base_csp), graph, stations, emergencies, blocked_edges, speed_kmh,
        max_iterations=max_ls_iterations, max_restarts=max_ls_restarts, seed=seed,
        record_trace=False,
    )
    ls_traced = solve_min_conflicts(
        clone_csp(base_csp), graph, stations, emergencies, blocked_edges, speed_kmh,
        max_iterations=max_ls_iterations, max_restarts=max_ls_restarts, seed=seed,
        record_trace=True,
    )
    ls_clean.trace = ls_traced.trace
    results["Local Search (Min-Conflicts)"] = ls_clean

    return base_csp, prep, results
