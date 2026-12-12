// S3 horizontal scenario: real Chrome, both layouts, copy parity, line measures.
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

import {
  buildExpectedCopyText,
  expandDetailHistory,
  openAuthenticatedTimeline,
} from "./scenarios.mjs";

const GROUP_HEADERS = ["Hemograma", "Eletrólitos", "Bioquímica", "Outros"];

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

function expectedLine(data) {
  return buildExpectedCopyText(
    data.expected_header_local,
    data.expected_items
  ).split("\n")[1];
}

async function assertGroupedCardUnchanged(page, eventPk, label, check) {
  const card = cardFor(page, eventPk);
  check(`${label} card present once`, (await card.count()) === 1);
  check(`${label} card has no horizontal text`, (await card.locator(".lab-horizontal-text").count()) === 0);
  return card;
}

async function assertShortCard(page, data, check) {
  const card = cardFor(page, data.event_pk);
  check("short horizontal card present once", (await card.count()) === 1);
  const texts = card.locator(".lab-horizontal-text");
  check("short card has exactly one horizontal text", (await texts.count()) === 1);
  check("short card horizontal text equals expected line", (await texts.first().textContent()) === expectedLine(data));
  check("short card has no group headers", (await card.locator("h4").count()) === 0);
  check("short card has no list", (await card.locator("ul").count()) === 0);
  check("short card has no expansion toggle", (await card.locator('[data-bs-toggle="collapse"]').count()) === 0);
  check("short card offers view details", await card.locator('a[href*="/labresults/release/"]').first().isVisible());
  check("short card offers copy results", await card.locator(".copy-content-btn").first().isVisible());
  return card;
}

async function assertLongCardClosed(page, data, runRoot, check) {
  const card = cardFor(page, data.event_pk);
  check("long horizontal card present once", (await card.count()) === 1);
  const toggle = card.locator('button[data-bs-toggle="collapse"]');
  check("long card toggle starts collapsed", (await toggle.getAttribute("aria-expanded")) === "false");
  check("long card toggle controls items container", (await toggle.getAttribute("aria-controls")) === `lab-items-${data.event_pk}`);
  const container = card.locator(`#lab-items-${data.event_pk}`);
  check("long card container present but not visible", (await container.count()) === 1 && (await container.isVisible()) === false);
  check("long card container holds expected line", (await container.locator(".lab-horizontal-text").textContent()) === expectedLine(data));
  const summaryLocator = card.locator(".lab-horizontal-summary");
  const summaryText = ((await summaryLocator.textContent()) ?? "").trim();
  check("long card summary text equals expected summary", summaryText === data.expected_summary);
  check("long card summary has no separator", !summaryText.includes("·"));
  check("long card summary is visible", (await summaryLocator.count()) === 1 && (await summaryLocator.isVisible()) === true);
  check("long card attribution visible while closed", await card.locator(".event-creator", { hasText: "Sistema — Laboratório" }).isVisible());
  const badgeCount = await card.locator(".badge", { hasText: "Atualizado em" }).count();
  check("long card update badge only if present is visible", badgeCount === 0 || (await card.locator(".badge", { hasText: "Atualizado em" }).first().isVisible()));
  await page.screenshot({ path: path.join(runRoot, "horizontal-long-closed.png"), fullPage: true });
  return { card, toggle, container };
}

async function clickCopy(page, locator, check, label) {
  await locator.click();
  await page.waitForTimeout(500);
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  const toast = await page.locator(".toast").last().innerText().catch(() => "");
  check(label, toast.includes("copiado"));
  return copied;
}

async function copyShortCard(page, card, data, check) {
  const copied = await clickCopy(page, card.locator(".copy-content-btn").first(), check, "short card copy shows success feedback");
  const expectedCopy = buildExpectedCopyText(data.expected_header_local, data.expected_items);
  check("short card copy matches full horizontal text", copied === expectedCopy);
  return copied;
}

