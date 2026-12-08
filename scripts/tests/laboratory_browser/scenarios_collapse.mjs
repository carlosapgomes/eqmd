// S2 collapse scenario: real Chrome, Bootstrap Collapse, clipboard parity (verification.md).
import path from "node:path";

import { chromium } from "playwright-core";

import {
  buildExpectedCopyText,
  openAuthenticatedTimeline,
} from "./scenarios.mjs";

function assert(condition, message) {
  if (!condition) throw new Error(`assertion failed: ${message}`);
}

function makeCheck(assertions) {
  return (name, condition) => {
    assert(condition, name);
    assertions.push(name);
  };
}

function cardFor(page, eventPk) {
  return page.locator(`article[aria-labelledby="event-${eventPk}-title"]`);
}

async function assertShortAndLegacyUnaffected(page, handshake, check) {
  const shortCard = cardFor(page, handshake.event_pk);
  check("short release card present once", (await shortCard.count()) === 1);
  check("short release has no collapse toggle", (await shortCard.locator('[data-bs-toggle="collapse"]').count()) === 0);
  check("short release items visible inline", await shortCard.locator("ul li").first().isVisible());

  const legacyCard = cardFor(page, handshake.legacy_event_pk);
  check("legacy card present once", (await legacyCard.count()) === 1);
  check("legacy card has no collapse toggle", (await legacyCard.locator('[data-bs-toggle="collapse"]').count()) === 0);
  check("legacy card keeps neutral structure", (await legacyCard.locator(".copy-content-btn").count()) === 0 && (await legacyCard.locator("a[href*='/labresults/release/']").count()) === 0);
}

async function assertCollapsedAndCopy(page, longCard, longData, expectedCopy, runRoot, check) {
  const targetId = `lab-items-${longData.event_pk}`;
  const toggle = longCard.locator('button[data-bs-toggle="collapse"]');
  const container = longCard.locator(`#${targetId}`);
  check("long card has collapsed toggle", (await toggle.getAttribute("aria-expanded")) === "false");
  check("long card toggle targets items container", (await toggle.getAttribute("aria-controls")) === targetId);
  check("long card items container not visible initially", (await container.isVisible()) === false);
  check("long card summary shows count and ordered labels", (await longCard.innerText()).includes(longData.expected_summary));
  check("closed label shown while collapsed", (await toggle.locator(".lab-toggle-closed").isVisible()) && !(await toggle.locator(".lab-toggle-open").isVisible()));
  check("update badge visible while collapsed", await longCard.locator(".badge", { hasText: "Atualizado em" }).isVisible());
  check("technical attribution visible while collapsed", await longCard.locator(".event-creator", { hasText: "Sistema — Laboratório" }).isVisible());
  await page.screenshot({ path: path.join(runRoot, "collapse-closed.png"), fullPage: true });
  await longCard.locator(".copy-content-btn").first().click();
  await page.waitForTimeout(500);
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  check("copy while collapsed matches full grouped text", copied === expectedCopy && !copied.includes(longData.old_value));
  const toast = await page.locator(".toast").last().innerText().catch(() => "");
  check("copy while collapsed shows success feedback", toast.includes("copiado"));
  return { toggle, container, targetId };
}

async function assertExpandedInPlace(page, toggle, container, targetId, longData, expectedCopy, runRoot, check) {
  await toggle.click();
  await page.waitForFunction(
    (id) => {
      const el = document.getElementById(id);
      return Boolean(el && el.classList.contains("show") && !el.classList.contains("collapsing"));
    },
    targetId,
    { timeout: 10000 }
  );
  check("expanded container is visible", (await container.isVisible()) === true);
  check("toggle aria-expanded switched to true", (await toggle.getAttribute("aria-expanded")) === "true");
  check("toggle label switched to open state", (await toggle.locator(".lab-toggle-open").isVisible()) && !(await toggle.locator(".lab-toggle-closed").isVisible()));
  const rendered = await container.evaluate((el) => ({
    headers: [...el.querySelectorAll("h4")].map((h) => h.textContent.trim()),
    items: [...el.querySelectorAll("li")].map((li) => li.textContent.trim()),
  }));
  const expectedLines = expectedCopy.split("\n").filter((line) => !line.startsWith("Resultados") && !line.startsWith("["));
  check("expanded headers follow clinical order", JSON.stringify(rendered.headers) === JSON.stringify(["Hemograma", "Eletrólitos", "Outros"]));
  check("expanded items match copy order", JSON.stringify(rendered.items) === JSON.stringify(expectedLines) && rendered.items.includes(`Hemoglobina: ${longData.new_value}`));
  await page.screenshot({ path: path.join(runRoot, "collapse-open.png"), fullPage: true });
}

async function assertDetailParity(page, longCard, expectedCopy, runRoot, check) {
  await longCard.locator('a[href*="/labresults/release/"]').first().click();
  await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
  const detail = await page.evaluate(() => {
    const nodes = [...document.querySelectorAll("main .container h2, main .container h3, main .container ul")];
    const historyIdx = nodes.findIndex((n) => n.tagName === "H2" && n.textContent.includes("Histórico"));
    const current = historyIdx === -1 ? nodes : nodes.slice(0, historyIdx);
    return {
      headers: current.filter((n) => n.tagName === "H3").map((h) => h.textContent.trim()),
      items: current.filter((n) => n.tagName === "UL").flatMap((ul) => [...ul.querySelectorAll("li")].map((li) => li.textContent.trim())),
    };
  });
  const expectedLines = expectedCopy.split("\n").filter((line) => !line.startsWith("Resultados") && !line.startsWith("["));
  check("detail shows same group headers in order", JSON.stringify(detail.headers) === JSON.stringify(["Hemograma", "Eletrólitos", "Outros"]));
  check("detail shows same items in order", JSON.stringify(detail.items) === JSON.stringify(expectedLines));
  await page.locator("main .container .copy-content-btn").first().click();
  await page.waitForTimeout(500);
  const detailCopied = await page.evaluate(() => navigator.clipboard.readText());
  check("detail copy matches card copy verbatim", detailCopied === expectedCopy);
  await page.screenshot({ path: path.join(runRoot, "collapse-detail.png"), fullPage: true });
}

export async function runCollapseScenario({ baseUrl, handshake, runRoot, password, triggerLongRelease }) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const assertions = [];
  const check = makeCheck(assertions);
  try {
    const { page } = await openAuthenticatedTimeline(browser, baseUrl, handshake, password, check);
    const longData = await triggerLongRelease();
    await page.reload({ waitUntil: "networkidle" });
    await assertShortAndLegacyUnaffected(page, handshake, check);
    const longCard = cardFor(page, longData.event_pk);
    check("long release card rendered once", (await longCard.count()) === 1);
    const expectedCopy = buildExpectedCopyText(longData.expected_header_local, longData.expected_items);
    const { toggle, container, targetId } = await assertCollapsedAndCopy(page, longCard, longData, expectedCopy, runRoot, check);
    await assertExpandedInPlace(page, toggle, container, targetId, longData, expectedCopy, runRoot, check);
    await assertDetailParity(page, longCard, expectedCopy, runRoot, check);
    return {
      assertions,
      screenshot: "collapse-closed.png",
      screenshots: ["collapse-closed.png", "collapse-open.png", "collapse-detail.png"],
      collapse: { event_pk: longData.event_pk, last_content_update_at: longData.last_content_update_at },
    };
  } finally {
    await browser.close();
  }
}
