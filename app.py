"""
app.py — Interactive Streamlit Dashboard for:
"Emergency Resource Allocation & Routing Simulation Using CSP Algorithms"

Reuses the exact Dhaka OSM road graph (~3,125 nodes in Central Dhaka) and
preserves the clean light OpenStreetMap + Streamlit visual style of the
previous assignment while providing full manual cursor-based controls,
simultaneous multi-emergency CSP solving, AC-3 inspection, live dispatch
animation, and fair 3-algorithm comparison.

Run:
    streamlit run app.py
"""

from __future__ import annotations

import importlib
import os
from typing import Dict, List, Optional, Set

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from streamlit_folium import st_folium

import config
import models
import routing
import csp_core
import ac3
import solvers
import demo_scenarios
import visualizer as viz
import simulation

# Live hot-reload guard: if Streamlit kept older module versions in sys.modules
# from an earlier session, reload all project modules in dependency order.
if getattr(viz, "_SCHEMA_VER", 0) != 5 or not hasattr(viz, "build_base_map"):
    for _mod in (config, models, routing, csp_core, ac3, solvers, demo_scenarios, viz, simulation):
        importlib.reload(_mod)

from ac3 import run_preprocessing
from csp_core import build_csp, clone_csp
from demo_scenarios import (
    DEMO_SCENARIO_NAMES,
    create_default_stations,
    generate_random_scenario,
    load_demo_scenario,
)
from graph_data import NodeIndex, RoadGraph, load_graph, place_index, subgraph_bbox
from models import Emergency, SolverResult, SolverStatus, Station
from routing import build_routing_table, find_nearest_edge, paired_edge_ids
from simulation import build_dispatch_animation_html
from solvers import (
    run_all_and_compare,
    solve_backjumping,
    solve_backtracking,
    solve_min_conflicts,
)

