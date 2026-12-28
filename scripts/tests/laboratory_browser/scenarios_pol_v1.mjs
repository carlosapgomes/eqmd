// S4 pol-v1 scenario: real Chrome, hybrid lab, imaging, date precision, revision + 1.
import path from "node:path";

import { chromium } from "playwright-core";

import {
  checkDetailNavigation,
  expandDetailHistory,
  openAuthenticatedTimeline,
} from "./scenarios.mjs";

const POL_GROUP_ORDER = {
  hemograma: 10,
  leucograma: 20,
  coagulograma: 30,
  eletrolitos: 40,
  funcao_renal: 50,
  perfil_hepatico: 60,
  gasometria: 70,
  bioquimica_outros: 80,
  outros: 999,
};

const MODALITY_LABELS = {
  usg: "USG",
  ct: "TC",
  xray: "RX",
  mri: "RM",
  echo: "ECO",
};

const SUBTYPE_HEADERS = {
  laboratory: "Laboratório",
  imaging: "Bioimagem",
  pathology: "Anatomia Patológica",
  other: "Outros",
};

function assert(condition, message) {
  if (!condition) throw new Error(`assertion failed: ${message}`);
}

function makeCheck(assertions) {
  return (name, condition) => {
    assert(condition, name);
    assertions.push(name);
  };
}

function compareText(a, b) {
  return a === b ? 0 : a < b ? -1 : 1;
}

export function polSubtypeHeader(category, modality = null) {
  if (category === "imaging") {
    if (typeof modality === "string" && modality.trim()) {
      const norm = modality.trim().toLowerCase();
      return `Bioimagem — ${MODALITY_LABELS[norm] || norm.toUpperCase()}`;
    }
    return "Bioimagem";
  }
  return SUBTYPE_HEADERS[category] || "Outros";
}

function formatAnalyte(entry) {
  const shortName = typeof entry.short_name === "string" && entry.short_name.trim()
    ? entry.short_name
    : entry.name;
  const unit = typeof entry.unit === "string" && entry.unit.trim() ? entry.unit : null;
  const value = unit ? `${entry.value_text} ${unit}` : entry.value_text;
  return `${shortName}: ${value}`;
}

function orderExams(exams) {
  return [...exams].sort((a, b) => {
    const sa = compareText(a.solicitation_id || "", b.solicitation_id || "");
    if (sa !== 0) return sa;
    const ia = a.item_seq ?? 999;
    const ib = b.item_seq ?? 999;
    if (ia !== ib) return ia - ib;
    return compareText(a.exam_name, b.exam_name);
  });
}

export function buildExpectedPolV1LabCopyText(headerLocal, exams) {
  const ordered = orderExams(exams);
  const combined = [];
  ordered.forEach((exam, examIdx) => {
    (exam.analytes || []).forEach((analyte, analyteIdx) => {
      combined.push({
        groupRank: POL_GROUP_ORDER[analyte.group] ?? 999,
        order: analyte.order ?? 999,
        name: analyte.name,
        examIdx,
        analyteIdx,
        analyte,
      });
    });
  });
  combined.sort((a, b) =>
    a.groupRank !== b.groupRank
      ? a.groupRank - b.groupRank
      : a.order !== b.order
        ? a.order - b.order
        : compareText(a.name, b.name) || a.examIdx - b.examIdx || a.analyteIdx - b.analyteIdx
  );
  const lines = [`Laboratório — ${headerLocal}`];
  if (combined.length > 0) {
    lines.push(`${combined.map((row) => formatAnalyte(row.analyte)).join("; ")};`);
  }
  for (const exam of ordered) {
    const analytes = exam.analytes || [];
    if (analytes.length === 0) {
      lines.push(`[${exam.exam_name}]`);
      if (exam.report_text) lines.push(exam.report_text);
      if (exam.notes) lines.push(`Observações: ${exam.notes}`);
    } else if (exam.notes) {
      lines.push(`Observações (${exam.exam_name}): ${exam.notes}`);
    }
  }
  return lines.join("\n");
}

