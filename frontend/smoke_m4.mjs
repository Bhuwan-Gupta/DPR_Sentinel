import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE ?? "playwright");
const origin = "http://127.0.0.1:5173";
const username = "smoke-m4-browser-" + randomUUID();
function local(code) {
  return execFileSync("docker", ["compose", "exec", "-T", "api", "python", "-"], {
    input: code, encoding: "utf8", timeout: 120000,
  });
}

let browser;
try {
  const [project, token, fixture, quote] = JSON.parse(local(
    "import base64,json\nfrom smoke_m4 import issue_token,seed,pdf_lines,WIDTH\n" +
    "token = issue_token(" + JSON.stringify(username) + ")\nproject, _ = seed(token,token,token)\n" +
    "print(json.dumps([project,token,base64.b64encode(pdf_lines([WIDTH], rotation=90)).decode(),WIDTH]))\n",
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
  await page.getByRole("button", { name: "Observations & Impact" }).click();
  await page.getByText("Search editions, inspect clauses and manage rules", { exact: true }).click();
  await page.getByText("Register an edition", { exact: true }).click();
  const editionForm = page.locator("form").filter({ hasText: "Local original PDF" });
  await editionForm.getByLabel("Authority").fill("Synthetic browser authority");
  await editionForm.getByLabel("Edition", { exact: true }).fill("Browser fixture");
  await editionForm.getByLabel("Effective from").fill("2026-01-01");
  await editionForm.getByLabel("Usage rights").fill("Synthetic fixture");
  await editionForm.getByLabel("Local original PDF").setInputFiles({
    name: "synthetic-regulatory.pdf", mimeType: "application/pdf", buffer: Buffer.from(fixture, "base64"),
  });
  await editionForm.getByRole("button", { name: "Register edition" }).click();
  await page.getByText("Verify a clause", { exact: true }).click();
  await page.getByLabel("Source edition").locator("option").filter({ hasText: "Browser fixture" }).waitFor({ state: "attached" });
  await page.getByLabel("PDF page", { exact: true }).fill("1");
  await page.getByLabel("Clause label").fill("F-1");
  await page.getByLabel("Applicability note").fill("Synthetic acceptance scope");
  await page.getByLabel("Exact PDF passage").fill(quote);
  await page.getByRole("button", { name: "Verify and register clause" }).click();
  await page.getByLabel("Cite in draft rule").check();
  await page.getByText("Draft a rule", { exact: true }).click();
  await page.getByLabel("Rule code").fill("browser-deck-width");
  await page.getByLabel("Rule version", { exact: true }).fill("1");
  await page.getByLabel("Corrective action").fill("Review the synthetic width.");
  await page.getByLabel("Parameter", { exact: true }).fill("Deck width");
  await page.getByLabel("Limit", { exact: true }).fill("3.5");
  await page.getByLabel(/^Unit/).selectOption("m");
  await page.getByLabel("Tolerance").fill("0");
  await page.getByRole("button", { name: "Save rule draft" }).click();
  await page.getByText("browser-deck-width · v1 · draft", { exact: true }).click();
  await page.getByLabel("Rationale", { exact: true }).fill("Verified the synthetic requirement PDF.");
  await page.getByRole("button", { name: "Record rule decision" }).click();
  await page.getByText("browser-deck-width · v1 · approved", { exact: true }).waitFor();
  await page.getByLabel("Clause search").fill("deck unsupportedterm");
  const [searchResponse] = await Promise.all([
    page.waitForResponse((response) => response.url().includes("/regulatory/library?") &&
      new URL(response.url()).searchParams.get("q") === "deck unsupportedterm"),
    page.getByRole("button", { name: "Search library" }).click(),
  ]);
  assert.equal((await searchResponse.json()).similarity_coverage, "complete");
  const clauseButton = page.getByRole("button", { name: "Open clause" });
  await clauseButton.click();
  const pdfPane = page.getByRole("region", { name: "Original PDF", exact: true });
  await pdfPane.getByLabel("Evidence highlight").waitFor();
  await page.getByLabel("Include geometry, checklist and BOQ checks").check();
  await page.getByLabel("Regulatory applicability date").fill("2026-06-01");
  await page.getByRole("button", { name: "Run checks" }).click();
  await page.getByRole("button", { name: /Geometry · Deck width.*1\+000/ }).click();
  await page.getByRole("heading", { name: "Geometry · Deck width", exact: true }).waitFor();
  await page.getByText(/Regulatory date 2026-06-01 · Snapshot /).waitFor();
  const ruleLink = page.getByText("Synthetic browser authority · Browser fixture · F-1 · p. 1", { exact: true });
  await ruleLink.last().locator("../..").getByTitle("Open in split comparison pane").click();
  await page.getByRole("region", { name: "Comparison PDF", exact: true }).getByLabel("Evidence highlight").waitFor();
  await page.getByLabel("Decision rationale").fill("Officer reviewed the synthetic observation and source.");
  await page.getByRole("button", { name: "Record decision", exact: true }).click();
  await page.getByText(/v2 · confirm · Officer reviewed/).waitFor();
  await page.getByRole("button", { name: "Export PDF", exact: true }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button", { name: "Download ReportLab PDF" }).click(),
  ]);
  assert.equal((await readFile(await download.path())).subarray(0, 5).toString(), "%PDF-");
  assert.deepEqual(external, []);
  console.log("M4 browser passed: curation, local search, engineering run, regulatory PDF highlights, review and export");
} finally {
  await browser?.close();
  local("from sentinel.admin import revoke_tokens\nrevoke_tokens(" + JSON.stringify(username) + ")\n");
}