st.set_page_config(
    page_title="Dhaka Emergency CSP Routing",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Explicit text colors so cards stay crystal-clear in both Dark Mode and Light Mode
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.2rem; padding-bottom: 2rem; }
    .legend-bar {
        display: flex; flex-wrap: wrap; gap: 14px; align-items: center;
        background: #f8fafc; color: #0f172a !important;
        border: 1px solid #cbd5e1; border-radius: 8px;
        padding: 8px 14px; font-size: 13px; margin-bottom: 10px;
    }
    .legend-item {
        display: inline-flex; align-items: center; gap: 6px;
        font-weight: 700; color: #0f172a !important;
    }
    .dot { width: 12px; height: 12px; border-radius: 3px; display: inline-block; }
    .bbox-banner {
        background: linear-gradient(90deg, #eff6ff 0%, #f8fafc 100%);
        border: 1.5px solid #93c5fd;
        border-left: 5px solid #1d4ed8;
        border-radius: 8px;
        padding: 10px 16px;
        margin-bottom: 12px;
        font-size: 13.5px;
        color: #0f172a !important;
    }
    .bbox-banner code {
        background: #dbeafe; color: #1e3a8a !important;
        padding: 1px 5px; border-radius: 4px; font-weight: 700;
    }
    .bbox-grid {
        display: flex; flex-wrap: wrap; gap: 18px; margin-top: 5px;
        font-size: 13px; color: #0f172a !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- #
# Cached Graph Loading (Preset Boxes + Custom N/S/W/E Rectangular Box)
# --------------------------------------------------------------------------- #
SCOPE_EXPANDED = "Expanded Central Dhaka Box (~11,547 nodes)"
SCOPE_FULL = "Full Dhaka OSM Box (30,444 nodes)"
SCOPE_COMPACT = "Compact Core Box (~3,125 nodes)"
SCOPE_CUSTOM = "Custom Rectangular Box (Set N/S/W/E)"

PRESET_BBOXES = {
    SCOPE_EXPANDED: config.DEMO_REGION_BBOX,
    SCOPE_FULL: config.FULL_DHAKA_BBOX,
    SCOPE_COMPACT: config.COMPACT_CORE_BBOX,
}


@st.cache_resource(show_spinner="Loading full Dhaka road network …")
def get_base_full_graph() -> RoadGraph:
    cfg = config.AppConfig(osm_file=config.DEFAULT_OSM_FILE, simplify=True)
    return load_graph(cfg, use_cache=True, verbose=False)


@st.cache_resource(show_spinner="Extracting Dhaka bounding-box subgraph …")
def get_graph_for_bbox(
    bbox: tuple[float, float, float, float],
    is_full: bool = False,
) -> tuple[RoadGraph, NodeIndex, Dict[str, int]]:
    full_g = get_base_full_graph()
    if is_full:
        return full_g, NodeIndex(full_g), place_index(full_g)
    sg = subgraph_bbox(full_g, bbox, verbose=False)
    return sg, NodeIndex(sg), place_index(sg)


st.session_state.setdefault("map_scope", SCOPE_EXPANDED)
st.session_state.setdefault("active_bbox", config.DEMO_REGION_BBOX)
graph, node_index, named_places = get_graph_for_bbox(
    st.session_state.active_bbox,
    is_full=(st.session_state.map_scope == SCOPE_FULL),
)


# --------------------------------------------------------------------------- #
# Session State Initialization & Invalidation
# --------------------------------------------------------------------------- #
def invalidate_results(reason: str = "") -> None:
    """Clear stale preprocessing and solver outputs whenever scenario changes."""
    st.session_state.routing_table = None
    st.session_state.csp_problem = None
    st.session_state.prep_result = None
    st.session_state.solver_results = {}
    st.session_state.active_solver_view = None
    if reason:
        st.session_state.flash_msg = reason


def init_state() -> None:
    """
    Ensure every session_state key exists using setdefault (prevents KeyError /
    AttributeError across live hot-reloads), and migrate older sessions cleanly.
    """
    ss = st.session_state

    # Migrate stale session if upgrading from an earlier schema version
    if ss.get("app_schema_ver") != 5:
        ss.app_schema_ver = 5
        ss.setdefault("map_scope", SCOPE_EXPANDED)
        ss.setdefault("active_bbox", config.DEMO_REGION_BBOX)
        g_init, idx_init, _ = get_graph_for_bbox(ss.active_bbox, is_full=(ss.map_scope == SCOPE_FULL))
        if "stations" not in ss or len(ss.stations) < 10:
            ss.stations = create_default_stations(g_init, idx_init)
            ss.next_st_num = len(ss.stations) + 1
        ss.routing_table = None
        ss.csp_problem = None
        ss.prep_result = None
        ss.solver_results = {}
        ss.active_solver_view = None

    ss.setdefault("stations", create_default_stations(graph, node_index))
    ss.setdefault("emergencies", [])
    ss.setdefault("blocked_edges", set())
    ss.setdefault("next_emg_num", 1)
    ss.setdefault("next_st_num", len(ss.stations) + 1)
    ss.setdefault("selected_emergency_id", None)
    ss.setdefault("selected_station_id", None)
    ss.setdefault("relocating_target", None)
    ss.setdefault("last_click", None)
    ss.setdefault(
        "flash_msg",
        "Click on the map in 'Place Emergency' mode to add emergencies, or load a demo scenario from the sidebar.",
    )
    ss.setdefault("speed_kmh", config.DEFAULT_SPEED_KMH)
    ss.setdefault("use_mrv", False)
    ss.setdefault("ls_max_iter", config.DEFAULT_MAX_LS_ITERATIONS)
    ss.setdefault("ls_restarts", config.DEFAULT_MAX_LS_RESTARTS)
    ss.setdefault("ls_seed", config.GLOBAL_SEED)
    ss.setdefault("offline_map", False)
    ss.setdefault("show_roads", True)
    ss.setdefault("show_nodes", True)
    ss.setdefault("show_station_names", True)
    ss.setdefault("show_coverage_box", True)
    ss.setdefault("routing_table", None)
    ss.setdefault("csp_problem", None)
    ss.setdefault("prep_result", None)
    ss.setdefault("solver_results", {})
    ss.setdefault("active_solver_view", None)


init_state()
# Re-fetch graph after possible migration so `graph` always matches `ss.active_bbox`
graph, node_index, named_places = get_graph_for_bbox(
    st.session_state.active_bbox,
    is_full=(st.session_state.map_scope == SCOPE_FULL),
)


def _ensure_preprocessed() -> bool:
    """Build routing table + CSP and run AC-3 preprocessing if not already fresh."""
    if not st.session_state.emergencies:
        st.session_state.flash_msg = "Add at least one emergency on the map first."
        return False
    if st.session_state.prep_result is not None and st.session_state.csp_problem is not None:
        return True
    rt = build_routing_table(
        graph,
        st.session_state.stations,
        st.session_state.emergencies,
        st.session_state.blocked_edges,
        st.session_state.speed_kmh,
    )
    csp = build_csp(st.session_state.stations, st.session_state.emergencies, rt)
    prep = run_preprocessing(csp)
    st.session_state.routing_table = rt
    st.session_state.csp_problem = csp
    st.session_state.prep_result = prep
    return True


def _run_single_solver(key: str) -> None:
    if not _ensure_preprocessed():
        return
    csp_copy = clone_csp(st.session_state.csp_problem)
    if key == "Backtracking":
        res = solve_backtracking(
            csp_copy, graph, st.session_state.stations, st.session_state.emergencies,
            st.session_state.blocked_edges, st.session_state.speed_kmh,
            use_mrv=st.session_state.use_mrv, record_trace=True,
        )
    elif key == "Backjumping (CBJ)":
        res = solve_backjumping(
            csp_copy, graph, st.session_state.stations, st.session_state.emergencies,
            st.session_state.blocked_edges, st.session_state.speed_kmh,
            use_mrv=st.session_state.use_mrv, record_trace=True,
        )
    else:
        res = solve_min_conflicts(
            csp_copy, graph, st.session_state.stations, st.session_state.emergencies,
            st.session_state.blocked_edges, st.session_state.speed_kmh,
            max_iterations=int(st.session_state.ls_max_iter),
            max_restarts=int(st.session_state.ls_restarts),
            seed=int(st.session_state.ls_seed),
            record_trace=True,
        )
    st.session_state.solver_results[key] = res
    st.session_state.active_solver_view = key
    st.session_state.flash_msg = f"{key}: {res.status.value} ({res.elapsed_ms:.2f} ms)."


def _run_compare_all() -> None:
    if not st.session_state.emergencies:
        st.session_state.flash_msg = "Add at least one emergency on the map first."
        return
    rt = build_routing_table(
        graph,
        st.session_state.stations,
        st.session_state.emergencies,
        st.session_state.blocked_edges,
        st.session_state.speed_kmh,
    )
    base_csp, prep, results = run_all_and_compare(
        graph=graph,
        stations=st.session_state.stations,
        emergencies=st.session_state.emergencies,
        routing_table=rt,
        blocked_edges=st.session_state.blocked_edges,
        speed_kmh=st.session_state.speed_kmh,
        use_mrv=st.session_state.use_mrv,
        max_ls_iterations=int(st.session_state.ls_max_iter),
        max_ls_restarts=int(st.session_state.ls_restarts),
        seed=int(st.session_state.ls_seed),
    )
    st.session_state.routing_table = rt
    st.session_state.csp_problem = base_csp
    st.session_state.prep_result = prep
    st.session_state.solver_results = results
    # Pick first solved algorithm for map display (prefer CBJ -> Backtracking -> Local Search)
    for pref in ("Backjumping (CBJ)", "Backtracking", "Local Search (Min-Conflicts)"):
        if results[pref].status == SolverStatus.SOLVED:
            st.session_state.active_solver_view = pref
            break
    else:
        st.session_state.active_solver_view = "Backtracking"
    st.session_state.flash_msg = "Ran AC-3 + all 3 CSP solvers on identical isolated snapshots."


# --------------------------------------------------------------------------- #
# Sidebar Controls
# --------------------------------------------------------------------------- #
st.sidebar.title("🚨 Dhaka Emergency CSP")
scope_options = [SCOPE_EXPANDED, SCOPE_FULL, SCOPE_COMPACT, SCOPE_CUSTOM]
chosen_scope = st.sidebar.selectbox(
    "Dhaka Coverage Box (Boundary)",
    scope_options,
    index=scope_options.index(st.session_state.map_scope) if st.session_state.map_scope in scope_options else 0,
    help="Select a preset Dhaka bounding box or adjust all 4 sides (South/North/West/East) manually.",
)

if chosen_scope != st.session_state.map_scope and chosen_scope != SCOPE_CUSTOM:
    new_bbox = PRESET_BBOXES[chosen_scope]
    st.session_state.map_scope = chosen_scope
    st.session_state.active_bbox = new_bbox
    new_g, new_idx, _ = get_graph_for_bbox(new_bbox, is_full=(chosen_scope == SCOPE_FULL))
    st.session_state.stations = create_default_stations(new_g, new_idx)
    st.session_state.emergencies = []
    st.session_state.blocked_edges = set()
    st.session_state.next_emg_num = 1
    st.session_state.next_st_num = len(st.session_state.stations) + 1
    st.session_state.selected_emergency_id = None
    st.session_state.selected_station_id = None
    invalidate_results(f"Switched Dhaka coverage box to {chosen_scope} ({len(st.session_state.stations)} base stations).")
    st.rerun()

if chosen_scope == SCOPE_CUSTOM:
    st.session_state.map_scope = SCOPE_CUSTOM
    cur_s, cur_w, cur_n, cur_e = st.session_state.active_bbox
    with st.sidebar.expander("📐 Adjust 4-Side Dhaka Box", expanded=True):
        s_lat = st.slider("⬇ South Lat (°N)", 23.670, 23.820, float(round(cur_s, 3)), 0.005)
        n_lat = st.slider("⬆ North Lat (°N)", 23.700, 23.855, float(round(max(cur_n, s_lat + 0.015), 3)), 0.005)
        w_lon = st.slider("⬅ West Lon (°E)", 90.290, 90.450, float(round(cur_w, 3)), 0.005)
        e_lon = st.slider("➡ East Lon (°E)", 90.330, 90.495, float(round(max(cur_e, w_lon + 0.015), 3)), 0.005)
        if st.button("Apply Custom Box", type="primary", use_container_width=True):
            if n_lat - s_lat < 0.01 or e_lon - w_lon < 0.01:
                st.warning("Box is too small; keep at least 0.01° span.")
            else:
                cb = (round(s_lat, 4), round(w_lon, 4), round(n_lat, 4), round(e_lon, 4))
                st.session_state.active_bbox = cb
                new_g, new_idx, _ = get_graph_for_bbox(cb, is_full=False)
                st.session_state.stations = create_default_stations(new_g, new_idx)
                st.session_state.emergencies = []
                st.session_state.blocked_edges = set()
                st.session_state.next_emg_num = 1
                st.session_state.next_st_num = len(st.session_state.stations) + 1
                invalidate_results(
                    f"Applied custom Dhaka box: {new_g.num_nodes():,} nodes, {len(st.session_state.stations)} stations."
                )
                st.rerun()

st.sidebar.caption(
    f"**Active Box Graph:** {graph.num_nodes():,} nodes · {graph.num_edges():,} edges · "
    f"**{len(st.session_state.stations)}** base stations"
)

# 1. Solver Execution Controls
st.sidebar.subheader("1. CSP Solvers")
if st.sidebar.button("✂️ Run AC-3 Preprocessing", use_container_width=True):
    if _ensure_preprocessed():
        p = st.session_state.prep_result
        st.session_state.flash_msg = (
            f"AC-3 complete: {p.values_removed} values pruned ({p.reduction_pct:.1f}% reduction, "
            f"{p.arcs_processed} arcs) in {p.elapsed_ms:.2f} ms."
        )

c1, c2 = st.sidebar.columns(2)
if c1.button("Backtracking", use_container_width=True):
    _run_single_solver("Backtracking")
if c2.button("Backjumping", use_container_width=True):
    _run_single_solver("Backjumping (CBJ)")

if st.sidebar.button("Local Search (Min-Conflicts)", use_container_width=True):
    _run_single_solver("Local Search (Min-Conflicts)")

if st.sidebar.button("▶ Run All & Compare", type="primary", use_container_width=True):
    _run_compare_all()

c3, c4 = st.sidebar.columns(2)
if c3.button("Clear Results", use_container_width=True):
    invalidate_results("Cleared preprocessing and solver results.")
if c4.button("Reset Scenario", use_container_width=True):
    st.session_state.stations = create_default_stations(graph, node_index)
    st.session_state.emergencies = []
    st.session_state.blocked_edges = set()
    st.session_state.next_emg_num = 1
    st.session_state.next_st_num = len(st.session_state.stations) + 1
    st.session_state.selected_emergency_id = None
    st.session_state.selected_station_id = None
    st.session_state.relocating_target = None
    invalidate_results("Scenario reset to default base stations.")

# 2. Demo & Random Scenarios (Convenience)
st.sidebar.divider()
st.sidebar.subheader("2. Demo / Random Scenarios")
demo_choice = st.sidebar.selectbox("Preset Scenario", DEMO_SCENARIO_NAMES, label_visibility="collapsed")
if st.sidebar.button("Load Demo Scenario", use_container_width=True):
    sts, emgs, blk, desc = load_demo_scenario(demo_choice, graph, node_index)
    st.session_state.stations = sts
    st.session_state.emergencies = emgs
    st.session_state.blocked_edges = blk
    st.session_state.next_emg_num = len(emgs) + 1
    st.session_state.next_st_num = len(sts) + 1
    st.session_state.selected_emergency_id = emgs[0].emergency_id if emgs else None
    st.session_state.selected_station_id = None
    st.session_state.relocating_target = None
    invalidate_results(f"Loaded demo: {desc}")

with st.sidebar.expander("🎲 Generate Random Emergencies", expanded=False):
    rand_count = st.slider("Number of emergencies", 1, 6, 3)
    rand_seed = st.number_input("Random seed", 0, 99999, 42)
    if st.button("Generate Random", use_container_width=True):
        emgs = generate_random_scenario(
            graph, node_index, st.session_state.stations, num_emergencies=int(rand_count), seed=int(rand_seed)
        )
        st.session_state.emergencies = emgs
        st.session_state.next_emg_num = len(emgs) + 1
        st.session_state.selected_emergency_id = emgs[0].emergency_id if emgs else None
        invalidate_results(f"Generated {len(emgs)} simultaneous random emergencies (seed={rand_seed}).")

# 3. Routing & Solver Settings
st.sidebar.divider()
st.sidebar.subheader("3. Routing & Search Settings")
new_speed = st.sidebar.slider("Emergency vehicle speed (km/h)", 15.0, 60.0, float(st.session_state.speed_kmh), 5.0)
if abs(new_speed - st.session_state.speed_kmh) > 1e-6:
    st.session_state.speed_kmh = new_speed
    invalidate_results(f"Vehicle speed changed to {new_speed:.0f} km/h. Results invalidated.")

new_mrv = st.sidebar.checkbox("Use MRV ordering (Backtracking & CBJ)", value=st.session_state.use_mrv)
if new_mrv != st.session_state.use_mrv:
    st.session_state.use_mrv = new_mrv
    invalidate_results("Variable ordering changed. Results invalidated.")

with st.sidebar.expander("Map Display & Local Search Options", expanded=True):
    st.session_state.show_coverage_box = st.checkbox("Show Dhaka coverage box border", value=st.session_state.show_coverage_box)
    st.session_state.show_nodes = st.checkbox("Show all graph nodes (blue dots)", value=st.session_state.show_nodes)
    st.session_state.show_station_names = st.checkbox("Show station names on map", value=st.session_state.show_station_names)
    st.session_state.show_roads = st.checkbox("Show road network overlay", value=st.session_state.show_roads)
    st.session_state.offline_map = st.checkbox("Offline map mode (no tiles)", value=st.session_state.offline_map)
    st.session_state.ls_max_iter = st.number_input("Max LS iterations", 50, 10000, int(st.session_state.ls_max_iter), 50)
    st.session_state.ls_restarts = st.number_input("Max LS restarts", 0, 50, int(st.session_state.ls_restarts), 1)
    st.session_state.ls_seed = st.number_input("LS random seed", 0, 99999, int(st.session_state.ls_seed), 1)

# --------------------------------------------------------------------------- #
# Main Header, Top Dhaka Coverage Box Summary Banner & Cursor Mode Toolbar
# --------------------------------------------------------------------------- #
st.title("Emergency Resource Allocation & Routing Simulation (CSP)")

bbox_info = config.describe_bbox(st.session_state.active_bbox)
st.markdown(
    f"""
    <div style="background:#1e293b; border:1.5px solid #3b82f6; border-left:5px solid #38bdf8; border-radius:10px; padding:12px 16px; margin-bottom:12px; color:#f8fafc;">
      <div style="font-size:14px; color:#f8fafc; line-height:1.6;">
        <span style="color:#f8fafc; font-weight:700;">📦 Active Dhaka Map Coverage Box:</span>
        <span style="color:#38bdf8; font-weight:800;"> {st.session_state.map_scope}</span>
        <span style="color:#cbd5e1;"> &nbsp;·&nbsp; Span: </span>
        <span style="color:#ffffff; font-weight:700;">{bbox_info['width_km']} km (W→E) × {bbox_info['height_km']} km (S→N)</span>
        <span style="color:#cbd5e1;"> (≈ {bbox_info['area_km2']} km²) &nbsp;·&nbsp; </span>
        <span style="background:#0f172a; color:#38bdf8; padding:2px 8px; border-radius:6px; font-weight:700;">{graph.num_nodes():,} Nodes</span>
        <span style="background:#0f172a; color:#a7f3d0; padding:2px 8px; border-radius:6px; font-weight:700; margin-left:4px;">{graph.num_edges():,} Roads</span>
        <span style="background:#0f172a; color:#fde68a; padding:2px 8px; border-radius:6px; font-weight:700; margin-left:4px;">{len(st.session_state.stations)} Base Stations</span>
      </div>
      <div style="display:flex; flex-wrap:wrap; gap:20px; margin-top:8px; font-size:13.5px; color:#f1f5f9;">
        <span style="color:#f1f5f9;">
          ⬇ <b style="color:#93c5fd;">South → ⬆ North:</b>
          <b style="color:#ffffff;">{bbox_info['south_area']}</b>
          <span style="background:#0f172a; color:#38bdf8; padding:1px 6px; border-radius:4px; font-family:monospace;">{bbox_info['min_lat']:.4f}°N</span>
          &nbsp;➔&nbsp;
          <b style="color:#ffffff;">{bbox_info['north_area']}</b>
          <span style="background:#0f172a; color:#38bdf8; padding:1px 6px; border-radius:4px; font-family:monospace;">{bbox_info['max_lat']:.4f}°N</span>
        </span>
        <span style="color:#f1f5f9;">
          ⬅ <b style="color:#93c5fd;">West → ➡ East:</b>
          <b style="color:#ffffff;">{bbox_info['west_area']}</b>
          <span style="background:#0f172a; color:#38bdf8; padding:1px 6px; border-radius:4px; font-family:monospace;">{bbox_info['min_lon']:.4f}°E</span>
          &nbsp;➔&nbsp;
          <b style="color:#ffffff;">{bbox_info['east_area']}</b>
          <span style="background:#0f172a; color:#38bdf8; padding:1px 6px; border-radius:4px; font-family:monospace;">{bbox_info['max_lon']:.4f}°E</span>
        </span>
      </div>
    </div>
    """,
    unsafe_allow_html=True,
)

if st.session_state.flash_msg:
    st.info(st.session_state.flash_msg)

def _place_emergency_at_node(nn: int, etype: str) -> None:
    cfg = config.EMERGENCY_TYPE_CONFIG[etype]
    eid = f"E{st.session_state.next_emg_num}"
    st.session_state.next_emg_num += 1
    road = graph.node_label(nn).rsplit(" [", 1)[0]
    new_emg = Emergency(
        emergency_id=eid,
        name=f"{etype} @ {road[:22]}",
        node_id=nn,
        emergency_type=etype,
        requirements=dict(cfg["default_requirements"]),
        max_time_min=float(cfg["default_max_time_min"]),
        max_budget=float(cfg["default_max_budget"]),
    )
    st.session_state.emergencies.append(new_emg)
    st.session_state.selected_emergency_id = eid
    st.session_state.selected_station_id = None
    invalidate_results(f"✅ Placed {cfg['icon']} {etype} ({eid}) at {road} (node {nn}).")


def _place_station_at_node(nn: int, stype: str) -> None:
    scfg = config.STATION_TYPE_CONFIG[stype]
    prefix = {"Hospital": "H", "Police Station": "P", "Fire Service Center": "FS"}[stype]
    sid = f"{prefix}{st.session_state.next_st_num}"
    st.session_state.next_st_num += 1
    road = graph.node_label(nn).rsplit(" [", 1)[0]
    new_st = Station(
        station_id=sid,
        name=f"{stype} ({road[:18]})",
        node_id=nn,
        station_type=stype,
        capacities=dict(scfg["default_capacities"]),
        base_cost=dict(scfg["default_base_cost"]),
        cost_per_km=dict(scfg["default_cost_per_km"]),
    )
    st.session_state.stations.append(new_st)
    st.session_state.selected_station_id = sid
    st.session_state.selected_emergency_id = None
    invalidate_results(f"✅ Placed {scfg['icon']} {stype} ({sid}) at {road} (node {nn}).")


# Separate interaction modes to prevent accidental clicks
st.session_state.setdefault("cursor_mode_key", "🚨 Place Emergency")
st.session_state.setdefault("emg_type_key", "Fire")
st.session_state.setdefault("st_type_key", "Hospital")

mode_col, sub_col = st.columns([2.6, 2.4])
with mode_col:
    cursor_mode = st.radio(
        "Map Cursor Mode (Click directly on the map below)",
        [
            "🚨 Place Emergency",
            "🏥 Place Station",
            "🚫 Block / Unblock Road",
            "🔍 Inspect / Select Entity",
        ],
        horizontal=True,
        key="cursor_mode_key",
    )
with sub_col:
    if cursor_mode == "🚨 Place Emergency":
        p1, p2, p3 = st.columns([1.3, 1.5, 0.7])
        emg_type_to_place = p1.selectbox(
            "Emergency Type",
            list(config.EMERGENCY_TYPE_CONFIG.keys()),
            format_func=lambda k: f"{config.EMERGENCY_TYPE_CONFIG[k]['icon']} {k}",
            key="emg_type_key",
        )
        place_opts = list(named_places.keys())
        picked_place = p2.selectbox(
            "Or pick road/place",
            place_opts,
            index=None,
            placeholder="Click map or search road…",
            key="quick_emg_place",
        )
        p3.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        if p3.button("➕ Add", use_container_width=True, disabled=(picked_place is None)):
            if picked_place in named_places:
                _place_emergency_at_node(named_places[picked_place], emg_type_to_place)
                st.rerun()
        st_type_to_place = st.session_state.get("st_type_key", "Hospital")
    elif cursor_mode == "🏥 Place Station":
        p1, p2, p3 = st.columns([1.3, 1.5, 0.7])
        st_type_to_place = p1.selectbox(
            "Station Type",
            list(config.STATION_TYPE_CONFIG.keys()),
            format_func=lambda k: f"{config.STATION_TYPE_CONFIG[k]['icon']} {k}",
            key="st_type_key",
        )
        place_opts = list(named_places.keys())
        picked_st_place = p2.selectbox(
            "Or pick road/place",
            place_opts,
            index=None,
            placeholder="Click map or search road…",
            key="quick_st_place",
        )
        p3.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)
        if p3.button("➕ Add", key="btn_add_st_place", use_container_width=True, disabled=(picked_st_place is None)):
            if picked_st_place in named_places:
                _place_station_at_node(named_places[picked_st_place], st_type_to_place)
                st.rerun()
        emg_type_to_place = st.session_state.get("emg_type_key", "Fire")
    elif cursor_mode == "🚫 Block / Unblock Road":
        st.caption("Click directly on any road segment on the map to toggle Blocked (red dashed) / Open.")
        emg_type_to_place = st.session_state.get("emg_type_key", "Fire")
        st_type_to_place = st.session_state.get("st_type_key", "Hospital")
    else:
        st.caption("Click near any emergency or station marker on the map to select and edit it.")
        emg_type_to_place = st.session_state.get("emg_type_key", "Fire")
        st_type_to_place = st.session_state.get("st_type_key", "Hospital")

if st.session_state.relocating_target is not None:
    kind, tid = st.session_state.relocating_target
    rc1, rc2 = st.columns([4, 1])
    rc1.warning(f"📍 Relocating **{kind} {tid}** — click anywhere on the map to move it there.")
    if rc2.button("Cancel Relocate"):
        st.session_state.relocating_target = None
        st.rerun()

# Legend bar (100% explicit inline styles for crisp Dark & Light Mode visibility)
st.markdown(
    f"""
    <div style="display:flex; flex-wrap:wrap; gap:12px; align-items:center; background:#1e293b; border:1px solid #334155; border-radius:10px; padding:9px 14px; font-size:13px; margin-bottom:10px;">
      <span style="display:inline-flex; align-items:center; gap:6px; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:6px; color:#f8fafc; font-weight:700;">
        <span style="width:11px; height:11px; border-radius:50%; background:#38bdf8; border:1.5px solid #2563eb; display:inline-block;"></span>
        <span style="color:#f8fafc;">Graph Nodes ({graph.num_nodes():,})</span>
      </span>
      <span style="display:inline-flex; align-items:center; gap:6px; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:6px; color:#f8fafc; font-weight:700;">
        <span style="width:12px; height:12px; border-radius:3px; background:#2ca02c; display:inline-block;"></span>
        <span style="color:#86efac;">🚑 Ambulance</span>
      </span>
      <span style="display:inline-flex; align-items:center; gap:6px; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:6px; color:#f8fafc; font-weight:700;">
        <span style="width:12px; height:12px; border-radius:3px; background:#1f77b4; display:inline-block;"></span>
        <span style="color:#93c5fd;">🚓 Police Car</span>
      </span>
      <span style="display:inline-flex; align-items:center; gap:6px; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:6px; color:#f8fafc; font-weight:700;">
        <span style="width:12px; height:12px; border-radius:3px; background:#d62728; display:inline-block;"></span>
        <span style="color:#fca5a5;">🚒 Fire Brigade</span>
      </span>
      <span style="display:inline-flex; align-items:center; gap:6px; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:6px; color:#f8fafc; font-weight:700;">
        <span style="width:12px; height:12px; border-radius:3px; background:#ff7f0e; display:inline-block;"></span>
        <span style="color:#fdba74;">🛟 Rescue Team</span>
      </span>
      <span style="display:inline-flex; align-items:center; gap:6px; background:#0f172a; border:1px solid #334155; padding:4px 10px; border-radius:6px; color:#f8fafc; font-weight:700;">
        <span style="width:14px; height:4px; background:#dc2626; border-top:2px dashed #ffffff; display:inline-block;"></span>
        <span style="color:#fda4af;">🚫 Blocked Road</span>
      </span>
      <span style="margin-left:auto; color:#e2e8f0; font-weight:600; background:#0f172a; padding:4px 10px; border-radius:6px; border:1px solid #334155;">
        Emergencies: <b style="color:#f87171;">{len(st.session_state.emergencies)}</b> &nbsp;·&nbsp;
        Stations: <b style="color:#4ade80;">{len(st.session_state.stations)}</b> &nbsp;·&nbsp;
        Blocked Edges: <b style="color:#fbbf24;">{len(st.session_state.blocked_edges)}</b>
      </span>
    </div>
    """,
    unsafe_allow_html=True,
)


# --------------------------------------------------------------------------- #
# Map Area + Right-Side Entity Editor
# --------------------------------------------------------------------------- #
active_result: Optional[SolverResult] = None
if st.session_state.active_solver_view and st.session_state.active_solver_view in st.session_state.solver_results:
    active_result = st.session_state.solver_results[st.session_state.active_solver_view]

active_allocs = active_result.allocations if (active_result and active_result.status == SolverStatus.SOLVED) else None
active_rem_caps = (
    active_result.validation.remaining_capacities
    if (active_result and active_result.validation and active_result.status == SolverStatus.SOLVED)
    else None
)

@st.cache_resource(show_spinner=False)
def get_cached_base_map(
    bbox: tuple[float, float, float, float],
    is_full: bool,
    show_coverage_box: bool,
    offline: bool,
    show_roads: bool,
    show_nodes: bool,
):
    g_cached, _, _ = get_graph_for_bbox(bbox, is_full=is_full)
    return viz.build_base_map(
        graph=g_cached,
        active_bbox=bbox,
        show_coverage_box=show_coverage_box,
        offline=offline,
        show_road_network=show_roads,
        show_graph_nodes=show_nodes,
    )


def handle_map_click_cb() -> None:
    """
    Process map clicks BEFORE Streamlit reruns the script, so the new marker or
    blocked road renders immediately in the same pass with zero iframe reload!
    """
    out = st.session_state.get("main_csp_map") or {}
    click = out.get("last_clicked")
    if not click:
        return
    lat, lon = float(click["lat"]), float(click["lng"])
    ckey = (round(lat, 7), round(lon, 7))
    if ckey == st.session_state.get("last_click"):
        return
    st.session_state.last_click = ckey

    mode = st.session_state.get("cursor_mode_key", "🚨 Place Emergency")
    etype = st.session_state.get("emg_type_key", "Fire")
    stype = st.session_state.get("st_type_key", "Hospital")

    if st.session_state.relocating_target is not None:
        kind, tid = st.session_state.relocating_target
        nn, d_km = node_index.nearest(lat, lon)
        if nn is not None and d_km <= 3.0:
            if kind == "emergency":
                for em in st.session_state.emergencies:
                    if em.emergency_id == tid:
                        em.node_id = nn
                        break
            else:
                for st_obj in st.session_state.stations:
                    if st_obj.station_id == tid:
                        st_obj.node_id = nn
                        break
            st.session_state.relocating_target = None
            invalidate_results(f"📍 Relocated {kind} {tid} to node {nn}.")
        else:
            st.session_state.flash_msg = "⚠️ Clicked outside the active Dhaka road box. Click inside the blue boundary box."
        return

    if mode == "🚨 Place Emergency":
        nn, d_km = node_index.nearest(lat, lon)
        if nn is not None and d_km <= 3.0:
            _place_emergency_at_node(nn, etype)
        else:
            st.session_state.flash_msg = "⚠️ Clicked too far outside the active Dhaka box. Click inside the blue boundary box."
    elif mode == "🏥 Place Station":
        nn, d_km = node_index.nearest(lat, lon)
        if nn is not None and d_km <= 3.0:
            _place_station_at_node(nn, stype)
        else:
            st.session_state.flash_msg = "⚠️ Clicked too far outside the active Dhaka box. Click inside the blue boundary box."
    elif mode == "🚫 Block / Unblock Road":
        edge, _ = find_nearest_edge(graph, lat, lon, max_dist_km=0.35)
        if edge is not None:
            eids = paired_edge_ids(graph, edge.eid)
            if any(x in st.session_state.blocked_edges for x in eids):
                for x in eids:
                    st.session_state.blocked_edges.discard(x)
                invalidate_results(f"🔓 Unblocked road: {edge.name}.")
            else:
                for x in eids:
                    st.session_state.blocked_edges.add(x)
                invalidate_results(f"🚫 Blocked road: {edge.name} ({len(eids)} directed edges).")
        else:
            st.session_state.flash_msg = "⚠️ Click closer to a road line to block/unblock it."
    else:
        from graph_data import haversine_km
        best_kind, best_id, best_d = None, None, 0.50
        for em in st.session_state.emergencies:
            d = haversine_km(graph.coord(em.node_id), (lat, lon))
            if d < best_d:
                best_kind, best_id, best_d = "emergency", em.emergency_id, d
        for st_obj in st.session_state.stations:
            d = haversine_km(graph.coord(st_obj.node_id), (lat, lon))
            if d < best_d:
                best_kind, best_id, best_d = "station", st_obj.station_id, d
        if best_kind == "emergency":
            st.session_state.selected_emergency_id = best_id
            st.session_state.selected_station_id = None
            st.session_state.flash_msg = f"Selected emergency {best_id} for editing."
        elif best_kind == "station":
            st.session_state.selected_station_id = best_id
            st.session_state.selected_emergency_id = None
            st.session_state.flash_msg = f"Selected station {best_id} for editing."


map_col, editor_col = st.columns([3.2, 1.3], gap="medium")

with map_col:
    view_tab_map, view_tab_sim = st.tabs(["🗺️ Interactive Map (Manual Edit & Routes)", "▶️ Simultaneous Dispatch Simulation"])

    with view_tab_map:
        base_fmap = get_cached_base_map(
            bbox=st.session_state.active_bbox,
            is_full=(st.session_state.map_scope == SCOPE_FULL),
            show_coverage_box=st.session_state.show_coverage_box,
            offline=st.session_state.offline_map,
            show_roads=st.session_state.show_roads,
            show_nodes=st.session_state.show_nodes,
        )
        dyn_fg = viz.build_dynamic_overlay(
            graph=graph,
            stations=st.session_state.stations,
            emergencies=st.session_state.emergencies,
            blocked_edges=st.session_state.blocked_edges,
            allocations=active_allocs,
            remaining_capacities=active_rem_caps,
            selected_emergency_id=st.session_state.selected_emergency_id,
            selected_station_id=st.session_state.selected_station_id,
            show_station_names=st.session_state.show_station_names,
        )
        st_folium(
            base_fmap,
            height=540,
            use_container_width=True,
            key="main_csp_map",
            feature_group_to_add=dyn_fg,
            returned_objects=["last_clicked"],
            on_change=handle_map_click_cb,
        )

    with view_tab_sim:
        if active_allocs:
            st.caption(
                f"Animating **{st.session_state.active_solver_view}** solution — "
                f"{len(active_allocs)} emergency vehicles dispatched simultaneously. "
                "(Animation speed does not affect solver timing or travel times.)"
            )
            sim_html = build_dispatch_animation_html(
                graph=graph,
                stations=st.session_state.stations,
                emergencies=st.session_state.emergencies,
                blocked_edges=st.session_state.blocked_edges,
                allocations=active_allocs,
                active_bbox=st.session_state.active_bbox,
                map_height=480,
            )
            if sim_html:
                if hasattr(st, "iframe"):
                    st.iframe(sim_html, height=560)
                else:
                    components.html(sim_html, height=560, scrolling=False)
        else:
            st.info("Run any CSP solver (or 'Run All & Compare') to obtain a valid allocation, then start the simultaneous dispatch animation here.")

# --------------------------------------------------------------------------- #
# Right Column: Manual Emergency / Station / Blocked Road Inspector & Editor
# --------------------------------------------------------------------------- #
with editor_col:
    ed_tab_emg, ed_tab_st, ed_tab_blk = st.tabs(["🚨 Emergencies", "🏥 Stations", "🚫 Roads"])

    with ed_tab_emg:
        if not st.session_state.emergencies:
            st.caption("No active emergencies. Select **Place Emergency** above and click on the map.")
        else:
            emg_ids = [e.emergency_id for e in st.session_state.emergencies]
            emg_labels = {
                e.emergency_id: f"{config.EMERGENCY_TYPE_CONFIG[e.emergency_type]['icon']} {e.emergency_id}: {e.name}"
                for e in st.session_state.emergencies
            }
            default_idx = (
                emg_ids.index(st.session_state.selected_emergency_id)
                if st.session_state.selected_emergency_id in emg_ids
                else 0
            )
            sel_eid = st.selectbox(
                "Select Emergency to Edit",
                emg_ids,
                index=default_idx,
                format_func=lambda eid, m=emg_labels: m.get(eid, str(eid)),
            )
            st.session_state.selected_emergency_id = sel_eid
            emg = next(e for e in st.session_state.emergencies if e.emergency_id == sel_eid)

            new_name = st.text_input("Name", value=emg.name, key=f"emg_name_{sel_eid}")
            new_time = st.number_input("Max Response Time (min)", 1.0, 60.0, float(emg.max_time_min), 1.0, key=f"emg_t_{sel_eid}")
            new_budget = st.number_input("Max Total Budget", 200.0, 50000.0, float(emg.max_budget), 200.0, key=f"emg_b_{sel_eid}")

            st.caption("Required Resources:")
            new_reqs: Dict[str, int] = {}
            rcols = st.columns(2)
            for idx_r, rtype in enumerate(config.RESOURCE_TYPES):
                cur_q = int(emg.requirements.get(rtype, 0))
                val = rcols[idx_r % 2].number_input(
                    f"{config.RESOURCE_ICONS[rtype]} {rtype}",
                    min_value=0, max_value=10, value=cur_q, step=1,
                    key=f"emg_req_{sel_eid}_{rtype}",
                )
                if val > 0:
                    new_reqs[rtype] = int(val)

            b1, b2, b3 = st.columns(3)
            if b1.button("💾 Save", key=f"save_emg_{sel_eid}", use_container_width=True):
                emg.name = new_name
                emg.max_time_min = float(new_time)
                emg.max_budget = float(new_budget)
                emg.requirements = new_reqs
                invalidate_results(f"Updated {sel_eid}. Results invalidated.")
                st.rerun()
            if b2.button("📍 Move", key=f"move_emg_{sel_eid}", use_container_width=True):
                st.session_state.relocating_target = ("emergency", sel_eid)
                st.rerun()
            if b3.button("🗑️ Del", key=f"del_emg_{sel_eid}", use_container_width=True):
                st.session_state.emergencies = [e for e in st.session_state.emergencies if e.emergency_id != sel_eid]
                st.session_state.selected_emergency_id = None
                invalidate_results(f"Removed emergency {sel_eid}.")
                st.rerun()

            if st.button("Clear All Emergencies", use_container_width=True):
                st.session_state.emergencies = []
                st.session_state.selected_emergency_id = None
                invalidate_results("Cleared all emergencies.")
                st.rerun()

    with ed_tab_st:
        if not st.session_state.stations:
            st.caption("No stations. Use **Place Station** mode to add one.")
        else:
            with st.expander(f"📍 All {len(st.session_state.stations)} Stations Directory", expanded=False):
                dir_rows = []
                for s in st.session_state.stations:
                    caps_txt = ", ".join(f"{r}: {c}" for r, c in s.capacities.items())
                    dir_rows.append({
                        "ID": s.station_id,
                        "Station": s.name,
                        "Resources": caps_txt,
                    })
                st.dataframe(pd.DataFrame(dir_rows), use_container_width=True, hide_index=True, height=220)

            st_ids = [s.station_id for s in st.session_state.stations]
            st_labels = {
                s.station_id: f"{config.STATION_TYPE_CONFIG[s.station_type]['icon']} {s.station_id}: {s.name}"
                for s in st.session_state.stations
            }
            default_sidx = (
                st_ids.index(st.session_state.selected_station_id)
                if st.session_state.selected_station_id in st_ids
                else 0
            )
            sel_sid = st.selectbox(
                "Select Station to Edit",
                st_ids,
                index=default_sidx,
                format_func=lambda sid, m=st_labels: m.get(sid, str(sid)),
            )
            st.session_state.selected_station_id = sel_sid
            st_obj = next(s for s in st.session_state.stations if s.station_id == sel_sid)

            st_name = st.text_input("Station Name", value=st_obj.name, key=f"st_name_{sel_sid}")
            new_caps, new_base, new_km = {}, {}, {}
            for rtype in config.STATION_TYPE_CONFIG[st_obj.station_type]["resources"]:
                st.markdown(f"**{config.RESOURCE_ICONS[rtype]} {rtype}**")
                sc1, sc2, sc3 = st.columns(3)
                new_caps[rtype] = int(
                    sc1.number_input("Cap", 0, 20, int(st_obj.capacities.get(rtype, 0)), 1, key=f"cap_{sel_sid}_{rtype}")
                )
                new_base[rtype] = float(
                    sc2.number_input("Base", 0.0, 10000.0, float(st_obj.base_cost.get(rtype, 400.0)), 50.0, key=f"base_{sel_sid}_{rtype}")
                )
                new_km[rtype] = float(
                    sc3.number_input("/km", 0.0, 2000.0, float(st_obj.cost_per_km.get(rtype, 150.0)), 25.0, key=f"km_{sel_sid}_{rtype}")
                )

            sb1, sb2, sb3 = st.columns(3)
            if sb1.button("💾 Save", key=f"save_st_{sel_sid}", use_container_width=True):
                st_obj.name = st_name
                st_obj.capacities = new_caps
                st_obj.base_cost = new_base
                st_obj.cost_per_km = new_km
                invalidate_results(f"Updated station {sel_sid}. Results invalidated.")
                st.rerun()
            if sb2.button("📍 Move", key=f"move_st_{sel_sid}", use_container_width=True):
                st.session_state.relocating_target = ("station", sel_sid)
                st.rerun()
            if sb3.button("🗑️ Del", key=f"del_st_{sel_sid}", use_container_width=True):
                st.session_state.stations = [s for s in st.session_state.stations if s.station_id != sel_sid]
                st.session_state.selected_station_id = None
                invalidate_results(f"Removed station {sel_sid}.")
                st.rerun()

    with ed_tab_blk:
        if not st.session_state.blocked_edges:
            st.caption("No blocked roads. Switch to **Block / Unblock Road** mode and click any road on the map.")
        else:
            shown = set()
            for eid in sorted(st.session_state.blocked_edges):
                e = graph.edges.get(eid)
                if e is None:
                    continue
                key = (min(e.u, e.v), max(e.u, e.v), e.way_id)
                if key in shown:
                    continue
                shown.add(key)
                bc1, bc2 = st.columns([3, 1])
                bc1.write(f"🚫 {e.name} (`{e.length_km*1000:.0f}m`)")
                if bc2.button("Open", key=f"unblk_{eid}"):
                    for x in paired_edge_ids(graph, eid):
                        st.session_state.blocked_edges.discard(x)
                    invalidate_results(f"Unblocked {e.name}.")
                    st.rerun()
            if st.button("Unblock All Roads", use_container_width=True):
                st.session_state.blocked_edges = set()
                invalidate_results("All roads unblocked.")
                st.rerun()

# --------------------------------------------------------------------------- #
# CSP Inspector & Results Panel (5 Tabs)
# --------------------------------------------------------------------------- #
st.divider()
tab_csp, tab_ac3, tab_trace, tab_alloc, tab_cmp = st.tabs([
    "📐 1. CSP Formulation",
    "✂️ 2. AC-3 & Preprocessing",
    "🔍 3. Execution Trace",
    "📋 4. Allocation Results",
    "📊 5. Algorithm Comparison",
])

# --- Tab 1: CSP Formulation ---
with tab_csp:
    if st.session_state.csp_problem is None:
        st.info("Run **AC-3 Preprocessing** or any solver to inspect the formal CSP variables, domains, and constraints.")
    else:
        csp = st.session_state.csp_problem
        prep = st.session_state.prep_result
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("CSP Variables (|X|)", len(csp.variables))
        m2.metric("Simultaneous Emergencies", len(csp.emergencies))
        m3.metric("Base Stations", len(csp.stations))
        m4.metric("Binary Constraint Arcs", sum(len(nb) for nb in csp.binary_neighbors.values()))

        st.markdown(
            "**Hard Constraints Enforced (C1–C6):** "
            "C1 Resource Compatibility · C2 Reachability (unblocked Dijkstra) · "
            "C3 Response Time ≤ Deadline · C4 Global Shared Station Capacity · "
            "C5 Cumulative Emergency Budget · C6 Complete Satisfaction. "
            "*(Nearest-source order is a value-ordering heuristic, not a hard constraint.)*"
        )

        rows = []
        for v in csp.variables:
            orig_d = prep.original_domains.get(v.var_id, []) if prep else [dv.station_id for dv in csp.domains[v.var_id]]
            final_d = prep.final_domains.get(v.var_id, []) if prep else orig_d
            rows.append({
                "Variable": v.var_id,
                "Emergency": f"{v.emergency_name} ({v.emergency_id})",
                "Resource": v.resource_type,
                "Deadline (min)": v.max_time_min,
                "Emg Budget": v.emergency_budget,
                "Initial Domain (Nearest-First)": ", ".join(orig_d) or "∅",
                "Post-AC-3 Domain": ", ".join(final_d) or "∅",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

# --- Tab 2: AC-3 & Preprocessing ---
with tab_ac3:
    if st.session_state.prep_result is None:
        st.info("Click **Run AC-3 Preprocessing** in the sidebar to see Unary Filtering, Binary AC-3, and Global Feasibility checks.")
    else:
        p = st.session_state.prep_result
        k1, k2, k3, k4, k5 = st.columns(5)
        k1.metric("Arcs Processed", p.arcs_processed)
        k2.metric("REVISE Calls", p.revise_calls)
        k3.metric("Values Removed", f"{p.values_removed} / {p.original_value_count}")
        k4.metric("Domain Reduction", f"{p.reduction_pct:.1f}%")
        k5.metric("Preprocessing Time", f"{p.elapsed_ms:.3f} ms")

        if p.infeasible:
            st.error(f"**Infeasibility Detected During Preprocessing:** {p.infeasible_reason}")
        else:
            st.success("All domains non-empty after Unary Filtering, Binary AC-3, and Global Lower-Bound checks.")

        for w in p.global_warnings:
            st.warning(w)

        st.subheader("Domain Comparison (Original → After Unary → After AC-3)")
        dom_rows = []
        for vid in p.original_domains:
            dom_rows.append({
                "Variable": vid,
                "Original Domain": ", ".join(p.original_domains[vid]) or "∅",
                "After Unary Filter": ", ".join(p.after_unary_domains[vid]) or "∅",
                "After AC-3": ", ".join(p.final_domains[vid]) or "∅",
            })
        st.dataframe(pd.DataFrame(dom_rows), use_container_width=True, hide_index=True)

        st.subheader("Removed Domain Values & Exact Reasons")
        if p.pruned_entries:
            prune_rows = [
                {
                    "Stage": pe.stage,
                    "Variable": pe.var_id,
                    "Removed Station": f"{pe.station_name} ({pe.station_id})",
                    "Reason": pe.reason,
                }
                for pe in p.pruned_entries
            ]
            st.dataframe(pd.DataFrame(prune_rows), use_container_width=True, hide_index=True)
        else:
            st.caption("No domain values needed to be pruned in this scenario.")

# --- Tab 3: Execution Trace ---
with tab_trace:
    if not st.session_state.solver_results:
        st.info("Run any CSP solver to inspect its real execution trace.")
    else:
        t_solver = st.selectbox("Select Solver Trace", list(st.session_state.solver_results.keys()), key="trace_sel")
        tres = st.session_state.solver_results[t_solver]
        st.caption(f"Showing {len(tres.trace)} recorded events for **{t_solver}** ({tres.status.value}).")
        if tres.trace:
            st.dataframe(pd.DataFrame(tres.trace), use_container_width=True, hide_index=True)
        else:
            st.caption("No trace events recorded (e.g., immediate empty domain).")

# --- Tab 4: Allocation Results ---
with tab_alloc:
    if not st.session_state.solver_results:
        st.info("Run a solver to view allocated stations, routes, travel times, dispatch costs, and validator status.")
    else:
        sol_keys = list(st.session_state.solver_results.keys())
        cur_idx = sol_keys.index(st.session_state.active_solver_view) if st.session_state.active_solver_view in sol_keys else 0
        chosen_sol = st.selectbox("Display Solver Solution on Map & Table", sol_keys, index=cur_idx)
        if chosen_sol != st.session_state.active_solver_view:
            st.session_state.active_solver_view = chosen_sol
            st.rerun()

        res = st.session_state.solver_results[chosen_sol]
        if res.status == SolverStatus.SOLVED and res.validation and res.validation.valid:
            st.success(f"✅ **{res.status.value}** — Independently Verified by Solution Validator ({res.elapsed_ms:.3f} ms)")
            v = res.validation
            a1, a2, a3, a4 = st.columns(4)
            a1.metric("Allocated Units", len(res.allocations))
            a2.metric("Total Dispatch Cost", f"{v.total_cost:,.0f}")
            a3.metric("Avg Response Time", f"{v.avg_response_time:.2f} min")
            a4.metric("Max Response Time", f"{v.max_response_time:.2f} min")

            alloc_df = pd.DataFrame([
                {
                    "Variable": r.var_id,
                    "Emergency": f"{r.emergency_name} ({r.emergency_id})",
                    "Resource": f"{config.RESOURCE_ICONS.get(r.resource_type, '')} {r.resource_type}",
                    "Assigned Station": f"{r.station_name} ({r.station_id})",
                    "Distance (km)": f"{r.distance_km:.2f}",
                    "Travel Time (min)": f"{r.travel_time_min:.2f}",
                    "Dispatch Cost": f"{r.dispatch_cost:,.0f}",
                    "Status": "✅ Valid",
                }
                for r in res.allocations
            ])
            st.dataframe(alloc_df, use_container_width=True, hide_index=True)

            st.subheader("Remaining Station Capacities")
            cap_rows = []
            for st_obj in st.session_state.stations:
                for rtype, tot in st_obj.capacities.items():
                    rem = v.remaining_capacities.get(st_obj.station_id, {}).get(rtype, tot)
                    cap_rows.append({
                        "Station": f"{st_obj.name} ({st_obj.station_id})",
                        "Resource": rtype,
                        "Allocated": tot - rem,
                        "Remaining": rem,
                        "Total Capacity": tot,
                    })
            st.dataframe(pd.DataFrame(cap_rows), use_container_width=True, hide_index=True)
        else:
            st.error(f"❌ **{res.status.value}** — {res.diagnostic}")
            if res.validation and res.validation.errors:
                for err in res.validation.errors:
                    st.warning(err)

# --- Tab 5: Algorithm Comparison ---
with tab_cmp:
    if not st.session_state.solver_results:
        st.info("Click **▶ Run All & Compare** in the sidebar to benchmark Backtracking, CBJ, and Min-Conflicts fairly on identical snapshots.")
    else:
        if st.session_state.prep_result:
            st.caption(
                f"Shared Preprocessing (Unary + AC-3): **{st.session_state.prep_result.elapsed_ms:.3f} ms** "
                f"(excluded from solver execution times below; each solver ran on an isolated deep copy)."
            )
        cmp_rows = []
        for name, r in st.session_state.solver_results.items():
            solved = r.status == SolverStatus.SOLVED and r.validation and r.validation.valid
            cmp_rows.append({
                "Algorithm": name,
                "Status": r.status.value,
                "Solver Time (ms)": f"{r.elapsed_ms:.3f}",
                "Constraint Checks": f"{r.constraint_checks:,}",
                "Search Nodes": f"{r.search_nodes:,}" if r.search_nodes is not None else "N/A",
                "Backtracks": f"{r.backtracks:,}" if r.backtracks is not None else "N/A",
                "Backjumps": f"{r.backjumps:,}" if r.backjumps is not None else "N/A",
                "LS Iterations": f"{r.iterations:,}" if r.iterations is not None else "N/A",
                "LS Restarts": f"{r.restarts:,}" if r.restarts is not None else "N/A",
                "Total Cost": f"{r.validation.total_cost:,.0f}" if solved else "N/A",
                "Avg Time (min)": f"{r.validation.avg_response_time:.2f}" if solved else "N/A",
                "Max Time (min)": f"{r.validation.max_response_time:.2f}" if solved else "N/A",
            })
        st.dataframe(pd.DataFrame(cmp_rows), use_container_width=True, hide_index=True)

        if len(st.session_state.solver_results) >= 2:
            fig_t, fig_c = viz.build_comparison_charts(st.session_state.solver_results)
            ch1, ch2 = st.columns(2)
            ch1.plotly_chart(fig_t, use_container_width=True)
            ch2.plotly_chart(fig_c, use_container_width=True)
