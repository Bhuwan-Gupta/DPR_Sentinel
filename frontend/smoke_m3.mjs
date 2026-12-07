import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE ?? "playwright");
const origin = "http://127.0.0.1:5173";
const username = "smoke-m3-browser-" + randomUUID();
function local(code) {
  return execFileSync("docker", ["compose", "exec", "-T", "api", "python", "-"], {
    input: code, encoding: "utf8", timeout: 120000,
  });
}

let browser;
try {
  const [project, token] = JSON.parse(local(
    "import json\nfrom smoke_m3 import issue_token,seed,grant\n" +
    "token = issue_token(" + JSON.stringify(username) + ")\nproject, _ = seed(token)\n" +
    "for role in ('reviewer','regulatory_curator'): grant(project,token,token,role)\n" +
    "print(json.dumps([project,token]))\n"
  ));
  browser = await chromium.launch({ executablePath: process.env.BROWSER_EXE, headless:true });
  const page = await browser.newPage({viewport:{width:1440,height:960}});
  const external = [];
  await page.route("**/*", route => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    external.push(route.request().url());
    return route.abort();
  });
  await page.goto(origin);
  await page.getByLabel("Access token").fill(token);
  await page.getByLabel("Project ID").fill(project);
  await page.getByRole("button",{name:"Open project"}).click();
  await page.getByRole("button",{name:"Observations & Impact"}).click();
  const run = page.getByRole("button",{name:"Run checks"});
  await run.click();
  await page.getByLabel("Curator approval rationale").fill("Synthetic browser exact-equality approval");
  await page.getByRole("button",{name:"Approve comparison pack"}).click();
  await page.getByRole("button",{name:"Approve comparison pack"}).waitFor({state:"hidden"});
  await run.click();
  await page.getByRole("button",{name:/Measurement mismatch/}).click();
  await page.getByRole("heading",{name:/Measurement mismatch/}).waitFor();
  await page.getByRole("button",{name:"Open",exact:true}).first().click();
  const reference = page.getByText(/Structure: BR-1 .*Value: 9 m/).first().locator("../..");
  await reference.getByTitle("Open in split comparison pane").click();
  for (const name of ["Original PDF","Comparison PDF"]) {
    const pane = page.getByRole("region",{name,exact:true});
    await pane.getByText("Source region highlighted").waitFor();
    assert.ok(await pane.getByLabel("Evidence highlight").isVisible());
  }
  await page.getByLabel("Decision rationale").fill("Both source dimensions checked in split view");
  await page.getByRole("button",{name:"Record decision"}).click();
  await page.getByText(/v2 · confirm · Both source/i).waitFor();
  await page.getByRole("button",{name:/Ambiguous entity match/}).click();
  await page.getByRole("heading",{name:/Ambiguous entity match/}).waitFor();
  await page.getByLabel("Officer decision").selectOption("amend");
  await page.getByLabel("Amendment note").fill("Selected the applicable drawing callout");
  await page.getByLabel(/Officer-selected comparator/).selectOption({index:1});
  await page.getByLabel("Decision rationale").fill("Officer verified the reference callout");
  await page.getByRole("button",{name:"Record decision"}).click();
  await page.getByText(/v2 · amend · Officer verified/i).waitFor();
  await page.getByRole("button",{name:"Export PDF"}).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("button",{name:"Download ReportLab PDF"}).click(),
  ]);
  assert.equal((await readFile(await download.path())).subarray(0,5).toString(),"%PDF-");
  await page.locator("select").filter({has:page.getByRole("option",{name:"Equivalent pairs"})}).selectOption("agreed");
  await page.getByRole("heading",{name:/Equivalent measurements/}).waitFor();
  assert.equal(await page.getByRole("button",{name:"Record decision"}).count(),0);
  assert.deepEqual(external,[]);
  console.log("M3 browser passed: approval, run, paired originals, officer decisions, equivalent pair and PDF download");
} finally {
  await browser?.close();
  local("from sentinel.admin import revoke_tokens\nrevoke_tokens(" + JSON.stringify(username) + ")\n");
}
