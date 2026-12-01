"""
models.py — Core data structures for Emergency Resource Allocation CSP.

Defines stations, emergencies, routing results, formal CSP variables/domains,
preprocessing logs, solver metrics, and independent validation outputs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple


class SolverStatus(Enum):
    NOT_STARTED = "Not Started"
    RUNNING = "Running"
    SOLVED = "Feasible Solution Found"
    PROVEN_INFEASIBLE = "Proven Infeasible"
    SEARCH_LIMIT_REACHED = "Search Limit Reached"
    NO_SOLUTION_WITHIN_LIMIT = "No Feasible Solution Found Within Limit"
    INVALID_SCENARIO = "Invalid Scenario"


@dataclass
class Station:
    """An emergency resource station located at a fixed graph node."""
    station_id: str
    name: str
    node_id: int
    station_type: str                     # "Hospital", "Police Station", "Fire Service Center"
    capacities: Dict[str, int]            # resource_type -> total units available
    base_cost: Dict[str, float]           # resource_type -> base dispatch cost
    cost_per_km: Dict[str, float]         # resource_type -> cost per km

    def provides(self, resource_type: str) -> bool:
        return resource_type in self.capacities

    def capacity_of(self, resource_type: str) -> int:
        return int(self.capacities.get(resource_type, 0))

    def dispatch_cost(self, resource_type: str, distance_km: float) -> float:
        base = float(self.base_cost.get(resource_type, 0.0))
        per_km = float(self.cost_per_km.get(resource_type, 0.0))
        return round(base + distance_km * per_km, 2)


@dataclass
class Emergency:
    """An active emergency event located at a graph node."""
    emergency_id: str
    name: str
    node_id: int
    emergency_type: str                   # "Fire", "Flood", "Crime", "Medical Emergency", "Road Accident"
    requirements: Dict[str, int]          # resource_type -> required unit count (>= 0)
    max_time_min: float                   # maximum allowed response time (minutes)
    max_budget: float                     # maximum cumulative dispatch budget

    def total_units_required(self) -> int:
        return sum(max(0, int(qty)) for qty in self.requirements.values())


@dataclass
class RouteInfo:
    """Shortest travel-time path from one station to one emergency node."""
    station_id: str
    emergency_id: str
    reachable: bool
    distance_km: float = float("inf")
    travel_time_min: float = float("inf")
    edge_ids: List[int] = field(default_factory=list)
    node_path: List[int] = field(default_factory=list)


@dataclass
class DomainValue:
    """One candidate station assignment in a CSP variable's domain."""
    station_id: str
    station_name: str
    resource_type: str
    reachable: bool
    distance_km: float
    travel_time_min: float
    dispatch_cost: float
    edge_ids: List[int] = field(default_factory=list)
    node_path: List[int] = field(default_factory=list)


@dataclass
class CSPVariable:
    """One required resource unit for a specific emergency."""
    var_id: str
    emergency_id: str
    emergency_name: str
    emergency_type: str
    resource_type: str
    unit_index: int                       # 1-based index within (emergency, resource_type)
    max_time_min: float
    emergency_budget: float


@dataclass
class CSPProblem:
    """Formal CSP = (X, D, C) for simultaneous emergency resource allocation."""
    variables: List[CSPVariable]
    var_map: Dict[str, CSPVariable]
    domains: Dict[str, List[DomainValue]]             # var_id -> ordered list of DomainValue
    stations: Dict[str, Station]
    emergencies: Dict[str, Emergency]
    domain_lookup: Dict[Tuple[str, str], DomainValue] # (var_id, station_id) -> DomainValue
    binary_neighbors: Dict[str, Set[str]]             # var_id -> neighboring var_ids with binary constraints


@dataclass
class PrunedEntry:
    """Record of one domain value removed during preprocessing."""
    var_id: str
    station_id: str
    station_name: str
    stage: str      # "Unary (Node Consistency)" | "AC-3 (Binary Arc)" | "Global Check"
    reason: str


@dataclass
class PreprocessingResult:
    """Complete record of Unary Filtering + AC-3 + Global Feasibility check."""
    original_domains: Dict[str, List[str]]
    after_unary_domains: Dict[str, List[str]]
    final_domains: Dict[str, List[str]]
    pruned_entries: List[PrunedEntry]
    arcs_processed: int
    revise_calls: int
    values_removed: int
    original_value_count: int
    final_value_count: int
    reduction_pct: float
    elapsed_ms: float
    infeasible: bool
    infeasible_reason: str = ""
    global_warnings: List[str] = field(default_factory=list)


@dataclass
class AllocationRow:
    """One resolved resource dispatch in a final solution."""
    var_id: str
    emergency_id: str
    emergency_name: str
    emergency_type: str
    resource_type: str
    station_id: str
    station_name: str
    distance_km: float
    travel_time_min: float
    dispatch_cost: float
    edge_ids: List[int]
    node_path: List[int]


@dataclass
class ValidationResult:
    """Output of the independent solution validator."""
    valid: bool
    errors: List[str]
    total_cost: float
    avg_response_time: float
    max_response_time: float
    remaining_capacities: Dict[str, Dict[str, int]]   # station_id -> {resource: remaining}


@dataclass
class SolverResult:
    """Unified result container for Backtracking, CBJ, and Min-Conflicts."""
    algorithm: str
    status: SolverStatus
    assignment: Dict[str, str]                        # var_id -> station_id
    allocations: List[AllocationRow]
    validation: Optional[ValidationResult]
    elapsed_ms: float
    constraint_checks: int
    search_nodes: Optional[int] = None
    backtracks: Optional[int] = None
    backjumps: Optional[int] = None
    jump_distances: List[int] = field(default_factory=list)
    conflict_set_updates: Optional[int] = None
    iterations: Optional[int] = None
    restarts: Optional[int] = None
    initial_conflicts: Optional[int] = None
    final_conflicts: Optional[int] = None
    trace: List[dict] = field(default_factory=list)
    diagnostic: str = ""
