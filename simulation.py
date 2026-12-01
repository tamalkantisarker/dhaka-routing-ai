"""
simulation.py — Self-contained simultaneous emergency dispatch animation player.

Animates all allocated emergency vehicles moving from their assigned base
stations toward their destination emergencies simultaneously along the exact
Dijkstra shortest paths. Completely decoupled from solver runtime measurements.
"""

from __future__ import annotations

import json
from typing import List, Optional, Set

import config
from graph_data import RoadGraph
from models import AllocationRow, Emergency, Station


def build_dispatch_animation_html(
    graph: RoadGraph,
    stations: List[Station],
    emergencies: List[Emergency],
    blocked_edges: Set[int],
    allocations: List[AllocationRow],
    active_bbox: Optional[tuple] = None,
    map_height: int = 520,
) -> Optional[str]:
    """Return a self-contained Leaflet HTML animation page, or None if no routes."""
    if not allocations:
        return None

    # Build route payloads with cumulative distance fractions for realistic speed pacing
    vehicles = []
    all_lats: List[float] = []
    all_lons: List[float] = []

    for row in allocations:
        coords: List[List[float]] = []
        for eid in row.edge_ids:
            e = graph.edges.get(eid)
            if e is None:
                continue
            pts = [[round(la, 5), round(lo, 5)] for la, lo in e.geometry]
            if not coords:
                coords.extend(pts)
            else:
                coords.extend(pts[1:])
        if not coords:
            st = next((s for s in stations if s.station_id == row.station_id), None)
            if st and st.node_id in graph.nodes:
                la, lo = graph.coord(st.node_id)
                coords = [[round(la, 5), round(lo, 5)], [round(la, 5), round(lo, 5)]]
        for la, lo in coords:
            all_lats.append(la)
            all_lons.append(lo)

        vehicles.append({
            "id": row.var_id,
            "resource": row.resource_type,
            "icon": config.RESOURCE_ICONS.get(row.resource_type, "🚗"),
            "color": config.RESOURCE_COLORS.get(row.resource_type, "#333333"),
            "from": f"{row.station_name} ({row.station_id})",
            "to": f"{row.emergency_name} ({row.emergency_id})",
            "time_min": round(row.travel_time_min, 2),
            "dist_km": round(row.distance_km, 2),
            "cost": round(row.dispatch_cost, 0),
            "coords": coords,
        })

    station_pts = []
    for s in stations:
        if s.node_id in graph.nodes:
            la, lo = graph.coord(s.node_id)
            all_lats.append(la)
            all_lons.append(lo)
            scfg = config.STATION_TYPE_CONFIG.get(s.station_type, {})
            station_pts.append({
                "id": s.station_id,
                "name": s.name,
                "icon": scfg.get("icon", "🏢"),
                "color": scfg.get("color", "#334155"),
                "lat": round(la, 5),
                "lon": round(lo, 5),
            })

    emg_pts = []
    for em in emergencies:
        if em.node_id in graph.nodes:
            la, lo = graph.coord(em.node_id)
            all_lats.append(la)
            all_lons.append(lo)
            ecfg = config.EMERGENCY_TYPE_CONFIG.get(em.emergency_type, {})
            emg_pts.append({
                "id": em.emergency_id,
                "name": em.name,
                "icon": ecfg.get("icon", "⚠️"),
                "color": ecfg.get("color", "#dc2626"),
                "lat": round(la, 5),
                "lon": round(lo, 5),
            })

    blocked_lines = []
    seen = set()
    for eid in blocked_edges:
        e = graph.edges.get(eid)
        if e is None:
            continue
        pair = (min(e.u, e.v), max(e.u, e.v), e.way_id)
        if pair in seen:
            continue
        seen.add(pair)
        blocked_lines.append([[round(la, 5), round(lo, 5)] for la, lo in e.geometry])

    center_lat = sum(all_lats) / len(all_lats) if all_lats else 23.738
    center_lon = sum(all_lons) / len(all_lons) if all_lons else 90.405
    max_time = max((v["time_min"] for v in vehicles), default=1.0)
    max_time = max(max_time, 0.5)

    payload = {
        "center": [round(center_lat, 5), round(center_lon, 5)],
        "bbox": list(active_bbox) if active_bbox else None,
        "max_time": max_time,
        "vehicles": vehicles,
        "stations": station_pts,
        "emergencies": emg_pts,
        "blocked": blocked_lines,
    }
    data_json = json.dumps(payload)

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background: #fff; }}
  #map {{ width: 100%; height: {map_height}px; border-radius: 8px; border: 1px solid #e2e8f0; }}
  .bar {{
    display: flex; align-items: center; gap: 10px; flex-wrap: wrap;
    padding: 8px 12px; background: #f8fafc; border: 1px solid #e2e8f0;
    border-radius: 8px; margin-bottom: 8px; font-size: 13px;
  }}
  button {{
    border: 1px solid #cbd5e1; background: #ffffff; color: #0f172a;
    border-radius: 6px; padding: 5px 12px; cursor: pointer; font-weight: 600;
  }}
  button.primary {{ background: #2563eb; color: #fff; border-color: #2563eb; }}
  button:hover {{ opacity: 0.9; }}
  input[type=range] {{ flex: 1; min-width: 120px; }}
  .badge {{ font-weight: 700; color: #0f172a; background: #e2e8f0; padding: 3px 8px; border-radius: 6px; }}
</style>
</head>
<body>
<div class="bar">
  <button id="btnPlay" class="primary">▶ Start Simulation</button>
  <button id="btnReset">↺ Reset</button>
  <label>Speed:
    <select id="selSpeed">
      <option value="0.5">0.5×</option>
      <option value="1" selected>1×</option>
      <option value="2">2×</option>
      <option value="4">4×</option>
    </select>
  </label>
  <input id="scrubber" type="range" min="0" max="1000" value="0" />
  <span class="badge" id="clock">0.0 / {max_time:.1f} min</span>
  <span class="badge" id="arrived">Arrived: 0/{len(vehicles)}</span>
</div>
<div id="map"></div>
<script>
const DATA = {data_json};
const map = L.map('map', {{ preferCanvas: true }}).setView(DATA.center, 13);
L.tileLayer('https://{{s}}.tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png', {{
  maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'
}}).addTo(map);

// Auto-fit bounds around active routes & emergencies
const fitPts = [];
DATA.emergencies.forEach(e => fitPts.push([e.lat, e.lon]));
DATA.vehicles.forEach(v => v.coords.forEach(c => fitPts.push(c)));
if (fitPts.length >= 2) {{
  map.fitBounds(fitPts, {{ padding: [35, 35], maxZoom: 15 }});
}}

// Coverage bounding box
if (DATA.bbox) {{
  const [minLa, minLo, maxLa, maxLo] = DATA.bbox;
  L.rectangle([[minLa, minLo], [maxLa, maxLo]], {{
    color: '#1e40af', weight: 3, dashArray: '10 6', fill: false, interactive: false
  }}).addTo(map);
}}

// Blocked roads
DATA.blocked.forEach(line => {{
  L.polyline(line, {{ color: '#dc2626', weight: 5, dashArray: '8 6', opacity: 0.9 }}).addTo(map);
}});

// Stations
DATA.stations.forEach(s => {{
  const icon = L.divIcon({{
    className: '',
    html: `<div style="background:#fff;border:2px solid ${{s.color}};border-radius:12px;padding:2px 6px;font-size:11px;font-weight:700;white-space:nowrap;transform:translate(-50%,-50%);box-shadow:0 1px 4px rgba(0,0,0,0.25);">${{s.icon}} ${{s.id}}</div>`,
    iconSize: [0, 0]
  }});
  L.marker([s.lat, s.lon], {{ icon }}).bindTooltip(`${{s.name}} (${{s.id}})`).addTo(map);
}});

// Emergencies
DATA.emergencies.forEach(e => {{
  const icon = L.divIcon({{
    className: '',
    html: `<div style="background:${{e.color}};color:#fff;border:2px solid #fff;border-radius:12px;padding:2px 7px;font-size:11px;font-weight:700;white-space:nowrap;transform:translate(-50%,-50%);box-shadow:0 2px 6px rgba(0,0,0,0.35);">${{e.icon}} ${{e.id}}</div>`,
    iconSize: [0, 0]
  }});
  L.marker([e.lat, e.lon], {{ icon }}).bindTooltip(`${{e.name}} (${{e.id}})`).addTo(map);
}});

// Draw routes and moving vehicle markers
const actors = DATA.vehicles.map(v => {{
  L.polyline(v.coords, {{ color: v.color, weight: 4, opacity: 0.55 }}).bindTooltip(
    `${{v.icon}} ${{v.resource}}: ${{v.from}} → ${{v.to}} (${{v.time_min}} min)`
  ).addTo(map);

  // Precompute cumulative segment lengths for smooth interpolation
  const cum = [0];
  for (let i = 1; i < v.coords.length; i++) {{
    const dy = v.coords[i][0] - v.coords[i-1][0];
    const dx = v.coords[i][1] - v.coords[i-1][1];
    cum.push(cum[i-1] + Math.hypot(dy, dx));
  }}
  const totalLen = cum[cum.length - 1] || 1e-9;

  const vIcon = L.divIcon({{
    className: '',
    html: `<div style="background:${{v.color}};color:#fff;border:2px solid #fff;border-radius:50%;width:26px;height:26px;display:flex;align-items:center;justify-content:center;font-size:14px;box-shadow:0 2px 6px rgba(0,0,0,0.4);transform:translate(-50%,-50%);">${{v.icon}}</div>`,
    iconSize: [0, 0]
  }});
  const marker = L.marker(v.coords[0], {{ icon: vIcon, zIndexOffset: 500 }})
    .bindTooltip(`${{v.icon}} ${{v.id}} (${{v.from}} → ${{v.to}})`)
    .addTo(map);
  return {{ v, cum, totalLen, marker }};
}});

function posAt(actor, frac) {{
  const f = Math.max(0, Math.min(1, frac));
  const target = f * actor.totalLen;
  const pts = actor.v.coords;
  const cum = actor.cum;
  for (let i = 1; i < cum.length; i++) {{
    if (cum[i] >= target) {{
      const seg = cum[i] - cum[i-1] || 1e-9;
      const t = (target - cum[i-1]) / seg;
      return [
        pts[i-1][0] + t * (pts[i][0] - pts[i-1][0]),
        pts[i-1][1] + t * (pts[i][1] - pts[i-1][1]),
      ];
    }}
  }}
  return pts[pts.length - 1];
}}

let simTime = 0;
let playing = false;
let lastTs = null;
const btnPlay = document.getElementById('btnPlay');
const btnReset = document.getElementById('btnReset');
const selSpeed = document.getElementById('selSpeed');
const scrubber = document.getElementById('scrubber');
const clockEl = document.getElementById('clock');
const arrivedEl = document.getElementById('arrived');

function render() {{
  let arrived = 0;
  actors.forEach(a => {{
    const dur = Math.max(a.v.time_min, 0.05);
    const frac = simTime / dur;
    if (frac >= 1.0) arrived++;
    a.marker.setLatLng(posAt(a, frac));
  }});
  clockEl.textContent = `${{simTime.toFixed(1)}} / ${{DATA.max_time.toFixed(1)}} min`;
  arrivedEl.textContent = `Arrived: ${{arrived}}/${{actors.length}}`;
  scrubber.value = Math.round((simTime / DATA.max_time) * 1000);
}}

function tick(ts) {{
  if (!playing) {{ lastTs = null; return; }}
  if (lastTs === null) lastTs = ts;
  const dtSec = (ts - lastTs) / 1000.0;
  lastTs = ts;
  // 1x plays the entire simulation over ~10 seconds regardless of real minutes
  const simRate = (DATA.max_time / 10.0) * parseFloat(selSpeed.value);
  simTime = Math.min(DATA.max_time, simTime + dtSec * simRate);
  render();
  if (simTime >= DATA.max_time) {{
    playing = false;
    btnPlay.textContent = '▶ Replay Simulation';
  }} else {{
    requestAnimationFrame(tick);
  }}
}}

btnPlay.onclick = () => {{
  if (simTime >= DATA.max_time) simTime = 0;
  playing = !playing;
  btnPlay.textContent = playing ? '⏸ Pause' : '▶ Resume';
  if (playing) requestAnimationFrame(tick);
}};

btnReset.onclick = () => {{
  playing = false;
  simTime = 0;
  btnPlay.textContent = '▶ Start Simulation';
  render();
}};

scrubber.oninput = () => {{
  playing = false;
  btnPlay.textContent = '▶ Resume';
  simTime = (parseFloat(scrubber.value) / 1000.0) * DATA.max_time;
  render();
}};

render();
</script>
</body>
</html>
"""
