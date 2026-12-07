import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";

const { chromium } = createRequire(import.meta.url)(process.env.PLAYWRIGHT_MODULE ?? "playwright");
const target = process.argv[2];
assert.ok(["staging", "deployed"].includes(target), "Choose staging or deployed explicitly");
const origin = target === "staging" ? "http://127.0.0.1:15173" : "http://127.0.0.1:5173";
const dockerArgs = target === "staging" ? ["exec", "-i", process.env.STAGING_API_CONTAINER ?? "dpr-review-api"] : ["compose", "exec", "-T", "api"];
const fixtureSource = readFileSync(new URL("../backend/browser_review_fixture.py", import.meta.url));
function fixture(...args) {
  return JSON.parse(execFileSync("docker", [...dockerArgs, "python", "-", ...args], { input: fixtureSource, encoding: "utf8" }));
}

const browser = await chromium.launch({ executablePath: process.env.BROWSER_EXE, headless: true });
let user;
try {
  const page = await browser.newPage();
  const pageErrors = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  await page.route("**/*", route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  user = fixture("seed");
  await page.goto(origin);
  await page.getByLabel("Username", { exact: true }).fill(user.username);
  await page.getByLabel("Password", { exact: true }).fill(user.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const project = page.getByRole("button", { name: new RegExp(user.project) });
  await project.waitFor();
  await page.reload();
  await project.click();
  const queue = page.getByRole("button", { name: "Review finding", exact: true });
  for (const [i, decision] of ["confirm", "amend", "dismiss"].entries()) {
    await queue.first().click();
    const form = page.locator("form").filter({ has: page.getByRole("button", { name: "Record decision" }) });
    const reason = "Synthetic browser rationale for " + decision;
    await form.getByLabel("Officer decision").selectOption(decision);
    if (decision === "amend") await form.getByLabel("Amendment note").fill("Synthetic amendment");
    await form.getByLabel("Decision rationale").fill(reason);
    const saved = page.waitForResponse(r => r.request().method() === "POST" && r.url().endsWith("/reviews"));
    await form.getByRole("button", { name: "Record decision" }).click();
    assert.equal((await saved).status(), 201);
    await page.getByText(new RegExp("v2 .*" + reason)).waitFor();
    await page.getByText("By " + user.username, { exact: false }).waitFor();
    if (decision === "amend") await page.getByText(/v2 .*Synthetic amendment/).waitFor();
    await page.waitForFunction(n => [...document.querySelectorAll("button")].filter(b => b.textContent.trim() === "Review finding").length === n, 2 - i);
  }
  await page.getByText(/The project review queue is clear/).waitFor();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.getByRole("button", { name: "Sign in", exact: true }).waitFor();
  assert.equal((await page.request.get(origin + "/api/v1/auth/me")).status(), 401);
  assert.deepEqual(pageErrors, []);
  console.log(target + " Chromium PASS: login, session reload, project picker, all three decisions, reasons, amendment, reviewer history, empty queue and logout");
} finally {
  try {
    if (user) assert.equal(fixture("retire", user.id).retired, true);
  } finally {
    await browser.close();
  }
}
