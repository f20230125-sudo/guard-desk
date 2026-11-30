// Builds viva.pdf from viva.html with Playwright's Chromium (borrowed from the flowboard install).
import { createRequire } from "node:module";
import path from "node:path";
import { pathToFileURL } from "node:url";
const here = path.dirname(new URL(import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1"));
const require = createRequire("D:/claude-workspace/flowboard/package.json");
const { chromium } = require("playwright");
const browser = await chromium.launch();
const tab = await browser.newPage();
await tab.goto(pathToFileURL(path.join(here, "viva.html")).href, { waitUntil: "load" });
await tab.pdf({ path: path.join(here, "Guard-Desk-Viva-Sheet.pdf"), preferCSSPageSize: true, printBackground: true });
await browser.close();
console.log("built viva sheet");
