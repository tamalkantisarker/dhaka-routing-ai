import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { describeBBox, EMERGENCY_CONFIG, RESOURCE_COLORS, RESOURCE_ICONS, STATION_CONFIG } from "./csp/config.ts";
import type { RoadNetwork } from "./csp/routing.ts";
import type { AllocationRow, BBox, Emergency, ResourceType, Station } from "./csp/types.ts";

interface SimActor {
  row: AllocationRow;
  coords: [number, number][];
  cumDist: number[];
  totalLen: number;
  marker: L.Marker;
}

function shortStationLabel(name: string): string {
  let clean = name.split("(")[0].trim();
  for (const drop of [
    "Model Police Stn", "Model Police Station", "Police Station", "Police Stn",
    "Fire Service Center", "Fire Service HQ", "Fire Station", "Fire HQ",
    "General Hospital", "Hospital", "Hosp",
  ]) {
    clean = clean.replace(drop, "").trim();
  }
  return clean.slice(0, 14) || name.slice(0, 12);
}

/**
 * Pure 60 FPS Leaflet Map Controller (zero iframe, zero Streamlit, <1ms click latency).
 * Renders roads, visible Canvas graph nodes, framed Dhaka coverage box, 20+ stations,
 * simultaneous emergencies, red-dashed blocked roads, color-coded routes, and live
 * simultaneous vehicle dispatch animation right on the same map.
 */
export class MapController {
  readonly map: L.Map;
  private readonly net: RoadNetwork;
  private readonly baseLayer = L.layerGroup();
  private readonly boxLayer = L.layerGroup();
  private readonly dynamicLayer = L.layerGroup();
  private readonly simLayer = L.layerGroup();

  // Live 60 FPS Dispatch Animation State
  private actors: SimActor[] = [];
  private simTime = 0;
  private maxTime = 1;
  private playing = false;
  private speedMult = 1;
  private lastTs: number | null = null;
  private rafId: number | null = null;
  private onSimTick?: (simTime: number, maxTime: number, arrived: number, total: number, playing: boolean) => void;

