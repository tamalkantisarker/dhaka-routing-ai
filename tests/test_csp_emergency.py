"""
tests/test_csp_emergency.py — Automated test suite verifying:
  - Dijkstra routing & road blocking
  - Formal CSP formulation & simultaneous multi-emergency handling
  - Unary filtering & genuine queue-based AC-3 binary pruning
  - Backtracking, Conflict-Directed Backjumping (CBJ), and Min-Conflicts Local Search
  - Independent solution validator
  - Fair isolated comparison
  - Real Central Dhaka OSM graph demo scenarios
"""

from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import config
from ac3 import run_preprocessing
from csp_core import build_csp, clone_csp, validate_solution
from demo_scenarios import DEMO_SCENARIO_NAMES, load_demo_scenario
from graph_data import Edge, NodeIndex, RoadGraph, load_graph, subgraph_bbox
from models import Emergency, SolverStatus, Station
from routing import build_routing_table
from solvers import (
    run_all_and_compare,
    solve_backjumping,
    solve_backtracking,
    solve_min_conflicts,
)


def _make_toy_graph() -> RoadGraph:
    """
    Small deterministic road graph for exact unit testing:
      Nodes:
        1 (H1), 2 (H2), 3 (FS1), 4 (FS2), 5 (Emg A), 6 (Emg B), 7 (Emg C), 8 (Emg D)
    """
    g = RoadGraph()
    coords = {
        1: (23.730, 90.400),
        2: (23.740, 90.400),
        3: (23.730, 90.410),
        4: (23.740, 90.410),
        5: (23.732, 90.401),
        6: (23.733, 90.401),
        7: (23.731, 90.409),
        8: (23.7305, 90.4005),
    }
    g.nodes = dict(coords)
    eid = 1

    def add_bi(u: int, v: int, dist_km: float, name: str):
        nonlocal eid
        for a, b in ((u, v), (v, u)):
            e = Edge(
                eid=eid, u=a, v=b, length_km=dist_km, way_id=eid,
                highway="primary", name=name, geometry=[coords[a], coords[b]],
            )
            g.edges[eid] = e
            g.adj[a].append(e)
            eid += 1

    # H1 (node 1) is very close to E1(5), E2(6), E4(8); H2 (node 2) is farther
    add_bi(1, 5, 1.0, "H1-E1")
    add_bi(1, 6, 1.2, "H1-E2")
    add_bi(1, 8, 0.5, "H1-E4")
    add_bi(2, 5, 2.5, "H2-E1")
    add_bi(2, 6, 2.5, "H2-E2")
    add_bi(2, 8, 6.0, "H2-E4")   # 6 km @ 30 km/h = 12 min
    # Fire stations 3 and 4 to E3(7) and E1(5)
    add_bi(3, 7, 1.0, "FS1-E3")
    add_bi(4, 7, 2.0, "FS2-E3")
    add_bi(3, 5, 2.0, "FS1-E1")
    add_bi(4, 5, 3.0, "FS2-E1")
    return g


def _make_stations(h1_cap: int = 2, h2_cap: int = 2) -> list[Station]:
    return [
        Station("H1", "Hospital 1", 1, "Hospital", {"Ambulance": h1_cap}, {"Ambulance": 400.0}, {"Ambulance": 100.0}),
        Station("H2", "Hospital 2", 2, "Hospital", {"Ambulance": h2_cap}, {"Ambulance": 400.0}, {"Ambulance": 100.0}),
        Station("FS1", "Fire 1", 3, "Fire Service Center", {"Fire Brigade": 2}, {"Fire Brigade": 500.0}, {"Fire Brigade": 150.0}),
        Station("FS2", "Fire 2", 4, "Fire Service Center", {"Fire Brigade": 2}, {"Fire Brigade": 500.0}, {"Fire Brigade": 150.0}),
    ]


def test_single_and_simultaneous_emergencies():
    g = _make_toy_graph()
    sts = _make_stations(h1_cap=2, h2_cap=2)
    emgs = [
        Emergency("E1", "Fire A", 5, "Fire", {"Ambulance": 1, "Fire Brigade": 1}, 15.0, 3000.0),
        Emergency("E2", "Med B", 6, "Medical Emergency", {"Ambulance": 1}, 15.0, 2000.0),
    ]
    rt = build_routing_table(g, sts, emgs, set(), 30.0)
    _, prep, res = run_all_and_compare(g, sts, emgs, rt, set(), 30.0)
    assert not prep.infeasible
    for name, r in res.items():
        assert r.status == SolverStatus.SOLVED, f"{name} failed"
        assert r.validation is not None and r.validation.valid


