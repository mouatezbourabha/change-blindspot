// Drives the built dashboard in an installed browser (Edge or Chrome), on the real local server and
// the sample repository. Run `npm run build` first. Screenshots go to e2e/screenshots.
import assert from "node:assert/strict";
import { execFileSync, spawn, type ChildProcess } from "node:child_process";
import { cpSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { after, before, test } from "node:test";
import { chromium, type Browser, type Page } from "playwright-core";

const root = resolve(import.meta.dirname, "../..");
const work = mkdtempSync(join(tmpdir(), "blindspot-e2e-"));
const shop = join(work, "shop");
const shots = join(import.meta.dirname, "screenshots");
const port = 8731;
const home = `http://127.0.0.1:${port}/`;
let server: ChildProcess;
let browser: Browser;
let page: Page;
const problems: string[] = [];

before(async () => {
  mkdirSync(shots, { recursive: true });
  cpSync(join(root, "tests/fixtures/sample-shop"), shop, { recursive: true });
  const git = (...a: string[]) =>
    execFileSync("git", ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", ...a], { cwd: shop, stdio: "ignore" });
  git("init", "-q");
  git("add", "-A");
  git("commit", "-q", "-m", "first");
  const tax = join(shop, "src/pricing/tax.ts");
  writeFileSync(tax, readFileSync(tax, "utf8").replace("rate: number = TAX_RATE", "rate: number"));

  server = spawn("uv", ["run", "--project", root, "python", "-m", "change_blindspot", "dashboard", "--port", String(port), "--no-browser"], {
    env: { ...process.env, BLINDSPOT_DATA: join(work, "data") },
    stdio: "inherit",
  });
  for (let i = 0; ; i++) {
    if (await fetch(home).then((r) => r.ok, () => false)) break;
    assert.ok(i < 120, "the server did not start");
    await new Promise((r) => setTimeout(r, 500));
  }
  for (const channel of ["msedge", "chrome"]) {
    browser = await chromium.launch({ channel }).catch(() => undefined as never);
    if (browser) break;
  }
  assert.ok(browser, "Edge or Chrome is needed");
  page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: "dark", locale: "en-GB" });
  page.setDefaultTimeout(30_000);
  page.on("pageerror", (e) => problems.push(e.message));
  page.on("console", (m) => m.type() === "error" && problems.push(`${m.text()} ${m.location().url}`));
  page.on("request", (r) => !r.url().startsWith(home) && !r.url().startsWith("data:") && problems.push(`left the machine: ${r.url()}`));
});

