"""
visualizer.py — Folium interactive map (base map + dynamic FeatureGroup overlay)
and Plotly comparison charts.

Key architecture for rock-solid interactive clicking in streamlit-folium:
  1. `build_base_map(...)` builds ONLY static layers (coverage box, roads,
     graph node dots using the map's native preferCanvas renderer with
     `interactive: false` so clicks are NEVER blocked, and constant JS hash so
     `st_folium` never reloads/resets the iframe when adding markers!).
  2. `build_dynamic_overlay(...)` builds a `folium.FeatureGroup` using pure
     Leaflet JS (`MacroElement`) so all custom HTML `L.divIcon` station/emergency
     badges render properly in Folium >= 0.20 + streamlit-folium AND forward
     marker/polyline clicks straight to `map_div` so clicking anywhere works!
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

_SCHEMA_VER = 5

MAJOR_HIGHWAYS = {
    "motorway", "motorway_link", "trunk", "trunk_link",
    "primary", "primary_link", "secondary", "secondary_link", "tertiary",
}


class CanvasGraphNodesLayer(MacroElement):
    """
    Renders thousands of road graph nodes onto the map's built-in Canvas
    renderer (`preferCanvas: true`) with `interactive: false` so mouse clicks
    pass straight through to `map.on('click')` without creating a blocking
    overlay canvas.
    """

    def __init__(
        self,
        major_pts: List[List[float]],
        minor_pts: List[List[float]],
        edge_badges: List[Tuple[Tuple[float, float], str]],
    ):
        super().__init__()
        self._name = "CanvasGraphNodesLayer"
        self.major_json = json.dumps(major_pts, separators=(",", ":"))
        self.minor_json = json.dumps(minor_pts, separators=(",", ":"))
        self.badges_json = json.dumps(
            [{"lat": b[0][0], "lon": b[0][1], "text": b[1]} for b in edge_badges],
            separators=(",", ":"),
        )
        self._template = Template(
            """
            {% macro script(this, kwargs) %}
            (function() {
                var m = {{ this._parent.get_name() }};
                var minor = {{ this.minor_json }};
                for (var i = 0; i < minor.length; i++) {
                    L.circleMarker(minor[i], {
                        radius: 2.2,
                        color: '#334155',
                        weight: 0.7,
                        fillColor: '#38bdf8',
                        fillOpacity: 0.72,
                        interactive: false,
                        bubblingMouseEvents: true
                    }).addTo(m);
                }
                var major = {{ this.major_json }};
                for (var j = 0; j < major.length; j++) {
                    L.circleMarker(major[j], {
                        radius: 3.2,
                        color: '#0f172a',
                        weight: 1.0,
                        fillColor: '#2563eb',
                        fillOpacity: 0.88,
                        interactive: false,
                        bubblingMouseEvents: true
                    }).addTo(m);
                }
                var badges = {{ this.badges_json }};
                for (var k = 0; k < badges.length; k++) {
                    var b = badges[k];
                    var ic = L.divIcon({
                        className: '',
                        iconSize: [0, 0],
                        html: '<div style="background:#1e3a8a;color:#fff;border:1.5px solid #93c5fd;border-radius:6px;padding:2px 7px;font-size:10.5px;font-weight:700;white-space:nowrap;transform:translate(-50%,-50%);box-shadow:0 2px 5px rgba(0,0,0,0.30);pointer-events:none;">' + b.text + '</div>'
                    });
                    L.marker([b.lat, b.lon], { icon: ic, interactive: false, keyboard: false }).addTo(m);
                }
            })();
            {% endmacro %}
            """
        )


class DynamicEntitiesLayer(MacroElement):
    """
    Pure Leaflet JS renderer inside a `folium.FeatureGroup` so custom HTML
    `L.divIcon` station & emergency badges render accurately in `st_folium`
    (working around folium>=0.20's dropped `setIcon` in streamlit-folium)
    AND forward clicks on markers/lines directly to `map_div` so map clicking
    never misses!
    """

    def __init__(self, payload: dict):
        super().__init__()
        self._name = "DynamicEntitiesLayer"
        self.payload_json = json.dumps(payload, separators=(",", ":"))
        self._template = Template(
            """
            {% macro script(this, kwargs) %}
            (function() {
                var fg = {{ this._parent.get_name() }};
                var data = {{ this.payload_json }};
                function forwardClick(ev) {
                    if (typeof map_div !== 'undefined' && map_div && ev && ev.latlng) {
                        map_div.fire('click', {
                            latlng: ev.latlng,
                            layerPoint: ev.layerPoint,
                            containerPoint: ev.containerPoint,
                            originalEvent: ev.originalEvent
                        });
                    }
                }

                // 1. Blocked roads (red dashed)
                for (var i = 0; i < data.blocked.length; i++) {
                    var blk = data.blocked[i];
                    L.polyline(blk.pts, {
                        color: '#dc2626',
                        weight: 6,
                        opacity: 0.95,
                        dashArray: '8 6',
                        bubblingMouseEvents: true
                    }).bindTooltip(blk.tooltip, { sticky: true }).on('click', forwardClick).addTo(fg);
                }

                // 2. Allocated emergency routes
                for (var r = 0; r < data.routes.length; r++) {
                    var rt = data.routes[r];
                    L.polyline(rt.pts, {
                        color: rt.color,
                        weight: 4.8,
                        opacity: 0.90,
                        bubblingMouseEvents: true
                    }).bindTooltip(rt.tooltip, { sticky: true }).on('click', forwardClick).addTo(fg);
                }

                // 3. Base Stations
                for (var s = 0; s < data.stations.length; s++) {
                    var st = data.stations[s];
                    var stIcon = L.divIcon({
                        className: '',
                        iconSize: [0, 0],
                        html: st.html
                    });
                    L.marker([st.lat, st.lon], { icon: stIcon, zIndexOffset: 200 })
                        .bindTooltip(st.tooltip)
                        .on('click', forwardClick)
                        .addTo(fg);
                }

                // 4. Active Simultaneous Emergencies
                for (var e = 0; e < data.emergencies.length; e++) {
                    var em = data.emergencies[e];
                    var emIcon = L.divIcon({
                        className: '',
                        iconSize: [0, 0],
                        html: em.html
                    });
                    L.marker([em.lat, em.lon], { icon: emIcon, zIndexOffset: 600 })
                        .bindTooltip(em.tooltip)
                        .on('click', forwardClick)
                        .addTo(fg);
                }
            })();
            {% endmacro %}
            """
        )


def _short_station_label(name: str) -> str:
    """Extract a crisp 1-2 word area/landmark label for map badges."""
    clean = name.split("(")[0].strip()
    for drop in (
        "Model Police Station", "Police Station", "Police Stn",
        "Fire Service Center", "Fire Service HQ", "Fire Station", "Fire HQ",
        "General Hospital", "Hospital",
    ):
        clean = clean.replace(drop, "").strip()
    return clean[:14] if clean else name[:12]


def _bbox_center(
    graph: RoadGraph,
    active_bbox: Optional[Tuple[float, float, float, float]] = None,
) -> Tuple[float, float]:
    if active_bbox is not None:
        return (
            round(0.5 * (active_bbox[0] + active_bbox[2]), 5),
            round(0.5 * (active_bbox[1] + active_bbox[3]), 5),
        )
    ns = list(graph.nodes.values())
    if not ns:
        return (23.745, 90.400)
    return (
        round(sum(p[0] for p in ns) / len(ns), 5),
        round(sum(p[1] for p in ns) / len(ns), 5),
    )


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


def build_base_map(
    graph: RoadGraph,
    active_bbox: Optional[Tuple[float, float, float, float]] = None,
    show_coverage_box: bool = True,
    offline: bool = False,
    show_road_network: bool = True,
    show_graph_nodes: bool = True,
    zoom: int = 13,
) -> folium.Map:
    """
    Build the static base map (coverage box + road lines + canvas node dots).
    Keeping this separate from dynamic markers guarantees a constant JS hash in
    `st_folium` so clicking on the map NEVER reloads/resets the map iframe!
    """
    center = _bbox_center(graph, active_bbox)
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

    edge_badges: List[Tuple[Tuple[float, float], str]] = []
    if show_coverage_box and active_bbox is not None:
        min_lat, min_lon, max_lat, max_lon = active_bbox
        info = config.describe_bbox(active_bbox)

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

        folium.Rectangle(
            bounds=[[min_lat, min_lon], [max_lat, max_lon]],
            color="#1e40af",
            weight=3.2,
            dash_array="10 6",
            fill=False,
            interactive=False,
        ).add_to(m)

        mid_lat = round(0.5 * (min_lat + max_lat), 5)
        mid_lon = round(0.5 * (min_lon + max_lon), 5)
        edge_badges = [
            ((max_lat, mid_lon), f"⬆ NORTH: {info['north_area']} ({max_lat:.4f}°N)"),
            ((min_lat, mid_lon), f"⬇ SOUTH: {info['south_area']} ({min_lat:.4f}°N)"),
            ((mid_lat, min_lon), f"⬅ WEST: {info['west_area']} ({min_lon:.4f}°E)"),
            ((mid_lat, max_lon), f"➡ EAST: {info['east_area']} ({max_lon:.4f}°E)"),
        ]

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
        for eid in sorted(graph.edges.keys()):
            e = graph.edges[eid]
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

    major_pts: List[List[float]] = []
    minor_pts: List[List[float]] = []
    if show_graph_nodes:
        all_nids = sorted(graph.nodes.keys())
        minor_stride = max(1, len(all_nids) // 14000)
        for idx_n, nid in enumerate(all_nids):
            la, lo = graph.nodes[nid]
            pt = [round(la, 5), round(lo, 5)]
            if nid in major_nodes or len(graph.adj.get(nid, ())) >= 3:
                major_pts.append(pt)
            elif idx_n % minor_stride == 0:
                minor_pts.append(pt)

    if major_pts or minor_pts or edge_badges:
        CanvasGraphNodesLayer(
            major_pts=major_pts,
            minor_pts=minor_pts,
            edge_badges=edge_badges,
        ).add_to(m)

    return m


def build_dynamic_overlay(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    allocations: Optional[List[AllocationRow]] = None,
    remaining_capacities: Optional[Dict[str, Dict[str, int]]] = None,
    selected_emergency_id: Optional[str] = None,
    selected_station_id: Optional[str] = None,
    show_station_names: bool = True,
) -> folium.FeatureGroup:
    """
    Build the dynamic FeatureGroup (blocked roads, CSP routes, base stations,
    and active emergencies) passed via `feature_group_to_add` in `st_folium`.
    """
    fg = folium.FeatureGroup(name="dynamic_entities")

    blocked_payload = []
    drawn_blocked = set()
    for eid in sorted(blocked_edges):
        e = graph.edges.get(eid)
        if e is None:
            continue
        pair = (min(e.u, e.v), max(e.u, e.v), e.way_id)
        if pair in drawn_blocked:
            continue
        drawn_blocked.add(pair)
        blocked_payload.append({
            "pts": [[round(la, 5), round(lo, 5)] for la, lo in e.geometry],
            "tooltip": f"🚫 Blocked Road: {e.name} (click in Block Road mode to unblock)",
        })

    routes_payload = []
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
            routes_payload.append({
                "pts": pts,
                "color": color,
                "tooltip": tooltip,
            })

    stations_payload = []
    for st in stations:
        if st.node_id not in graph.nodes:
            continue
        lat, lon = graph.coord(st.node_id)
        scfg = config.STATION_TYPE_CONFIG.get(st.station_type, {})
        icon = scfg.get("icon", "🏢")
        color = scfg.get("color", "#334155")
        border = "3px solid #facc15" if st.station_id == selected_station_id else f"2px solid {color}"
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

        html = (
            f'<div style="display:inline-flex;align-items:center;gap:4px;'
            f'background:#ffffff;color:#0f172a;border:{border};'
            f'border-radius:14px;padding:2px 7px;font-size:11px;font-weight:700;'
            f'box-shadow:0 2px 6px rgba(0,0,0,0.28);white-space:nowrap;'
            f'transform:translate(-50%,-50%);cursor:pointer;">'
            f'<span>{icon}</span><span>{title_txt}</span>'
            f'<span style="background:{color};color:#fff;border-radius:8px;padding:0 5px;font-size:10px;">{cap_badge}</span>'
            f'</div>'
        )
        stations_payload.append({
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "html": html,
            "tooltip": "<br>".join(tooltip_lines),
        })

    emergencies_payload = []
    for em in emergencies:
        if em.node_id not in graph.nodes:
            continue
        lat, lon = graph.coord(em.node_id)
        ecfg = config.EMERGENCY_TYPE_CONFIG.get(em.emergency_type, {})
        icon = ecfg.get("icon", "⚠️")
        color = ecfg.get("color", "#dc2626")
        ring = "0 0 0 4px rgba(250,204,21,0.95)" if em.emergency_id == selected_emergency_id else "0 0 0 3px rgba(220,38,38,0.35)"
        req_str = ", ".join(f"{qty}× {r}" for r, qty in em.requirements.items() if qty > 0) or "None"
        tooltip = (
            f"<b>{icon} {em.name} ({em.emergency_id})</b><br>"
            f"Type: {em.emergency_type} · Node: {em.node_id}<br>"
            f"Needs: {req_str}<br>"
            f"Max Time: {em.max_time_min:.1f} min · Budget: {em.max_budget:.0f}"
        )
        html = (
            f'<div style="display:inline-flex;align-items:center;gap:4px;'
            f'background:{color};color:#ffffff;border:2px solid #ffffff;'
            f'border-radius:14px;padding:3px 9px;font-size:11.5px;font-weight:800;'
            f'box-shadow:{ring},0 3px 9px rgba(0,0,0,0.45);white-space:nowrap;'
            f'transform:translate(-50%,-50%);cursor:pointer;">'
            f'<span>{icon}</span><span>{em.emergency_id}: {em.emergency_type}</span>'
            f'</div>'
        )
        emergencies_payload.append({
            "lat": round(lat, 5),
            "lon": round(lon, 5),
            "html": html,
            "tooltip": tooltip,
        })

    DynamicEntitiesLayer({
        "blocked": blocked_payload,
        "routes": routes_payload,
        "stations": stations_payload,
        "emergencies": emergencies_payload,
    }).add_to(fg)

    return fg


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
    zoom: int = 13,
) -> folium.Map:
    """Combined map helper (base + dynamic overlay attached)."""
    m = build_base_map(
        graph=graph,
        active_bbox=active_bbox,
        show_coverage_box=show_coverage_box,
        offline=offline,
        show_road_network=show_road_network,
        show_graph_nodes=show_graph_nodes,
        zoom=zoom,
    )
    fg = build_dynamic_overlay(
        graph=graph,
        stations=stations,
        emergencies=emergencies,
        blocked_edges=blocked_edges,
        allocations=allocations,
        remaining_capacities=remaining_capacities,
        selected_emergency_id=selected_emergency_id,
        selected_station_id=selected_station_id,
        show_station_names=show_station_names,
    )
    fg.add_to(m)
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
