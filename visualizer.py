"""
visualizer.py — Folium interactive map and Plotly comparison charts.

Renders:
  1. Road network (major & minor roads in crisp slate tones)
  2. Visible Graph Nodes (fast HTML5 Canvas junction dots for all 11,500+ nodes)
  3. Blocked Roads (bold red dashed polylines)
  4. Color-coded CSP Emergency Routes (with overlap offset)
  5. All 20+ Emergency Base Stations with area names & live capacity badges
  6. Active Simultaneous Emergencies
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

from branca.element import MacroElement, Template
import folium
import plotly.graph_objects as go

import config
from graph_data import RoadGraph
from models import AllocationRow, Emergency, SolverResult, Station

_SCHEMA_VER = 4

MAJOR_HIGHWAYS = {
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link", "tertiary",
}


class CanvasGraphNodesLayer(MacroElement):
    """
    Ultra-fast Leaflet Canvas layer that renders thousands of road graph nodes
    clearly on the map without bloating Folium Python object serialization or
    blocking map cursor click events.
    """

    def __init__(self, major_pts: List[List[float]], minor_pts: List[List[float]]):
        super().__init__()
        self._name = "CanvasGraphNodesLayer"
        self.major_json = json.dumps(major_pts, separators=(",", ":"))
        self.minor_json = json.dumps(minor_pts, separators=(",", ":"))
        self._template = Template(
            """
            {% macro script(this, kwargs) %}
            (function() {
                var m = {{ this._parent.get_name() }};
                var ren = L.canvas({ padding: 0.3 });
                var minor = {{ this.minor_json }};
                for (var i = 0; i < minor.length; i++) {
                    L.circleMarker(minor[i], {
                        renderer: ren,
                        radius: 2.2,
                        color: '#334155',
                        weight: 0.7,
                        fillColor: '#38bdf8',
                        fillOpacity: 0.72,
                        interactive: false
                    }).addTo(m);
                }
                var major = {{ this.major_json }};
                for (var j = 0; j < major.length; j++) {
                    L.circleMarker(major[j], {
                        renderer: ren,
                        radius: 3.2,
                        color: '#0f172a',
                        weight: 1.0,
                        fillColor: '#2563eb',
                        fillOpacity: 0.88,
                        interactive: false
                    }).addTo(m);
                }
            })();
            {% endmacro %}
            """
        )


def _short_station_label(name: str) -> str:
    """Extract a crisp 1-2 word area/landmark label for map badges."""
    clean = name.split("(")[0].strip()
    for drop in ("Model Police Station", "Police Station", "Police Stn", "Fire Service Center",
                 "Fire Service HQ", "Fire Station", "Fire HQ", "General Hospital", "Hospital"):
        clean = clean.replace(drop, "").strip()
    return clean[:14] if clean else name[:12]


def _map_center(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
) -> Tuple[float, float]:
    pts = [graph.coord(e.node_id) for e in emergencies if e.node_id in graph.nodes]
    if not pts:
        pts = [graph.coord(s.node_id) for s in stations if s.node_id in graph.nodes]
    if not pts:
        ns = list(graph.nodes.values())
        if not ns:
            return (23.742, 90.398)
        return (sum(p[0] for p in ns) / len(ns), sum(p[1] for p in ns) / len(ns))
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def _offset_coords(
    coords: List[Tuple[float, float]],
    offset_idx: int,
    total_overlap: int,
) -> List[List[float]]:
    """Apply a tiny perpendicular lat/lon jitter when routes overlap so all stay visible."""
    if total_overlap <= 1 or offset_idx == 0:
        return [[round(la, 5), round(lo, 5)] for la, lo in coords]
    sign = 1 if offset_idx % 2 == 1 else -1
    mag = ((offset_idx + 1) // 2) * 0.000055 * sign
    return [[round(la + mag, 5), round(lo - mag, 5)] for la, lo in coords]


def build_interactive_map(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    allocations: Optional[List[AllocationRow]] = None,
    remaining_capacities: Optional[Dict[str, Dict[str, int]]] = None,
    selected_emergency_id: Optional[str] = None,
    selected_station_id: Optional[str] = None,
    active_bbox: Optional[Tuple[float, float, float, float]] = None,
    show_coverage_box: bool = True,
    offline: bool = False,
    show_road_network: bool = True,
    show_graph_nodes: bool = True,
    show_station_names: bool = True,
    zoom: int = 12,
) -> folium.Map:
    """Build the main interactive Folium map with visible graph nodes & stations."""
    center = _map_center(graph, stations, emergencies)
    if offline:
        m = folium.Map(
            location=center,
            zoom_start=zoom,
            tiles=None,
            control_scale=True,
            prefer_canvas=True,
        )
        folium.Rectangle(
            bounds=[[-90, -180], [90, 180]],
            color=None,
            interactive=False,
            fill=True,
            fill_color="#f2f2f2",
            fill_opacity=1.0,
        ).add_to(m)
    else:
        m = folium.Map(
            location=center,
            zoom_start=zoom,
            tiles="OpenStreetMap",
            control_scale=True,
            prefer_canvas=True,
        )

    # 0. Rectangular Dhaka Coverage Bounding Box + Outer Mask + N/S/W/E Labels
    if show_coverage_box and active_bbox is not None:
        min_lat, min_lon, max_lat, max_lon = active_bbox
        info = config.describe_bbox(active_bbox)

        # Subtle shaded mask outside the active box so the Dhaka boundary stands out
        outer_ring = [[22.5, 89.0], [22.5, 92.0], [25.0, 92.0], [25.0, 89.0]]
        inner_hole = [
            [min_lat, min_lon],
            [max_lat, min_lon],
            [max_lat, max_lon],
            [min_lat, max_lon],
        ]
        folium.Polygon(
            locations=[outer_ring, inner_hole],
            color=None,
            weight=0,
            fill=True,
            fill_color="#0f172a",
            fill_opacity=0.14,
            interactive=False,
        ).add_to(m)

        # Bold dashed rectangular border around the active Dhaka box
        folium.Rectangle(
            bounds=[[min_lat, min_lon], [max_lat, max_lon]],
            color="#1e40af",
            weight=3.2,
            dash_array="10 6",
            fill=False,
            interactive=False,
        ).add_to(m)

        mid_lat = 0.5 * (min_lat + max_lat)
        mid_lon = 0.5 * (min_lon + max_lon)
        edge_badges = [
            ((max_lat, mid_lon), f"⬆ NORTH: {info['north_area']} ({max_lat:.4f}°N)"),
            ((min_lat, mid_lon), f"⬇ SOUTH: {info['south_area']} ({min_lat:.4f}°N)"),
            ((mid_lat, min_lon), f"⬅ WEST: {info['west_area']} ({min_lon:.4f}°E)"),
            ((mid_lat, max_lon), f"➡ EAST: {info['east_area']} ({max_lon:.4f}°E)"),
        ]
        for (blat, blon), btxt in edge_badges:
            bhtml = f"""
            <div style="
                background:#1e3a8a; color:#ffffff; border:1.5px solid #93c5fd;
                border-radius:6px; padding:2px 7px; font-size:10.5px; font-weight:700;
                white-space:nowrap; transform:translate(-50%, -50%);
                box-shadow:0 2px 5px rgba(0,0,0,0.30); pointer-events:none;
            ">{btxt}</div>
            """
            folium.Marker(
                location=(blat, blon),
                icon=folium.DivIcon(html=bhtml, icon_size=(0, 0)),
            ).add_to(m)

    # 1. Context road network
    major_nodes: Set[int] = set()
    for e in graph.edges.values():
        if e.highway in MAJOR_HIGHWAYS:
            major_nodes.add(e.u)
            major_nodes.add(e.v)

    if show_road_network:
        major_lines = []
        minor_lines = []
        seen_pairs = set()
        max_minor = 18000
        for e in graph.edges.values():
            if e.eid in blocked_edges:
                continue
            pair = (min(e.u, e.v), max(e.u, e.v), e.way_id)
            if pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            line = [[round(la, 5), round(lo, 5)] for la, lo in e.geometry]
            if e.highway in MAJOR_HIGHWAYS:
                major_lines.append(line)
            elif len(minor_lines) < max_minor:
                minor_lines.append(line)
        if minor_lines:
            folium.PolyLine(
                minor_lines,
                color="#94a3b8",
                weight=1.3,
                opacity=0.45,
                interactive=False,
            ).add_to(m)
        if major_lines:
            folium.PolyLine(
                major_lines,
                color="#475569",
                weight=2.2,
                opacity=0.62,
                interactive=False,
            ).add_to(m)

    # 2. Visible Graph Nodes (Canvas junction dots)
    if show_graph_nodes:
        major_pts: List[List[float]] = []
        minor_pts: List[List[float]] = []
        all_nids = list(graph.nodes.keys())
        # Cap minor nodes smoothly only if user switches to 30k full graph
        minor_stride = max(1, len(all_nids) // 14000)
        for idx_n, nid in enumerate(all_nids):
            la, lo = graph.nodes[nid]
            pt = [round(la, 5), round(lo, 5)]
            if nid in major_nodes or len(graph.adj.get(nid, ())) >= 3:
                major_pts.append(pt)
            elif idx_n % minor_stride == 0:
                minor_pts.append(pt)
        CanvasGraphNodesLayer(major_pts=major_pts, minor_pts=minor_pts).add_to(m)

    # 3. Blocked roads (red dashed)
    drawn_blocked = set()
    for eid in sorted(blocked_edges):
        e = graph.edges.get(eid)
        if e is None:
            continue
        pair = (min(e.u, e.v), max(e.u, e.v), e.way_id)
        if pair in drawn_blocked:
            continue
        drawn_blocked.add(pair)
        line = [[round(la, 5), round(lo, 5)] for la, lo in e.geometry]
        folium.PolyLine(
            line,
            color="#dc2626",
            weight=5.5,
            opacity=0.95,
            dash_array="8 6",
            tooltip=f"🚫 Blocked Road: {e.name} (eid {e.eid})",
        ).add_to(m)

    # 4. Allocated emergency response routes (color-coded per resource type)
    if allocations:
        pair_counts: Dict[Tuple[str, str], int] = defaultdict(int)
        pair_seen: Dict[Tuple[str, str], int] = defaultdict(int)
        for row in allocations:
            pair_counts[(row.station_id, row.emergency_id)] += 1

        for row in allocations:
            coords: List[Tuple[float, float]] = []
            for eid in row.edge_ids:
                e = graph.edges.get(eid)
                if e is not None:
                    if not coords:
                        coords.extend(e.geometry)
                    else:
                        coords.extend(e.geometry[1:])
            if len(coords) < 2:
                continue
            key = (row.station_id, row.emergency_id)
            idx = pair_seen[key]
            pair_seen[key] += 1
            pts = _offset_coords(coords, idx, pair_counts[key])
            color = config.RESOURCE_COLORS.get(row.resource_type, "#333333")
            icon = config.RESOURCE_ICONS.get(row.resource_type, "🚗")
            tooltip = (
                f"{icon} <b>{row.resource_type}</b> ({row.var_id})<br>"
                f"From: {row.station_name} ({row.station_id})<br>"
                f"To: {row.emergency_name} ({row.emergency_id})<br>"
                f"Distance: {row.distance_km:.2f} km · Time: {row.travel_time_min:.1f} min · Cost: {row.dispatch_cost:.0f}"
            )
            folium.PolyLine(
                pts,
                color=color,
                weight=4.8,
                opacity=0.90,
                tooltip=tooltip,
            ).add_to(m)

    # 5. Resource Base Stations with Area Name & Live Capacity Badges
    for st in stations:
        if st.node_id not in graph.nodes:
            continue
        lat, lon = graph.coord(st.node_id)
        scfg = config.STATION_TYPE_CONFIG.get(st.station_type, {})
        icon = scfg.get("icon", "🏢")
        color = scfg.get("color", "#334155")
        border = "3px solid #111827" if st.station_id == selected_station_id else f"2px solid {color}"
        road_lbl = graph.node_label(st.node_id).rsplit(" [", 1)[0]

        cap_parts = []
        tooltip_lines = [
            f"<b>{icon} {st.name} ({st.station_id})</b>",
            f"Type: {st.station_type} · Node: {st.node_id} ({road_lbl})",
        ]
        for rtype, total in st.capacities.items():
            rem = (
                remaining_capacities[st.station_id].get(rtype, total)
                if remaining_capacities and st.station_id in remaining_capacities
                else total
            )
            short_r = rtype.split()[0][:3]
            cap_parts.append(f"{short_r}:{rem}/{total}")
            tooltip_lines.append(
                f"• {rtype}: <b>{rem}/{total}</b> avail | Base {st.base_cost.get(rtype, 0):.0f} + {st.cost_per_km.get(rtype, 0):.0f}/km"
            )
        cap_badge = " ".join(cap_parts)
        title_txt = f"{st.station_id}·{_short_station_label(st.name)}" if show_station_names else st.station_id

        html = f"""
        <div style="
            display:inline-flex; align-items:center; gap:4px;
            background:#ffffff; color:#0f172a; border:{border};
            border-radius:14px; padding:2px 7px; font-size:11px; font-weight:700;
            box-shadow:0 2px 6px rgba(0,0,0,0.28); white-space:nowrap;
            transform:translate(-50%, -50%);
        ">
            <span>{icon}</span>
            <span>{title_txt}</span>
            <span style="background:{color}; color:#fff; border-radius:8px; padding:0 5px; font-size:10px;">
                {cap_badge}
            </span>
        </div>
        """
        folium.Marker(
            location=(lat, lon),
            icon=folium.DivIcon(html=html, icon_size=(0, 0)),
            tooltip="<br>".join(tooltip_lines),
        ).add_to(m)

    # 6. Active Simultaneous Emergencies
    for em in emergencies:
        if em.node_id not in graph.nodes:
            continue
        lat, lon = graph.coord(em.node_id)
        ecfg = config.EMERGENCY_TYPE_CONFIG.get(em.emergency_type, {})
        icon = ecfg.get("icon", "⚠️")
        color = ecfg.get("color", "#dc2626")
        ring = "0 0 0 4px rgba(250,204,21,0.95)" if em.emergency_id == selected_emergency_id else "0 0 0 3px rgba(220,38,38,0.32)"

        req_str = ", ".join(f"{qty}× {r}" for r, qty in em.requirements.items() if qty > 0) or "None"
        tooltip = (
            f"<b>{icon} {em.name} ({em.emergency_id})</b><br>"
            f"Type: {em.emergency_type} · Node: {em.node_id}<br>"
            f"Needs: {req_str}<br>"
            f"Max Time: {em.max_time_min:.1f} min · Budget: {em.max_budget:.0f}"
        )
        html = f"""
        <div style="
            display:inline-flex; align-items:center; gap:4px;
            background:{color}; color:#ffffff; border:2px solid #ffffff;
            border-radius:14px; padding:3px 9px; font-size:11.5px; font-weight:800;
            box-shadow:{ring}, 0 3px 9px rgba(0,0,0,0.40); white-space:nowrap;
            transform:translate(-50%, -50%);
        ">
            <span>{icon}</span>
            <span>{em.emergency_id}: {em.emergency_type}</span>
        </div>
        """
        folium.Marker(
            location=(lat, lon),
            icon=folium.DivIcon(html=html, icon_size=(0, 0)),
            tooltip=tooltip,
        ).add_to(m)

    return m


def build_comparison_charts(results: Dict[str, SolverResult]) -> Tuple[go.Figure, go.Figure]:
    """Build two clean Plotly bar charts comparing solver performance."""
    names = list(results.keys())
    colors = ["#2563eb", "#7c3aed", "#059669"][: len(names)]

    times = [results[n].elapsed_ms for n in names]
    checks = [results[n].constraint_checks for n in names]

    fig_time = go.Figure(
        data=[
            go.Bar(
                x=names,
                y=times,
                marker_color=colors,
                text=[f"{t:.3f} ms" for t in times],
                textposition="auto",
            )
        ]
    )
    fig_time.update_layout(
        title="Solver Execution Time (ms) — lower is faster",
        yaxis_title="Time (ms)",
        height=300,
        margin=dict(l=20, r=20, t=45, b=25),
        template="plotly_white",
    )

    fig_checks = go.Figure(
        data=[
            go.Bar(
                x=names,
                y=checks,
                marker_color=colors,
                text=[f"{c:,}" for c in checks],
                textposition="auto",
            )
        ]
    )
    fig_checks.update_layout(
        title="Constraint Checks — lower is fewer evaluations",
        yaxis_title="Checks",
        height=300,
        margin=dict(l=20, r=20, t=45, b=25),
        template="plotly_white",
    )

    return fig_time, fig_checks