after(async () => {
  await browser?.close();
  if (server?.pid && process.platform === "win32") {
    execFileSync("taskkill", ["/pid", String(server.pid), "/t", "/f"], { stdio: "ignore" });
  } else server?.kill();
  rmSync(work, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
});

const shot = (name: string) => page.screenshot({ path: join(shots, `${name}.png`) });
const heading = () => page.getByRole("heading", { level: 1 });

test("opens a repository, and refuses a folder that does not exist", async () => {
  await page.goto(home);
  // Someone new finds the guide, and its example works without a project.
  await page.getByRole("link", { name: "Read the guide and try an example" }).click();
  await page.getByRole("heading", { name: "Know what a change breaks, before you make it" }).waitFor();
  await page.getByRole("button", { name: "Run this example for real" }).click();
  await page.getByText("2 places in 2 files would no longer compile.").waitFor();
  await page.locator(".react-flow__node").first().waitFor();
  await page.getByRole("button", { name: "example" }).click();
  await page.getByLabel("Folder").fill(join(work, "nowhere"));
  await page.getByRole("button", { name: "Open", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: "Repository not found" }).waitFor();
  await page.getByLabel("Folder").fill(shop);
  await page.getByRole("button", { name: "Open", exact: true }).click();
  await page.getByRole("heading", { name: "shop" }).waitFor();
  await page.getByText("2 files import each other").waitFor();
  const logo = page.getByRole("link", { name: "Made by Mouatez Bourabha" }).locator("img");
  assert.ok(await logo.evaluate((i: HTMLImageElement) => i.complete && i.naturalWidth > 0), "the signature is shown");
  await shot("overview");
  problems.length = 0; // The refusal above is logged by the browser.
});

test("explains the uncommitted changes", async () => {
  await page.getByRole("button", { name: "Analyse my uncommitted changes" }).click();
  await page.waitForURL(/impact\/\?id=/);
  await page.getByText("parameter rate became required", { exact: true }).waitFor();
  await page.locator(".react-flow__node").first().waitFor();
  assert.equal(await page.locator(".react-flow__node").count(), 6);
  await shot("impact");
  await page.locator(".react-flow__node", { hasText: "CheckoutService.checkout" }).click();
  await page.getByText("src/services/checkout.ts:15", { exact: true }).waitFor();
  await page.getByRole("tab", { name: /^Tests/ }).click();
  await page.getByRole("button", { name: "adds tax" }).waitFor();
  await page.getByText("Test computeTax through its new signature.").waitFor();
});

test("simulates a change chosen with the keyboard", async () => {
  await page.getByRole("link", { name: "Simulator" }).click();
  await page.getByLabel("What to change").fill("Repository.save");
  await page.getByRole("option").first().waitFor();
  const interfaceMethod = page.getByRole("option", { name: "in src/repositories/repository.ts" });
  while ((await interfaceMethod.getAttribute("aria-selected")) !== "true") await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await page.getByText("Used today by").waitFor();
  await page.getByText("Change its return type").click();
  await page.getByLabel("New return type").fill("Promise<void>");
  await shot("simulator");
  await page.getByRole("button", { name: "See what would break" }).click();
  await page.waitForURL(/simulator\/\?id=/);
  await page.getByText("2 places in 2 files would no longer compile.").waitFor();
  await page.locator(".react-flow__node").first().waitFor();
  await shot("simulation");
  await page.getByRole("tab", { name: /Still compiles/ }).click();
  await page.getByText("src/services/checkout.ts:17", { exact: true }).waitFor();
});

test("shows mistakes next to the form", async () => {
  await page.goto(`${home}simulator/?target=${encodeURIComponent("src/pricing/tax.ts#computeTax")}`);
  await page.getByLabel("New name").fill("not valid");
  await page.getByRole("button", { name: "See what would break" }).click();
  await page.getByRole("alert").filter({ hasText: "not a valid name" }).waitFor();
  problems.length = 0;
});

test("explores symbols and their users", async () => {
  await page.getByRole("link", { name: "Explorer" }).click();
  await page.getByText("Import cycles").waitFor();
  await page.getByRole("link", { name: /^tax\.ts/ }).click();
  await page.getByRole("link", { name: "computeTax", exact: true }).click();
  await page.getByText("src/pricing/total.ts:3").waitFor();
  await shot("explorer");
});

test("keeps the history, and deletes from it", async () => {
  await page.getByRole("link", { name: "History" }).click();
  await page.getByText("2 analyses of this repository").waitFor();
  await shot("history");
  await page.getByRole("button", { name: "Simulations" }).click();
  assert.equal(await page.locator("tbody tr").count(), 1);
  await page.getByRole("button", { name: /^Delete return type/ }).click();
  await page.getByText("1 analysis of this repository").waitFor();
});

test("saves settings that change the next analysis", async () => {
  await page.getByRole("link", { name: "Settings" }).click();
  await page.getByLabel("Leave out").fill("tests/");
  await page.getByLabel("Allow explanations").click();
  await shot("settings");
  await page.getByRole("button", { name: "Save settings" }).click();
  await page.getByText("Saved. The next analysis uses them.").waitFor();
  await page.getByRole("link", { name: "Overview" }).click();
  await page.getByText("No test was found in this repository.").waitFor();
  await page.getByRole("link", { name: /HEAD/ }).click();
  await page.getByRole("button", { name: "Show what Claude would receive" }).click();
  await page.getByText("facts would be sent to the Claude API").waitFor();
});

test("works on a phone, in light, without overflow", async () => {
  await page.getByRole("button", { name: "Light theme" }).click();
  assert.equal(await page.evaluate(() => document.documentElement.classList.contains("dark")), false);
  await page.waitForTimeout(300);
  await shot("light");
  await page.setViewportSize({ width: 390, height: 844 });
  for (const name of ["Overview", "Explorer", "Impact", "Simulator", "History", "Settings"]) {
    await page.getByRole("link", { name, exact: true }).click();
    await heading().first().waitFor();
    await page.waitForLoadState("networkidle");
    const extra = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    const wide = extra > 0 && (await page.evaluate(() => [...document.querySelectorAll("main *")].filter((e) => e.getBoundingClientRect().right > innerWidth).map((e) => `${e.tagName} ${(e.textContent ?? "").slice(0, 60)}`).slice(-3).join(" | ")));
    assert.ok(extra <= 0, `${name} overflows by ${extra}px: ${wide}`);
    await shot(`phone-${name.toLowerCase()}`);
  }
});

test("speaks French, and analyses Python", async () => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${home}settings/`);
  await page.getByLabel("Leave out").fill("");
  await page.getByRole("button", { name: "Save settings" }).click();
  await page.getByText("Saved. The next analysis uses them.").waitFor();
  await page.getByLabel("Language of the interface").click();
  await page.getByRole("option", { name: "Français" }).click();
  await page.getByRole("heading", { name: "Réglages" }).waitFor();
  await page.getByRole("textbox", { name: "Dossier" }).fill(join(work, "rien"));
  await page.getByRole("button", { name: "Ouvrir", exact: true }).click();
  await page.getByRole("alert").filter({ hasText: "Dépôt introuvable" }).waitFor();
  problems.length = 0; // The refusal above is logged by the browser.
  await page.getByRole("textbox", { name: "Dossier" }).fill(join(root, "tests/fixtures/sample-shop-py"));
  await page.getByRole("button", { name: "Ouvrir", exact: true }).click();
  await page.getByRole("button", { name: "sample-shop-py" }).waitFor();
  await page.getByRole("link", { name: "Simulateur" }).click();
  await page.getByLabel("Quoi changer").fill("compute_tax");
  await page.getByRole("option").first().click();
  await page.getByText("Changer sa signature").click();
  await page.getByRole("button", { name: "Partir de celle-ci" }).click();
  assert.equal(await page.getByLabel("Nouvelle signature").inputValue(), "(amount: float, rate: float = ...) -> float");
  await page.getByLabel("Nouvelle signature").fill("(amount: float, rate: float) -> float");
  await page.getByRole("button", { name: "Voir ce qui casserait" }).click();
  await page.getByText("1 endroit dans 1 fichier ne marcherait plus.").waitFor();
  await page.getByText('Argument manquant pour le paramètre "rate"').first().waitFor();
  await page.locator(".react-flow__node").first().waitFor();
  await shot("french-python");
  await page.getByRole("link", { name: "Guide" }).click();
  await page.getByRole("heading", { name: "Savoir ce qu'un changement casse, avant de le faire" }).waitFor();
  await page.screenshot({ path: join(shots, "guide.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "the guide overflows");
  await page.screenshot({ path: join(shots, "phone-guide.png"), fullPage: true });
});

test("nothing failed in the console, and nothing left the machine", () => {
  assert.deepEqual(problems, []);
});
