"""
routing.py — Dijkstra shortest travel-time routing and road-blocking helpers.

Computes shortest paths over the existing Dhaka OSM RoadGraph while excluding
user-blocked edges. Also provides fast nearest-edge lookup so users can click
directly on roads in the interactive map to block/unblock them.
"""

from __future__ import annotations

import heapq
import math
from typing import Dict, List, Optional, Set, Tuple

from graph_data import Edge, RoadGraph, haversine_km
from models import Emergency, RouteInfo, Station


def dijkstra_from_node(
    graph: RoadGraph,
    source_node: int,
    blocked_edges: Set[int],
    speed_kmh: float,
) -> Tuple[Dict[int, float], Dict[int, Tuple[int, int]]]:
    """
    Single-source Dijkstra maximizing speed over the ~3k-node Dhaka subgraph.

    Returns:
        dist_km: node_id -> shortest travel distance in km
        parent:  node_id -> (prev_node_id, edge_id)
    """
    if source_node not in graph.nodes:
        return {}, {}

    dist_km: Dict[int, float] = {source_node: 0.0}
    parent: Dict[int, Tuple[int, int]] = {}
    heap: List[Tuple[float, int]] = [(0.0, source_node)]

    while heap:
        d, u = heapq.heappop(heap)
        if d > dist_km.get(u, math.inf):
            continue
        for e in graph.adj.get(u, ()):
            if e.eid in blocked_edges:
                continue
            nd = d + e.length_km
            if nd < dist_km.get(e.v, math.inf):
                dist_km[e.v] = nd
                parent[e.v] = (u, e.eid)
                heapq.heappush(heap, (nd, e.v))

    return dist_km, parent


def reconstruct_path(
    source_node: int,
    target_node: int,
    parent: Dict[int, Tuple[int, int]],
) -> Tuple[List[int], List[int]]:
    """Reconstruct (node_path, edge_ids) from Dijkstra parent pointers."""
    if source_node == target_node:
        return [source_node], []
    if target_node not in parent:
        return [], []

    nodes: List[int] = [target_node]
    edges: List[int] = []
    cur = target_node
    while cur != source_node:
        prev_u, eid = parent[cur]
        edges.append(eid)
        nodes.append(prev_u)
        cur = prev_u
    nodes.reverse()
    edges.reverse()
    return nodes, edges


def build_routing_table(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    speed_kmh: float,
) -> Dict[Tuple[str, str], RouteInfo]:
    """
    Precompute shortest travel-time routes for every (station_id, emergency_id) pair.

    Travel time (minutes) = (distance_km / speed_kmh) * 60.0
    """
    safe_speed = max(1.0, float(speed_kmh))
    table: Dict[Tuple[str, str], RouteInfo] = {}

    for st in stations:
        dist_map, parent_map = dijkstra_from_node(graph, st.node_id, blocked_edges, safe_speed)
        for em in emergencies:
            if em.node_id in dist_map:
                d_km = dist_map[em.node_id]
                t_min = (d_km / safe_speed) * 60.0
                n_path, e_path = reconstruct_path(st.node_id, em.node_id, parent_map)
                table[(st.station_id, em.emergency_id)] = RouteInfo(
                    station_id=st.station_id,
                    emergency_id=em.emergency_id,
                    reachable=True,
                    distance_km=round(d_km, 4),
                    travel_time_min=round(t_min, 2),
                    edge_ids=e_path,
                    node_path=n_path,
                )
            else:
                table[(st.station_id, em.emergency_id)] = RouteInfo(
                    station_id=st.station_id,
                    emergency_id=em.emergency_id,
                    reachable=False,
                )

    return table


def _point_to_segment_km(
    p: Tuple[float, float],
    a: Tuple[float, float],
    b: Tuple[float, float],
) -> float:
    """Approximate distance in km from lat/lon point p to segment a-b."""
    lat_scale = 111.32
    lon_scale = 111.32 * math.cos(math.radians(p[0]))
    px, py = p[1] * lon_scale, p[0] * lat_scale
    ax, ay = a[1] * lon_scale, a[0] * lat_scale
    bx, by = b[1] * lon_scale, b[0] * lat_scale

    dx, dy = bx - ax, by - ay
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
    cx, cy = ax + t * dx, ay + t * dy
    return math.hypot(px - cx, py - cy)


def find_nearest_edge(
    graph: RoadGraph,
    lat: float,
    lon: float,
    max_dist_km: float = 0.15,
) -> Tuple[Optional[Edge], float]:
    """Find the closest road Edge to a clicked (lat, lon) coordinate."""
    best_edge: Optional[Edge] = None
    best_d = math.inf
    p = (lat, lon)

    # Fast bounding filter (~max_dist_km + margin in degrees)
    deg_margin = max(0.004, max_dist_km / 80.0)
    for e in graph.edges.values():
        u_lat, u_lon = graph.nodes[e.u]
        v_lat, v_lon = graph.nodes[e.v]
        if (
            max(u_lat, v_lat) < lat - deg_margin
            or min(u_lat, v_lat) > lat + deg_margin
            or max(u_lon, v_lon) < lon - deg_margin
            or min(u_lon, v_lon) > lon + deg_margin
        ):
            continue
        geom = e.geometry
        for i in range(len(geom) - 1):
            d = _point_to_segment_km(p, geom[i], geom[i + 1])
            if d < best_d:
                best_d = d
                best_edge = e

    if best_edge is None or best_d > max_dist_km:
        return None, math.inf
    return best_edge, best_d


def paired_edge_ids(graph: RoadGraph, eid: int) -> List[int]:
    """
    Return the clicked edge ID plus its opposite-direction sibling (if the road
    is two-way between the same endpoints on the same OSM way), so blocking a
    road closes both directions cleanly.
    """
    if eid not in graph.edges:
        return []
    e = graph.edges[eid]
    result = [eid]
    for rev in graph.adj.get(e.v, ()):
        if rev.v == e.u and rev.way_id == e.way_id and rev.eid != eid:
            result.append(rev.eid)
    return result
