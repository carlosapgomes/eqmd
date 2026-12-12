// S1 initial and S3 correction scenarios: real Chrome, login, clipboard (verification.md).
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

function assert(condition, message) {
  if (!condition) throw new Error(`assertion failed: ${message}`);
}

function compareText(a, b) {
  return a === b ? 0 : a < b ? -1 : 1;
}

function effectiveGroup(item) {
  const rawLabel = item.exam_group_label;
  if (typeof rawLabel !== "string" || !rawLabel.trim()) {
    return { order: 999, label: "Outros" };
  }
  return {
    order: item.exam_group_order ?? 999,
    label: rawLabel,
  };
}

function sortItemInGroup(a, b) {
  const ia = a.exam_item_order ?? 999;
  const ib = b.exam_item_order ?? 999;
  if (ia !== ib) return ia - ib;
  const byName = compareText(a.name, b.name);
  if (byName !== 0) return byName;
  return compareText(String(a.external_result_id), String(b.external_result_id));
}

function groupedItems(items) {
  const buckets = new Map();
  for (const item of items) {
    const { order, label } = effectiveGroup(item);
    const key = `${order}\0${label}`;
    if (!buckets.has(key)) buckets.set(key, { order, label, items: [] });
    buckets.get(key).items.push(item);
  }
  return [...buckets.values()].sort((a, b) =>
    a.order !== b.order ? a.order - b.order : compareText(a.label, b.label)
  );
}

function orderedItems(items) {
  return groupedItems(items).flatMap((group) =>
    [...group.items].sort(sortItemInGroup)
  );
}

function resultLabel(item) {
  const shortName = item.exam_short_name;
  return typeof shortName === "string" && shortName.trim() ? shortName : item.name;
}

function usesHorizontalLayout(items) {
  return (
    items.length > 0 &&
    items.every((item) => typeof item.exam_short_name === "string")
  );
}

export function buildExpectedCopyText(headerLocal, items) {
  const header = `Resultados laboratoriais — ${headerLocal}`;
  if (usesHorizontalLayout(items)) {
    const line = orderedItems(items)
      .map((item) => `${resultLabel(item)}: ${item.value}`)
      .join("; ");
    return `${header}\n${line};`;
  }
  const groups = groupedItems(items);
  const showHeaders = groups.length > 1;
  const lines = [header];
  for (const group of groups) {
    if (showHeaders) lines.push(`[${group.label}]`);
    for (const item of [...group.items].sort(sortItemInGroup)) {
      lines.push(`${item.name}: ${item.value}`);
    }
  }
  return lines.join("\n");
}

// The detail keeps the revision history in a Bootstrap Collapse that is
// closed on load, and body.innerText() ignores display:none content, so every
// scenario expands it before reading the visible detail text.
export async function expandDetailHistory(page, check) {
  const toggle = page.locator('button[data-bs-target="#lab-revision-history"]');
  const history = page.locator("#lab-revision-history");
  check("detail history collapsed by default", (await toggle.getAttribute("aria-expanded")) === "false");
  check("detail history hidden before expansion", (await history.isVisible()) === false);
  await toggle.click();
  await page.waitForFunction(
    () => document.querySelector("#lab-revision-history")?.classList.contains("show") === true,
    { timeout: 10000 }
  );
  check(
    "detail history expanded on demand",
    (await toggle.getAttribute("aria-expanded")) === "true" && (await history.isVisible()) === true
  );
}

export async function checkDetailNavigation(page, check) {
  const breadcrumbLink = page.locator('nav[aria-label="breadcrumb"] a[href$="/timeline/"]');
  check("detail breadcrumb links to patient timeline", (await breadcrumbLink.count()) === 1);
  // The shared layout renders a desktop and a mobile header; only one is visible.
  const back = page.locator('main a.btn:has-text("Voltar"):visible');
  const backHref = (await back.count()) === 1 ? await back.getAttribute("href") : "";
  check("detail back action targets patient timeline", /\/timeline\/$/.test(backHref ?? ""));
}

