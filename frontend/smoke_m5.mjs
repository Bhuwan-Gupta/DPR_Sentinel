import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE ?? "playwright");
const origin = "http://127.0.0.1:5173";
const username = "smoke-m5-browser-" + randomUUID();
const local = (code) => execFileSync("docker", ["compose", "exec", "-T", "api", "python", "-"], {
  input: code, encoding: "utf8", timeout: 120_000,
});

let browser;
try {
  const [project, target, token] = JSON.parse(local(
    "import json\nfrom smoke_m5 import issue_token, seed\n" +
    "token = issue_token(" + JSON.stringify(username) + ")\n" +
    "project, _, target, _, _ = seed(token, token, token)\nprint(json.dumps([project, target, token]))\n",
  ));
  browser = await chromium.launch({ executablePath: process.env.BROWSER_EXE, headless: true });
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  const external = [];
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    external.push(route.request().url());
    return route.abort();
  });
  await page.goto(origin);
  await page.getByLabel("Access token").fill(token);
  await page.getByLabel("Project ID").fill(project);
  await page.getByRole("button", { name: "Open project" }).click();
  const [graphResponse] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/revisions/${target}/graph?`) && r.ok()),
    page.getByRole("button", { name: "Knowledge Graph" }).click(),
  ]);
  const graph = await graphResponse.json();
  assert.equal(graph.stale, false);
  const node = graph.nodes.find((n) => n.observation_id && n.label.includes("BR-CHANGED"));
  const structure = graph.structures.find((s) => s.label === "BR-CHANGED");
  await page.getByLabel("Structure", { exact: true }).selectOption(structure.id);
  await page.locator('[aria-label="Engineering knowledge graph canvas"] canvas').first().waitFor();
  const element = page.getByLabel("Graph element");
  await element.selectOption(node.id);
  const pdf = page.getByRole("region", { name: "Original PDF", exact: true });
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/evidence/${node.evidence_id}`) && r.ok()),
    page.getByRole("button", { name: "Open source evidence", exact: true }).click(),
  ]);
  await pdf.getByLabel("Evidence highlight").waitFor();
  await page.getByRole("button", { name: "Open observation", exact: true }).click();
  await page.getByRole("heading", { name: node.label, exact: true }).waitFor();
  const [chainageResponse] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/revisions/${target}/chainage?`) && r.ok()),
    page.getByRole("button", { name: "Chainage Strip" }).click(),
  ]);
  const chainage = await chainageResponse.json();
  assert.equal(chainage.markers.find((m) => m.observation_id === node.id).evidence_id, node.evidence_id);
  const station = page.getByRole("button", { name: `Open ${node.label} at 2+000`, exact: true });
  await station.waitFor();
  assert.ok((await station.boundingBox()).width > 0);
  const interval = chainage.markers.find((m) => m.end_m === "1250");
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/evidence/${interval.evidence_id}`) && r.ok()),
    page.getByRole("button", { name: `Open ${interval.label} at ${interval.station_label}`, exact: true }).click(),
  ]);
  assert.equal(await page.getByText("Unresolved station equation", { exact: true }).count(), 1);
  await page.getByLabel("Alignment", { exact: true }).selectOption("nh-2");
  await page.getByRole("heading", { name: "nh-2 · lhs", exact: true }).waitFor();
  assert.equal(await page.getByRole("heading", { name: "nh-1 · lhs", exact: true }).count(), 0);
  const [diffResponse] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/revisions/${target}/diff?`) && r.ok()),
    page.getByRole("button", { name: /Revision Diff/ }).click(),
  ]);
  const diff = await diffResponse.json();
  const item = diff.items.find((i) => i.category === "page_moved" && i.entity_key.includes("br-moved"));
  const pageMove = page.locator("li").filter({ hasText: /page moved/i }).filter({ hasText: "br-moved" });
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/evidence/${item.base_evidence_id}`) && r.ok()),
    page.waitForResponse((r) => r.url().endsWith(`/evidence/${item.target_evidence_id}`) && r.ok()),
    pageMove.getByRole("button", { name: "Compare PDFs" }).click(),
  ]);
  await pdf.getByLabel("Evidence highlight").waitFor();
  await page.getByRole("region", { name: "Comparison PDF", exact: true }).getByLabel("Evidence highlight").waitFor();

  const [costProject, costRevision, costRun] = JSON.parse(local(
    "import json\nfrom smoke_m5 import verify_cost\n" +
    "token = " + JSON.stringify(token) + "\nprint(json.dumps(verify_cost(token, token)))\n",
  ));
  await page.goto(origin);
  await page.getByLabel("Access token").fill(token);
  await page.getByLabel("Project ID").fill(costProject);
  await page.getByRole("button", { name: "Open project" }).click();
  await page.getByRole("button", { name: "Observations & Impact" }).click();
  await page.getByLabel("Recent revision runs").selectOption(costRun);
  await page.getByText("USD 2.75", { exact: true }).waitFor();
  const [costGraphResponse] = await Promise.all([
    page.waitForResponse((r) => r.url().includes(`/revisions/${costRevision}/graph?`) && r.ok()),
    page.getByRole("button", { name: "Knowledge Graph" }).click(),
  ]);
  const costGraph = await costGraphResponse.json();
  assert.equal(costGraph.stale, false);
  const priced = costGraph.nodes.find((n) => n.impact?.signed_exposure === "4.00");
  const overlap = costGraph.nodes.find((n) => n.impact?.overlap_group);
  await page.getByLabel("Graph element").selectOption(priced.id);
  await page.getByText("Estimated exposure USD 4.00 · increase", { exact: true }).waitFor();
  await page.getByText("Synthetic BOQ line unit rate", { exact: true }).waitFor();
  await page.getByLabel("Graph element").selectOption(overlap.id);
  await page.getByText("Unpriced exposure · Potential overlap", { exact: true }).waitFor();
  assert.deepEqual(external, []);
  console.log("M5 browser graph, linked observation, chainage, split revision PDFs, pricing and loopback requests passed");
} finally {
  try {
    await browser?.close();
  } finally {
    local("from smoke_m5 import revoke_tokens\nrevoke_tokens(" + JSON.stringify(username) + ")\n");
  }
}
