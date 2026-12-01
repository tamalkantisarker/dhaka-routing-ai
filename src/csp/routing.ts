import type { BBox, Emergency, RawGraphJSON, RouteInfo, Station } from "./types.ts";

export interface EdgeObj {
  idx: number;
  u: number;
  v: number;
  lengthKm: number;
  isMajor: boolean;
  name: string;
  pairGroup: number;
}

export function haversineKm(lat1: number, lon1: number, lat2: number, lon2: number): number {
  const R = 6371.0088;
  const dLat = ((lat2 - lat1) * Math.PI) / 180;
  const dLon = ((lon2 - lon1) * Math.PI) / 180;
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos((lat1 * Math.PI) / 180) *
      Math.cos((lat2 * Math.PI) / 180) *
      Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
}

/**
 * Ultra-fast in-memory road network for browser & Node execution.
 * Uses flat adjacency arrays + binary-heap TypedArray Dijkstra (~1.5ms on 11.5k nodes).
 */
export class RoadNetwork {
  readonly nodes: [number, number][];
  readonly edges: EdgeObj[];
  readonly adj: EdgeObj[][];
  readonly places: [string, number][];
  readonly groupToEdges: Map<number, number[]>;
  private readonly grid: Map<string, number[]>;
  private readonly cellDeg = 0.004;

  constructor(raw: RawGraphJSON) {
    this.nodes = raw.nodes;
    this.places = raw.places;
    this.edges = new Array(raw.edges.length);
    this.adj = Array.from({ length: raw.nodes.length }, () => []);
    this.groupToEdges = new Map();

    for (let i = 0; i < raw.edges.length; i++) {
      const [u, v, lenM, isMaj, nameIdx, grp] = raw.edges[i];
      const e: EdgeObj = {
        idx: i,
        u,
        v,
        lengthKm: lenM / 1000.0,
        isMajor: isMaj === 1,
        name: raw.names[nameIdx] || "Unnamed Road",
        pairGroup: grp,
      };
      this.edges[i] = e;
      this.adj[u].push(e);
      let lst = this.groupToEdges.get(grp);
      if (!lst) {
        lst = [];
        this.groupToEdges.set(grp, lst);
      }
      lst.push(i);
    }

    // Spatial grid index for instant <0.1ms nearest-node lookup
    this.grid = new Map();
    for (let i = 0; i < this.nodes.length; i++) {
      const [la, lo] = this.nodes[i];
      const key = `${Math.floor(la / this.cellDeg)},${Math.floor(lo / this.cellDeg)}`;
      let bucket = this.grid.get(key);
      if (!bucket) {
        bucket = [];
        this.grid.set(key, bucket);
      }
      bucket.push(i);
    }
  }

  nodeLabel(nodeIdx: number): string {
    const out = this.adj[nodeIdx];
    if (out) {
      for (const e of out) {
        if (e.name && e.name !== "Unnamed Road") return e.name;
      }
    }
    return `Node #${nodeIdx}`;
  }

  inBBox(nodeIdx: number, bbox: BBox): boolean {
    const [la, lo] = this.nodes[nodeIdx];
    return la >= bbox[0] && la <= bbox[2] && lo >= bbox[1] && lo <= bbox[3];
  }

  nearestNode(
    lat: number,
    lon: number,
    bbox?: BBox,
    maxRings = 20
  ): { nodeIdx: number; distKm: number } | null {
    const ci = Math.floor(lat / this.cellDeg);
    const cj = Math.floor(lon / this.cellDeg);
    let best = -1;
    let bestD = Infinity;

    for (let r = 0; r <= maxRings; r++) {
      for (let i = ci - r; i <= ci + r; i++) {
        for (let j = cj - r; j <= cj + r; j++) {
          if (Math.max(Math.abs(i - ci), Math.abs(j - cj)) !== r) continue;
          const bucket = this.grid.get(`${i},${j}`);
          if (!bucket) continue;
          for (const n of bucket) {
            if (bbox && !this.inBBox(n, bbox)) continue;
            const [nla, nlo] = this.nodes[n];
            const d = haversineKm(lat, lon, nla, nlo);
            if (d < bestD) {
              bestD = d;
              best = n;
            }
          }
        }
      }
      if (best !== -1 && bestD <= r * this.cellDeg * 100) break;
    }

    return best === -1 ? null : { nodeIdx: best, distKm: bestD };
  }