export async function openAuthenticatedTimeline(browser, baseUrl, handshake, password, check) {
  const origin = new URL(baseUrl).origin;
  const context = await browser.newContext({
    permissions: ["clipboard-read", "clipboard-write"],
    origin,
  });
  const page = await context.newPage();

  // Real login through the allauth form (no force_login). The app uses
  // ACCOUNT_LOGIN_METHODS={"email"}, so the login field is the email.
  await page.goto(`${baseUrl}/accounts/login/`, { waitUntil: "networkidle" });
  const loginEmail = handshake.email || `${handshake.username}@example.com`;
  const emailField = page.locator('input[name="email"]');
  const loginField = page.locator('input[name="login"]');
  if ((await emailField.count()) > 0) {
    await emailField.fill(loginEmail);
  } else {
    await loginField.fill(loginEmail);
  }
  await page.fill('input[name="password"]', password);
  await page.click('button[type="submit"], input[type="submit"]');
  await page.waitForURL((url) => !url.pathname.includes("/accounts/login/"), {
    timeout: 30000,
  });
  check("real login left the login page", !page.url().includes("/accounts/login/"));

  await page.goto(handshake.timeline_url.replace(handshake.live_server_url, baseUrl), {
    waitUntil: "networkidle",
  });
  const bodyText = await page.locator("body").innerText();
  check("authenticated timeline reached after login", !bodyText.includes("Entrar"));
  return { page, bodyText };
}

