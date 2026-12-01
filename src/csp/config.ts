import type { BBox, EmergencyType, ResourceType, StationType } from "./types.ts";

export const DEFAULT_BBOX: BBox = [23.710, 90.365, 23.780, 90.435];
export const COMPACT_BBOX: BBox = [23.725, 90.390, 23.760, 90.425];
export const DEFAULT_SPEED_KMH = 30.0;
export const DEFAULT_SEED = 1234;

export const RESOURCE_TYPES: ResourceType[] = [
  "Ambulance",
  "Fire Brigade",
  "Rescue Team",
  "Police Car",
];

export const RESOURCE_COLORS: Record<ResourceType, string> = {
  "Ambulance": "#22c55e",
  "Police Car": "#3b82f6",
  "Fire Brigade": "#ef4444",
  "Rescue Team": "#f97316",
};

export const RESOURCE_ICONS: Record<ResourceType, string> = {
  "Ambulance": "🚑",
  "Fire Brigade": "🚒",
  "Rescue Team": "🛟",
  "Police Car": "🚓",
};

export const STATION_CONFIG: Record<
  StationType,
  {
    icon: string;
    color: string;
    resources: ResourceType[];
    defaultCapacities: Partial<Record<ResourceType, number>>;
    defaultBaseCost: Partial<Record<ResourceType, number>>;
    defaultCostPerKm: Partial<Record<ResourceType, number>>;
  }
> = {
  "Hospital": {
    icon: "🏥",
    color: "#16a34a",
    resources: ["Ambulance"],
    defaultCapacities: { "Ambulance": 2 },
    defaultBaseCost: { "Ambulance": 400 },
    defaultCostPerKm: { "Ambulance": 150 },
  },
  "Police Station": {
    icon: "🚔",
    color: "#2563eb",
    resources: ["Police Car"],
    defaultCapacities: { "Police Car": 2 },
    defaultBaseCost: { "Police Car": 300 },
    defaultCostPerKm: { "Police Car": 120 },
  },
  "Fire Service Center": {
    icon: "🚒",
    color: "#dc2626",
    resources: ["Fire Brigade", "Rescue Team"],
    defaultCapacities: { "Fire Brigade": 2, "Rescue Team": 2 },
    defaultBaseCost: { "Fire Brigade": 600, "Rescue Team": 500 },
    defaultCostPerKm: { "Fire Brigade": 200, "Rescue Team": 180 },
  },
};

export const EMERGENCY_CONFIG: Record<
  EmergencyType,
  {
    icon: string;
    color: string;
    defaultRequirements: Partial<Record<ResourceType, number>>;
    defaultMaxTimeMin: number;
    defaultMaxBudget: number;
  }
> = {
  "Fire": {
    icon: "🔥",
    color: "#dc2626",
    defaultRequirements: { "Fire Brigade": 2, "Ambulance": 1, "Rescue Team": 1 },
    defaultMaxTimeMin: 12,
    defaultMaxBudget: 5000,
  },
  "Flood": {
    icon: "🌊",
    color: "#0284c7",
    defaultRequirements: { "Rescue Team": 2, "Ambulance": 1 },
    defaultMaxTimeMin: 15,
    defaultMaxBudget: 4000,
  },
  "Crime": {
    icon: "🚨",
    color: "#1d4ed8",
    defaultRequirements: { "Police Car": 2 },
    defaultMaxTimeMin: 10,
    defaultMaxBudget: 2500,
  },
  "Medical Emergency": {
    icon: "🩺",
    color: "#15803d",
    defaultRequirements: { "Ambulance": 1 },
    defaultMaxTimeMin: 10,
    defaultMaxBudget: 2000,
  },
  "Road Accident": {
    icon: "💥",
    color: "#ea580c",
    defaultRequirements: { "Ambulance": 2, "Police Car": 1 },
    defaultMaxTimeMin: 12,
    defaultMaxBudget: 3500,
  },
};

export interface StationAnchor {
  id: string;
  name: string;
  shortName: string;
  type: StationType;
  lat: number;
  lon: number;
  caps: Partial<Record<ResourceType, number>>;
}

