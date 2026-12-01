import "./styles.css";
import { runPreprocessing } from "./csp/ac3.ts";
import {
  COMPACT_BBOX,
  DEFAULT_BBOX,
  DEFAULT_SEED,
  DEFAULT_SPEED_KMH,
  describeBBox,
  EMERGENCY_CONFIG,
  RESOURCE_COLORS,
  RESOURCE_ICONS,
  RESOURCE_TYPES,
  STATION_CONFIG,
} from "./csp/config.ts";
import { buildCSP, cloneCSP } from "./csp/cspCore.ts";
import {
  createDefaultStations,
  DEMO_SCENARIOS,
  generateRandomEmergencies,
  loadDemoScenario,
} from "./csp/demos.ts";
import { buildRoutingTable, haversineKm, RoadNetwork } from "./csp/routing.ts";
import {
  runAllAndCompare,
  solveBackjumping,
  solveBacktracking,
  solveMinConflicts,
} from "./csp/solvers.ts";
import type {
  BBox,
  CSPProblem,
  Emergency,
  EmergencyType,
  PreprocessingResult,
  RawGraphJSON,
  ResourceType,
  SolverResult,
  Station,
  StationType,
} from "./csp/types.ts";
import { MapController } from "./mapView.ts";

type CursorMode = "place_emergency" | "place_station" | "block_road" | "inspect";
type EditorTab = "emergencies" | "stations" | "roads";
type ResultTab = "csp" | "ac3" | "trace" | "alloc" | "compare";

interface AppState {
  net: RoadNetwork;
  mapCtrl: MapController;
  bboxScope: "expanded" | "compact" | "custom";
  activeBBox: BBox;
  stations: Station[];
  emergencies: Emergency[];
  blockedEdges: Set<number>;
  nextEmgNum: number;
  nextStNum: number;

  cursorMode: CursorMode;
  emgTypeToPlace: EmergencyType;
  stTypeToPlace: StationType;
  selectedEmergencyId: string | null;
  selectedStationId: string | null;
  relocating: { kind: "emergency" | "station"; id: string } | null;

  speedKmh: number;
  useMRV: boolean;
  lsMaxIter: number;
  lsMaxRestarts: number;
  lsSeed: number;
  showBox: boolean;
  showRoads: boolean;
  showNodes: boolean;
  showStationNames: boolean;

  editorTab: EditorTab;
  resultTab: ResultTab;
  activeSolverView: string | null;
  traceSolverView: string | null;

  csp: CSPProblem | null;
  prep: PreprocessingResult | null;
  results: Record<string, SolverResult>;
  flash: string;
}

const esc = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

