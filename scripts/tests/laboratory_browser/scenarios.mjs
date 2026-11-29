// S1 initial scenario only: real Chrome, real login, clipboard (verification.md).
import fs from "node:fs";
import path from "node:path";

import { chromium } from "playwright-core";

function assert(condition, message) {
  if (!condition) throw new Error(`assertion failed: ${message}`);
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
    // Success = leaving the login page; the app redirects to its dashboard,
    // not necessarily to patients/timeline.
    await page.waitForURL((url) => !url.pathname.includes("/accounts/login/"), {
      timeout: 30000,
    });
    check("real login left the login page", !page.url().includes("/accounts/login/"));

    await page.goto(handshake.timeline_url.replace(handshake.live_server_url, baseUrl), {
      waitUntil: "networkidle",
    });
    const bodyText = await page.locator("body").innerText();
    check("authenticated timeline reached after login", !bodyText.includes("Entrar"));
    check("card shows technical attribution", bodyText.includes("Importado automaticamente pelo sistema"));
    check("card names technical identity", bodyText.includes("Sistema — Laboratório"));
    check("no human approval shown", !bodyText.includes("Aprovado por"));
    check("copy button offered", bodyText.includes("Copiar resultados"));
    check("hostile content rendered as text", bodyText.includes('<b>Item</b> & "x"'));
    // Hostile markup must not have been parsed as an element: no <b> whose
    // own text is exactly the hostile item name, and no script injected it.
    const hostileElement = await page.evaluate(() =>
      [...document.querySelectorAll("b")].some((el) => el.textContent.trim() === "Item")
    );
    check("hostile markup not executed as element", !hostileElement);
    const injectedScript = await page.evaluate(() =>
      [...document.scripts].some((s) => s.textContent.includes("<b>Item</b>"))
    );
    check("hostile content not injected as script", !injectedScript);

    // Exactly one structured laboratory card for this release, and no
    // write actions inside that card (global page actions are separate).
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

    // Synthetic legacy raw type-4 fallback next to the structured card.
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

    // Independent clipboard expectation: built here from the handshake
    // items/header, never from the page's own data-content attribute.
    const expectedItems = [...handshake.expected_items].sort((a, b) =>
      a.name === b.name
        ? String(a.external_result_id).localeCompare(String(b.external_result_id))
        : a.name.localeCompare(b.name)
    );
    const expectedCopy = [
      `Resultados laboratoriais — ${handshake.expected_header_local}`,
      ...expectedItems.map((item) => `${item.name}: ${item.value}`),
    ].join("\n");
    await copyButton.click();
    await page.waitForTimeout(500);
    const clipboardText = await page.evaluate(() => navigator.clipboard.readText());
    check("clipboard equals independent expectation with all items", clipboardText === expectedCopy);
    check("clipboard starts with release header", clipboardText.startsWith("Resultados laboratoriais —"));
    const toast = await page.locator(".toast").first().innerText().catch(() => "");
    check("success feedback shown", toast.includes("copiado"));

    // Clipboard failure path, simulated inside the isolated browser context.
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

    // Detail page through the card link.
    await page.locator('a[href*="/labresults/release/"]').first().click();
    await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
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