export function buildExpectedPolV1NonLabCopyText(headerLocal, exam) {
  const header = `${polSubtypeHeader(exam.category, exam.modality)} — ${headerLocal}`;
  const lines = [header, exam.exam_name];
  if (exam.received_at_display) lines.push(`Recebido em: ${exam.received_at_display}`);
  if (exam.diagnostic_impression) {
    lines.push(`Impressão diagnóstica:\n${exam.diagnostic_impression}`);
  }
  if (exam.notes) lines.push(`Observações:\n${exam.notes}`);
  if (exam.report_text) lines.push(exam.report_text);
  if (exam.reported_by) lines.push(`Laudado por: ${exam.reported_by}`);
  return lines.join("\n");
}

function cardFor(page, eventPk) {
  return page.locator(`article[aria-labelledby="event-${eventPk}-title"]`);
}

async function clickCopyAndVerify(page, button, expectedText, check, label) {
  await button.click();
  await page.waitForTimeout(500);
  const copied = await page.evaluate(() => navigator.clipboard.readText());
  const toast = await page.locator(".toast").last().innerText().catch(() => "");
  check(`${label} toast shown`, toast.includes("copiado"));
  check(`${label} clipboard matches expectation`, copied === expectedText);
}

async function verifyPolLabCard(page, data, expectedCopy, check) {
  const card = cardFor(page, data.lab_event_pk);
  check("pol-v1 lab card rendered once", (await card.count()) === 1);
  check(
    "pol-v1 lab subtype header is Laboratório",
    ((await card.locator(".lab-subtype-header").textContent()) ?? "").trim() === "Laboratório"
  );
  check("pol-v1 lab card has no modality badge", (await card.locator(".lab-modality-badge").count()) === 0);
  check(
    "pol-v1 lab card creator attribution",
    ((await card.locator(".event-creator").textContent()) ?? "").trim() === "Sistema — Laboratório"
  );
  const timeEl = card.locator("time").first();
  const timeText = ((await timeEl.textContent()) ?? "").trim();
  const timeAttr = (await timeEl.getAttribute("datetime")) ?? "";
  check(
    "date precision card omits 00:00 and uses YYYY-MM-DD datetime",
    timeText === data.lab_header_local && !timeText.includes("00:00") && /^\d{4}-\d{2}-\d{2}$/.test(timeAttr)
  );
  const expectedLine = expectedCopy.split("\n")[1];
  check(
    "pol-v1 hybrid card renders clinically ordered analyte line",
    ((await card.locator(".lab-horizontal-text").textContent()) ?? "").trim() === expectedLine
  );
  const cardText = await card.innerText();
  check("pol-v1 lab card shows fallback exam block", cardText.includes("HEMOCULTURA AERÓBIA") && cardText.includes("Cultura parcial negativa."));
  check("pol-v1 lab card escapes hostile report script as text", cardText.includes('<script>alert("xss")</script>'));
  check("pol-v1 lab card shows notes and update badge", cardText.includes("Amostra sem hemólise.") && cardText.includes("Nova leitura em 48h.") && cardText.includes("Atualizado em"));
  check("pol-v1 lab card hides superseded Hb value", !cardText.includes(data.lab_old_hb));
  const injectedScript = await page.evaluate(() =>
    [...document.scripts].some((s) => s.textContent.includes('alert("xss")'))
  );
  check("pol-v1 fallback XSS not executed as script", !injectedScript);
  await clickCopyAndVerify(page, card.locator(".copy-content-btn").first(), expectedCopy, check, "pol-v1 lab card copy");
  return card;
}