def test_greedy_nearest_fails_but_csp_succeeds():
    """
    H1 has cap=1, H2 has cap=1.
    E1 prefers H1 (1km) over H2 (2.5km), deadline 10 min.
    E4 can ONLY reach H1 within 3 min (H1=1min, H2=12min).
    Greedy assigns E1->H1, leaving E4 stuck. All CSP solvers must assign E1->H2, E4->H1.
    """
    g = _make_toy_graph()
    sts = _make_stations(h1_cap=1, h2_cap=1)
    emgs = [
        Emergency("E1", "Med A", 5, "Medical Emergency", {"Ambulance": 1}, 10.0, 2000.0),
        Emergency("E4", "Crit D", 8, "Medical Emergency", {"Ambulance": 1}, 3.0, 2000.0),
    ]
    rt = build_routing_table(g, sts, emgs, set(), 30.0)
    _, prep, res = run_all_and_compare(g, sts, emgs, rt, set(), 30.0)
    assert not prep.infeasible
    # Genuine AC-3 binary pruning should prune H1 from E1 because E4 only has {H1} and cap(H1)=1!
    ac3_pruned = [p for p in prep.pruned_entries if p.stage == "AC-3 (Binary Arc)"]
    assert len(ac3_pruned) >= 1, "Expected genuine AC-3 binary pruning on cap=1 conflict"
    assert prep.final_domains["E1_Ambulance_1"] == ["H2"]
    for name, r in res.items():
        assert r.status == SolverStatus.SOLVED
        assert r.assignment["E1_Ambulance_1"] == "H2"
        assert r.assignment["E4_Ambulance_1"] == "H1"


def test_blocked_road_forces_alternative_and_all_blocked_infeasible():
    g = _make_toy_graph()
    sts = _make_stations()
    emgs = [Emergency("E1", "Med A", 5, "Medical Emergency", {"Ambulance": 1}, 8.0, 2000.0)]

    # Block direct H1 -> E1 road: detour 1->6->2->5 takes 12.4 min (> 8 min), so only H2 (5 min) survives!
    h1_e1_edges = {e.eid for e in g.edges.values() if {e.u, e.v} == {1, 5}}
    rt = build_routing_table(g, sts, emgs, h1_e1_edges, 30.0)
    csp = build_csp(sts, emgs, rt)
    prep = run_preprocessing(csp)
    assert not prep.infeasible
    assert prep.final_domains["E1_Ambulance_1"] == ["H2"]

    # Now block all roads touching E1 (node 5) -> all hospitals unreachable
    all_blk = {e.eid for e in g.edges.values() if 5 in (e.u, e.v)}
    rt2 = build_routing_table(g, sts, emgs, all_blk, 30.0)
    _, prep2, res2 = run_all_and_compare(g, sts, emgs, rt2, all_blk, 30.0)
    assert prep2.infeasible
    assert res2["Backtracking"].status == SolverStatus.PROVEN_INFEASIBLE
    assert res2["Backjumping (CBJ)"].status == SolverStatus.PROVEN_INFEASIBLE
    assert res2["Local Search (Min-Conflicts)"].status == SolverStatus.NO_SOLUTION_WITHIN_LIMIT


def test_cumulative_budget_violation_and_capacity_violation():
    g = _make_toy_graph()
    sts = _make_stations(h1_cap=1, h2_cap=1)
    # 2 Ambulances for E1: cheapest is H1 (500) + H2 (650) = 1150, set budget = 1000
    emgs = [Emergency("E1", "Big Med", 5, "Medical Emergency", {"Ambulance": 2}, 15.0, 1000.0)]
    rt = build_routing_table(g, sts, emgs, set(), 30.0)
    _, prep, res = run_all_and_compare(g, sts, emgs, rt, set(), 30.0)
    assert prep.infeasible
    assert res["Backtracking"].status == SolverStatus.PROVEN_INFEASIBLE

    # Capacity violation: require 3 ambulances when total is 2
    emgs_cap = [Emergency("E1", "Huge Med", 5, "Medical Emergency", {"Ambulance": 3}, 15.0, 5000.0)]
    rt_cap = build_routing_table(g, sts, emgs_cap, set(), 30.0)
    _, prep_cap, res_cap = run_all_and_compare(g, sts, emgs_cap, rt_cap, set(), 30.0)
    assert prep_cap.infeasible
    assert any("Global Capacity" in w for w in prep_cap.global_warnings)


def test_cbj_skips_irrelevant_variable_non_chronological_backjump():
    """
    H1 has cap=2 (so binary AC-3 CANNOT prune H1 from E1/E2).
    Order: E1(Amb), E2(Amb), E3(Fire - irrelevant), E4(Amb - deadline 3m -> only H1).
    E1=H1, E2=H1 fill H1 (2/2); E3=FS1; E4=H1 fails!
    Backtracking backtracks into E3 (Fire); CBJ skips E3 and backjumps directly to E2!
    """
    g = _make_toy_graph()
    sts = _make_stations(h1_cap=2, h2_cap=2)
    emgs = [
        Emergency("E1", "Med A", 5, "Medical Emergency", {"Ambulance": 1}, 10.0, 2000.0),
        Emergency("E2", "Med B", 6, "Medical Emergency", {"Ambulance": 1}, 10.0, 2000.0),
        Emergency("E3", "Fire C (Irrelevant)", 7, "Fire", {"Fire Brigade": 1}, 15.0, 2000.0),
        Emergency("E4", "Crit D", 8, "Medical Emergency", {"Ambulance": 1}, 3.0, 2000.0),
    ]
    rt = build_routing_table(g, sts, emgs, set(), 30.0)
    _, prep, res = run_all_and_compare(g, sts, emgs, rt, set(), 30.0)
    assert not prep.infeasible

    bt = res["Backtracking"]
    cbj = res["Backjumping (CBJ)"]
    ls = res["Local Search (Min-Conflicts)"]

    assert bt.status == SolverStatus.SOLVED
    assert cbj.status == SolverStatus.SOLVED
    assert ls.status == SolverStatus.SOLVED

    # CBJ MUST have performed at least one genuine non-chronological backjump (jump_dist >= 2)
    assert cbj.backjumps >= 1
    assert any(d >= 2 for d in cbj.jump_distances)
    assert cbj.search_nodes < bt.search_nodes