export const DEFAULT_STATION_ANCHORS: StationAnchor[] = [
  // 8 Hospitals
  { id: "H1", name: "DMCH (Bakshibazar)", shortName: "DMCH", type: "Hospital", lat: 23.7260, lon: 90.3976, caps: { "Ambulance": 3 } },
  { id: "H2", name: "BIRDEM Hospital (Shahbagh)", shortName: "BIRDEM", type: "Hospital", lat: 23.7392, lon: 90.3965, caps: { "Ambulance": 2 } },
  { id: "H3", name: "Square Hospital (Panthapath)", shortName: "Square", type: "Hospital", lat: 23.7529, lon: 90.3816, caps: { "Ambulance": 2 } },
  { id: "H4", name: "LabAid Hospital (Dhanmondi)", shortName: "LabAid", type: "Hospital", lat: 23.7418, lon: 90.3828, caps: { "Ambulance": 2 } },
  { id: "H5", name: "Mitford Hospital (Old Dhaka)", shortName: "Mitford", type: "Hospital", lat: 23.7128, lon: 90.4012, caps: { "Ambulance": 2 } },
  { id: "H6", name: "Holy Family (Moghbazar)", shortName: "Holy Family", type: "Hospital", lat: 23.7465, lon: 90.4045, caps: { "Ambulance": 2 } },
  { id: "H7", name: "Khilgaon General Hospital", shortName: "Khilgaon", type: "Hospital", lat: 23.7485, lon: 90.4275, caps: { "Ambulance": 2 } },
  { id: "H8", name: "Suhrawardy Hosp (Agargaon)", shortName: "Suhrawardy", type: "Hospital", lat: 23.7688, lon: 90.3715, caps: { "Ambulance": 2 } },
  // 6 Fire Service Centers
  { id: "FS1", name: "Siddikbazar Fire HQ", shortName: "Siddikbazar", type: "Fire Service Center", lat: 23.7245, lon: 90.4085, caps: { "Fire Brigade": 3, "Rescue Team": 2 } },
  { id: "FS2", name: "Palashi Fire Station", shortName: "Palashi", type: "Fire Service Center", lat: 23.7272, lon: 90.3905, caps: { "Fire Brigade": 2, "Rescue Team": 2 } },
  { id: "FS3", name: "Tejgaon Fire Station", shortName: "Tejgaon", type: "Fire Service Center", lat: 23.7615, lon: 90.3985, caps: { "Fire Brigade": 2, "Rescue Team": 2 } },
  { id: "FS4", name: "Mohammadpur Fire Station", shortName: "Mohammadpur", type: "Fire Service Center", lat: 23.7595, lon: 90.3680, caps: { "Fire Brigade": 2, "Rescue Team": 2 } },
  { id: "FS5", name: "Khilgaon Fire Center", shortName: "Khilgaon FS", type: "Fire Service Center", lat: 23.7515, lon: 90.4215, caps: { "Fire Brigade": 2, "Rescue Team": 2 } },
  { id: "FS6", name: "Sadarghat Fire Station", shortName: "Sadarghat", type: "Fire Service Center", lat: 23.7135, lon: 90.4155, caps: { "Fire Brigade": 2, "Rescue Team": 1 } },
  // 6 Police Stations
  { id: "P1", name: "Ramna Model Police Stn", shortName: "Ramna", type: "Police Station", lat: 23.7435, lon: 90.4075, caps: { "Police Car": 2 } },
  { id: "P2", name: "Motijheel Police Station", shortName: "Motijheel", type: "Police Station", lat: 23.7315, lon: 90.4185, caps: { "Police Car": 2 } },
  { id: "P3", name: "Dhanmondi Police Station", shortName: "Dhanmondi", type: "Police Station", lat: 23.7445, lon: 90.3775, caps: { "Police Car": 2 } },
  { id: "P4", name: "Tejgaon Police (Farmgate)", shortName: "Farmgate", type: "Police Station", lat: 23.7575, lon: 90.3885, caps: { "Police Car": 2 } },
  { id: "P5", name: "Lalbagh Police Station", shortName: "Lalbagh", type: "Police Station", lat: 23.7205, lon: 90.3855, caps: { "Police Car": 2 } },
  { id: "P6", name: "Rampura Police Station", shortName: "Rampura", type: "Police Station", lat: 23.7625, lon: 90.4220, caps: { "Police Car": 2 } },
];

const DHAKA_AREAS: [string, number, number][] = [
  ["Old Dhaka / Sadarghat", 23.7085, 90.4080],
  ["Mitford / Old Dhaka", 23.7115, 90.3980],
  ["Kamrangirchar / Lalbagh South", 23.7140, 90.3760],
  ["Jatrabari / Sayedabad", 23.7105, 90.4330],
  ["Lalbagh / Azimpur", 23.7225, 90.3865],
  ["Shahbagh / Dhaka University", 23.7350, 90.3955],
  ["Motijheel / Paltan", 23.7330, 90.4165],
  ["Hazaribagh / Rayerbazar", 23.7360, 90.3655],
  ["Dhanmondi", 23.7460, 90.3770],
  ["Ramna / Moghbazar", 23.7465, 90.4055],
  ["Khilgaon / Basabo", 23.7460, 90.4295],
  ["Mugda / Maniknagar", 23.7320, 90.4335],
  ["Mohammadpur", 23.7595, 90.3655],
  ["Farmgate / Karwan Bazar", 23.7545, 90.3915],
  ["Tejgaon", 23.7625, 90.3995],
  ["Rampura / Banasree", 23.7635, 90.4275],
  ["Agargaon / Sher-e-Bangla Nagar", 23.7755, 90.3755],
  ["Mohakhali / Gulshan-1 South", 23.7790, 90.4055],
  ["Middle Badda / Hatirjheel", 23.7795, 90.4255],
];

export function nearestDhakaArea(lat: number, lon: number): string {
  let best = "Central Dhaka";
  let bestD2 = Infinity;
  for (const [name, ala, alo] of DHAKA_AREAS) {
    const d2 = (lat - ala) ** 2 + (lon - alo) ** 2;
    if (d2 < bestD2) {
      bestD2 = d2;
      best = name;
    }
  }
  return best;
}

export function describeBBox(bbox: BBox) {
  const [minLat, minLon, maxLat, maxLon] = bbox;
  const midLat = 0.5 * (minLat + maxLat);
  const midLon = 0.5 * (minLon + maxLon);
  const heightKm = (maxLat - minLat) * 111.32;
  const widthKm = (maxLon - minLon) * 111.32 * Math.cos((midLat * Math.PI) / 180);
  return {
    minLat,
    minLon,
    maxLat,
    maxLon,
    northArea: nearestDhakaArea(maxLat, midLon),
    southArea: nearestDhakaArea(minLat, midLon),
    westArea: nearestDhakaArea(midLat, minLon),
    eastArea: nearestDhakaArea(midLat, maxLon),
    widthKm: Number(widthKm.toFixed(2)),
    heightKm: Number(heightKm.toFixed(2)),
    areaKm2: Number((widthKm * heightKm).toFixed(1)),
  };
}