async function boot() {
  const root = document.getElementById("app")!;
  root.innerHTML = `<div style="display:flex;height:100vh;align-items:center;justify-content:center;font-size:16px;color:#38bdf8;font-weight:700;">Loading Central Dhaka Road Network (11,547 nodes)…</div>`;

  const resp = await fetch("/dhaka_graph.json");
  const raw = (await resp.json()) as RawGraphJSON;
  const net = new RoadNetwork(raw);

  // Build static shell once; only lightweight DOM sub-regions re-render on state change
  root.innerHTML = `
  <div class="layout">
    <aside class="sidebar">
      <div>
        <h1>🚨 Dhaka Emergency CSP</h1>
        <div class="sub">Real Central Dhaka OSM Graph · 60 FPS Client Engine</div>
      </div>

      <div class="section">
        <div class="section-title">Dhaka Coverage Box</div>
        <select id="selScope">
          <option value="expanded">Expanded Central Dhaka (11,547 nodes)</option>
          <option value="compact">Compact Core Box (~3,125 nodes)</option>
          <option value="custom">Custom 4-Side Box (N/S/W/E)</option>
        </select>
        <div id="customBoxControls" style="display:none;flex-direction:column;gap:5px;">
          <div class="slider-row"><span>⬇ South Lat: <b id="lblS">23.710</b>°N</span><input id="slS" type="range" min="23.710" max="23.765" step="0.002" value="23.710" /></div>
          <div class="slider-row"><span>⬆ North Lat: <b id="lblN">23.780</b>°N</span><input id="slN" type="range" min="23.725" max="23.780" step="0.002" value="23.780" /></div>
          <div class="slider-row"><span>⬅ West Lon: <b id="lblW">90.365</b>°E</span><input id="slW" type="range" min="90.365" max="90.420" step="0.002" value="90.365" /></div>
          <div class="slider-row"><span>➡ East Lon: <b id="lblE">90.435</b>°E</span><input id="slE" type="range" min="90.380" max="90.435" step="0.002" value="90.435" /></div>
          <button id="btnApplyBox" class="primary">Apply Custom Box</button>
        </div>
      </div>

      <div class="section">
        <div class="section-title">1. CSP Solvers</div>
        <button id="btnAC3">✂️ Run AC-3 Preprocessing</button>
        <div class="btn-row">
          <button id="btnBT">Backtracking</button>
          <button id="btnCBJ">Backjumping</button>
        </div>
        <button id="btnLS">Local Search (Min-Conflicts)</button>
        <button id="btnRunAll" class="primary">▶ Run All &amp; Compare</button>
        <div class="btn-row">
          <button id="btnClearRes">Clear Results</button>
          <button id="btnReset">Reset Scenario</button>
        </div>
      </div>

      <div class="section">
        <div class="section-title">2. Demo &amp; Random Scenarios</div>
        <select id="selDemo">
          ${DEMO_SCENARIOS.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join("")}
        </select>
        <button id="btnLoadDemo">Load Demo Scenario</button>
        <div class="btn-row">
          <input id="inpRandCount" type="number" min="1" max="8" value="4" title="Emergency count" />
          <input id="inpRandSeed" type="number" min="0" max="99999" value="42" title="Random seed" />
        </div>
        <button id="btnRand">🎲 Generate Random Emergencies</button>
      </div>

      <div class="section">
        <div class="section-title">3. Routing &amp; Map Display</div>
        <div class="slider-row"><span>Vehicle Speed: <b id="lblSpeed">30</b> km/h</span><input id="slSpeed" type="range" min="15" max="60" step="5" value="30" /></div>
        <label class="chk"><input id="chkMRV" type="checkbox" /> Use MRV Ordering (BT &amp; CBJ)</label>
        <label class="chk"><input id="chkBox" type="checkbox" checked /> Show Dhaka Coverage Box</label>
        <label class="chk"><input id="chkNodes" type="checkbox" checked /> Show All Graph Nodes (Blue Dots)</label>
        <label class="chk"><input id="chkRoads" type="checkbox" checked /> Show Road Network Overlay</label>
        <label class="chk"><input id="chkStNames" type="checkbox" checked /> Show Station Names on Map</label>
        <div class="form-grid-3">
          <div class="field"><span>LS Iter</span><input id="inpLSIter" type="number" min="50" max="10000" value="1000" /></div>
          <div class="field"><span>Restarts</span><input id="inpLSRest" type="number" min="0" max="50" value="10" /></div>
          <div class="field"><span>Seed</span><input id="inpLSSeed" type="number" min="0" max="99999" value="${DEFAULT_SEED}" /></div>
        </div>
      </div>
    </aside>

    <main class="main">
      <div id="bboxBanner" class="bbox-banner"></div>

      <div class="toolbar">
        <div class="mode-group">
          <button class="mode-btn active-mode" data-mode="place_emergency">🚨 Place Emergency</button>
          <button class="mode-btn" data-mode="place_station">🏥 Place Station</button>
          <button class="mode-btn" data-mode="block_road">🚫 Block / Unblock Road</button>
          <button class="mode-btn" data-mode="inspect">🔍 Inspect / Select</button>
        </div>
        <div class="toolbar-right" id="toolbarRight"></div>
      </div>

      <div id="flashBar" class="flash-bar"></div>
      <div id="legendBar" class="legend-bar"></div>

      <div class="workspace-grid">
        <div class="map-card">
          <div id="simBar" class="sim-bar" style="display:none;">
            <button id="btnSimPlay" class="primary">▶ Start Simulation</button>
            <button id="btnSimReset">↺ Reset</button>
            <select id="selSimSpeed" style="width:72px;">
              <option value="0.5">0.5×</option>
              <option value="1" selected>1×</option>
              <option value="2">2×</option>
              <option value="4">4×</option>
            </select>
            <input id="simScrub" type="range" min="0" max="1000" value="0" />
            <span id="simClock" class="pill">0.0 / 0.0 min</span>
            <span id="simArrived" class="pill">Arrived: 0/0</span>
          </div>
          <div id="map"></div>
        </div>

        <div class="editor-card">
          <div class="tabs">
            <button class="tab-btn active" data-etab="emergencies">🚨 Emergencies</button>
            <button class="tab-btn" data-etab="stations">🏥 Stations</button>
            <button class="tab-btn" data-etab="roads">🚫 Roads</button>
          </div>
          <div id="editorBody"></div>
        </div>
      </div>

      <div class="results-card">
        <div class="tabs">
          <button class="tab-btn active" data-rtab="csp">📐 1. CSP Formulation</button>
          <button class="tab-btn" data-rtab="ac3">✂️ 2. AC-3 &amp; Preprocessing</button>
          <button class="tab-btn" data-rtab="trace">🔍 3. Execution Trace</button>
          <button class="tab-btn" data-rtab="alloc">📋 4. Allocation Results</button>
          <button class="tab-btn" data-rtab="compare">📊 5. Algorithm Comparison</button>
        </div>
        <div id="resultsBody"></div>
      </div>
    </main>
  </div>
  <datalist id="dhakaPlacesList">
    ${net.places.slice(0, 1200).map(([lbl]) => `<option value="${esc(lbl)}"></option>`).join("")}
  </datalist>
  `;

  const placeMap = new Map<string, number>(net.places);

  const state: AppState = {
    net,
    mapCtrl: null as unknown as MapController,
    bboxScope: "expanded",
    activeBBox: [...DEFAULT_BBOX],
    stations: createDefaultStations(net, DEFAULT_BBOX),
    emergencies: [],
    blockedEdges: new Set<number>(),
    nextEmgNum: 1,
    nextStNum: 21,

    cursorMode: "place_emergency",
    emgTypeToPlace: "Fire",
    stTypeToPlace: "Hospital",
    selectedEmergencyId: null,
    selectedStationId: null,
    relocating: null,

    speedKmh: DEFAULT_SPEED_KMH,
    useMRV: false,
    lsMaxIter: 1000,
    lsMaxRestarts: 10,
    lsSeed: DEFAULT_SEED,
    showBox: true,
    showRoads: true,
    showNodes: true,
    showStationNames: true,

    editorTab: "emergencies",
    resultTab: "csp",
    activeSolverView: null,
    traceSolverView: null,

    csp: null,
    prep: null,
    results: {},
    flash: "Click anywhere inside the blue Dhaka box to place Emergencies (Fire, Flood, Crime, Medical, Accident), or load a Demo Scenario!",
  };

  function invalidateResults(msg: string) {
    state.csp = null;
    state.prep = null;
    state.results = {};
    state.activeSolverView = null;
    state.traceSolverView = null;
    state.flash = msg;
    state.mapCtrl.setupSimulation(null, updateSimHUD);
    document.getElementById("simBar")!.style.display = "none";
  }

  function placeEmergencyAt(nodeIdx: number, etype: EmergencyType) {
    const cfg = EMERGENCY_CONFIG[etype];
    const eid = `E${state.nextEmgNum++}`;
    const road = net.nodeLabel(nodeIdx);
    state.emergencies.push({
      emergencyId: eid,
      name: `${etype} @ ${road.slice(0, 22)}`,
      nodeIdx,
      emergencyType: etype,
      requirements: { ...cfg.defaultRequirements },
      maxTimeMin: cfg.defaultMaxTimeMin,
      maxBudget: cfg.defaultMaxBudget,
    });
    state.selectedEmergencyId = eid;
    state.selectedStationId = null;
    state.editorTab = "emergencies";
    invalidateResults(`✅ Placed ${cfg.icon} ${etype} (${eid}) at ${road}. Click more locations to add simultaneous emergencies!`);
    refreshDynamicUI();
  }

  function placeStationAt(nodeIdx: number, stype: StationType) {
    const cfg = STATION_CONFIG[stype];
    const prefix = stype === "Hospital" ? "H" : stype === "Police Station" ? "P" : "FS";
    const sid = `${prefix}${state.nextStNum++}`;
    const road = net.nodeLabel(nodeIdx);
    state.stations.push({
      stationId: sid,
      name: `${stype} (${road.slice(0, 16)})`,
      nodeIdx,
      stationType: stype,
      capacities: { ...cfg.defaultCapacities },
      baseCost: { ...cfg.defaultBaseCost },
      costPerKm: { ...cfg.defaultCostPerKm },
    });
    state.selectedStationId = sid;
    state.selectedEmergencyId = null;
    state.editorTab = "stations";
    invalidateResults(`✅ Placed ${cfg.icon} ${stype} (${sid}) at ${road}.`);
    refreshDynamicUI();
  }

  function handleMapClick(lat: number, lon: number) {
    if (state.relocating) {
      const hit = net.nearestNode(lat, lon, state.activeBBox);
      if (!hit || hit.distKm > 3.0) {
        state.flash = "⚠️ Click inside the blue Dhaka boundary box to relocate.";
        renderFlash();
        return;
      }
      if (state.relocating.kind === "emergency") {
        const em = state.emergencies.find((e) => e.emergencyId === state.relocating!.id);
        if (em) em.nodeIdx = hit.nodeIdx;
      } else {
        const st = state.stations.find((s) => s.stationId === state.relocating!.id);
        if (st) st.nodeIdx = hit.nodeIdx;
      }
      const msg = `📍 Relocated ${state.relocating.kind} ${state.relocating.id} to ${net.nodeLabel(hit.nodeIdx)}.`;
      state.relocating = null;
      invalidateResults(msg);
      refreshDynamicUI();
      return;
    }

    if (state.cursorMode === "place_emergency") {
      const hit = net.nearestNode(lat, lon, state.activeBBox);
      if (!hit || hit.distKm > 3.0) {
        state.flash = "⚠️ Click inside the blue Dhaka boundary box to place an emergency.";
        renderFlash();
        return;
      }
      placeEmergencyAt(hit.nodeIdx, state.emgTypeToPlace);
    } else if (state.cursorMode === "place_station") {
      const hit = net.nearestNode(lat, lon, state.activeBBox);
      if (!hit || hit.distKm > 3.0) {
        state.flash = "⚠️ Click inside the blue Dhaka boundary box to place a station.";
        renderFlash();
        return;
      }
      placeStationAt(hit.nodeIdx, state.stTypeToPlace);
    } else if (state.cursorMode === "block_road") {
      const hit = net.nearestEdge(lat, lon, 0.35);
      if (!hit) {
        state.flash = "⚠️ Click closer to a road line to block or unblock it.";
        renderFlash();
        return;
      }
      const grpEdges = net.groupToEdges.get(hit.edge.pairGroup) ?? [hit.edge.idx];
      const already = grpEdges.some((id) => state.blockedEdges.has(id));
      if (already) {
        for (const id of grpEdges) state.blockedEdges.delete(id);
        invalidateResults(`🔓 Unblocked road: ${hit.edge.name}.`);
      } else {
        for (const id of grpEdges) state.blockedEdges.add(id);
        invalidateResults(`🚫 Blocked road: ${hit.edge.name} (${grpEdges.length} directed edges).`);
      }
      state.editorTab = "roads";
      refreshDynamicUI();
    } else {
      // Inspect / Select nearest entity
      let bestKind: "emergency" | "station" | null = null;
      let bestId: string | null = null;
      let bestD = 0.5;
      for (const em of state.emergencies) {
        const [ela, elo] = net.nodes[em.nodeIdx];
        const d = haversineKm(lat, lon, ela, elo);
        if (d < bestD) { bestKind = "emergency"; bestId = em.emergencyId; bestD = d; }
      }
      for (const st of state.stations) {
        const [sla, slo] = net.nodes[st.nodeIdx];
        const d = haversineKm(lat, lon, sla, slo);
        if (d < bestD) { bestKind = "station"; bestId = st.stationId; bestD = d; }
      }
      if (bestKind === "emergency") {
        state.selectedEmergencyId = bestId;
        state.selectedStationId = null;
        state.editorTab = "emergencies";
        state.flash = `🔍 Selected emergency ${bestId} for editing.`;
        refreshDynamicUI();
      } else if (bestKind === "station") {
        state.selectedStationId = bestId;
        state.selectedEmergencyId = null;
        state.editorTab = "stations";
        state.flash = `🔍 Selected station ${bestId} for editing.`;
        refreshDynamicUI();
      }
    }
  }

  state.mapCtrl = new MapController("map", net, state.activeBBox, handleMapClick);

  function updateSimHUD(simTime: number, maxTime: number, arrived: number, total: number, playing: boolean) {
    const btnPlay = document.getElementById("btnSimPlay")!;
    btnPlay.textContent = playing ? "⏸ Pause" : simTime >= maxTime && total > 0 ? "▶ Replay" : "▶ Start Simulation";
    document.getElementById("simClock")!.textContent = `${simTime.toFixed(1)} / ${maxTime.toFixed(1)} min`;
    document.getElementById("simArrived")!.textContent = `Arrived: ${arrived}/${total}`;
    const scrub = document.getElementById("simScrub") as HTMLInputElement;
    scrub.value = String(Math.round((simTime / Math.max(0.01, maxTime)) * 1000));
  }

  function ensurePreprocessed(): boolean {
    if (state.emergencies.length === 0) {
      state.flash = "⚠️ Place at least one emergency on the map first (or click Load Demo Scenario).";
      renderFlash();
      return false;
    }
    if (state.csp && state.prep) return true;
    const rt = buildRoutingTable(net, state.stations, state.emergencies, state.blockedEdges, state.speedKmh, state.activeBBox);
    const csp = buildCSP(state.stations, state.emergencies, rt);
    const prep = runPreprocessing(csp);
    state.csp = csp;
    state.prep = prep;
    return true;
  }

  function runSingle(algoKey: "Backtracking" | "Backjumping (CBJ)" | "Local Search (Min-Conflicts)") {
    if (!ensurePreprocessed()) return;
    const copy = cloneCSP(state.csp!);
    let res: SolverResult;
    if (algoKey === "Backtracking") {
      res = solveBacktracking(copy, net, state.stations, state.emergencies, state.blockedEdges, state.speedKmh, { useMRV: state.useMRV, recordTrace: true });
    } else if (algoKey === "Backjumping (CBJ)") {
      res = solveBackjumping(copy, net, state.stations, state.emergencies, state.blockedEdges, state.speedKmh, { useMRV: state.useMRV, recordTrace: true });
    } else {
      res = solveMinConflicts(copy, net, state.stations, state.emergencies, state.blockedEdges, state.speedKmh, {
        maxIterations: state.lsMaxIter,
        maxRestarts: state.lsMaxRestarts,
        seed: state.lsSeed,
        recordTrace: true,
      });
    }
    state.results[algoKey] = res;
    state.activeSolverView = algoKey;
    state.traceSolverView = algoKey;
    state.resultTab = "alloc";
    state.flash = `✅ ${algoKey}: ${res.status} (${res.elapsedMs.toFixed(3)} ms, ${res.constraintChecks} checks).`;
    syncSimulationForActive();
    refreshDynamicUI();
  }

  function runCompareAll() {
    if (state.emergencies.length === 0) {
      state.flash = "⚠️ Place at least one emergency on the map first (or click Load Demo Scenario).";
      renderFlash();
      return;
    }
    const rt = buildRoutingTable(net, state.stations, state.emergencies, state.blockedEdges, state.speedKmh, state.activeBBox);
    const out = runAllAndCompare(net, state.stations, state.emergencies, rt, state.blockedEdges, state.speedKmh, {
      useMRV: state.useMRV,
      maxIterations: state.lsMaxIter,
      maxRestarts: state.lsMaxRestarts,
      seed: state.lsSeed,
    });
    state.csp = out.csp;
    state.prep = out.prep;
    state.results = out.results;
    state.activeSolverView =
      out.results["Backjumping (CBJ)"].status === "Feasible Solution Found"
        ? "Backjumping (CBJ)"
        : out.results["Backtracking"].status === "Feasible Solution Found"
          ? "Backtracking"
          : "Local Search (Min-Conflicts)";
    state.traceSolverView = state.activeSolverView;
    state.resultTab = "compare";
    state.flash = `⚡ Ran AC-3 (${out.prep.elapsedMs} ms) + all 3 CSP solvers on isolated snapshots!`;
    syncSimulationForActive();
    refreshDynamicUI();
  }

  function syncSimulationForActive() {
    const res = state.activeSolverView ? state.results[state.activeSolverView] : null;
    const allocs = res && res.status === "Feasible Solution Found" ? res.allocations : null;
    const simBar = document.getElementById("simBar")!;
    if (allocs && allocs.length > 0) {
      simBar.style.display = "flex";
      state.mapCtrl.setupSimulation(allocs, updateSimHUD);
    } else {
      simBar.style.display = "none";
      state.mapCtrl.setupSimulation(null, updateSimHUD);
    }
  }

  // ------------------------------------------------------------------------- //
  // Rendering Helpers
  // ------------------------------------------------------------------------- //
  function renderBanner() {
    const info = describeBBox(state.activeBBox);
    let nodeCount = 0;
    for (let i = 0; i < net.nodes.length; i++) if (net.inBBox(i, state.activeBBox)) nodeCount++;
    let edgeCount = 0;
    for (const e of net.edges) if (net.inBBox(e.u, state.activeBBox) && net.inBBox(e.v, state.activeBBox)) edgeCount++;

    const scopeLabel =
      state.bboxScope === "expanded"
        ? "Expanded Central Dhaka Box"
        : state.bboxScope === "compact"
          ? "Compact Core Box"
          : "Custom Rectangular Dhaka Box";

    document.getElementById("bboxBanner")!.innerHTML = `
      <div class="bbox-top">
        <b>📦 Active Dhaka Coverage Box:</b>
        <span style="color:#38bdf8;font-weight:800;">${scopeLabel}</span>
        <span style="color:#94a3b8;">·</span>
        <span>Span: <b>${info.widthKm} km (W→E) × ${info.heightKm} km (S→N)</b> (≈ ${info.areaKm2} km²)</span>
        <span class="pill" style="color:#38bdf8;">${nodeCount.toLocaleString()} Nodes</span>
        <span class="pill" style="color:#86efac;">${edgeCount.toLocaleString()} Roads</span>
        <span class="pill" style="color:#fde68a;">${state.stations.length} Base Stations</span>
      </div>
      <div class="bbox-grid">
        <span>⬇ <b style="color:#93c5fd;">South → ⬆ North:</b> <b>${info.southArea}</b> <span class="code-tag">${info.minLat.toFixed(4)}°N</span> ➔ <b>${info.northArea}</b> <span class="code-tag">${info.maxLat.toFixed(4)}°N</span></span>
        <span>⬅ <b style="color:#93c5fd;">West → ➡ East:</b> <b>${info.westArea}</b> <span class="code-tag">${info.minLon.toFixed(4)}°E</span> ➔ <b>${info.eastArea}</b> <span class="code-tag">${info.maxLon.toFixed(4)}°E</span></span>
      </div>
    `;
  }

  function renderToolbarRight() {
    const el = document.getElementById("toolbarRight")!;
    if (state.cursorMode === "place_emergency") {
      el.innerHTML = `
        <select id="selEmgType" style="width:185px;">
          ${(Object.keys(EMERGENCY_CONFIG) as EmergencyType[])
            .map((t) => `<option value="${t}" ${t === state.emgTypeToPlace ? "selected" : ""}>${EMERGENCY_CONFIG[t].icon} ${t}</option>`)
            .join("")}
        </select>
        <input id="inpQuickPlace" list="dhakaPlacesList" type="text" placeholder="Or search road & Add…" style="width:185px;" />
        <button id="btnQuickAdd" class="primary">➕ Add</button>
      `;
      (document.getElementById("selEmgType") as HTMLSelectElement).onchange = (ev) => {
        state.emgTypeToPlace = (ev.target as HTMLSelectElement).value as EmergencyType;
      };
      document.getElementById("btnQuickAdd")!.onclick = () => {
        const val = (document.getElementById("inpQuickPlace") as HTMLInputElement).value.trim();
        const nid = placeMap.get(val);
        if (nid !== undefined) {
          placeEmergencyAt(nid, state.emgTypeToPlace);
          (document.getElementById("inpQuickPlace") as HTMLInputElement).value = "";
        } else {
          state.flash = "⚠️ Pick a road from the suggestions or click directly on the map!";
          renderFlash();
        }
      };
    } else if (state.cursorMode === "place_station") {
      el.innerHTML = `
        <select id="selStType" style="width:185px;">
          ${(Object.keys(STATION_CONFIG) as StationType[])
            .map((t) => `<option value="${t}" ${t === state.stTypeToPlace ? "selected" : ""}>${STATION_CONFIG[t].icon} ${t}</option>`)
            .join("")}
        </select>
        <input id="inpQuickPlace" list="dhakaPlacesList" type="text" placeholder="Or search road & Add…" style="width:185px;" />
        <button id="btnQuickAddSt" class="primary">➕ Add</button>
      `;
      (document.getElementById("selStType") as HTMLSelectElement).onchange = (ev) => {
        state.stTypeToPlace = (ev.target as HTMLSelectElement).value as StationType;
      };
      document.getElementById("btnQuickAddSt")!.onclick = () => {
        const val = (document.getElementById("inpQuickPlace") as HTMLInputElement).value.trim();
        const nid = placeMap.get(val);
        if (nid !== undefined) {
          placeStationAt(nid, state.stTypeToPlace);
          (document.getElementById("inpQuickPlace") as HTMLInputElement).value = "";
        }
      };
    } else if (state.cursorMode === "block_road") {
      el.innerHTML = `<span style="color:#fda4af;font-weight:600;">Click any road on the map to toggle Blocked (red dashed) / Open</span>`;
    } else {
      el.innerHTML = `<span style="color:#93c5fd;font-weight:600;">Click any Emergency or Station badge on the map to inspect &amp; edit</span>`;
    }
  }

  function renderFlash() {
    const bar = document.getElementById("flashBar")!;
    if (state.relocating) {
      bar.innerHTML = `<span>📍 <b>Relocating ${state.relocating.kind} ${state.relocating.id}</b> — click anywhere inside the blue Dhaka box!</span><button id="btnCancelReloc" class="danger">Cancel</button>`;
      document.getElementById("btnCancelReloc")!.onclick = () => {
        state.relocating = null;
        renderFlash();
      };
    } else {
      bar.innerHTML = `<span>${esc(state.flash)}</span>`;
    }
  }

  function renderLegend() {
    document.getElementById("legendBar")!.innerHTML = `
      <span class="legend-chip"><span class="dot" style="background:#38bdf8;border-radius:50%;"></span>Graph Nodes</span>
      <span class="legend-chip" style="color:#86efac;"><span class="dot" style="background:${RESOURCE_COLORS["Ambulance"]};"></span>🚑 Ambulance</span>
      <span class="legend-chip" style="color:#93c5fd;"><span class="dot" style="background:${RESOURCE_COLORS["Police Car"]};"></span>🚓 Police Car</span>
      <span class="legend-chip" style="color:#fca5a5;"><span class="dot" style="background:${RESOURCE_COLORS["Fire Brigade"]};"></span>🚒 Fire Brigade</span>
      <span class="legend-chip" style="color:#fdba74;"><span class="dot" style="background:${RESOURCE_COLORS["Rescue Team"]};"></span>🛟 Rescue Team</span>
      <span class="legend-chip" style="color:#fda4af;"><span class="dot" style="background:#dc2626;border:1px dashed #fff;"></span>🚫 Blocked Road</span>
      <span class="pill" style="margin-left:auto;">
        Emergencies: <b style="color:#f87171;">${state.emergencies.length}</b> ·
        Stations: <b style="color:#4ade80;">${state.stations.length}</b> ·
        Blocked: <b style="color:#fbbf24;">${state.blockedEdges.size}</b>
      </span>
    `;
  }

  function renderEditor() {
    document.querySelectorAll<HTMLButtonElement>("[data-etab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.etab === state.editorTab);
    });
    const body = document.getElementById("editorBody")!;

    if (state.editorTab === "emergencies") {
      if (state.emergencies.length === 0) {
        body.innerHTML = `<div style="color:var(--muted);padding:8px 0;">No active emergencies. Click anywhere on the map in <b>Place Emergency</b> mode to add one or more simultaneous emergencies!</div>`;
        return;
      }
      if (!state.selectedEmergencyId || !state.emergencies.some((e) => e.emergencyId === state.selectedEmergencyId)) {
        state.selectedEmergencyId = state.emergencies[0].emergencyId;
      }
      const em = state.emergencies.find((e) => e.emergencyId === state.selectedEmergencyId)!;
      body.innerHTML = `
        <div class="field">
          <span>Active Emergencies (${state.emergencies.length})</span>
          <select id="edSelEmg">
            ${state.emergencies
              .map((e) => `<option value="${e.emergencyId}" ${e.emergencyId === em.emergencyId ? "selected" : ""}>${EMERGENCY_CONFIG[e.emergencyType].icon} ${e.emergencyId}: ${esc(e.name)}</option>`)
              .join("")}
          </select>
        </div>
        <div class="field" style="margin-top:6px;"><span>Name</span><input id="edEmgName" type="text" value="${esc(em.name)}" /></div>
        <div class="form-grid-2" style="margin-top:6px;">
          <div class="field"><span>Max Time (min)</span><input id="edEmgTime" type="number" min="1" max="60" step="1" value="${em.maxTimeMin}" /></div>
          <div class="field"><span>Max Budget</span><input id="edEmgBudget" type="number" min="200" max="50000" step="100" value="${em.maxBudget}" /></div>
        </div>
        <div style="margin-top:8px;font-size:11.5px;color:#93c5fd;font-weight:700;">Required Resources</div>
        <div class="form-grid-2" style="margin-top:4px;">
          ${RESOURCE_TYPES.map(
            (r) => `<div class="field"><span>${RESOURCE_ICONS[r]} ${r}</span><input data-req="${r}" type="number" min="0" max="10" value="${em.requirements[r] ?? 0}" /></div>`
          ).join("")}
        </div>
        <div class="btn-row-3" style="margin-top:10px;">
          <button id="btnSaveEmg" class="primary">💾 Save</button>
          <button id="btnMoveEmg">📍 Move</button>
          <button id="btnDelEmg" class="danger">🗑️ Del</button>
        </div>
        <button id="btnClearEmgs" style="margin-top:6px;width:100%;">Clear All Emergencies</button>
      `;
      (document.getElementById("edSelEmg") as HTMLSelectElement).onchange = (ev) => {
        state.selectedEmergencyId = (ev.target as HTMLSelectElement).value;
        refreshDynamicUI();
      };
      document.getElementById("btnSaveEmg")!.onclick = () => {
        em.name = (document.getElementById("edEmgName") as HTMLInputElement).value.trim() || em.name;
        em.maxTimeMin = Number((document.getElementById("edEmgTime") as HTMLInputElement).value) || em.maxTimeMin;
        em.maxBudget = Number((document.getElementById("edEmgBudget") as HTMLInputElement).value) || em.maxBudget;
        const nextReq: Partial<Record<ResourceType, number>> = {};
        body.querySelectorAll<HTMLInputElement>("[data-req]").forEach((inp) => {
          const v = Math.max(0, Math.floor(Number(inp.value) || 0));
          if (v > 0) nextReq[inp.dataset.req as ResourceType] = v;
        });
        em.requirements = nextReq;
        invalidateResults(`💾 Updated ${em.emergencyId}. Results invalidated.`);
        refreshDynamicUI();
      };
      document.getElementById("btnMoveEmg")!.onclick = () => {
        state.relocating = { kind: "emergency", id: em.emergencyId };
        renderFlash();
      };
      document.getElementById("btnDelEmg")!.onclick = () => {
        state.emergencies = state.emergencies.filter((e) => e.emergencyId !== em.emergencyId);
        state.selectedEmergencyId = state.emergencies[0]?.emergencyId ?? null;
        invalidateResults(`🗑️ Removed emergency ${em.emergencyId}.`);
        refreshDynamicUI();
      };
      document.getElementById("btnClearEmgs")!.onclick = () => {
        state.emergencies = [];
        state.selectedEmergencyId = null;
        invalidateResults("Cleared all emergencies.");
        refreshDynamicUI();
      };
    } else if (state.editorTab === "stations") {
      if (state.stations.length === 0) {
        body.innerHTML = `<div style="color:var(--muted);">No stations. Use Place Station mode to add one.</div>`;
        return;
      }
      if (!state.selectedStationId || !state.stations.some((s) => s.stationId === state.selectedStationId)) {
        state.selectedStationId = state.stations[0].stationId;
      }
      const st = state.stations.find((s) => s.stationId === state.selectedStationId)!;
      const supported = STATION_CONFIG[st.stationType].resources;
      body.innerHTML = `
        <div class="field">
          <span>Base Stations (${state.stations.length})</span>
          <select id="edSelSt">
            ${state.stations
              .map((s) => `<option value="${s.stationId}" ${s.stationId === st.stationId ? "selected" : ""}>${STATION_CONFIG[s.stationType].icon} ${s.stationId}: ${esc(s.name)}</option>`)
              .join("")}
          </select>
        </div>
        <div class="field" style="margin-top:6px;"><span>Name</span><input id="edStName" type="text" value="${esc(st.name)}" /></div>
        ${supported
          .map(
            (r) => `
          <div style="margin-top:8px;font-size:12px;font-weight:700;color:#86efac;">${RESOURCE_ICONS[r]} ${r}</div>
          <div class="form-grid-3" style="margin-top:3px;">
            <div class="field"><span>Cap</span><input data-st-cap="${r}" type="number" min="0" max="20" value="${st.capacities[r] ?? 0}" /></div>
            <div class="field"><span>Base</span><input data-st-base="${r}" type="number" min="0" max="10000" step="50" value="${st.baseCost[r] ?? 400}" /></div>
            <div class="field"><span>/km</span><input data-st-km="${r}" type="number" min="0" max="2000" step="25" value="${st.costPerKm[r] ?? 150}" /></div>
          </div>`
          )
          .join("")}
        <div class="btn-row-3" style="margin-top:10px;">
          <button id="btnSaveSt" class="primary">💾 Save</button>
          <button id="btnMoveSt">📍 Move</button>
          <button id="btnDelSt" class="danger">🗑️ Del</button>
        </div>
        <details style="margin-top:10px;">
          <summary style="cursor:pointer;color:#93c5fd;font-weight:700;font-size:12px;">📍 All ${state.stations.length} Stations Directory</summary>
          <div style="margin-top:6px;max-height:180px;overflow-y:auto;font-size:11.5px;display:flex;flex-direction:column;gap:4px;">
            ${state.stations
              .map((s) => `<div style="background:#0f172a;padding:4px 7px;border-radius:5px;"><b>${s.stationId}</b> ${esc(s.name)} — ${Object.entries(s.capacities).map(([r, c]) => `${r}:${c}`).join(", ")}</div>`)
              .join("")}
          </div>
        </details>
      `;
      (document.getElementById("edSelSt") as HTMLSelectElement).onchange = (ev) => {
        state.selectedStationId = (ev.target as HTMLSelectElement).value;
        refreshDynamicUI();
      };
      document.getElementById("btnSaveSt")!.onclick = () => {
        st.name = (document.getElementById("edStName") as HTMLInputElement).value.trim() || st.name;
        for (const r of supported) {
          const capInp = body.querySelector<HTMLInputElement>(`[data-st-cap="${r}"]`);
          const baseInp = body.querySelector<HTMLInputElement>(`[data-st-base="${r}"]`);
          const kmInp = body.querySelector<HTMLInputElement>(`[data-st-km="${r}"]`);
          st.capacities[r] = Math.max(0, Math.floor(Number(capInp?.value) || 0));
          st.baseCost[r] = Math.max(0, Number(baseInp?.value) || 0);
          st.costPerKm[r] = Math.max(0, Number(kmInp?.value) || 0);
        }
        invalidateResults(`💾 Updated station ${st.stationId}. Results invalidated.`);
        refreshDynamicUI();
      };
      document.getElementById("btnMoveSt")!.onclick = () => {
        state.relocating = { kind: "station", id: st.stationId };
        renderFlash();
      };
      document.getElementById("btnDelSt")!.onclick = () => {
        state.stations = state.stations.filter((s) => s.stationId !== st.stationId);
        state.selectedStationId = state.stations[0]?.stationId ?? null;
        invalidateResults(`🗑️ Removed station ${st.stationId}.`);
        refreshDynamicUI();
      };
    } else {
      // Blocked Roads tab
      const shown = new Set<number>();
      const items: { grp: number; name: string; lenM: number }[] = [];
      for (const eIdx of state.blockedEdges) {
        const e = net.edges[eIdx];
        if (!e || shown.has(e.pairGroup)) continue;
        shown.add(e.pairGroup);
        items.push({ grp: e.pairGroup, name: e.name, lenM: Math.round(e.lengthKm * 1000) });
      }
      if (items.length === 0) {
        body.innerHTML = `<div style="color:var(--muted);padding:8px 0;">No blocked roads. Switch to <b>🚫 Block / Unblock Road</b> mode and click any road on the map.</div>`;
        return;
      }
      body.innerHTML = `
        <div style="display:flex;flex-direction:column;gap:6px;">
          ${items
            .map(
              (it) => `<div style="display:flex;justify-content:space-between;align-items:center;background:#0f172a;padding:6px 8px;border-radius:6px;border:1px solid #7f1d1d;">
                <span>🚫 ${esc(it.name)} (${it.lenM}m)</span>
                <button data-unblk="${it.grp}" style="padding:3px 8px;">Open</button>
              </div>`
            )
            .join("")}
        </div>
        <button id="btnUnblkAll" style="margin-top:8px;width:100%;">Unblock All Roads</button>
      `;
      body.querySelectorAll<HTMLButtonElement>("[data-unblk]").forEach((btn) => {
        btn.onclick = () => {
          const grp = Number(btn.dataset.unblk);
          for (const eIdx of net.groupToEdges.get(grp) ?? []) state.blockedEdges.delete(eIdx);
          invalidateResults("🔓 Unblocked road segment.");
          refreshDynamicUI();
        };
      });
      document.getElementById("btnUnblkAll")!.onclick = () => {
        state.blockedEdges.clear();
        invalidateResults("🔓 All roads unblocked.");
        refreshDynamicUI();
      };
    }
  }

  function renderResults() {
    document.querySelectorAll<HTMLButtonElement>("[data-rtab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.rtab === state.resultTab);
    });
    const body = document.getElementById("resultsBody")!;

    if (state.resultTab === "csp") {
      if (!state.csp) {
        body.innerHTML = `<div style="color:var(--muted);">Click <b>✂️ Run AC-3 Preprocessing</b> or <b>▶ Run All &amp; Compare</b> to inspect the formal CSP = (X, D, C).</div>`;
        return;
      }
      const csp = state.csp;
      const prep = state.prep;
      let arcs = 0;
      for (const s of csp.binaryNeighbors.values()) arcs += s.size;
      body.innerHTML = `
        <div class="kpi-row">
          <div class="kpi"><div class="label">CSP Variables (|X|)</div><div class="val">${csp.variables.length}</div></div>
          <div class="kpi"><div class="label">Simultaneous Emergencies</div><div class="val">${csp.emergencies.size}</div></div>
          <div class="kpi"><div class="label">Base Stations</div><div class="val">${csp.stations.size}</div></div>
          <div class="kpi"><div class="label">Binary Constraint Arcs</div><div class="val">${arcs}</div></div>
        </div>
        <div style="font-size:12px;color:#cbd5e1;">
          <b>Hard Constraints (C1–C6):</b> C1 Compatibility · C2 Reachability (Unblocked Dijkstra) · C3 Response Time ≤ Deadline · C4 Global Shared Capacity · C5 Cumulative Emergency Budget · C6 Complete Satisfaction. <i>(Nearest-first ordering is a search heuristic, not a hard constraint.)</i>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Variable</th><th>Emergency</th><th>Resource</th><th>Deadline</th><th>Budget</th><th>Initial Domain (Nearest-First)</th><th>Post-AC-3 Domain</th></tr></thead>
            <tbody>
              ${csp.variables
                .map((v) => {
                  const orig = prep?.originalDomains[v.varId] ?? [];
                  const fin = prep?.finalDomains[v.varId] ?? [];
                  return `<tr><td><code>${v.varId}</code></td><td>${esc(v.emergencyName)}</td><td>${RESOURCE_ICONS[v.resourceType]} ${v.resourceType}</td><td>${v.maxTimeMin}m</td><td>${v.emergencyBudget}</td><td>${orig.join(", ") || "∅"}</td><td><b>${fin.join(", ") || "∅"}</b></td></tr>`;
                })
                .join("")}
            </tbody>
          </table>
        </div>
      `;
    } else if (state.resultTab === "ac3") {
      if (!state.prep) {
        body.innerHTML = `<div style="color:var(--muted);">Click <b>✂️ Run AC-3 Preprocessing</b> to see Unary Filtering, Binary AC-3, and Global Checks.</div>`;
        return;
      }
      const p = state.prep;
      body.innerHTML = `
        <div class="kpi-row">
          <div class="kpi"><div class="label">Arcs Processed</div><div class="val">${p.arcsProcessed}</div></div>
          <div class="kpi"><div class="label">REVISE Calls</div><div class="val">${p.reviseCalls}</div></div>
          <div class="kpi"><div class="label">Values Pruned</div><div class="val">${p.valuesRemoved} / ${p.originalValueCount}</div></div>
          <div class="kpi"><div class="label">Domain Reduction</div><div class="val">${p.reductionPct.toFixed(1)}%</div></div>
          <div class="kpi"><div class="label">Time (ms)</div><div class="val">${p.elapsedMs.toFixed(3)}</div></div>
        </div>
        ${
          p.infeasible
            ? `<div class="status-err">❌ Infeasibility Detected During Preprocessing: ${esc(p.infeasibleReason)}</div>`
            : `<div class="status-ok">✅ All domains non-empty after Unary Filtering, Binary AC-3, and Global Lower-Bound checks.</div>`
        }
        <div class="table-wrap">
          <table>
            <thead><tr><th>Stage</th><th>Variable</th><th>Removed Station</th><th>Exact Reason</th></tr></thead>
            <tbody>
              ${
                p.prunedEntries.length === 0
                  ? `<tr><td colspan="4" style="color:var(--muted);">No domain values needed pruning in this scenario.</td></tr>`
                  : p.prunedEntries
                      .map((pe) => `<tr><td>${pe.stage}</td><td><code>${pe.varId}</code></td><td>${esc(pe.stationName)} (${pe.stationId})</td><td>${esc(pe.reason)}</td></tr>`)
                      .join("")
              }
            </tbody>
          </table>
        </div>
      `;
    } else if (state.resultTab === "trace") {
      const keys = Object.keys(state.results);
      if (keys.length === 0) {
        body.innerHTML = `<div style="color:var(--muted);">Run any CSP solver to inspect its real execution trace.</div>`;
        return;
      }
      if (!state.traceSolverView || !state.results[state.traceSolverView]) state.traceSolverView = keys[0];
      const r = state.results[state.traceSolverView];
      body.innerHTML = `
        <div style="display:flex;gap:10px;align-items:center;">
          <select id="selTraceSolver" style="width:260px;">
            ${keys.map((k) => `<option value="${k}" ${k === state.traceSolverView ? "selected" : ""}>${k} (${state.results[k].status})</option>`).join("")}
          </select>
          <span style="color:var(--muted);">Showing ${r.trace.length} real execution events</span>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Step</th><th>Action</th><th>Variable</th><th>Station / Target</th><th>Detail</th></tr></thead>
            <tbody>
              ${
                r.trace.length === 0
                  ? `<tr><td colspan="5" style="color:var(--muted);">No trace events recorded.</td></tr>`
                  : r.trace
                      .map(
                        (ev) => `<tr class="${ev.action === "Backjump" ? "row-backjump" : ev.action === "Conflict" ? "row-conflict" : ""}">
                          <td>${ev.step}</td><td><b>${ev.action}</b></td><td><code>${ev.variable}</code></td><td>${esc(ev.station)}</td><td>${esc(ev.detail)}</td>
                        </tr>`
                      )
                      .join("")
              }
            </tbody>
          </table>
        </div>
      `;
      (document.getElementById("selTraceSolver") as HTMLSelectElement).onchange = (ev) => {
        state.traceSolverView = (ev.target as HTMLSelectElement).value;
        renderResults();
      };
    } else if (state.resultTab === "alloc") {
      const keys = Object.keys(state.results);
      if (keys.length === 0) {
        body.innerHTML = `<div style="color:var(--muted);">Run any solver to inspect allocated routes, costs, response times, and Independent Validator status.</div>`;
        return;
      }
      if (!state.activeSolverView || !state.results[state.activeSolverView]) state.activeSolverView = keys[0];
      const res = state.results[state.activeSolverView];
      const solved = res.status === "Feasible Solution Found" && res.validation?.valid;
      body.innerHTML = `
        <div style="display:flex;gap:10px;align-items:center;">
          <select id="selAllocSolver" style="width:260px;">
            ${keys.map((k) => `<option value="${k}" ${k === state.activeSolverView ? "selected" : ""}>Display on Map: ${k}</option>`).join("")}
          </select>
        </div>
        ${
          solved
            ? `
          <div class="status-ok">✅ ${res.status} — Independently Verified by Solution Validator (${res.elapsedMs.toFixed(3)} ms)</div>
          <div class="kpi-row">
            <div class="kpi"><div class="label">Allocated Units</div><div class="val">${res.allocations.length}</div></div>
            <div class="kpi"><div class="label">Total Dispatch Cost</div><div class="val">${Math.round(res.validation!.totalCost).toLocaleString()}</div></div>
            <div class="kpi"><div class="label">Avg Response Time</div><div class="val">${res.validation!.avgResponseTime.toFixed(2)} min</div></div>
            <div class="kpi"><div class="label">Max Response Time</div><div class="val">${res.validation!.maxResponseTime.toFixed(2)} min</div></div>
          </div>
          <div class="table-wrap">
            <table>
              <thead><tr><th>Variable</th><th>Emergency</th><th>Resource</th><th>Assigned Station</th><th>Dist (km)</th><th>Time (min)</th><th>Cost</th><th>Status</th></tr></thead>
              <tbody>
                ${res.allocations
                  .map(
                    (a) => `<tr>
                      <td><code>${a.varId}</code></td><td>${esc(a.emergencyName)}</td>
                      <td>${RESOURCE_ICONS[a.resourceType]} ${a.resourceType}</td>
                      <td>${esc(a.stationName)} (${a.stationId})</td>
                      <td>${a.distanceKm.toFixed(2)}</td><td>${a.travelTimeMin.toFixed(2)}</td>
                      <td>${Math.round(a.dispatchCost).toLocaleString()}</td><td>✅ Valid</td>
                    </tr>`
                  )
                  .join("")}
              </tbody>
            </table>
          </div>`
            : `<div class="status-err">❌ ${res.status} — ${esc(res.diagnostic)}</div>`
        }
      `;
      (document.getElementById("selAllocSolver") as HTMLSelectElement).onchange = (ev) => {
        state.activeSolverView = (ev.target as HTMLSelectElement).value;
        syncSimulationForActive();
        refreshDynamicUI();
      };
    } else {
      // Comparison Tab
      const keys = Object.keys(state.results);
      if (keys.length === 0) {
        body.innerHTML = `<div style="color:var(--muted);">Click <b>▶ Run All &amp; Compare</b> in the sidebar to benchmark Backtracking, CBJ, and Min-Conflicts fairly on isolated snapshots.</div>`;
        return;
      }
      const maxChecks = Math.max(1, ...keys.map((k) => state.results[k].constraintChecks));
      const maxTime = Math.max(0.001, ...keys.map((k) => state.results[k].elapsedMs));
      const barColors = ["#3b82f6", "#8b5cf6", "#10b981"];

      body.innerHTML = `
        <div style="font-size:12px;color:#94a3b8;">
          Shared Preprocessing (Unary + AC-3): <b style="color:#38bdf8;">${state.prep?.elapsedMs.toFixed(3) ?? "0.000"} ms</b> (excluded from solver times below; each solver ran on an isolated deep copy).
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Algorithm</th><th>Status</th><th>Time (ms)</th><th>Checks</th>
                <th>Nodes</th><th>Backtracks</th><th>Backjumps</th>
                <th>LS Iters</th><th>LS Restarts</th><th>Total Cost</th><th>Avg Time</th><th>Max Time</th>
              </tr>
            </thead>
            <tbody>
              ${keys
                .map((k) => {
                  const r = state.results[k];
                  const ok = r.status === "Feasible Solution Found" && r.validation?.valid;
                  return `<tr>
                    <td><b>${k}</b></td>
                    <td>${ok ? "✅ " : "❌ "}${r.status}</td>
                    <td>${r.elapsedMs.toFixed(3)}</td>
                    <td>${r.constraintChecks.toLocaleString()}</td>
                    <td>${r.searchNodes !== null ? r.searchNodes.toLocaleString() : "N/A"}</td>
                    <td>${r.backtracks !== null ? r.backtracks.toLocaleString() : "N/A"}</td>
                    <td>${r.backjumps !== null ? r.backjumps.toLocaleString() : "N/A"}</td>
                    <td>${r.iterations !== null ? r.iterations.toLocaleString() : "N/A"}</td>
                    <td>${r.restarts !== null ? r.restarts.toLocaleString() : "N/A"}</td>
                    <td>${ok ? Math.round(r.validation!.totalCost).toLocaleString() : "N/A"}</td>
                    <td>${ok ? `${r.validation!.avgResponseTime.toFixed(2)}m` : "N/A"}</td>
                    <td>${ok ? `${r.validation!.maxResponseTime.toFixed(2)}m` : "N/A"}</td>
                  </tr>`;
                })
                .join("")}
            </tbody>
          </table>
        </div>
        <div class="form-grid-2">
          <div class="bar-chart">
            <div style="font-weight:700;color:#93c5fd;">Solver Execution Time (ms) — lower is faster</div>
            ${keys
              .map(
                (k, i) => `<div class="bar-row"><span>${k}</span><div class="bar-track"><div class="bar-fill" style="width:${Math.max(4, (state.results[k].elapsedMs / maxTime) * 100)}%;background:${barColors[i % 3]};"></div></div><b>${state.results[k].elapsedMs.toFixed(3)} ms</b></div>`
              )
              .join("")}
          </div>
          <div class="bar-chart">
            <div style="font-weight:700;color:#93c5fd;">Constraint Checks — lower is fewer evaluations</div>
            ${keys
              .map(
                (k, i) => `<div class="bar-row"><span>${k}</span><div class="bar-track"><div class="bar-fill" style="width:${Math.max(4, (state.results[k].constraintChecks / maxChecks) * 100)}%;background:${barColors[i % 3]};"></div></div><b>${state.results[k].constraintChecks.toLocaleString()}</b></div>`
              )
              .join("")}
          </div>
        </div>
      `;
    }
  }

  function refreshBaseMap() {
    state.mapCtrl.renderBaseNetwork(state.activeBBox, state.showRoads, state.showNodes, state.showBox);
    renderBanner();
  }

  function refreshDynamicUI() {
    const activeRes = state.activeSolverView ? state.results[state.activeSolverView] : null;
    const allocs = activeRes && activeRes.status === "Feasible Solution Found" ? activeRes.allocations : null;
    const remCaps = activeRes && activeRes.status === "Feasible Solution Found" ? activeRes.validation?.remainingCapacities ?? null : null;

    state.mapCtrl.renderDynamic({
      stations: state.stations,
      emergencies: state.emergencies,
      blockedEdges: state.blockedEdges,
      allocations: allocs,
      remainingCapacities: remCaps,
      selectedEmergencyId: state.selectedEmergencyId,
      selectedStationId: state.selectedStationId,
      showStationNames: state.showStationNames,
      onClickAt: handleMapClick,
    });
    renderBanner();
    renderFlash();
    renderLegend();
    renderEditor();
    renderResults();
  }

  // ------------------------------------------------------------------------- //
  // Wire Event Listeners
  // ------------------------------------------------------------------------- //
  document.querySelectorAll<HTMLButtonElement>(".mode-btn").forEach((btn) => {
    btn.onclick = () => {
      state.cursorMode = btn.dataset.mode as CursorMode;
      document.querySelectorAll<HTMLButtonElement>(".mode-btn").forEach((b) => b.classList.toggle("active-mode", b === btn));
      renderToolbarRight();
    };
  });

  document.querySelectorAll<HTMLButtonElement>("[data-etab]").forEach((btn) => {
    btn.onclick = () => {
      state.editorTab = btn.dataset.etab as EditorTab;
      renderEditor();
    };
  });

  document.querySelectorAll<HTMLButtonElement>("[data-rtab]").forEach((btn) => {
    btn.onclick = () => {
      state.resultTab = btn.dataset.rtab as ResultTab;
      renderResults();
    };
  });

  // Coverage Box Controls
  const selScope = document.getElementById("selScope") as HTMLSelectElement;
  const customCtrl = document.getElementById("customBoxControls")!;
  selScope.onchange = () => {
    const v = selScope.value as "expanded" | "compact" | "custom";
    state.bboxScope = v;
    customCtrl.style.display = v === "custom" ? "flex" : "none";
    if (v !== "custom") {
      state.activeBBox = v === "compact" ? [...COMPACT_BBOX] : [...DEFAULT_BBOX];
      state.stations = createDefaultStations(net, state.activeBBox);
      state.emergencies = [];
      state.blockedEdges.clear();
      invalidateResults(`Switched Dhaka coverage box (${state.stations.length} base stations).`);
      refreshBaseMap();
      refreshDynamicUI();
    }
  };

  for (const [slId, lblId] of [["slS", "lblS"], ["slN", "lblN"], ["slW", "lblW"], ["slE", "lblE"]]) {
    (document.getElementById(slId) as HTMLInputElement).oninput = (ev) => {
      document.getElementById(lblId)!.textContent = Number((ev.target as HTMLInputElement).value).toFixed(3);
    };
  }
  document.getElementById("btnApplyBox")!.onclick = () => {
    const s = Number((document.getElementById("slS") as HTMLInputElement).value);
    const n = Number((document.getElementById("slN") as HTMLInputElement).value);
    const w = Number((document.getElementById("slW") as HTMLInputElement).value);
    const e = Number((document.getElementById("slE") as HTMLInputElement).value);
    if (n - s < 0.01 || e - w < 0.01) {
      state.flash = "⚠️ Keep at least 0.01° span between South/North and West/East.";
      renderFlash();
      return;
    }
    state.activeBBox = [s, w, n, e];
    state.stations = createDefaultStations(net, state.activeBBox);
    state.emergencies = [];
    state.blockedEdges.clear();
    invalidateResults(`Applied custom Dhaka coverage box (${state.stations.length} base stations).`);
    refreshBaseMap();
    refreshDynamicUI();
  };

  // Solver buttons
  document.getElementById("btnAC3")!.onclick = () => {
    if (!ensurePreprocessed()) return;
    const p = state.prep!;
    state.resultTab = "ac3";
    state.flash = `✂️ AC-3 complete: ${p.valuesRemoved} values pruned (${p.reductionPct.toFixed(1)}% reduction, ${p.arcsProcessed} arcs) in ${p.elapsedMs.toFixed(3)} ms.`;
    refreshDynamicUI();
  };
  document.getElementById("btnBT")!.onclick = () => runSingle("Backtracking");
  document.getElementById("btnCBJ")!.onclick = () => runSingle("Backjumping (CBJ)");
  document.getElementById("btnLS")!.onclick = () => runSingle("Local Search (Min-Conflicts)");
  document.getElementById("btnRunAll")!.onclick = () => runCompareAll();
  document.getElementById("btnClearRes")!.onclick = () => {
    invalidateResults("Cleared preprocessing and solver results.");
    refreshDynamicUI();
  };
  document.getElementById("btnReset")!.onclick = () => {
    state.stations = createDefaultStations(net, state.activeBBox);
    state.emergencies = [];
    state.blockedEdges.clear();
    state.nextEmgNum = 1;
    state.nextStNum = state.stations.length + 1;
    state.selectedEmergencyId = null;
    state.selectedStationId = null;
    state.relocating = null;
    invalidateResults("Reset scenario to default Dhaka base stations.");
    refreshDynamicUI();
  };

  // Demos & Random
  document.getElementById("btnLoadDemo")!.onclick = () => {
    const name = (document.getElementById("selDemo") as HTMLSelectElement).value;
    const demo = loadDemoScenario(name, net, state.activeBBox);
    state.stations = demo.stations;
    state.emergencies = demo.emergencies;
    state.blockedEdges = demo.blockedEdges;
    state.nextEmgNum = demo.emergencies.length + 1;
    state.nextStNum = demo.stations.length + 1;
    state.selectedEmergencyId = demo.emergencies[0]?.emergencyId ?? null;
    state.selectedStationId = null;
    state.relocating = null;
    invalidateResults(`Loaded demo: ${demo.description}`);
    refreshDynamicUI();
  };
  document.getElementById("btnRand")!.onclick = () => {
    const count = Math.max(1, Math.min(8, Number((document.getElementById("inpRandCount") as HTMLInputElement).value) || 4));
    const seed = Number((document.getElementById("inpRandSeed") as HTMLInputElement).value) || 42;
    state.emergencies = generateRandomEmergencies(net, state.stations, count, seed, state.activeBBox);
    state.nextEmgNum = state.emergencies.length + 1;
    state.selectedEmergencyId = state.emergencies[0]?.emergencyId ?? null;
    invalidateResults(`🎲 Generated ${state.emergencies.length} simultaneous random emergencies (seed=${seed}).`);
    refreshDynamicUI();
  };

  // Display & Search settings
  (document.getElementById("slSpeed") as HTMLInputElement).oninput = (ev) => {
    state.speedKmh = Number((ev.target as HTMLInputElement).value);
    document.getElementById("lblSpeed")!.textContent = String(state.speedKmh);
    invalidateResults(`Speed updated to ${state.speedKmh} km/h. Results invalidated.`);
    refreshDynamicUI();
  };
  (document.getElementById("chkMRV") as HTMLInputElement).onchange = (ev) => {
    state.useMRV = (ev.target as HTMLInputElement).checked;
    invalidateResults("Variable ordering updated.");
    refreshDynamicUI();
  };
  (document.getElementById("chkBox") as HTMLInputElement).onchange = (ev) => {
    state.showBox = (ev.target as HTMLInputElement).checked;
    refreshBaseMap();
  };
  (document.getElementById("chkNodes") as HTMLInputElement).onchange = (ev) => {
    state.showNodes = (ev.target as HTMLInputElement).checked;
    refreshBaseMap();
  };
  (document.getElementById("chkRoads") as HTMLInputElement).onchange = (ev) => {
    state.showRoads = (ev.target as HTMLInputElement).checked;
    refreshBaseMap();
  };
  (document.getElementById("chkStNames") as HTMLInputElement).onchange = (ev) => {
    state.showStationNames = (ev.target as HTMLInputElement).checked;
    refreshDynamicUI();
  };
  (document.getElementById("inpLSIter") as HTMLInputElement).onchange = (ev) => {
    state.lsMaxIter = Math.max(50, Number((ev.target as HTMLInputElement).value) || 1000);
  };
  (document.getElementById("inpLSRest") as HTMLInputElement).onchange = (ev) => {
    state.lsMaxRestarts = Math.max(0, Number((ev.target as HTMLInputElement).value) || 10);
  };
  (document.getElementById("inpLSSeed") as HTMLInputElement).onchange = (ev) => {
    state.lsSeed = Number((ev.target as HTMLInputElement).value) || DEFAULT_SEED;
  };

  // Simulation controls
  document.getElementById("btnSimPlay")!.onclick = () => state.mapCtrl.togglePlay();
  document.getElementById("btnSimReset")!.onclick = () => state.mapCtrl.resetSimulation();
  (document.getElementById("selSimSpeed") as HTMLSelectElement).onchange = (ev) => {
    state.mapCtrl.setSpeed(Number((ev.target as HTMLSelectElement).value));
  };
  (document.getElementById("simScrub") as HTMLInputElement).oninput = (ev) => {
    state.mapCtrl.scrub(Number((ev.target as HTMLInputElement).value) / 1000);
  };

  // Initial render
  renderToolbarRight();
  refreshBaseMap();
  refreshDynamicUI();
}

boot().catch((err) => {
  document.getElementById("app")!.innerHTML = `<div style="padding:24px;color:#f87171;">Failed to start app: ${String(err)}</div>`;
});