def test_independent_validator_rejects_invalid_allocations():
    g = _make_toy_graph()
    sts = _make_stations(h1_cap=1, h2_cap=1)
    emgs = [
        Emergency("E1", "Med A", 5, "Medical Emergency", {"Ambulance": 1}, 15.0, 2000.0),
        Emergency("E2", "Med B", 6, "Medical Emergency", {"Ambulance": 1}, 15.0, 2000.0),
    ]
    rt = build_routing_table(g, sts, emgs, set(), 30.0)
    csp = build_csp(sts, emgs, rt)

    # Intentionally over-allocate H1 (cap=1) to both E1 and E2
    bad_assign = {"E1_Ambulance_1": "H1", "E2_Ambulance_1": "H1"}
    val = validate_solution(g, sts, emgs, set(), 30.0, csp, bad_assign)
    assert not val.valid
    assert any("capacity" in err.lower() for err in val.errors)

    # Intentionally omit a required variable
    partial_assign = {"E1_Ambulance_1": "H1"}
    val2 = validate_solution(g, sts, emgs, set(), 30.0, csp, partial_assign)
    assert not val2.valid
    assert any("unassigned" in err.lower() for err in val2.errors)


def test_real_dhaka_graph_all_demo_scenarios():
    """Verify all 4 demo scenarios on the real Central Dhaka OSM road graph."""
    cfg = config.AppConfig(osm_file=config.DEFAULT_OSM_FILE, simplify=True)
    full_g = load_graph(cfg, use_cache=True, verbose=False)
    region_g = subgraph_bbox(full_g, config.DEMO_REGION_BBOX, verbose=False)
    nidx = NodeIndex(region_g)

    # 1. Easy
    sts, emgs, blk, _ = load_demo_scenario(DEMO_SCENARIO_NAMES[0], region_g, nidx)
    rt = build_routing_table(region_g, sts, emgs, blk, config.DEFAULT_SPEED_KMH)
    _, prep, res = run_all_and_compare(region_g, sts, emgs, rt, blk, config.DEFAULT_SPEED_KMH)
    assert not prep.infeasible
    assert all(r.status == SolverStatus.SOLVED for r in res.values())

    # 2. Challenging (4 simultaneous emergencies + blocked road)
    sts, emgs, blk, _ = load_demo_scenario(DEMO_SCENARIO_NAMES[1], region_g, nidx)
    rt = build_routing_table(region_g, sts, emgs, blk, config.DEFAULT_SPEED_KMH)
    _, prep, res = run_all_and_compare(region_g, sts, emgs, rt, blk, config.DEFAULT_SPEED_KMH)
    assert not prep.infeasible
    assert res["Backtracking"].status == SolverStatus.SOLVED
    assert res["Backjumping (CBJ)"].status == SolverStatus.SOLVED
    assert res["Local Search (Min-Conflicts)"].status == SolverStatus.SOLVED

    # 3. CBJ Showcase on real Dhaka map
    sts, emgs, blk, _ = load_demo_scenario(DEMO_SCENARIO_NAMES[2], region_g, nidx)
    rt = build_routing_table(region_g, sts, emgs, blk, config.DEFAULT_SPEED_KMH)
    _, prep, res = run_all_and_compare(region_g, sts, emgs, rt, blk, config.DEFAULT_SPEED_KMH)
    assert not prep.infeasible
    assert res["Backjumping (CBJ)"].status == SolverStatus.SOLVED
    assert res["Backjumping (CBJ)"].backjumps >= 1

    # 4. Infeasible
    sts, emgs, blk, _ = load_demo_scenario(DEMO_SCENARIO_NAMES[3], region_g, nidx)
    rt = build_routing_table(region_g, sts, emgs, blk, config.DEFAULT_SPEED_KMH)
    _, prep, res = run_all_and_compare(region_g, sts, emgs, rt, blk, config.DEFAULT_SPEED_KMH)
    assert prep.infeasible
    assert res["Backtracking"].status == SolverStatus.PROVEN_INFEASIBLE
    assert res["Backjumping (CBJ)"].status == SolverStatus.PROVEN_INFEASIBLE
    assert res["Local Search (Min-Conflicts)"].status == SolverStatus.NO_SOLUTION_WITHIN_LIMIT
