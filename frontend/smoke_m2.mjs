import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE ?? "playwright");
const origin = "http://127.0.0.1:5173";
const seed = `
from base64 import b64encode
from json import dumps
from uuid import uuid4
from smoke_m2 import fixtures
from sentinel.admin import issue_token
username = "smoke-browser-" + uuid4().hex
print(dumps([username, issue_token(username), *[b64encode(pdf).decode() for pdf in fixtures()]]))
`;

function runLocalPython(code) {
  return execFileSync("docker", ["compose", "exec", "-T", "api", "python", "-"], {
    input: code, encoding: "utf8", maxBuffer: 10 * 1024 * 1024,
  });
}

const [username, token, schedule, drawing] = JSON.parse(runLocalPython(seed));
let browser;
try {
  const response = await fetch(origin + "/api/v1/projects", {
    method: "POST",
    headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
    body: JSON.stringify({ name: "Synthetic browser acceptance" }),
  });
  assert.equal(response.status, 201);
  const project = await response.json();
  browser = await chromium.launch({ executablePath: process.env.BROWSER_EXE, headless: true });
  const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
  const external = [];
  await page.route("**/*", (route) => {
    const url = route.request().url();
    if (url.startsWith(origin + "/")) return route.continue();
    external.push(url);
    return route.abort();
  });
  const document = await page.goto(origin);
  assert.match(document.headers()["content-security-policy"], /default-src 'self'/);
  for (const path of ["/@vite/client", "/src/main.tsx"]) {
    assert.equal((await page.request.get(origin + path)).status(), 404);
  }
  await page.getByText("API ready", { exact: true }).waitFor();
  await page.getByLabel("Access token").fill(token);
  await page.getByLabel("Project ID").fill(project.id);
  await page.getByRole("button", { name: "Open project" }).click();
  await page.getByLabel("New revision label").fill("Synthetic PDF.js revision");
  await page.getByRole("button", { name: "Create revision" }).click();

  async function upload(role, name, bytes) {
    await page.getByLabel("Document role").selectOption(role);
    await page.getByLabel("PDF", { exact: true }).setInputFiles({
      name, mimeType: "application/pdf", buffer: Buffer.from(bytes, "base64"),
    });
    await page.getByRole("button", { name: "Upload PDF" }).click();
  }

  await upload("schedule", "synthetic-schedule.pdf", schedule);
  await page.getByText("1 documents · 1 pages", { exact: false }).waitFor();
  await upload("drawing", "synthetic-drawing.pdf", drawing);
  await page.getByText("2 documents · 4 pages", { exact: false }).waitFor();
  const [seal] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith("/seal") && response.request().method() === "POST"),
    page.getByRole("button", { name: "Seal and extract" }).click(),
  ]);
  assert.equal(seal.status(), 200);
  await page.getByText("3 extracted · 0 pending · 1 need review", { exact: false }).waitFor();

  async function verifyHighlight(width, height) {
    await page.getByText("Source region highlighted", { exact: true }).waitFor();
    const anchor = await page.getByLabel("Evidence highlight").evaluate((highlight) => {
      const canvas = highlight.parentElement.querySelector("canvas");
      const viewport = canvas.getBoundingClientRect();
      const region = highlight.getBoundingClientRect();
      const scaleX = canvas.width / viewport.width;
      const scaleY = canvas.height / viewport.height;
      const data = canvas.getContext("2d").getImageData(
        Math.ceil((region.x - viewport.x + 3) * scaleX),
        Math.ceil((region.y - viewport.y + 3) * scaleY),
        Math.floor((region.width - 6) * scaleX), Math.floor((region.height - 6) * scaleY),
      ).data;
      let dark = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (data[i] < 100 && data[i + 1] < 100 && data[i + 2] < 100 && data[i + 3] > 200) dark++;
      }
      return { width: viewport.width, height: viewport.height, dark };
    });
    assert.equal(anchor.width, width);
    assert.equal(anchor.height, height);
    assert.ok(anchor.dark > 40, "The highlight contains visible source text");
  }

  await page.getByLabel("Submitted document").selectOption({ label: "schedule · synthetic-schedule.pdf" });
  await page.getByRole("button", { name: /table cell.*12\.50 m/i }).click();
  await verifyHighlight(600, 450);
  await page.getByLabel("Zoom").selectOption("1.5");
  await verifyHighlight(900, 675);

  await page.getByLabel("Submitted document").selectOption({ label: "drawing · synthetic-drawing.pdf" });
  await page.getByRole("button", { name: /drawing callout.*WIDTH 12\.50 m/i }).click();
  await verifyHighlight(510, 600);
  await page.getByRole("button", { name: "D-2 · extracted" }).click();
  await page.getByRole("button", { name: /drawing callout.*SCAN WIDTH/i }).click();
  await verifyHighlight(600, 450);
  await page.getByRole("region", { name: "Pages needing review" })
    .getByRole("button", { name: /synthetic-drawing\.pdf · Page D-3/ }).click();
  await page.getByText("Page-only evidence", { exact: true }).waitFor();
  assert.equal(await page.getByLabel("Evidence highlight").count(), 0);
  assert.deepEqual(external, []);
  console.log("PDF.js browser smoke passed: uploads, coverage, table cell, rotated/cropped callout, OCR, zoom and page-only evidence");
} finally {
  await browser?.close();
  runLocalPython(`from sentinel.admin import revoke_tokens\nrevoke_tokens(${JSON.stringify(username)})\n`);
}