  constructor(
    containerId: string,
    net: RoadNetwork,
    initialBBox: BBox,
    onMapClick: (lat: number, lon: number) => void
  ) {
    this.net = net;
    const centerLat = 0.5 * (initialBBox[0] + initialBBox[2]);
    const centerLon = 0.5 * (initialBBox[1] + initialBBox[3]);

    this.map = L.map(containerId, {
      center: [centerLat, centerLon],
      zoom: 13,
      preferCanvas: true,
      zoomControl: true,
    });

    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "&copy; OpenStreetMap contributors",
    }).addTo(this.map);

    L.control.scale({ imperial: false }).addTo(this.map);

    this.baseLayer.addTo(this.map);
    this.boxLayer.addTo(this.map);
    this.dynamicLayer.addTo(this.map);
    this.simLayer.addTo(this.map);

    this.map.on("click", (ev: L.LeafletMouseEvent) => {
      onMapClick(ev.latlng.lat, ev.latlng.lng);
    });
  }

  /** Render static road lines + all visible blue graph junction nodes onto Canvas */
  renderBaseNetwork(bbox: BBox, showRoads: boolean, showNodes: boolean, showBox: boolean): void {
    this.baseLayer.clearLayers();
    this.boxLayer.clearLayers();

    if (showBox) {
      const [minLat, minLon, maxLat, maxLon] = bbox;
      const info = describeBBox(bbox);

      // Subtle shaded mask outside the active Dhaka box
      const outer: L.LatLngExpression[] = [[22.5, 89.0], [22.5, 92.0], [25.0, 92.0], [25.0, 89.0]];
      const hole: L.LatLngExpression[] = [[minLat, minLon], [maxLat, minLon], [maxLat, maxLon], [minLat, maxLon]];
      L.polygon([outer, hole], {
        stroke: false,
        fillColor: "#0f172a",
        fillOpacity: 0.16,
        interactive: false,
      }).addTo(this.boxLayer);

      // Crisp dashed rectangular boundary
      L.rectangle([[minLat, minLon], [maxLat, maxLon]], {
        color: "#1e40af",
        weight: 3.2,
        dashArray: "10 6",
        fill: false,
        interactive: false,
      }).addTo(this.boxLayer);

      const midLat = 0.5 * (minLat + maxLat);
      const midLon = 0.5 * (minLon + maxLon);
      const badges: [[number, number], string][] = [
        [[maxLat, midLon], `⬆ NORTH: ${info.northArea} (${maxLat.toFixed(4)}°N)`],
        [[minLat, midLon], `⬇ SOUTH: ${info.southArea} (${minLat.toFixed(4)}°N)`],
        [[midLat, minLon], `⬅ WEST: ${info.westArea} (${minLon.toFixed(4)}°E)`],
        [[midLat, maxLon], `➡ EAST: ${info.eastArea} (${maxLon.toFixed(4)}°E)`],
      ];
      for (const [[la, lo], text] of badges) {
        L.marker([la, lo], {
          interactive: false,
          keyboard: false,
          icon: L.divIcon({
            className: "",
            iconSize: [0, 0],
            html: `<div style="background:#1e3a8a;color:#fff;border:1.5px solid #93c5fd;border-radius:6px;padding:2px 7px;font-size:10.5px;font-weight:700;white-space:nowrap;transform:translate(-50%,-50%);box-shadow:0 2px 5px rgba(0,0,0,0.35);pointer-events:none;">${text}</div>`,
          }),
        }).addTo(this.boxLayer);
      }
    }

    const majorNodes = new Set<number>();
    if (showRoads || showNodes) {
      const majorSegs: L.LatLngExpression[][] = [];
      const minorSegs: L.LatLngExpression[][] = [];
      const seenGroups = new Set<number>();

      for (const e of this.net.edges) {
        if (!this.net.inBBox(e.u, bbox) || !this.net.inBBox(e.v, bbox)) continue;
        if (e.isMajor) {
          majorNodes.add(e.u);
          majorNodes.add(e.v);
        }
        if (showRoads && !seenGroups.has(e.pairGroup)) {
          seenGroups.add(e.pairGroup);
          const seg: L.LatLngExpression[] = [this.net.nodes[e.u], this.net.nodes[e.v]];
          if (e.isMajor) majorSegs.push(seg);
          else minorSegs.push(seg);
        }
      }

      if (showRoads) {
        if (minorSegs.length > 0) {
          L.polyline(minorSegs, { color: "#64748b", weight: 1.1, opacity: 0.40, interactive: false }).addTo(this.baseLayer);
        }
        if (majorSegs.length > 0) {
          L.polyline(majorSegs, { color: "#334155", weight: 2.1, opacity: 0.62, interactive: false }).addTo(this.baseLayer);
        }
      }
    }

    if (showNodes) {
      for (let i = 0; i < this.net.nodes.length; i++) {
        if (!this.net.inBBox(i, bbox)) continue;
        const isMaj = majorNodes.has(i) || this.net.adj[i].length >= 3;
        L.circleMarker(this.net.nodes[i], {
          radius: isMaj ? 2.8 : 1.9,
          color: isMaj ? "#0f172a" : "#334155",
          weight: isMaj ? 0.9 : 0.6,
          fillColor: isMaj ? "#2563eb" : "#38bdf8",
          fillOpacity: isMaj ? 0.85 : 0.65,
          interactive: false,
        }).addTo(this.baseLayer);
      }
    }
  }

  /** Render dynamic stations, emergencies, blocked roads, and CSP routes (<2ms!) */
  renderDynamic(params: {
    stations: Station[];
    emergencies: Emergency[];
    blockedEdges: Set<number>;
    allocations: AllocationRow[] | null;
    remainingCapacities: Record<string, Partial<Record<ResourceType, number>>> | null;
    selectedEmergencyId: string | null;
    selectedStationId: string | null;
    showStationNames: boolean;
    onClickAt: (lat: number, lon: number) => void;
  }): void {
    this.dynamicLayer.clearLayers();
    const {
      stations, emergencies, blockedEdges, allocations,
      remainingCapacities, selectedEmergencyId, selectedStationId,
      showStationNames, onClickAt,
    } = params;

    const fwd = (ev: L.LeafletMouseEvent) => {
      L.DomEvent.stopPropagation(ev);
      onClickAt(ev.latlng.lat, ev.latlng.lng);
    };

    // 1. Blocked roads (bold red dashed)
    const drawnGroups = new Set<number>();
    for (const eIdx of blockedEdges) {
      const e = this.net.edges[eIdx];
      if (!e || drawnGroups.has(e.pairGroup)) continue;
      drawnGroups.add(e.pairGroup);
      L.polyline([this.net.nodes[e.u], this.net.nodes[e.v]], {
        color: "#dc2626",
        weight: 6,
        opacity: 0.96,
        dashArray: "8 6",
      })
        .bindTooltip(`🚫 Blocked Road: ${e.name}`, { sticky: true })
        .on("click", fwd)
        .addTo(this.dynamicLayer);
    }

    // 2. Color-coded CSP Routes (with overlap jitter)
    if (allocations && allocations.length > 0) {
      const pairCounts = new Map<string, number>();
      const pairSeen = new Map<string, number>();
      for (const row of allocations) {
        const k = `${row.stationId}::${row.emergencyId}`;
        pairCounts.set(k, (pairCounts.get(k) ?? 0) + 1);
      }

      for (const row of allocations) {
        if (row.nodePath.length < 2) continue;
        const k = `${row.stationId}::${row.emergencyId}`;
        const idx = pairSeen.get(k) ?? 0;
        pairSeen.set(k, idx + 1);
        const total = pairCounts.get(k) ?? 1;
        const sign = idx % 2 === 1 ? 1 : -1;
        const mag = total > 1 && idx > 0 ? Math.floor((idx + 1) / 2) * 0.000055 * sign : 0;

        const pts: [number, number][] = row.nodePath.map((n) => [
          this.net.nodes[n][0] + mag,
          this.net.nodes[n][1] - mag,
        ]);
        const color = RESOURCE_COLORS[row.resourceType];
        const icon = RESOURCE_ICONS[row.resourceType];
        L.polyline(pts, { color, weight: 4.8, opacity: 0.90 })
          .bindTooltip(
            `${icon} <b>${row.resourceType}</b> (${row.varId})<br>From: ${row.stationName} (${row.stationId})<br>To: ${row.emergencyName} (${row.emergencyId})<br>Dist: ${row.distanceKm.toFixed(2)} km · Time: ${row.travelTimeMin.toFixed(1)} min · Cost: ${Math.round(row.dispatchCost)}`,
            { sticky: true }
          )
          .on("click", fwd)
          .addTo(this.dynamicLayer);
      }
    }

    // 3. Base Stations
    for (const st of stations) {
      const coord = this.net.nodes[st.nodeIdx];
      if (!coord) continue;
      const scfg = STATION_CONFIG[st.stationType];
      const border = st.stationId === selectedStationId ? "3px solid #facc15" : `2px solid ${scfg.color}`;
      const capParts: string[] = [];
      const tipLines = [`<b>${scfg.icon} ${st.name} (${st.stationId})</b>`, `Type: ${st.stationType} · ${this.net.nodeLabel(st.nodeIdx)}`];

      for (const [rKey, totRaw] of Object.entries(st.capacities)) {
        const r = rKey as ResourceType;
        const tot = totRaw ?? 0;
        const rem = remainingCapacities?.[st.stationId]?.[r] ?? tot;
        capParts.push(`${r.slice(0, 3)}:${rem}/${tot}`);
        tipLines.push(`• ${r}: <b>${rem}/${tot}</b> avail | Base ${st.baseCost[r] ?? 0} + ${st.costPerKm[r] ?? 0}/km`);
      }

      const title = showStationNames ? `${st.stationId}·${shortStationLabel(st.name)}` : st.stationId;
      const html = `<div style="display:inline-flex;align-items:center;gap:4px;background:#fff;color:#0f172a;border:${border};border-radius:14px;padding:2px 7px;font-size:11px;font-weight:700;box-shadow:0 2px 6px rgba(0,0,0,0.32);white-space:nowrap;transform:translate(-50%,-50%);cursor:pointer;"><span>${scfg.icon}</span><span>${title}</span><span style="background:${scfg.color};color:#fff;border-radius:8px;padding:0 5px;font-size:10px;">${capParts.join(" ")}</span></div>`;

      L.marker(coord, {
        zIndexOffset: 200,
        icon: L.divIcon({ className: "", iconSize: [0, 0], html }),
      })
        .bindTooltip(tipLines.join("<br>"))
        .on("click", fwd)
        .addTo(this.dynamicLayer);
    }

    // 4. Simultaneous Emergencies
    for (const em of emergencies) {
      const coord = this.net.nodes[em.nodeIdx];
      if (!coord) continue;
      const ecfg = EMERGENCY_CONFIG[em.emergencyType];
      const ring = em.emergencyId === selectedEmergencyId
        ? "0 0 0 4px rgba(250,204,21,0.95)"
        : "0 0 0 3px rgba(239,68,68,0.4)";
      const reqStr = Object.entries(em.requirements)
        .filter(([, q]) => (q ?? 0) > 0)
        .map(([r, q]) => `${q}× ${r}`)
        .join(", ") || "None";

      const html = `<div style="display:inline-flex;align-items:center;gap:4px;background:${ecfg.color};color:#fff;border:2px solid #fff;border-radius:14px;padding:3px 9px;font-size:11.5px;font-weight:800;box-shadow:${ring},0 3px 9px rgba(0,0,0,0.45);white-space:nowrap;transform:translate(-50%,-50%);cursor:pointer;"><span>${ecfg.icon}</span><span>${em.emergencyId}: ${em.emergencyType}</span></div>`;

      L.marker(coord, {
        zIndexOffset: 600,
        icon: L.divIcon({ className: "", iconSize: [0, 0], html }),
      })
        .bindTooltip(`<b>${ecfg.icon} ${em.name} (${em.emergencyId})</b><br>Needs: ${reqStr}<br>Max Time: ${em.maxTimeMin} min · Budget: ${em.maxBudget}`)
        .on("click", fwd)
        .addTo(this.dynamicLayer);
    }
  }

  // ------------------------------------------------------------------------- //
  // Live 60 FPS On-Map Simultaneous Dispatch Animation
  // ------------------------------------------------------------------------- //
  setupSimulation(
    allocations: AllocationRow[] | null,
    onTick: (simTime: number, maxTime: number, arrived: number, total: number, playing: boolean) => void
  ): void {
    this.stopSimulation();
    this.simLayer.clearLayers();
    this.actors = [];
    this.onSimTick = onTick;
    this.simTime = 0;

    if (!allocations || allocations.length === 0) {
      this.maxTime = 1;
      onTick(0, 1, 0, 0, false);
      return;
    }

    this.maxTime = Math.max(0.5, ...allocations.map((a) => a.travelTimeMin));

    for (const row of allocations) {
      const coords: [number, number][] = row.nodePath.map((n) => this.net.nodes[n]);
      if (coords.length < 2) continue;
      const cumDist = [0];
      for (let i = 1; i < coords.length; i++) {
        cumDist.push(cumDist[i - 1] + Math.hypot(coords[i][0] - coords[i - 1][0], coords[i][1] - coords[i - 1][1]));
      }
      const totalLen = cumDist[cumDist.length - 1] || 1e-9;
      const color = RESOURCE_COLORS[row.resourceType];
      const icon = RESOURCE_ICONS[row.resourceType];
      const marker = L.marker(coords[0], {
        zIndexOffset: 1000,
        interactive: false,
        icon: L.divIcon({
          className: "",
          iconSize: [0, 0],
          html: `<div style="background:${color};color:#fff;border:2px solid #fff;border-radius:50%;width:26px;height:26px;display:flex;align-items:center;justify-content:center;font-size:14px;box-shadow:0 2px 8px rgba(0,0,0,0.55);transform:translate(-50%,-50%);">${icon}</div>`,
        }),
      }).addTo(this.simLayer);

      this.actors.push({ row, coords, cumDist, totalLen, marker });
    }

    this.renderSimFrame();
  }

  togglePlay(): void {
    if (this.actors.length === 0) return;
    if (this.simTime >= this.maxTime) this.simTime = 0;
    this.playing = !this.playing;
    this.lastTs = null;
    if (this.playing) {
      this.rafId = requestAnimationFrame((ts) => this.tick(ts));
    } else if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    this.renderSimFrame();
  }

  resetSimulation(): void {
    this.stopSimulation();
    this.simTime = 0;
    this.renderSimFrame();
  }

  stopSimulation(): void {
    this.playing = false;
    this.lastTs = null;
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  setSpeed(mult: number): void {
    this.speedMult = mult;
  }

  scrub(fraction: number): void {
    this.stopSimulation();
    this.simTime = Math.max(0, Math.min(1, fraction)) * this.maxTime;
    this.renderSimFrame();
  }

  private tick(ts: number): void {
    if (!this.playing) return;
    if (this.lastTs === null) this.lastTs = ts;
    const dt = (ts - this.lastTs) / 1000;
    this.lastTs = ts;
    const rate = (this.maxTime / 9.0) * this.speedMult;
    this.simTime = Math.min(this.maxTime, this.simTime + dt * rate);
    this.renderSimFrame();
    if (this.simTime >= this.maxTime) {
      this.playing = false;
      this.rafId = null;
      this.renderSimFrame();
    } else {
      this.rafId = requestAnimationFrame((t) => this.tick(t));
    }
  }

  private renderSimFrame(): void {
    let arrived = 0;
    for (const a of this.actors) {
      const dur = Math.max(0.05, a.row.travelTimeMin);
      const f = Math.max(0, Math.min(1, this.simTime / dur));
      if (f >= 1) arrived++;
      const target = f * a.totalLen;
      let pos = a.coords[a.coords.length - 1];
      for (let i = 1; i < a.cumDist.length; i++) {
        if (a.cumDist[i] >= target) {
          const seg = a.cumDist[i] - a.cumDist[i - 1] || 1e-9;
          const t = (target - a.cumDist[i - 1]) / seg;
          pos = [
            a.coords[i - 1][0] + t * (a.coords[i][0] - a.coords[i - 1][0]),
            a.coords[i - 1][1] + t * (a.coords[i][1] - a.coords[i - 1][1]),
          ];
          break;
        }
      }
      a.marker.setLatLng(pos);
    }
    this.onSimTick?.(this.simTime, this.maxTime, arrived, this.actors.length, this.playing);
  }
}
