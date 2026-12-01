"""
config.py — central configuration for the Dhaka Emergency CSP Routing project.

Preserves all graph-loading constants required by graph_data.py while adding
configuration for emergency resource stations, emergency profiles, travel speed
assumptions, dispatch cost models, and route visualization colors.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List

# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
_HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLED_OSM_FILE = os.path.join(_HERE, "data", "dhaka_central_roads.osm")
_DOWNLOADS_OSM = os.path.expanduser("~/Downloads/dhaka_central_roads.osm")
DEFAULT_OSM_FILE = BUNDLED_OSM_FILE if os.path.exists(BUNDLED_OSM_FILE) else _DOWNLOADS_OSM

CACHE_DIR = os.path.join(_HERE, ".cache")

# --------------------------------------------------------------------------- #
# Road classification (required by graph_data.py)
# --------------------------------------------------------------------------- #
DRIVABLE_HIGHWAYS = {
    "motorway", "motorway_link",
    "trunk", "trunk_link",
    "primary", "primary_link",
    "secondary", "secondary_link",
    "tertiary", "tertiary_link",
    "unclassified",
    "residential",
    "living_street",
    "service",
    "road",
}

DEFAULT_ONEWAY_HIGHWAYS = {"motorway", "motorway_link", "trunk_link"}
CLOSED_HIGHWAYS = {"construction", "proposed"}

# Expanded Central Dhaka bounding box (~11,547 nodes, ~26,752 directed edges):
# Covers Old Dhaka, Sadarghat, Lalbagh, Dhanmondi, Mohammadpur, Agargaon,
# Farmgate, Tejgaon, Shahbagh, Ramna, Moghbazar, Motijheel, Khilgaon & Rampura.
DEMO_REGION_BBOX = (23.710, 90.365, 23.780, 90.435)
COMPACT_CORE_BBOX = (23.725, 90.390, 23.760, 90.425)
FULL_DHAKA_BBOX = (23.670, 90.290, 23.855, 90.495)

# Real Dhaka neighborhoods for human-readable N/S/E/W boundary descriptions
DHAKA_AREAS = [
    ("Old Dhaka / Sadarghat", 23.7085, 90.4080),
    ("Mitford / Keraniganj Edge", 23.7115, 90.3980),
    ("Kamrangirchar / Lalbagh South", 23.7140, 90.3760),
    ("Postogola / Jurain", 23.6960, 90.4280),
    ("Jatrabari / Sayedabad", 23.7105, 90.4330),
    ("Lalbagh / Azimpur", 23.7225, 90.3865),
    ("Shahbagh / Dhaka University", 23.7350, 90.3955),
    ("Motijheel / Paltan", 23.7330, 90.4165),
    ("Hazaribagh / Rayerbazar", 23.7360, 90.3655),
    ("Dhanmondi", 23.7460, 90.3770),
    ("Ramna / Moghbazar", 23.7465, 90.4055),
    ("Khilgaon / Basabo", 23.7460, 90.4295),
    ("Mugda / Maniknagar", 23.7320, 90.4335),
    ("Mohammadpur", 23.7595, 90.3655),
    ("Farmgate / Karwan Bazar", 23.7545, 90.3915),
    ("Tejgaon", 23.7625, 90.3995),
    ("Rampura / Banasree", 23.7635, 90.4275),
    ("Agargaon / Sher-e-Bangla Nagar", 23.7755, 90.3755),
    ("Mohakhali / Gulshan-1 South", 23.7790, 90.4055),
    ("Middle Badda / Hatirjheel North", 23.7795, 90.4255),
    ("Mirpur-1 / Gabtoli", 23.7850, 90.3500),
    ("Mirpur-10 / Kazipara", 23.8065, 90.3685),
    ("Banani / Gulshan-2", 23.7945, 90.4125),
    ("Baridhara / Bashundhara", 23.8150, 90.4280),
    ("Uttara / Airport", 23.8500, 90.4050),
    ("Demra / Matuail", 23.7150, 90.4750),
    ("Savar / Aminbazar Edge", 23.7850, 90.3100),
]


def nearest_dhaka_area(lat: float, lon: float) -> str:
    """Return the closest named Dhaka neighborhood to (lat, lon)."""
    best_name = "Dhaka"
    best_d2 = 1e9
    for name, ala, alo in DHAKA_AREAS:
        d2 = (lat - ala) ** 2 + (lon - alo) ** 2
        if d2 < best_d2:
            best_d2 = d2
            best_name = name
    return best_name


def describe_bbox(bbox: tuple[float, float, float, float]) -> dict:
    """
    Compute human-readable N/S/W/E Dhaka landmark names, coordinate bounds,
    and width/height/area in km for a (min_lat, min_lon, max_lat, max_lon) box.
    """
    import math
    min_lat, min_lon, max_lat, max_lon = bbox
    mid_lat = 0.5 * (min_lat + max_lat)
    mid_lon = 0.5 * (min_lon + max_lon)

    height_km = (max_lat - min_lat) * 111.32
    width_km = (max_lon - min_lon) * 111.32 * math.cos(math.radians(mid_lat))
    area_km2 = width_km * height_km

    return {
        "min_lat": min_lat,
        "min_lon": min_lon,
        "max_lat": max_lat,
        "max_lon": max_lon,
        "north_area": nearest_dhaka_area(max_lat, mid_lon),
        "south_area": nearest_dhaka_area(min_lat, mid_lon),
        "west_area": nearest_dhaka_area(mid_lat, min_lon),
        "east_area": nearest_dhaka_area(mid_lat, max_lon),
        "sw_area": nearest_dhaka_area(min_lat, min_lon),
        "ne_area": nearest_dhaka_area(max_lat, max_lon),
        "width_km": round(width_km, 2),
        "height_km": round(height_km, 2),
        "area_km2": round(area_km2, 1),
    }

LANDMARK_ALIASES = [
    ("Dhaka University / ঢাকা বিশ্ববিদ্যালয় — at TSC Mor", ["TSC Mor"]),
    ("Dhaka University / ঢাকা বিশ্ববিদ্যালয় — at Curzon Hall Road", ["Curzon Hall Road"]),
    ("Dhaka University / ঢাকা বিশ্ববিদ্যালয় — at Teachers Club Gate",
     ["Teachers Club Gate (place)"]),
    ("Jatiya Sangsad / Parliament — Sangsad Bhaban Road", ["Sangsad Bhaban Road"]),
    ("Airport area — Airport Road", ["Airport Road"]),
]

GLOBAL_SEED = 1234


@dataclass
class AppConfig:
    """Configuration bundle used by graph_data.load_graph."""
    osm_file: str = DEFAULT_OSM_FILE
    simplify: bool = True
    use_largest_component: bool = True
    seed: int = GLOBAL_SEED


# --------------------------------------------------------------------------- #
# Emergency Resource Allocation & CSP Configuration
# --------------------------------------------------------------------------- #

# Travel speed assumption: OSM road graph stores edge lengths in km.
# Emergency vehicles travel at an average urban emergency speed of 30 km/h
# (i.e., 2.0 minutes per km). Configurable in the UI.
DEFAULT_SPEED_KMH: float = 30.0

RESOURCE_TYPES: List[str] = [
    "Ambulance",
    "Fire Brigade",
    "Rescue Team",
    "Police Car",
]

# Visually distinct route colors (consistent with existing map palette)
RESOURCE_COLORS: Dict[str, str] = {
    "Ambulance": "#2ca02c",     # Green
    "Police Car": "#1f77b4",    # Blue
    "Fire Brigade": "#d62728",  # Red
    "Rescue Team": "#ff7f0e",   # Orange
}

RESOURCE_ICONS: Dict[str, str] = {
    "Ambulance": "🚑",
    "Fire Brigade": "🚒",
    "Rescue Team": "🛟",
    "Police Car": "🚓",
}

STATION_TYPE_CONFIG: Dict[str, dict] = {
    "Hospital": {
        "icon": "🏥",
        "color": "#2ca02c",
        "resources": ["Ambulance"],
        "default_capacities": {"Ambulance": 2},
        "default_base_cost": {"Ambulance": 400.0},
        "default_cost_per_km": {"Ambulance": 150.0},
    },
    "Police Station": {
        "icon": "🚔",
        "color": "#1f77b4",
        "resources": ["Police Car"],
        "default_capacities": {"Police Car": 2},
        "default_base_cost": {"Police Car": 300.0},
        "default_cost_per_km": {"Police Car": 120.0},
    },
    "Fire Service Center": {
        "icon": "🚒",
        "color": "#d62728",
        "resources": ["Fire Brigade", "Rescue Team"],
        "default_capacities": {"Fire Brigade": 2, "Rescue Team": 2},
        "default_base_cost": {"Fire Brigade": 600.0, "Rescue Team": 500.0},
        "default_cost_per_km": {"Fire Brigade": 200.0, "Rescue Team": 180.0},
    },
}

EMERGENCY_TYPE_CONFIG: Dict[str, dict] = {
    "Fire": {
        "icon": "🔥",
        "color": "#d62728",
        "default_requirements": {"Fire Brigade": 2, "Ambulance": 1, "Rescue Team": 1},
        "default_max_time_min": 12.0,
        "default_max_budget": 5000.0,
    },
    "Flood": {
        "icon": "🌊",
        "color": "#0284c7",
        "default_requirements": {"Rescue Team": 2, "Ambulance": 1},
        "default_max_time_min": 15.0,
        "default_max_budget": 4000.0,
    },
    "Crime": {
        "icon": "🚨",
        "color": "#1d4ed8",
        "default_requirements": {"Police Car": 2},
        "default_max_time_min": 10.0,
        "default_max_budget": 2500.0,
    },
    "Medical Emergency": {
        "icon": "🩺",
        "color": "#15803d",
        "default_requirements": {"Ambulance": 1},
        "default_max_time_min": 10.0,
        "default_max_budget": 2000.0,
    },
    "Road Accident": {
        "icon": "💥",
        "color": "#ea580c",
        "default_requirements": {"Ambulance": 2, "Police Car": 1},
        "default_max_time_min": 12.0,
        "default_max_budget": 3500.0,
    },
}

# Solver defaults
DEFAULT_MAX_LS_ITERATIONS: int = 1000
DEFAULT_MAX_LS_RESTARTS: int = 10
DEFAULT_SEARCH_NODE_LIMIT: int = 200_000
