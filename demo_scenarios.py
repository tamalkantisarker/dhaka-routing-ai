"""
demo_scenarios.py — 20 real fixed emergency base stations distributed across
Dhaka (Hospitals, Fire Service Centers, Police Stations) plus reproducible
demonstration scenarios and seeded random scenario generation.
"""

from __future__ import annotations

import random
from typing import List, Set, Tuple

import config
from graph_data import NodeIndex, RoadGraph
from models import Emergency, Station
from routing import find_nearest_edge, paired_edge_ids


# 20 Real Well-Known Emergency Base Stations across Dhaka:
#   - 8 Hospitals (H1..H8)
#   - 6 Fire Service Centers (FS1..FS6)
#   - 6 Police Stations (P1..P6)
_DEFAULT_STATION_ANCHORS = [
    # --- Hospitals (Ambulances) ---
    ("H1", "DMCH (Bakshibazar)", "Hospital", (23.7260, 90.3976), {"Ambulance": 3}),
    ("H2", "BIRDEM Hospital (Shahbagh)", "Hospital", (23.7392, 90.3965), {"Ambulance": 2}),
    ("H3", "Square Hospital (Panthapath)", "Hospital", (23.7529, 90.3816), {"Ambulance": 2}),
    ("H4", "LabAid Hospital (Dhanmondi)", "Hospital", (23.7418, 90.3828), {"Ambulance": 2}),
    ("H5", "Mitford Hospital (Old Dhaka)", "Hospital", (23.7128, 90.4012), {"Ambulance": 2}),
    ("H6", "Holy Family Hospital (Moghbazar)", "Hospital", (23.7465, 90.4045), {"Ambulance": 2}),
    ("H7", "Khilgaon General Hospital", "Hospital", (23.7485, 90.4275), {"Ambulance": 2}),
    ("H8", "Suhrawardy Hospital (Agargaon)", "Hospital", (23.7688, 90.3715), {"Ambulance": 2}),

    # --- Fire Service Centers (Fire Brigade + Rescue Team) ---
    ("FS1", "Siddikbazar Fire HQ (Gulistan)", "Fire Service Center", (23.7245, 90.4085), {"Fire Brigade": 3, "Rescue Team": 2}),
    ("FS2", "Palashi Fire Station (BUET)", "Fire Service Center", (23.7272, 90.3905), {"Fire Brigade": 2, "Rescue Team": 2}),
    ("FS3", "Tejgaon Fire Station", "Fire Service Center", (23.7615, 90.3985), {"Fire Brigade": 2, "Rescue Team": 2}),
    ("FS4", "Mohammadpur Fire Station", "Fire Service Center", (23.7595, 90.3680), {"Fire Brigade": 2, "Rescue Team": 2}),
    ("FS5", "Khilgaon Fire Service Center", "Fire Service Center", (23.7515, 90.4215), {"Fire Brigade": 2, "Rescue Team": 2}),
    ("FS6", "Sadarghat Fire Station", "Fire Service Center", (23.7135, 90.4155), {"Fire Brigade": 2, "Rescue Team": 1}),

    # --- Police Stations (Police Cars) ---
    ("P1", "Ramna Model Police Station", "Police Station", (23.7435, 90.4075), {"Police Car": 2}),
    ("P2", "Motijheel Police Station", "Police Station", (23.7315, 90.4185), {"Police Car": 2}),
    ("P3", "Dhanmondi Police Station", "Police Station", (23.7445, 90.3775), {"Police Car": 2}),
    ("P4", "Tejgaon Police Stn (Farmgate)", "Police Station", (23.7575, 90.3885), {"Police Car": 2}),
    ("P5", "Lalbagh Police Station", "Police Station", (23.7205, 90.3855), {"Police Car": 2}),
    ("P6", "Rampura Police Station", "Police Station", (23.7625, 90.4220), {"Police Car": 2}),
]


def create_default_stations(graph: RoadGraph, node_index: NodeIndex) -> List[Station]:
    """
    Place fixed emergency base stations at real road nodes within the active map.
    Only stations within 400m of an active graph node are included so switching
    between Compact/Expanded/Full scopes stays accurate.
    """
    stations: List[Station] = []
    used_nodes: Set[int] = set()
    for sid, name, stype, (lat, lon), caps in _DEFAULT_STATION_ANCHORS:
        nid, dist_km = node_index.nearest(lat, lon)
        if nid is None or dist_km > 0.40 or nid in used_nodes:
            continue
        used_nodes.add(nid)
        cfg = config.STATION_TYPE_CONFIG[stype]
        stations.append(
            Station(
                station_id=sid,
                name=name,
                node_id=nid,
                station_type=stype,
                capacities=dict(caps),
                base_cost=dict(cfg["default_base_cost"]),
                cost_per_km=dict(cfg["default_cost_per_km"]),
            )
        )
    return stations