async function verifyPolImagingCard(page, data, expectedCopy, check) {
  const card = cardFor(page, data.img_event_pk);
  check("pol-v1 imaging card rendered once", (await card.count()) === 1);
  check(
    "pol-v1 imaging subtype header is Bioimagem — TC",
    ((await card.locator(".lab-subtype-header").textContent()) ?? "").trim() === "Bioimagem — TC"
  );
  check(
    "pol-v1 imaging modality badge is TC",
    ((await card.locator(".lab-modality-badge").textContent()) ?? "").trim() === "TC"
  );
  check(
    "pol-v1 imaging card creator attribution",
    ((await card.locator(".event-creator").textContent()) ?? "").trim() === "Sistema — Bioimagem"
  );
  const cardText = await card.innerText();
  check("imaging card shows exam name and updated impression", cardText.includes("TOMOGRAFIA DE TÓRAX") && cardText.includes(data.img_new_impression));
  check("imaging card hides superseded impression", !cardText.includes(data.img_old_impression));
  check("imaging card shows reported_by and notes", cardText.includes("DR. RADIOLOGISTA - CRM 4321") && cardText.includes("Exame sem contraste."));
  check("imaging card shows update badge", cardText.includes("Atualizado em"));

  const reportId = `lab-report-${data.img_event_pk}`;
  const toggle = card.locator(`button[data-bs-target="#${reportId}"]`);
  const collapse = card.locator(`#${reportId}`);
  check("imaging report collapsed by default", (await toggle.getAttribute("aria-expanded")) === "false" && !(await collapse.isVisible()));
  await toggle.click();
  await page.waitForFunction(
    (id) => document.getElementById(id)?.classList.contains("show") === true,
    reportId,
    { timeout: 10000 }
  );
  check("imaging report expands in place", (await toggle.getAttribute("aria-expanded")) === "true" && (await collapse.isVisible()));
  const reportText = await collapse.innerText();
  check("imaging expanded report shows rev 2 text escaped", reportText.includes("ACHADOS REV 2") && reportText.includes("<b>laudo completo</b>"));
  const boldInjected = await collapse.evaluate((el) =>
    [...el.querySelectorAll("b")].some((b) => b.textContent.trim() === "laudo completo")
  );
  check("imaging report markup not rendered as bold element", !boldInjected);
  await clickCopyAndVerify(page, card.locator(".copy-content-btn").first(), expectedCopy, check, "pol-v1 imaging card copy");
  return card;
}

async function verifyPolLabDetail(page, card, data, expectedCopy, runRoot, check) {
  await card.locator('a[href*="/labresults/release/"]').first().click();
  await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
  await checkDetailNavigation(page, check);
  const current = page.locator("#lab-current-results");
  const currentText = await current.innerText();
  check("pol-v1 lab detail shows horizontal summary at top", ((await current.locator(".lab-horizontal-text").textContent()) ?? "").trim() === expectedCopy.split("\n")[1]);
  check("pol-v1 lab detail shows metadata and analyte reference range", currentText.includes("90007001") && currentText.includes("BANCADA HEMATOLOGIA") && currentText.includes("13,0 - 17,0"));
  check("pol-v1 lab detail omits 00:00 on date precision", !(await page.locator("main.app-main-content").innerText()).includes(`${data.lab_header_local} 00:00`));

  const reportToggle = current.locator('button[data-bs-target="#lab-exam-report-1"]');
  const reportBox = current.locator("#lab-exam-report-1");
  check("pol-v1 lab detail original report collapsed", (await reportToggle.getAttribute("aria-expanded")) === "false" && !(await reportBox.isVisible()));
  await reportToggle.click();
  await page.waitForFunction(
    () => document.getElementById("lab-exam-report-1")?.classList.contains("show") === true,
    { timeout: 10000 }
  );
  check("pol-v1 lab detail original report expands", (await reportBox.isVisible()) && (await reportBox.innerText()).includes("LAUDO ORIGINAL DO HEMOGRAMA REV 2"));

  await expandDetailHistory(page, check);
  const historyText = await page.locator("#lab-revision-history").innerText();
  check("pol-v1 lab detail history retains rev 1 and rev 2", historyText.includes("Revisão 1") && historyText.includes(data.lab_old_hb) && historyText.includes("Revisão 2") && historyText.includes(data.lab_new_hb));
  check("pol-v1 lab detail has no write forms", (await page.locator(".container form").count()) === 0);
  await clickCopyAndVerify(page, page.locator("main .container .copy-content-btn:visible").first(), expectedCopy, check, "pol-v1 lab detail copy");
  await page.screenshot({ path: path.join(runRoot, "pol-v1-lab-detail.png"), fullPage: true });
}