async function assertLongCopyAndExpand(page, data, parts, runRoot, check) {
  const expectedCopy = buildExpectedCopyText(data.expected_header_local, data.expected_items);
  const copied = await clickCopy(page, parts.card.locator(".copy-content-btn").first(), check, "copy while closed shows success feedback");
  check("copy while closed matches full horizontal text", copied === expectedCopy);
  await parts.toggle.click();
  await page.waitForFunction(
    (id) => document.getElementById(id)?.classList.contains("show") === true,
    `lab-items-${data.event_pk}`,
    { timeout: 10000 }
  );
  check("long card expanded container visible", await parts.container.isVisible());
  check("long card toggle aria-expanded true", (await parts.toggle.getAttribute("aria-expanded")) === "true");
  check("long card toggle label switched to open", await parts.toggle.locator(".lab-toggle-open").isVisible());
  check("long card expanded line equals expected", (await parts.container.locator(".lab-horizontal-text").textContent()) === expectedLine(data));
  await page.screenshot({ path: path.join(runRoot, "horizontal-long-open.png"), fullPage: true });
  return expectedCopy;
}

async function assertDetail(page, card, data, expectedCopy, label, check) {
  await card.locator('a[href*="/labresults/release/"]').first().click();
  await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
  const current = page.locator("#lab-current-results");
  const texts = current.locator(".lab-horizontal-text");
  check(`${label} detail has one horizontal text`, (await texts.count()) === 1);
  check(`${label} detail line equals expected`, (await texts.first().textContent()) === expectedLine(data));
  check(`${label} detail current results have no h3`, (await current.locator("h3").count()) === 0);
  await expandDetailHistory(page, check);
  const headers = await page.locator("#lab-revision-history h3").evaluateAll((els) => els.map((el) => el.textContent.trim()));
  check(`${label} detail history headers in clinical order`, JSON.stringify(headers) === JSON.stringify(GROUP_HEADERS));
  const historyText = await page.locator("#lab-revision-history").innerText();
  check(`${label} detail history shows full names`, data.expected_items.every((item) => historyText.includes(item.name)));
  const copied = await clickCopy(page, page.locator("main .container .copy-content-btn:visible").first(), check, `${label} detail copy shows success feedback`);
  check(`${label} detail copy matches card copy verbatim`, copied === expectedCopy);
}

async function assertDesktopLong(page, data, check) {
  const card = cardFor(page, data.event_pk);
  const toggle = card.locator("button.lab-horizontal-toggle");
  check("desktop long toggle still server-collapsed", (await toggle.getAttribute("aria-expanded")) === "false");
  check("desktop long text visible without interaction", await card.locator(".lab-horizontal-text").first().isVisible());
  check("desktop long toggle hidden by CSS", (await toggle.isVisible()) === false);
  check("desktop long summary hidden by CSS", (await card.locator(".lab-horizontal-summary").isVisible()) === false);
  check("desktop long line equals expected", (await card.locator(".lab-horizontal-text").first().textContent()) === expectedLine(data));
}

async function expandLongCard(page, longPk) {
  const card = cardFor(page, longPk);
  const toggle = card.locator('button[data-bs-toggle="collapse"]');
  if ((await toggle.getAttribute("aria-expanded")) === "false" && (await toggle.isVisible())) {
    await toggle.click();
    await page.waitForFunction(
      (id) => document.getElementById(id)?.classList.contains("show") === true,
      `lab-items-${longPk}`,
      { timeout: 10000 }
    );
  }
}

async function measureCard(page, eventPk) {
  const card = cardFor(page, eventPk);
  const collapsed = (await card.locator('button[data-bs-toggle="collapse"]').count()) > 0;
  const measured = await card.locator(".lab-horizontal-text").first().evaluate((el) => {
    const rect = el.getBoundingClientRect();
    const lineHeight = Number.parseFloat(getComputedStyle(el).lineHeight);
    const lines = Math.round(rect.height / lineHeight);
    const chars = el.textContent.length;
    return { chars, lines, chars_per_line: lines > 0 ? Math.round((chars / lines) * 10) / 10 : 0 };
  });
  return { ...measured, collapsed };
}

async function measureAtViewport(page, timelineUrl, short, long, viewport, width, height) {
  await page.setViewportSize({ width, height });
  await page.goto(timelineUrl, { waitUntil: "networkidle" });
  await expandLongCard(page, long.event_pk);
  const entry = {
    viewport,
    short: await measureCard(page, short.event_pk),
    long: await measureCard(page, long.event_pk),
  };
  return entry;
}