DEMO_SCENARIO_NAMES: List[str] = [
    "Easy — Multi-Area Simultaneous Response",
    "Challenging — 5 Simultaneous Emergencies + Blocked Roads + Shared Capacity",
    "CBJ Showcase — Non-Chronological Backjump",
    "Infeasible — Demand Exceeds Total Fleet Capacity",
]


def load_demo_scenario(
    scenario_name: str,
    graph: RoadGraph,
    node_index: NodeIndex,
) -> Tuple[List[Station], List[Emergency], Set[int], str]:
    """
    Build a reproducible demonstration scenario on the active Dhaka road graph.
    """
    stations = create_default_stations(graph, node_index)
    blocked: Set[int] = set()

    def snap(lat: float, lon: float) -> int:
        nid, _ = node_index.nearest(lat, lon)
        return nid if nid is not None else next(iter(graph.nodes))

    if scenario_name == DEMO_SCENARIO_NAMES[0]:
        emergencies = [
            Emergency(
                emergency_id="E1",
                name="Fire @ Kakrail",
                node_id=snap(23.7410, 90.4085),
                emergency_type="Fire",
                requirements={"Fire Brigade": 2, "Ambulance": 1},
                max_time_min=15.0,
                max_budget=4500.0,
            ),
            Emergency(
                emergency_id="E2",
                name="Crime @ Motijheel",
                node_id=snap(23.7320, 90.4170),
                emergency_type="Crime",
                requirements={"Police Car": 2},
                max_time_min=12.0,
                max_budget=2500.0,
            ),
            Emergency(
                emergency_id="E3",
                name="Medical @ Dhanmondi",
                node_id=snap(23.7450, 90.3820),
                emergency_type="Medical Emergency",
                requirements={"Ambulance": 1},
                max_time_min=12.0,
                max_budget=2000.0,
            ),
        ]
        desc = "3 simultaneous emergencies across Kakrail, Motijheel, and Dhanmondi with ample capacities."
        return stations, emergencies, blocked, desc

    if scenario_name == DEMO_SCENARIO_NAMES[1]:
        # Tighten nearby capacities so simultaneous emergencies genuinely compete
        for s in stations:
            if s.station_id in ("H1", "H2", "H4"):
                s.capacities["Ambulance"] = 1
            if s.station_id in ("FS1", "FS2"):
                s.capacities["Fire Brigade"] = 1
                s.capacities["Rescue Team"] = 1

        # Block two strategic road segments (Shahbagh & Paltan)
        for blat, blon in ((23.7365, 90.3970), (23.7345, 90.4105)):
            edge, _ = find_nearest_edge(graph, blat, blon, max_dist_km=0.3)
            if edge is not None:
                blocked.update(paired_edge_ids(graph, edge.eid))

        emergencies = [
            Emergency(
                emergency_id="E1",
                name="Fire @ Paltan",
                node_id=snap(23.7355, 90.4120),
                emergency_type="Fire",
                requirements={"Fire Brigade": 2, "Ambulance": 1},
                max_time_min=16.0,
                max_budget=4800.0,
            ),
            Emergency(
                emergency_id="E2",
                name="Accident @ Shahbagh",
                node_id=snap(23.7380, 90.3955),
                emergency_type="Road Accident",
                requirements={"Ambulance": 2, "Police Car": 1},
                max_time_min=15.0,
                max_budget=4000.0,
            ),
            Emergency(
                emergency_id="E3",
                name="Flood @ Segunbagicha",
                node_id=snap(23.7340, 90.4055),
                emergency_type="Flood",
                requirements={"Rescue Team": 2},
                max_time_min=18.0,
                max_budget=3800.0,
            ),
            Emergency(
                emergency_id="E4",
                name="Fire @ Science Lab",
                node_id=snap(23.7395, 90.3840),
                emergency_type="Fire",
                requirements={"Fire Brigade": 1, "Ambulance": 1},
                max_time_min=15.0,
                max_budget=3500.0,
            ),
            Emergency(
                emergency_id="E5",
                name="Crime @ Farmgate",
                node_id=snap(23.7565, 90.3895),
                emergency_type="Crime",
                requirements={"Police Car": 2},
                max_time_min=14.0,
                max_budget=2600.0,
            ),
        ]
        desc = (
            "5 simultaneous emergencies across Dhaka competing for tightened Hospital & Fire capacities, "
            "with 2 blocked road segments forcing alternative routing and multi-station dispatch."
        )
        return stations, emergencies, blocked, desc

    if scenario_name == DEMO_SCENARIO_NAMES[2]:
        # CBJ Showcase:
        # H2 (BIRDEM Shahbagh) has capacity = 2.
        # E1 & E2 are near Shahbagh so both try H2 first (filling H2 to 2/2).
        # E3 is an unrelated Fire + Police emergency in Motijheel (2 variables in between).
        # E4 is right at Shahbagh Gate with a 1.8 min deadline so ONLY H2 can reach E4!
        # When E4 fails on H2, CBJ skips BOTH E3 variables and jumps straight back to E2!
        for s in stations:
            if s.station_type == "Hospital":
                s.capacities["Ambulance"] = 2

        emergencies = [
            Emergency(
                emergency_id="E1",
                name="Medical @ Bangla Motor",
                node_id=snap(23.7422, 90.3958),
                emergency_type="Medical Emergency",
                requirements={"Ambulance": 1},
                max_time_min=14.0,
                max_budget=2500.0,
            ),
            Emergency(
                emergency_id="E2",
                name="Medical @ Katabon",
                node_id=snap(23.7372, 90.3942),
                emergency_type="Medical Emergency",
                requirements={"Ambulance": 1},
                max_time_min=14.0,
                max_budget=2500.0,
            ),
            Emergency(
                emergency_id="E3",
                name="Fire @ Motijheel (Unrelated)",
                node_id=snap(23.7325, 90.4180),
                emergency_type="Fire",
                requirements={"Fire Brigade": 1, "Police Car": 1},
                max_time_min=15.0,
                max_budget=3500.0,
            ),
            Emergency(
                emergency_id="E4",
                name="Critical @ BIRDEM Gate",
                node_id=snap(23.7392, 90.3965),
                emergency_type="Medical Emergency",
                requirements={"Ambulance": 1},
                max_time_min=1.8,   # Only H2 at Shahbagh can arrive within 1.8 min!
                max_budget=2000.0,
            ),
        ]
        desc = (
            "Demonstrates genuine Conflict-Directed Backjumping: E1 & E2 fill H2 (cap=2), "
            "E3 (Fire + Police) sits in between, and E4's 1.8 min deadline forces H2. "
            "CBJ skips E3's irrelevant variables and jumps directly back to E2!"
        )
        return stations, emergencies, blocked, desc

    # Infeasible scenario: set total ambulance supply across whole map = 3, demand = 5
    hosp_seen = 0
    for s in stations:
        if s.station_type == "Hospital":
            hosp_seen += 1
            s.capacities["Ambulance"] = 1 if hosp_seen <= 3 else 0

    emergencies = [
        Emergency(
            emergency_id="E1",
            name="Major Pileup @ TSC",
            node_id=snap(23.7328, 90.3955),
            emergency_type="Road Accident",
            requirements={"Ambulance": 3, "Police Car": 1},
            max_time_min=14.0,
            max_budget=4500.0,
        ),
        Emergency(
            emergency_id="E2",
            name="Factory Fire @ Motijheel",
            node_id=snap(23.7310, 90.4175),
            emergency_type="Fire",
            requirements={"Ambulance": 2, "Fire Brigade": 2},
            max_time_min=14.0,
            max_budget=5000.0,
        ),
    ]
    desc = (
        "Infeasible scenario: 5 Ambulances required simultaneously, but only 3 active Ambulances "
        "exist across all Hospitals. Preprocessing & Backtracking/CBJ prove infeasibility."
    )
    return stations, emergencies, blocked, desc


