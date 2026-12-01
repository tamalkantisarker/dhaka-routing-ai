import { DEFAULT_STATION_ANCHORS, EMERGENCY_CONFIG, STATION_CONFIG } from "./config.ts";
import type { RoadNetwork } from "./routing.ts";
import type { BBox, Emergency, EmergencyType, Station } from "./types.ts";

export function createDefaultStations(net: RoadNetwork, activeBBox?: BBox): Station[] {
  const stations: Station[] = [];
  const usedNodes = new Set<number>();
  for (const a of DEFAULT_STATION_ANCHORS) {
    if (activeBBox) {
      if (a.lat < activeBBox[0] || a.lat > activeBBox[2] || a.lon < activeBBox[1] || a.lon > activeBBox[3]) {
        continue;
      }
    }
    const found = net.nearestNode(a.lat, a.lon, activeBBox);
    if (!found || found.distKm > 0.4 || usedNodes.has(found.nodeIdx)) continue;
    usedNodes.add(found.nodeIdx);
    const cfg = STATION_CONFIG[a.type];
    stations.push({
      stationId: a.id,
      name: a.name,
      nodeIdx: found.nodeIdx,
      stationType: a.type,
      capacities: { ...a.caps },
      baseCost: { ...cfg.defaultBaseCost },
      costPerKm: { ...cfg.defaultCostPerKm },
    });
  }
  return stations;
}

export const DEMO_SCENARIOS = [
  "Easy — 3 Simultaneous Emergencies",
  "Challenging — 5 Emergencies + Blocked Roads + Shared Capacity",
  "CBJ Showcase — Non-Chronological Backjump",
  "Infeasible — Demand Exceeds Total Fleet Capacity",
] as const;