async function verifyPolImagingDetail(page, card, data, expectedCopy, runRoot, check) {
  await card.locator('a[href*="/labresults/release/"]').first().click();
  await page.waitForURL(/\/labresults\/release\//, { timeout: 30000 });
  await checkDetailNavigation(page, check);
  const mainText = await page.locator("main.app-main-content").innerText();
  check("pol-v1 imaging detail shows Bioimagem — TC title and metadata", mainText.includes("Bioimagem — TC") && mainText.includes("80001001") && mainText.includes("TOMOGRAFIA"));
  const reportToggle = page.locator('button[data-bs-target="#lab-report-detail"]');
  const reportBox = page.locator("#lab-report-detail");
  check("pol-v1 imaging detail report collapsed by default", (await reportToggle.getAttribute("aria-expanded")) === "false" && !(await reportBox.isVisible()));
  await reportToggle.click();
  await page.waitForFunction(
    () => document.getElementById("lab-report-detail")?.classList.contains("show") === true,
    { timeout: 10000 }
  );
  check("pol-v1 imaging detail report expands", (await reportBox.isVisible()) && (await reportBox.innerText()).includes("ACHADOS REV 2"));

  await expandDetailHistory(page, check);
  const historyText = await page.locator("#lab-revision-history").innerText();
  check("pol-v1 imaging detail history retains rev 1 and rev 2", historyText.includes("Revisão 1") && historyText.includes(data.img_old_impression) && historyText.includes("Revisão 2") && historyText.includes(data.img_new_impression));
  check("pol-v1 imaging detail has no write forms", (await page.locator(".container form").count()) === 0);
  await clickCopyAndVerify(page, page.locator("main .container .copy-content-btn:visible").first(), expectedCopy, check, "pol-v1 imaging detail copy");
  await page.screenshot({ path: path.join(runRoot, "pol-v1-imaging-detail.png"), fullPage: true });
}

export async function runPolV1Scenario({ baseUrl, handshake, runRoot, password, triggerPolV1 }) {
  const executablePath = process.env.CHROME_PATH || "/usr/bin/google-chrome";
  const browser = await chromium.launch({
    executablePath,
    args: ["--no-sandbox", "--disable-dev-shm-usage"],
  });
  const assertions = [];
  const check = makeCheck(assertions);
  try {
    const { page } = await openAuthenticatedTimeline(browser, baseUrl, handshake, password, check);
    const data = await triggerPolV1();
    check("pol-v1 replay reported noop with unchanged update timestamps", data.replay_status === "noop" && data.lab_ts_unchanged && data.img_ts_unchanged);

    const timelineUrl = data.timeline_url.replace(handshake.live_server_url, baseUrl);
    await page.goto(timelineUrl, { waitUntil: "networkidle" });
    const expectedLabCopy = buildExpectedPolV1LabCopyText(data.lab_header_local, data.lab_exams);
    const expectedImgCopy = buildExpectedPolV1NonLabCopyText(data.img_header_local, data.img_exam);

    const labCard = await verifyPolLabCard(page, data, expectedLabCopy, check);
    const imgCard = await verifyPolImagingCard(page, data, expectedImgCopy, check);
    await page.screenshot({ path: path.join(runRoot, "pol-v1-timeline.png"), fullPage: true });

    await verifyPolLabDetail(page, labCard, data, expectedLabCopy, runRoot, check);
    await page.goto(timelineUrl, { waitUntil: "networkidle" });
    await verifyPolImagingDetail(page, imgCard, data, expectedImgCopy, runRoot, check);

    return {
      assertions,
      screenshot: "pol-v1-timeline.png",
      screenshots: ["pol-v1-timeline.png", "pol-v1-lab-detail.png", "pol-v1-imaging-detail.png"],
      pol_v1: {
        lab_event_pk: data.lab_event_pk,
        img_event_pk: data.img_event_pk,
        replay_status: data.replay_status,
      },
    };
  } finally {
    await browser.close();
  }
}