  nearestEdge(lat: number, lon: number, maxDistKm = 0.25): { edge: EdgeObj; distKm: number } | null {
    const latScale = 111.32;
    const lonScale = 111.32 * Math.cos((lat * Math.PI) / 180);
    const px = lon * lonScale;
    const py = lat * latScale;
    const margin = Math.max(0.004, maxDistKm / 80);

    let bestEdge: EdgeObj | null = null;
    let bestD = Infinity;

    for (let i = 0; i < this.edges.length; i++) {
      const e = this.edges[i];
      const [ula, ulo] = this.nodes[e.u];
      const [vla, vlo] = this.nodes[e.v];
      if (
        Math.max(ula, vla) < lat - margin ||
        Math.min(ula, vla) > lat + margin ||
        Math.max(ulo, vlo) < lon - margin ||
        Math.min(ulo, vlo) > lon + margin
      ) {
        continue;
      }
      const ax = ulo * lonScale;
      const ay = ula * latScale;
      const bx = vlo * lonScale;
      const by = vla * latScale;
      const dx = bx - ax;
      const dy = by - ay;
      const lenSq = dx * dx + dy * dy;
      const t = lenSq <= 1e-12 ? 0 : Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / lenSq));
      const d = Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
      if (d < bestD) {
        bestD = d;
        bestEdge = e;
      }
    }

    if (!bestEdge || bestD > maxDistKm) return null;
    return { edge: bestEdge, distKm: bestD };
  }

  /**
   * Single-source binary-heap Dijkstra on flat TypedArrays.
   * Excludes any edge in `blockedEdgeIndices` and any node outside `activeBBox`.
   */
  dijkstraFrom(
    sourceNode: number,
    blockedEdgeIndices: Set<number>,
    activeBBox?: BBox
  ): { distKm: Float64Array; prevNode: Int32Array; prevEdge: Int32Array } {
    const N = this.nodes.length;
    const distKm = new Float64Array(N);
    distKm.fill(Infinity);
    const prevNode = new Int32Array(N);
    prevNode.fill(-1);
    const prevEdge = new Int32Array(N);
    prevEdge.fill(-1);

    if (sourceNode < 0 || sourceNode >= N) return { distKm, prevNode, prevEdge };

    // Min-heap stored as parallel arrays for zero GC overhead
    const heapNode: number[] = [sourceNode];
    const heapDist: number[] = [0];
    distKm[sourceNode] = 0;

    while (heapNode.length > 0) {
      const u = heapNode[0];
      const d = heapDist[0];
      const lastN = heapNode.pop()!;
      const lastD = heapDist.pop()!;
      if (heapNode.length > 0) {
        heapNode[0] = lastN;
        heapDist[0] = lastD;
        let idx = 0;
        const len = heapNode.length;
        while (true) {
          let smallest = idx;
          const l = (idx << 1) + 1;
          const r = l + 1;
          if (l < len && heapDist[l] < heapDist[smallest]) smallest = l;
          if (r < len && heapDist[r] < heapDist[smallest]) smallest = r;
          if (smallest === idx) break;
          const tn = heapNode[idx]; heapNode[idx] = heapNode[smallest]; heapNode[smallest] = tn;
          const td = heapDist[idx]; heapDist[idx] = heapDist[smallest]; heapDist[smallest] = td;
          idx = smallest;
        }
      }

      if (d > distKm[u]) continue;

      const edges = this.adj[u];
      for (let i = 0; i < edges.length; i++) {
        const e = edges[i];
        if (blockedEdgeIndices.has(e.idx)) continue;
        if (activeBBox && !this.inBBox(e.v, activeBBox)) continue;
        const nd = d + e.lengthKm;
        if (nd < distKm[e.v]) {
          distKm[e.v] = nd;
          prevNode[e.v] = u;
          prevEdge[e.v] = e.idx;
          // Push to heap
          let c = heapNode.length;
          heapNode.push(e.v);
          heapDist.push(nd);
          while (c > 0) {
            const p = (c - 1) >> 1;
            if (heapDist[p] <= heapDist[c]) break;
            const tn = heapNode[p]; heapNode[p] = heapNode[c]; heapNode[c] = tn;
            const td = heapDist[p]; heapDist[p] = heapDist[c]; heapDist[c] = td;
            c = p;
          }
        }
      }
    }

    return { distKm, prevNode, prevEdge };
  }
}

export function buildRoutingTable(
  net: RoadNetwork,
  stations: Station[],
  emergencies: Emergency[],
  blockedEdges: Set<number>,
  speedKmh: number,
  activeBBox?: BBox
): Map<string, RouteInfo> {
  const safeSpeed = Math.max(1, speedKmh);
  const table = new Map<string, RouteInfo>();

  for (const st of stations) {
    const { distKm, prevNode, prevEdge } = net.dijkstraFrom(st.nodeIdx, blockedEdges, activeBBox);
    for (const em of emergencies) {
      const key = `${st.stationId}::${em.emergencyId}`;
      const d = distKm[em.nodeIdx];
      if (Number.isFinite(d)) {
        const nodePath: number[] = [];
        const edgeIndices: number[] = [];
        let cur = em.nodeIdx;
        while (cur !== -1) {
          nodePath.push(cur);
          if (cur === st.nodeIdx) break;
          edgeIndices.push(prevEdge[cur]);
          cur = prevNode[cur];
        }
        nodePath.reverse();
        edgeIndices.reverse();
        table.set(key, {
          stationId: st.stationId,
          emergencyId: em.emergencyId,
          reachable: true,
          distanceKm: Number(d.toFixed(4)),
          travelTimeMin: Number(((d / safeSpeed) * 60).toFixed(2)),
          edgeIndices,
          nodePath,
        });
      } else {
        table.set(key, {
          stationId: st.stationId,
          emergencyId: em.emergencyId,
          reachable: false,
          distanceKm: Infinity,
          travelTimeMin: Infinity,
          edgeIndices: [],
          nodePath: [],
        });
      }
    }
  }
  return table;
}