def generate_random_scenario(
    graph: RoadGraph,
    node_index: NodeIndex,
    stations: List[Station],
    num_emergencies: int = 4,
    seed: int = 42,
) -> List[Emergency]:
    """Generate `num_emergencies` reproducible random emergencies on graph nodes."""
    rng = random.Random(seed)
    all_nodes = sorted(graph.nodes.keys())
    station_nodes = {s.node_id for s in stations}
    candidates = [n for n in all_nodes if n not in station_nodes]
    if not candidates:
        candidates = all_nodes

    chosen_nodes = rng.sample(candidates, min(num_emergencies, len(candidates)))
    etypes = list(config.EMERGENCY_TYPE_CONFIG.keys())
    emergencies: List[Emergency] = []

    for i, nid in enumerate(chosen_nodes, start=1):
        etype = rng.choice(etypes)
        cfg = config.EMERGENCY_TYPE_CONFIG[etype]
        road_name = graph.node_label(nid).rsplit(" [", 1)[0]
        emergencies.append(
            Emergency(
                emergency_id=f"E{i}",
                name=f"{etype} @ {road_name[:22]}",
                node_id=nid,
                emergency_type=etype,
                requirements=dict(cfg["default_requirements"]),
                max_time_min=float(cfg["default_max_time_min"]),
                max_budget=float(cfg["default_max_budget"]),
            )
        )
    return emergencies