export async function runInitialScenario({ baseUrl, handshake, runRoot, password }) {
  const executablePath = process.env.CHROME_PATH || "/usr/bin/google-chrome";
  const browser = await chromium.launch({
    executablePath,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const assertions = [];
  const check = (name, condition) => {
    assert(condition, name);
    assertions.push(name);
  };
  try {
    const { page, bodyText } = await openAuthenticatedTimeline(
      browser, baseUrl, handshake, password, check
    );
    check("card shows technical attribution", bodyText.includes("Importado automaticamente pelo sistema"));
    check("card names technical identity", bodyText.includes("Sistema — Laboratório"));
    check("no human approval shown", !bodyText.includes("Aprovado por"));
    check("copy button offered", bodyText.includes("Copiar resultados"));
    check("hostile content rendered as text", bodyText.includes('<b>Item</b> & "x"'));

    const hostileElement = await page.evaluate(() =>
      [...document.querySelectorAll("b")].some((el) => el.textContent.trim() === "Item")
    );
    check("hostile markup not executed as element", !hostileElement);
    const injectedScript = await page.evaluate(() =>
      [...document.scripts].some((s) => s.textContent.includes("<b>Item</b>"))
    );
    check("hostile content not injected as script", !injectedScript);

    const labCard = page.locator(`article[aria-labelledby="event-${handshake.event_pk}-title"]`);
    check("exactly one structured lab card", (await labCard.count()) === 1);
    check("lab card has no edit action", (await labCard.locator(".bi-pencil").count()) === 0);
    check("lab card has no delete action", (await labCard.locator(".bi-trash").count()) === 0);
    check("lab card offers only view and copy", (await labCard.locator("a[href*='/labresults/release/']").count()) === 1 && (await labCard.locator(".copy-content-btn").count()) === 1);
    const multiline = await labCard.evaluate((el) => {
      const span = [...el.querySelectorAll("span")].find((s) => s.textContent.includes("primeira linha"));
      return span ? { style: getComputedStyle(span).whiteSpace, text: span.innerText } : null;
    });
    check("multiline value visually preserved in card", !!multiline && /pre-wrap|pre-line/.test(multiline.style) && multiline.text.includes("primeira linha\nsegunda linha"));

    const legacyCard = page.locator(`article[aria-labelledby="event-${handshake.legacy_event_pk}-title"]`);
    check("legacy card rendered exactly once", (await legacyCard.count()) === 1);
    const legacyText = await legacyCard.innerText();
    check("legacy card shows neutral description", legacyText.includes("Registro legado sintético"));
    check("legacy card has no copy button", (await legacyCard.locator(".copy-content-btn").count()) === 0);
    check("legacy card has no lab detail link", (await legacyCard.locator("a[href*='/labresults/release/']").count()) === 0);
    check("legacy card has no false technical attribution", !legacyText.includes("Sistema — Laboratório"));

    const copyButton = labCard.locator(".copy-content-btn").first();
    const dataContent = await copyButton.getAttribute("data-content");
    check("copy attribute present", typeof dataContent === "string" && dataContent.length > 4000);
    check("copy attribute holds full long value", dataContent.includes("z".repeat(4500)));

    const expectedCopy = buildExpectedCopyText(
      handshake.expected_header_local, handshake.expected_items
    );
    await copyButton.click();
    await page.waitForTimeout(500);
    const clipboardText = await page.evaluate(() => navigator.clipboard.readText());
    check("clipboard equals independent expectation with all items", clipboardText === expectedCopy);
    check("clipboard starts with release header", clipboardText.startsWith("Resultados laboratoriais —"));
    const toast = await page.locator(".toast").first().innerText().catch(() => "");
    check("success feedback shown", toast.includes("copiado"));

    await page.evaluate(() => {
      Object.defineProperty(navigator, "clipboard", {
        value: { writeText: async () => { throw new Error("denied by test"); } },
        configurable: true,
      });
    });
    await copyButton.click();
    await page.waitForTimeout(500);
    const failureToast = await page.locator(".toast").last().innerText().catch(() => "");
    check("failure feedback shown", failureToast.includes("Falha ao copiar"));

    await page.locator('a[href*="/labresults/release/"]').first().click();
    await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
    await checkDetailNavigation(page, check);
    await expandDetailHistory(page, check);
    const detailText = await page.locator("body").innerText();
    check("detail shows current results", detailText.includes("Item 1"));
    check("detail shows observed revision", detailText.includes("Revisão 1"));
    check("detail shows technical authorship", detailText.includes("Sistema — Laboratório"));

    await page.screenshot({ path: path.join(runRoot, "initial.png"), fullPage: true });
    return { assertions, screenshot: "initial.png" };
  } finally {
    await browser.close();
  }
}

export async function runCorrectionScenario({
  baseUrl,
  handshake,
  runRoot,
  password,
  triggerCorrection,
}) {
  const executablePath = process.env.CHROME_PATH || "/usr/bin/google-chrome";
  const browser = await chromium.launch({
    executablePath,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const assertions = [];
  const check = (name, condition) => {
    assert(condition, name);
    assertions.push(name);
  };
  try {
    const { page } = await openAuthenticatedTimeline(
      browser, baseUrl, handshake, password, check
    );
    const cardSelector = `article[aria-labelledby="event-${handshake.event_pk}-title"]`;
    const initialCard = page.locator(cardSelector);
    check("initial single lab card present before correction", (await initialCard.count()) === 1);
    const initialCardText = await initialCard.innerText();
    check("initial value visible before correction", initialCardText.includes("valor <1>"));
    check("no update badge before correction", !initialCardText.includes("Atualizado em"));

    const correction = await triggerCorrection();
    check("correction kept exact event pk", correction.event_pk === handshake.event_pk);
    check(
      "single card after correction and redelivery",
      correction.event_count_after_correction === 1 &&
        correction.event_count_after_redelivery === 1
    );
    check("redelivery reported noop", correction.replay_status === "noop");
    check(
      "redelivery kept identical update timestamp",
      Boolean(correction.last_content_update_at_after_correction) &&
        correction.last_content_update_at_after_correction ===
          correction.last_content_update_at_after_redelivery
    );

    await page.reload({ waitUntil: "networkidle" });
    const updatedCard = page.locator(cardSelector);
    check("still exactly one lab card after reload", (await updatedCard.count()) === 1);
    const updatedText = await updatedCard.innerText();
    check("updated card shows revised value", updatedText.includes(correction.new_value));
    check("updated card shows additional item", updatedText.includes("Sódio: 141"));
    check("updated card hides superseded value", !updatedText.includes(correction.old_value));
    check("updated card displays Atualizado em badge", updatedText.includes("Atualizado em"));

    const copyButton = updatedCard.locator(".copy-content-btn").first();
    await copyButton.click();
    await page.waitForTimeout(500);
    const clipboardText = await page.evaluate(() => navigator.clipboard.readText());
    const expectedCopy = buildExpectedCopyText(
      correction.expected_header_local,
      correction.expected_items_after_correction
    );
    check("clipboard matches full current items after correction", clipboardText === expectedCopy);
    check("clipboard excludes historical old value", !clipboardText.includes(correction.old_value));

    await updatedCard.locator('a[href*="/labresults/release/"]').first().click();
    await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
    // Read once while the history is still collapsed: current values must be
    // visible and revision lines must not.
    const closedText = await page.locator("body").innerText();
    check("detail shows Atualizado em indicator", closedText.includes("Atualizado em"));
    check(
      "detail shows current results with history closed",
      closedText.includes(correction.new_value) && closedText.includes("Sódio: 141")
    );
    check("detail hides revision lines while collapsed", !closedText.includes("Revisão"));
    await expandDetailHistory(page, check);
    const detailText = await page.locator("body").innerText();
    check("detail shows revised value after expanding", detailText.includes(correction.new_value));
    check("detail shows current revised value", detailText.includes(correction.new_value));
    check("detail shows additional item", detailText.includes("Sódio: 141"));
    check("detail preserves prior revision 1 value", detailText.includes("Revisão 1") && detailText.includes(correction.old_value));
    check("detail shows revision 2 and technical author", detailText.includes("Revisão 2") && detailText.includes("Sistema — Laboratório"));
    check("detail has no write forms", (await page.locator(".container form").count()) === 0);

    await page.screenshot({ path: path.join(runRoot, "correction.png"), fullPage: true });
    return {
      assertions,
      screenshot: "correction.png",
      correction: {
        event_pk: correction.event_pk,
        last_content_update_at_after_correction: correction.last_content_update_at_after_correction,
        last_content_update_at_after_redelivery: correction.last_content_update_at_after_redelivery,
        replay_status: correction.replay_status,
      },
    };
  } finally {
    await browser.close();
  }
}

export async function runCommandScenario({
  baseUrl,
  handshake,
  runRoot,
  password,
  triggerCommand,
}) {
  const executablePath = process.env.CHROME_PATH || "/usr/bin/google-chrome";
  const browser = await chromium.launch({
    executablePath,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const assertions = [];
  const check = (name, condition) => {
    assert(condition, name);
    assertions.push(name);
  };
  try {
    const { page } = await openAuthenticatedTimeline(
      browser, baseUrl, handshake, password, check
    );
    const cmd = await triggerCommand();
    check("command created exactly two cards (latest + incremental)", cmd.event_count === 2);
    check(
      "command outputs stayed sanitized",
      cmd.command_outputs.length === 3 &&
        cmd.command_outputs.every((line) => !line.includes("browser-synthetic-key"))
    );

    await page.goto(cmd.timeline_url.replace(handshake.live_server_url, baseUrl), {
      waitUntil: "networkidle",
    });
    const timelineText = await page.locator("body").innerText();
    check("omitted older bootstrap release is absent", !timelineText.includes(cmd.omitted_value));

    const r1Card = page.locator(`article[aria-labelledby="event-${cmd.r1_event_pk}-title"]`);
    const r2Card = page.locator(`article[aria-labelledby="event-${cmd.r2_event_pk}-title"]`);
    check("both command cards rendered once", (await r1Card.count()) === 1 && (await r2Card.count()) === 1);

    const r1Text = await r1Card.innerText();
    check("r1 card shows technical author and update badge", r1Text.includes("Sistema — Laboratório") && r1Text.includes("Atualizado em"));
    check("r1 card shows revised glucose and potassium", r1Text.includes("Glicose: 112") && r1Text.includes("Potássio: 4.1"));
    check("r1 card hides superseded value", !r1Text.includes(cmd.old_value));

    const r2Text = await r2Card.innerText();
    check("r2 card shows incremental creatinine without false update badge", r2Text.includes("Creatinina: 1.1") && !r2Text.includes("Atualizado em"));

    await r1Card.locator(".copy-content-btn").first().click();
    await page.waitForTimeout(500);
    const copied = await page.evaluate(() => navigator.clipboard.readText());
    const expectedCopy = buildExpectedCopyText(cmd.r1_header_local, cmd.r1_items_after);
    check("command r1 copy matches current items without historical values", copied === expectedCopy && !copied.includes(cmd.old_value));

    await r1Card.locator('a[href*="/labresults/release/"]').first().click();
    await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
    await expandDetailHistory(page, check);
    const detailText = await page.locator("body").innerText();
    check("command detail shows revision 1 and 2 history", detailText.includes("Revisão 1") && detailText.includes(cmd.old_value) && detailText.includes("Revisão 2") && detailText.includes(cmd.new_value));
    check("command detail shows technical author and no write forms", detailText.includes("Sistema — Laboratório") && (await page.locator(".container form").count()) === 0);

    await page.screenshot({ path: path.join(runRoot, "command.png"), fullPage: true });
    return {
      assertions,
      screenshot: "command.png",
      command: {
        r1_event_pk: cmd.r1_event_pk,
        r2_event_pk: cmd.r2_event_pk,
        event_count: cmd.event_count,
      },
    };
  } finally {
    await browser.close();
  }
}
