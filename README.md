# Dhaka Emergency Resource Allocation & Routing Simulation (CSP)

An ultra-fast **60 FPS interactive web application** built with **TypeScript, Vite, and Leaflet (HTML5 Canvas)** on top of the real **Central Dhaka OpenStreetMap road network** (`11,547` nodes, `26,752` directed edges), solving simultaneous multi-emergency dispatch as a formal **Constraint Satisfaction Problem (CSP)**.

## Key Features
- **Instant Client-Side Performance (Zero Server Lag):** Binary-heap TypedArray Dijkstra routing, AC-3 preprocessing, all 3 CSP solvers, and 60 FPS Canvas map rendering run natively in the browser (`< 1 ms` per click, `0.2–0.7 ms` solver runtimes).
- **Framed Dhaka Coverage Box & Top Boundary Banner:**
  - Shows exact **South → North** and **West → East** Dhaka neighborhood bounds, coordinates, km span, area (`km²`), active nodes, roads, and base stations.
  - Supports **Expanded Central Dhaka (11,547 nodes)**, **Compact Core (~3,125 nodes)**, and **Custom 4-Side N/S/W/E Box Sliders**.
- **20 Real Dhaka Base Stations:** 8 Hospitals (`H1–H8`), 6 Fire Service Centers (`FS1–FS6`), and 6 Police Stations (`P1–P6`) with live capacity badges and a full Station Directory.
- **Full Manual Direct-on-Map Control:**
  - Click anywhere inside the blue Dhaka box to place multiple simultaneous emergencies (**Fire, Flood, Crime, Medical Emergency, Road Accident**), add/move/edit/delete stations, or click roads to **Block / Unblock** them (red dashed).
  - Also supports searching named Dhaka roads/places for 1-click placement.
- **Genuine CSP Algorithms & Independent Validator:**
  - **Stage A Unary + Stage B Queue-Based AC-3 (`REVISE`) + Stage C Global Feasibility Checks** (`src/csp/ac3.ts`)
  - **Backtracking Search**, **Conflict-Directed Backjumping (CBJ)** with conflict sets & non-chronological jumps, and **Local Search (Min-Conflicts)** with seeded RNG & random restarts (`src/csp/solvers.ts`)
  - **Independent Solution Validator** (`src/csp/cspCore.ts`) verifying every path, unblocked edge, deadline, shared capacity, and cumulative budget
- **Live On-Map Simultaneous Dispatch Simulation:** Watch all allocated vehicles (`🚑`, `🚒`, `🛟`, `🚓`) glide smoothly along their exact Dijkstra routes simultaneously with Start/Pause/Reset/Speed controls.

## Local Development & Tests
```bash
npm install
npm test        # Runs automated CSP, AC-3, CBJ, Local Search & Dhaka graph tests
npm run dev     # Starts local dev server
npm run build   # Type-checks and builds production bundle in dist/
```

## Deploy on Vercel
Configured with `vercel.json` (`framework: "vite"`, `buildCommand: "npm run build"`, `outputDirectory: "dist"`). Connect the GitHub repo `tamalkantisarker/dhaka-routing-ai` in Vercel for automatic deployments on every push to `main`.
