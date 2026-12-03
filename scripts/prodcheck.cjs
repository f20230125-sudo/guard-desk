// Production check of the live desk: every page loads, shows its heading and logs no errors (both themes), the
// main API endpoints answer, and the main pages fit a phone. Read-only: nothing is clicked that changes anything.
// Run daily by .github/workflows/uptime.yml (a failure fails the job, and GitHub emails the owner) and by hand:
//   node scripts/prodcheck.cjs        (needs the playwright package and a Chromium; PLAYWRIGHT_PATH may point at one)
const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");
const SITE = process.env.SITE || "https://guard-desk.vercel.app";
const API = process.env.API || "https://guard-desk-api.vercel.app";

(async () => {
  const results = [];
  const ok = (name, pass, detail = "") => results.push({ name, pass, detail });
  for (const p of ["/api/health", "/api/floor", "/api/cases", "/api/repos", "/api/bench", "/api/memory", "/api/talk", "/api/recap?minutes=60", "/api/runs?limit=5"]) {
    const t0 = Date.now();
    try {
      const r = await fetch(API + p);
      const body = await r.text();
      ok(`API ${p}`, r.status === 200, `${r.status} ${body.length}B ${Date.now() - t0}ms`);
    } catch (e) {
      ok(`API ${p}`, false, String(e));
    }
  }
  const cases = await (await fetch(API + "/api/cases")).json();
  const caseId = (Array.isArray(cases) ? cases : cases.cases ?? [])[0]?.id;
  // the GPU draws the 3D room on Windows; CI runners draw it in software
  const browser = await chromium.launch(process.platform === "win32" ? { args: ["--use-angle=d3d11", "--ignore-gpu-blocklist"] } : {});
  for (const scheme of ["dark", "light"]) {
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, colorScheme: scheme });
    for (const path of ["/", "/live", "/talk", "/cases", `/cases/${caseId}`, "/repos", "/bench", "/brief", "/team", "/setup"]) {
      const errors = [];
      const onConsole = (m) => m.type() === "error" && errors.push(m.text().slice(0, 160));
      const onPageError = (e) => errors.push(String(e).slice(0, 160));
      page.on("console", onConsole);
      page.on("pageerror", onPageError);
      try {
        const resp = await page.goto(SITE + path, { waitUntil: "networkidle", timeout: 45000 });
        const status = resp?.status() ?? 0;
        await page.waitForTimeout(1500);
        const h1 = await page.locator("h1").first().textContent({ timeout: 5000 }).catch(() => "");
        const real = errors.filter((e) => !/favicon|Failed to load resource: the server responded with a status of 404/.test(e));
        ok(`${scheme} ${path}`, status === 200 && !!h1 && real.length === 0, `${status} h1="${(h1 || "").trim().slice(0, 50)}" errors=${real.length}${real.length ? " " + real[0] : ""}`);
      } catch (e) {
        ok(`${scheme} ${path}`, false, String(e).slice(0, 160));
      }
      page.off("console", onConsole);
      page.off("pageerror", onPageError);
    }
    await page.close();
  }
  const phone = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: "dark" });
  for (const path of ["/", "/live", "/talk", "/bench"]) {
    await phone.goto(SITE + path, { waitUntil: "networkidle", timeout: 45000 });
    const over = await phone.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    ok(`phone ${path} no sideways scroll`, over <= 1, `overflow ${over}px`);
  }
  await browser.close();
  const failed = results.filter((r) => !r.pass);
  for (const r of results) console.log(`${r.pass ? "ok  " : "FAIL"} ${r.name}  ${r.detail}`);
  console.log(`\n${results.length - failed.length}/${results.length} passed`);
  process.exit(failed.length ? 1 : 0);
})().catch((e) => {
  console.error(e);
  process.exit(1);
});