export function loadDemoScenario(
  name: string,
  net: RoadNetwork,
  activeBBox?: BBox
): { stations: Station[]; emergencies: Emergency[]; blockedEdges: Set<number>; description: string } {
  const stations = createDefaultStations(net, activeBBox);
  const blockedEdges = new Set<number>();

  const snap = (lat: number, lon: number) => net.nearestNode(lat, lon, activeBBox)?.nodeIdx ?? 0;

  if (name === DEMO_SCENARIOS[0]) {
    return {
      stations,
      blockedEdges,
      emergencies: [
        { emergencyId: "E1", name: "Fire @ Kakrail", nodeIdx: snap(23.7410, 90.4085), emergencyType: "Fire", requirements: { "Fire Brigade": 2, "Ambulance": 1 }, maxTimeMin: 15, maxBudget: 4500 },
        { emergencyId: "E2", name: "Crime @ Motijheel", nodeIdx: snap(23.7320, 90.4170), emergencyType: "Crime", requirements: { "Police Car": 2 }, maxTimeMin: 12, maxBudget: 2500 },
        { emergencyId: "E3", name: "Medical @ Dhanmondi", nodeIdx: snap(23.7450, 90.3820), emergencyType: "Medical Emergency", requirements: { "Ambulance": 1 }, maxTimeMin: 12, maxBudget: 2000 },
      ],
      description: "3 simultaneous emergencies across Kakrail, Motijheel, and Dhanmondi with ample capacities.",
    };
  }

  if (name === DEMO_SCENARIOS[1]) {
    for (const s of stations) {
      if (s.stationId === "H1" || s.stationId === "H2" || s.stationId === "H4") s.capacities["Ambulance"] = 1;
      if (s.stationId === "FS1" || s.stationId === "FS2") {
        s.capacities["Fire Brigade"] = 1;
        s.capacities["Rescue Team"] = 1;
      }
    }
    for (const [bla, blo] of [[23.7365, 90.3970], [23.7345, 90.4105]]) {
      const hit = net.nearestEdge(bla, blo, 0.3);
      if (hit) {
        for (const eIdx of net.groupToEdges.get(hit.edge.pairGroup) ?? [hit.edge.idx]) {
          blockedEdges.add(eIdx);
        }
      }
    }
    return {
      stations,
      blockedEdges,
      emergencies: [
        { emergencyId: "E1", name: "Fire @ Paltan", nodeIdx: snap(23.7355, 90.4120), emergencyType: "Fire", requirements: { "Fire Brigade": 2, "Ambulance": 1 }, maxTimeMin: 16, maxBudget: 4800 },
        { emergencyId: "E2", name: "Accident @ Shahbagh", nodeIdx: snap(23.7380, 90.3955), emergencyType: "Road Accident", requirements: { "Ambulance": 2, "Police Car": 1 }, maxTimeMin: 15, maxBudget: 4000 },
        { emergencyId: "E3", name: "Flood @ Segunbagicha", nodeIdx: snap(23.7340, 90.4055), emergencyType: "Flood", requirements: { "Rescue Team": 2 }, maxTimeMin: 18, maxBudget: 3800 },
        { emergencyId: "E4", name: "Fire @ Science Lab", nodeIdx: snap(23.7395, 90.3840), emergencyType: "Fire", requirements: { "Fire Brigade": 1, "Ambulance": 1 }, maxTimeMin: 15, maxBudget: 3500 },
        { emergencyId: "E5", name: "Crime @ Farmgate", nodeIdx: snap(23.7565, 90.3895), emergencyType: "Crime", requirements: { "Police Car": 2 }, maxTimeMin: 14, maxBudget: 2600 },
      ],
      description: "5 simultaneous emergencies competing for tightened Hospital & Fire capacities with 2 blocked road segments.",
    };
  }

  if (name === DEMO_SCENARIOS[2]) {
    for (const s of stations) {
      if (s.stationType === "Hospital") s.capacities["Ambulance"] = 2;
    }
    return {
      stations,
      blockedEdges,
      emergencies: [
        { emergencyId: "E1", name: "Medical @ Bangla Motor", nodeIdx: snap(23.7422, 90.3958), emergencyType: "Medical Emergency", requirements: { "Ambulance": 1 }, maxTimeMin: 14, maxBudget: 2500 },
        { emergencyId: "E2", name: "Medical @ Katabon", nodeIdx: snap(23.7372, 90.3942), emergencyType: "Medical Emergency", requirements: { "Ambulance": 1 }, maxTimeMin: 14, maxBudget: 2500 },
        { emergencyId: "E3", name: "Fire @ Motijheel (Unrelated)", nodeIdx: snap(23.7325, 90.4180), emergencyType: "Fire", requirements: { "Fire Brigade": 1, "Police Car": 1 }, maxTimeMin: 15, maxBudget: 3500 },
        { emergencyId: "E4", name: "Critical @ BIRDEM Gate", nodeIdx: snap(23.7392, 90.3965), emergencyType: "Medical Emergency", requirements: { "Ambulance": 1 }, maxTimeMin: 1.8, maxBudget: 2000 },
      ],
      description: "Demonstrates genuine Conflict-Directed Backjumping: E1 & E2 fill H2 (cap=2), E3 sits in between, and E4's 1.8m deadline forces H2. CBJ skips E3 and jumps directly back to E2!",
    };
  }

  // Infeasible
  let hSeen = 0;
  for (const s of stations) {
    if (s.stationType === "Hospital") {
      hSeen++;
      s.capacities["Ambulance"] = hSeen <= 3 ? 1 : 0;
    }
  }
  return {
    stations,
    blockedEdges,
    emergencies: [
      { emergencyId: "E1", name: "Major Pileup @ TSC", nodeIdx: snap(23.7328, 90.3955), emergencyType: "Road Accident", requirements: { "Ambulance": 3, "Police Car": 1 }, maxTimeMin: 14, maxBudget: 4500 },
      { emergencyId: "E2", name: "Factory Fire @ Motijheel", nodeIdx: snap(23.7310, 90.4175), emergencyType: "Fire", requirements: { "Ambulance": 2, "Fire Brigade": 2 }, maxTimeMin: 14, maxBudget: 5000 },
    ],
    description: "Infeasible: 5 Ambulances required simultaneously, but only 3 exist across all Hospitals.",
  };
}

export function generateRandomEmergencies(
  net: RoadNetwork,
  stations: Station[],
  count: number,
  seed: number,
  activeBBox?: BBox
): Emergency[] {
  let a = seed >>> 0;
  const rand = () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
  const stNodes = new Set(stations.map((s) => s.nodeIdx));
  const pool: number[] = [];
  for (let i = 0; i < net.nodes.length; i++) {
    if (stNodes.has(i)) continue;
    if (activeBBox && !net.inBBox(i, activeBBox)) continue;
    pool.push(i);
  }
  const etypes = Object.keys(EMERGENCY_CONFIG) as EmergencyType[];
  const out: Emergency[] = [];
  for (let i = 1; i <= count && pool.length > 0; i++) {
    const pickIdx = Math.floor(rand() * pool.length);
    const nid = pool.splice(pickIdx, 1)[0];
    const etype = etypes[Math.floor(rand() * etypes.length)];
    const cfg = EMERGENCY_CONFIG[etype];
    out.push({
      emergencyId: `E${i}`,
      name: `${etype} @ ${net.nodeLabel(nid).slice(0, 20)}`,
      nodeIdx: nid,
      emergencyType: etype,
      requirements: { ...cfg.defaultRequirements },
      maxTimeMin: cfg.defaultMaxTimeMin,
      maxBudget: cfg.defaultMaxBudget,
    });
  }
  return out;
}