export async function runHorizontalScenario({ baseUrl, handshake, runRoot, password, triggerHorizontalReleases }) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_PATH || "/usr/bin/google-chrome",
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const assertions = [];
  const check = makeCheck(assertions);
  try {
    const { page } = await openAuthenticatedTimeline(browser, baseUrl, handshake, password, check);
    await page.setViewportSize({ width: 360, height: 800 });
    const timelineUrl = handshake.timeline_url.replace(handshake.live_server_url, baseUrl);
    await page.goto(timelineUrl, { waitUntil: "networkidle" });
    const data = await triggerHorizontalReleases();
    await page.reload({ waitUntil: "networkidle" });

    const initialCard = await assertGroupedCardUnchanged(page, handshake.event_pk, "initial grouped", check);
    check("initial card keeps grouped list and actions", (await initialCard.locator("ul li").count()) >= 1 && (await initialCard.locator(".copy-content-btn").count()) === 1 && (await initialCard.locator('a[href*="/labresults/release/"]').count()) === 1);
    const legacyCard = await assertGroupedCardUnchanged(page, handshake.legacy_event_pk, "legacy", check);
    check("legacy card keeps neutral structure", (await legacyCard.locator(".copy-content-btn").count()) === 0 && (await legacyCard.locator('a[href*="/labresults/release/"]').count()) === 0);

    const shortCard = await assertShortCard(page, data.short, check);
    await page.screenshot({ path: path.join(runRoot, "horizontal-card.png"), fullPage: true });
    const longParts = await assertLongCardClosed(page, data.long, runRoot, check);
    const longCopy = await assertLongCopyAndExpand(page, data.long, longParts, runRoot, check);
    const shortCopy = await copyShortCard(page, shortCard, data.short, check);

    const shortEntryChars = data.short.line_chars;
    const longEntryChars = data.long.line_chars;
    check("fixture line lengths bracket the 110 limit", shortEntryChars <= 110 && longEntryChars > 110);

    await assertDetail(page, shortCard, data.short, shortCopy, "short", check);
    await page.goto(timelineUrl, { waitUntil: "networkidle" });
    await assertDetail(page, cardFor(page, data.long.event_pk), data.long, longCopy, "long", check);
    await page.screenshot({ path: path.join(runRoot, "horizontal-detail.png"), fullPage: true });

    const at360 = await measureAtViewport(page, timelineUrl, data.short, data.long, "360x800", 360, 800);
    await page.screenshot({ path: path.join(runRoot, "horizontal-360.png"), fullPage: true });
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(timelineUrl, { waitUntil: "networkidle" });
    await assertDesktopLong(page, data.long, check);
    await assertGroupedCardUnchanged(page, handshake.event_pk, "desktop initial grouped", check);
    await assertGroupedCardUnchanged(page, handshake.legacy_event_pk, "desktop legacy", check);
    await page.screenshot({ path: path.join(runRoot, "horizontal-desktop.png"), fullPage: true });
    const at1280 = await measureAtViewport(page, timelineUrl, data.short, data.long, "1280x800", 1280, 800);
    const measurements = [at360, at1280];
    fs.writeFileSync(path.join(runRoot, "horizontal-measurements.json"), JSON.stringify(measurements, null, 2));
    const criterionOk = at360.short.lines <= 4 && !at360.short.collapsed && at360.long.lines >= 5;
    if (!criterionOk) {
      throw new Error(`360px line criterion failed: ${JSON.stringify(measurements)}`);
    }
    check("short card within four lines at 360px", at360.short.lines <= 4);
    check("long card at least five lines at 360px", at360.long.lines >= 5);
    check("only the two horizontal cards show horizontal text", (await page.locator("article .lab-horizontal-text").count()) === 2);

    return {
      assertions,
      screenshot: "horizontal-card.png",
      screenshots: ["horizontal-card.png", "horizontal-long-closed.png", "horizontal-long-open.png", "horizontal-detail.png", "horizontal-360.png", "horizontal-desktop.png"],
      horizontal: {
        short: { event_pk: data.short.event_pk, line_chars: data.short.line_chars },
        long: { event_pk: data.long.event_pk, line_chars: data.long.line_chars },
        measurements,
      },
    };
  } finally {
    await browser.close();
  }
}

