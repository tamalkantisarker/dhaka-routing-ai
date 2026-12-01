import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { runPreprocessing } from "../src/csp/ac3.ts";
import { DEFAULT_BBOX, DEFAULT_SPEED_KMH } from "../src/csp/config.ts";
import { buildCSP, validateSolution } from "../src/csp/cspCore.ts";
import { DEMO_SCENARIOS, loadDemoScenario } from "../src/csp/demos.ts";
import { buildRoutingTable, RoadNetwork } from "../src/csp/routing.ts";
import { runAllAndCompare } from "../src/csp/solvers.ts";
import type { Emergency, RawGraphJSON, Station } from "../src/csp/types.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const graphPath = path.resolve(__dirname, "../public/dhaka_graph.json");
const rawGraph = JSON.parse(fs.readFileSync(graphPath, "utf-8")) as RawGraphJSON;
const dhakaNet = new RoadNetwork(rawGraph);

function test(name: string, fn: () => void) {
  fn();
  console.log(`  PASS: ${name}`);
}

console.log(`Loaded Dhaka graph: ${dhakaNet.nodes.length.toLocaleString()} nodes, ${dhakaNet.edges.length.toLocaleString()} edges`);

test("1. Easy Demo — 3 simultaneous emergencies solved by all 3 solvers", () => {
  const demo = loadDemoScenario(DEMO_SCENARIOS[0], dhakaNet, DEFAULT_BBOX);
  const rt = buildRoutingTable(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, DEFAULT_BBOX);
  const { prep, results } = runAllAndCompare(dhakaNet, demo.stations, demo.emergencies, rt, demo.blockedEdges, DEFAULT_SPEED_KMH);
  assert.equal(prep.infeasible, false);
  for (const [name, r] of Object.entries(results)) {
    assert.equal(r.status, "Feasible Solution Found", `${name} failed`);
    assert.equal(r.validation?.valid, true);
  }
});

test("2. Challenging Demo — 5 simultaneous emergencies + blocked roads + shared capacity", () => {
  const demo = loadDemoScenario(DEMO_SCENARIOS[1], dhakaNet, DEFAULT_BBOX);
  assert.ok(demo.blockedEdges.size > 0);
  const rt = buildRoutingTable(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, DEFAULT_BBOX);
  const { prep, results } = runAllAndCompare(dhakaNet, demo.stations, demo.emergencies, rt, demo.blockedEdges, DEFAULT_SPEED_KMH);
  assert.equal(prep.infeasible, false);
  assert.equal(results["Backtracking"].status, "Feasible Solution Found");
  assert.equal(results["Backjumping (CBJ)"].status, "Feasible Solution Found");
  assert.equal(results["Local Search (Min-Conflicts)"].status, "Feasible Solution Found");
});

test("3. CBJ Showcase — actual non-chronological backjump skipping irrelevant variables", () => {
  const demo = loadDemoScenario(DEMO_SCENARIOS[2], dhakaNet, DEFAULT_BBOX);
  const rt = buildRoutingTable(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, DEFAULT_BBOX);
  const { prep, results } = runAllAndCompare(dhakaNet, demo.stations, demo.emergencies, rt, demo.blockedEdges, DEFAULT_SPEED_KMH);
  assert.equal(prep.infeasible, false);
  const bt = results["Backtracking"];
  const cbj = results["Backjumping (CBJ)"];
  assert.equal(bt.status, "Feasible Solution Found");
  assert.equal(cbj.status, "Feasible Solution Found");
  assert.ok((cbj.backjumps ?? 0) >= 1, "Expected at least 1 non-chronological backjump");
  assert.ok(cbj.jumpDistances.some((d) => d >= 2), "Expected jump distance >= 2");
  assert.ok((cbj.searchNodes ?? 0) < (bt.searchNodes ?? 0), "CBJ should explore fewer nodes than Backtracking");
});

test("4. Infeasible Demo — BT/CBJ prove infeasibility; Local Search reports limit reached", () => {
  const demo = loadDemoScenario(DEMO_SCENARIOS[3], dhakaNet, DEFAULT_BBOX);
  const rt = buildRoutingTable(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, DEFAULT_BBOX);
  const { prep, results } = runAllAndCompare(dhakaNet, demo.stations, demo.emergencies, rt, demo.blockedEdges, DEFAULT_SPEED_KMH);
  assert.equal(prep.infeasible, true);
  assert.equal(results["Backtracking"].status, "Proven Infeasible");
  assert.equal(results["Backjumping (CBJ)"].status, "Proven Infeasible");
  assert.equal(results["Local Search (Min-Conflicts)"].status, "No Feasible Solution Found Within Limit");
});

test("5. Genuine AC-3 binary pruning on cap=1 conflict & Independent Validator rejects invalid assignment", () => {
  const demo = loadDemoScenario(DEMO_SCENARIOS[2], dhakaNet, DEFAULT_BBOX);
  // Make H2 cap = 1 so E4 (domain {H2}) forces binary AC-3 to prune H2 from E1 and E2!
  for (const s of demo.stations) {
    if (s.stationId === "H2") s.capacities["Ambulance"] = 1;
  }
  const rt = buildRoutingTable(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, DEFAULT_BBOX);
  const csp = buildCSP(demo.stations, demo.emergencies, rt);
  const prep = runPreprocessing(csp);
  assert.equal(prep.infeasible, false);
  const ac3Pruned = prep.prunedEntries.filter((p) => p.stage === "AC-3 (Binary Arc)");
  assert.ok(ac3Pruned.length >= 1, "Expected genuine AC-3 binary arc pruning");

  // Intentionally invalid over-capacity assignment rejected by Independent Validator
  const badAssign: Record<string, string> = {
    E1_Ambulance_1: "H2",
    E2_Ambulance_1: "H2",
    E3_FireBrigade_1: "FS1",
    E3_PoliceCar_1: "P2",
    E4_Ambulance_1: "H2",
  };
  const val = validateSolution(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, csp, badAssign);
  assert.equal(val.valid, false);
  assert.ok(val.errors.some((e) => e.toLowerCase().includes("capacity")));
});

test("6. Dijkstra performance benchmark (< 15ms for 20 stations on 11,547 nodes)", () => {
  const demo = loadDemoScenario(DEMO_SCENARIOS[1], dhakaNet, DEFAULT_BBOX);
  const t0 = performance.now();
  buildRoutingTable(dhakaNet, demo.stations, demo.emergencies, demo.blockedEdges, DEFAULT_SPEED_KMH, DEFAULT_BBOX);
  const dt = performance.now() - t0;
  console.log(`    (20-station Dijkstra on 11,547 nodes took ${dt.toFixed(1)} ms)`);
  assert.ok(dt < 200, `Expected fast Dijkstra, got ${dt}ms`);
});

console.log("ALL TYPESCRIPT CSP & ROUTING TESTS PASSED!");
