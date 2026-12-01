export type ResourceType = "Ambulance" | "Fire Brigade" | "Rescue Team" | "Police Car";
export type StationType = "Hospital" | "Police Station" | "Fire Service Center";
export type EmergencyType = "Fire" | "Flood" | "Crime" | "Medical Emergency" | "Road Accident";

export type BBox = [number, number, number, number]; // [minLat, minLon, maxLat, maxLon]

export interface RawGraphJSON {
  bbox: BBox;
  nodes: [number, number][]; // [lat, lon]
  edges: [number, number, number, number, number, number][]; // [u, v, length_m, is_major, nameIdx, pairGroup]
  names: string[];
  places: [string, number][]; // [label, nodeIdx]
}

export interface Station {
  stationId: string;
  name: string;
  nodeIdx: number;
  stationType: StationType;
  capacities: Partial<Record<ResourceType, number>>;
  baseCost: Partial<Record<ResourceType, number>>;
  costPerKm: Partial<Record<ResourceType, number>>;
}

export interface Emergency {
  emergencyId: string;
  name: string;
  nodeIdx: number;
  emergencyType: EmergencyType;
  requirements: Partial<Record<ResourceType, number>>;
  maxTimeMin: number;
  maxBudget: number;
}

export interface RouteInfo {
  stationId: string;
  emergencyId: string;
  reachable: boolean;
  distanceKm: number;
  travelTimeMin: number;
  edgeIndices: number[];
  nodePath: number[];
}

export interface DomainValue {
  stationId: string;
  stationName: string;
  resourceType: ResourceType;
  reachable: boolean;
  distanceKm: number;
  travelTimeMin: number;
  dispatchCost: number;
  edgeIndices: number[];
  nodePath: number[];
}

export interface CSPVariable {
  varId: string;
  emergencyId: string;
  emergencyName: string;
  emergencyType: EmergencyType;
  resourceType: ResourceType;
  unitIndex: number;
  maxTimeMin: number;
  emergencyBudget: number;
}

export interface CSPProblem {
  variables: CSPVariable[];
  varMap: Map<string, CSPVariable>;
  domains: Map<string, DomainValue[]>;
  stations: Map<string, Station>;
  emergencies: Map<string, Emergency>;
  domainLookup: Map<string, DomainValue>; // `${varId}::${stationId}`
  binaryNeighbors: Map<string, Set<string>>;
}

export interface PrunedEntry {
  varId: string;
  stationId: string;
  stationName: string;
  stage: "Unary (Node Consistency)" | "AC-3 (Binary Arc)" | "Global Check";
  reason: string;
}

export interface PreprocessingResult {
  originalDomains: Record<string, string[]>;
  afterUnaryDomains: Record<string, string[]>;
  finalDomains: Record<string, string[]>;
  prunedEntries: PrunedEntry[];
  arcsProcessed: number;
  reviseCalls: number;
  valuesRemoved: number;
  originalValueCount: number;
  finalValueCount: number;
  reductionPct: number;
  elapsedMs: number;
  infeasible: boolean;
  infeasibleReason: string;
  globalWarnings: string[];
}

export type SolverStatus =
  | "Feasible Solution Found"
  | "Proven Infeasible"
  | "Search Limit Reached"
  | "No Feasible Solution Found Within Limit"
  | "Invalid Scenario";

export interface AllocationRow {
  varId: string;
  emergencyId: string;
  emergencyName: string;
  emergencyType: EmergencyType;
  resourceType: ResourceType;
  stationId: string;
  stationName: string;
  distanceKm: number;
  travelTimeMin: number;
  dispatchCost: number;
  edgeIndices: number[];
  nodePath: number[];
}

export interface ValidationResult {
  valid: boolean;
  errors: string[];
  totalCost: number;
  avgResponseTime: number;
  maxResponseTime: number;
  remainingCapacities: Record<string, Partial<Record<ResourceType, number>>>;
}

export interface TraceEvent {
  step: number;
  action: string;
  variable: string;
  station: string;
  detail: string;
}

export interface SolverResult {
  algorithm: string;
  status: SolverStatus;
  assignment: Record<string, string>;
  allocations: AllocationRow[];
  validation: ValidationResult | null;
  elapsedMs: number;
  constraintChecks: number;
  searchNodes: number | null;
  backtracks: number | null;
  backjumps: number | null;
  jumpDistances: number[];
  conflictSetUpdates: number | null;
  iterations: number | null;
  restarts: number | null;
  initialConflicts: number | null;
  finalConflicts: number | null;
  trace: TraceEvent[];
  diagnostic: string;
}
