# Dhaka Emergency Resource Allocation & Routing Simulation (CSP)

An interactive **Emergency Resource Allocation and Routing Simulation** built on the real Central Dhaka OpenStreetMap road network (`3,125` nodes, `6,925` directed edges), solving simultaneous multi-emergency dispatch as a formal **Constraint Satisfaction Problem (CSP)**.

## Key Features
- **Exact Existing Map & Theme Reused:** Uses the bundled `data/dhaka_central_roads.osm` (`data/dhaka_graph_v5.pkl.gz`) Central Dhaka road network and preserves the clean light Streamlit + OpenStreetMap Folium design.
- **Full Manual Cursor-Based Map Control:**
  - **Place Emergency Mode:** Select Fire, Flood, Crime, Medical Emergency, or Road Accident and click anywhere on the map to place multiple simultaneous emergencies.
  - **Place Station Mode:** Add, relocate, or edit Hospitals, Police Stations, and Fire Service Centers (capacities, base dispatch cost, per-km cost).
  - **Block / Unblock Road Mode:** Click any road directly on the map to toggle it blocked (red dashed) and exclude it from Dijkstra routing.
  - **Inspect / Select Mode:** Click map markers to inspect, edit, relocate, or delete entities.
- **Simultaneous Multi-Emergency CSP Formulation:** All active emergencies on the map are solved together in one unified CSP (`CSP = (X, D, C)`):
  - **Variables (`X`):** One variable per required resource unit across all active emergencies.
  - **Domains (`D`):** Candidate stations providing that resource, ordered nearest-first by Dijkstra travel time (value-ordering heuristic, not a hard constraint).
  - **Hard Constraints (`C1–C6`):** Resource compatibility, unblocked reachability, response time deadline, global shared station capacity, cumulative emergency budget, and complete satisfaction.
- **Genuine Preprocessing & Three Independent Solvers:**
  1. **Unary Filtering + Queue-Based AC-3 (`ac3.py`):** Logs every pruned value with its exact stage and reason, clearly separated from global lower-bound checks.
  2. **Backtracking Search (`solvers.py`):** Recursive chronological backtracking with nearest-first ordering.
  3. **Conflict-Directed Backjumping (`solvers.py`):** Genuine CBJ with per-variable conflict sets that skips irrelevant variables on dead ends.
  4. **Local Search — Min-Conflicts (`solvers.py`):** Complete-assignment repair with nonnegative conflict scoring, random tie-breaking, seeded RNG, and random restarts.
- **Independent Solution Validator (`csp_core.py`):** Re-verifies every path, unblocked edge, deadline, shared capacity, and cumulative budget before marking any solution valid.
- **Simultaneous Dispatch Simulation (`simulation.py`):** Browser-side Leaflet animation player (`Start / Pause / Reset / Speed`) moving all allocated vehicles simultaneously from their stations to their assigned emergencies without affecting solver timing.

## Assumptions & Cost Model
- **Travel Time:** `Travel Time (min) = (Dijkstra Distance km / Speed km/h) × 60` (default urban emergency speed: `30 km/h`, configurable in the sidebar).
- **Dispatch Cost:** `Dispatch Cost = Base Dispatch Cost + (Travel Distance km × Cost per km)`.
- Resources travel simultaneously and independently; road congestion and vehicle reuse after arrival are out of scope.

## How to Run
```bash
cd C:\Users\USER\Downloads\dhaka-routing-ai
pip install -r requirements.txt
streamlit run app.py
```

## How to Run Automated Tests
```bash
python -c "import sys; sys.path.insert(0, '.'); import tests.test_csp_emergency as t; [getattr(t, n)() for n in sorted(dir(t)) if n.startswith('test_')]; print('ALL TESTS PASSED')"
```

## Project Structure
- `app.py` — Interactive Streamlit dashboard (cursor modes, entity editors, 5-tab CSP inspector, comparison view)
- `graph_data.py` — Original Dhaka OSM road graph loader & spatial index (preserved)
- `config.py` — Paths, Central Dhaka bounding box, resource/station/emergency defaults, route colors
- `models.py` — Dataclasses for stations, emergencies, CSP, preprocessing, solver results, and validation
- `routing.py` — Dijkstra shortest travel-time routing and cursor nearest-edge road blocking
- `csp_core.py` — Formal CSP builder, shared constraint checks, conflict scorer, and Independent Validator
- `ac3.py` — Stage A Unary filtering, Stage B genuine queue-based AC-3, Stage C global feasibility checks
- `solvers.py` — Backtracking, Conflict-Directed Backjumping (CBJ), Min-Conflicts Local Search, and Fair Comparison runner
- `demo_scenarios.py` — Fixed Dhaka base stations, 4 reproducible demo scenarios, and seeded random generator
- `visualizer.py` — Folium interactive map and Plotly comparison charts
- `simulation.py` — Self-contained simultaneous vehicle dispatch animation player
- `tests/test_csp_emergency.py` — Automated unit and real Dhaka graph integration tests
