// Harness unit tests: preflight refuses non-exclusive DBs and divergence.
import assert from "node:assert/strict";
import { randomUUID } from "node:crypto";
import test from "node:test";

import fs from "node:fs";
import os from "node:os";
import path from "node:path";

import {
  assertExactDatabaseName,
  buildManifest,
  copySnapshot,
  evaluateTeardown,
  exclusiveDbName,
  findManifestDivergence,
  validateRunArgs,
} from "./laboratory_browser/runtime.mjs";
import { parseCliArgs } from "./laboratory_browser.mjs";
import { buildExpectedCopyText } from "./laboratory_browser/scenarios.mjs";

const RUN_ID = randomUUID();

test("validateRunArgs accepts the initial scenario with ownership flag", () => {
  const parsed = validateRunArgs([
    "--scenario", "initial", "--run-id", RUN_ID, "--allow-owned-test-db", "1",
  ]);
  assert.equal(parsed.runId, RUN_ID);
  assert.equal(parsed.scenario, "initial");
});

test("validateRunArgs refuses missing ownership acceptance", () => {
  assert.throws(() =>
    validateRunArgs(["--scenario", "initial", "--run-id", RUN_ID])
  );
});

test("validateRunArgs refuses non-UUID run ids and future scenarios", () => {
  assert.throws(() =>
    validateRunArgs(["--scenario", "initial", "--run-id", "abc", "--allow-owned-test-db", "1"])
  );
  assert.throws(() =>
    validateRunArgs(["--scenario", "correction", "--run-id", RUN_ID, "--allow-owned-test-db", "1"])
  );
});

test("exclusiveDbName derives a test-only database name", () => {
  const name = exclusiveDbName(RUN_ID);
  assert.equal(name, `test_lab_browser_${RUN_ID.replace(/-/g, "")}`);
  assert.ok(name.startsWith("test_lab_browser_"));
});

test("copySnapshot refuses an existing destination without touching it", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "lab-harness-"));
  const src = path.join(base, "src");
  const dest = path.join(base, "dest");
  fs.mkdirSync(src);
  fs.writeFileSync(path.join(src, "a.py"), "a");
  fs.mkdirSync(dest);
  fs.writeFileSync(path.join(dest, "keep.txt"), "keep");
  assert.throws(() => copySnapshot(src, dest), /already exists/);
  assert.equal(fs.readFileSync(path.join(dest, "keep.txt"), "utf8"), "keep");
});

test("buildManifest excludes .git file, env, logs and credentials", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "lab-manifest-"));
  fs.writeFileSync(path.join(base, ".git"), "gitdir: elsewhere");
  fs.writeFileSync(path.join(base, ".env"), "SECRET=1");
  fs.writeFileSync(path.join(base, "run.log"), "log");
  fs.writeFileSync(path.join(base, "credentials.json"), "secret");
  fs.writeFileSync(path.join(base, "code.py"), "code");
  const manifest = buildManifest(base);
  assert.deepEqual(Object.keys(manifest), ["code.py"]);
});

test("runtime and scenarios contain no destructive deletion or vacuous checks", () => {
  const runtime = fs.readFileSync(
    new URL("./laboratory_browser/runtime.mjs", import.meta.url), "utf8");
  assert.ok(!runtime.includes("rm -rf"), "runtime must not use rm -rf");
  assert.ok(!runtime.includes("rmSync"), "runtime must not use recursive rm");
  const scenarioFiles = ["scenarios.mjs", "scenarios_collapse.mjs", "scenarios_horizontal.mjs"];
  for (const file of scenarioFiles) {
    const source = fs.readFileSync(
      new URL(`./laboratory_browser/${file}`, import.meta.url), "utf8");
    assert.ok(!source.includes("rm -rf"), `${file} must not use rm -rf`);
    assert.ok(!source.includes("rmSync"), `${file} must not use recursive rm`);
    assert.ok(!source.includes(">= 0"), `${file}: no vacuous script count check`);
    assert.ok(!source.includes("|| bodyText.length"), `${file}: no vacuous toast check`);
  }
  const scenarios = fs.readFileSync(
    new URL("./laboratory_browser/scenarios.mjs", import.meta.url), "utf8");
  assert.ok(scenarios.includes("Falha ao copiar"), "real failure feedback text");
  const fixture = fs.readFileSync(
    new URL("../../apps/labresults/tests/browser_fixture.py", import.meta.url), "utf8");
  assert.ok(!fixture.includes('"password":'), "fixture handshake must not carry a password");
});

test("copySnapshot refuses symlinks instead of silently omitting them", () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), "lab-symlink-"));
  const src = path.join(base, "src");
  const dest = path.join(base, "dest");
  fs.mkdirSync(src);
  fs.writeFileSync(path.join(src, "code.py"), "code");
  fs.symlinkSync(path.join(src, "code.py"), path.join(src, "link.py"));
  assert.throws(() => copySnapshot(src, dest), /symlink/i);
});

test("assertExactDatabaseName rejects prefix-only and divergent names", () => {
  const expected = exclusiveDbName(RUN_ID);
  assertExactDatabaseName(expected, RUN_ID);
  assert.equal(assertExactDatabaseName(expected, RUN_ID), expected);
  assert.throws(() => assertExactDatabaseName("test_lab_browser_prefix", RUN_ID), /exact/);
  assert.throws(() => assertExactDatabaseName("eqmd_dev", RUN_ID), /exact/);
});

test("evaluateTeardown only passes with normal exit, flush proof and absent DB", () => {
  const good = { scenarioPassed: true, fixtureExit: 0, timedOut: false, killed: false, logFlushed: true, dbAbsent: true };
  assert.equal(evaluateTeardown(good).ok, true);
  for (const bad of [
    { ...good, fixtureExit: 1 },
    { ...good, timedOut: true },
    { ...good, killed: true },
    { ...good, logFlushed: false },
    { ...good, dbAbsent: false },
    { ...good, scenarioPassed: false },
  ]) {
    assert.equal(evaluateTeardown(bad).ok, false, JSON.stringify(bad));
  }
});

test("findManifestDivergence detects changed and missing files", () => {
  const expected = { "a.py": "1", "b.py": "2", "c.py": "3" };
  const actual = { "a.py": "1", "b.py": "changed" };
  assert.deepEqual(findManifestDivergence(expected, actual), ["b.py", "c.py"]);
  assert.deepEqual(findManifestDivergence(expected, expected), []);
});

test("parseCliArgs accepts initial, correction and command scenarios while delegating runtime checks", () => {
  const initial = parseCliArgs([
    "--scenario", "initial", "--run-id", RUN_ID, "--allow-owned-test-db", "1",
  ]);
  assert.deepEqual(initial, { runId: RUN_ID, scenario: "initial" });
  const correction = parseCliArgs([
    "--scenario", "correction", "--run-id", RUN_ID, "--allow-owned-test-db", "1",
  ]);
  assert.deepEqual(correction, { runId: RUN_ID, scenario: "correction" });
  const command = parseCliArgs([
    "--scenario", "command", "--run-id", RUN_ID, "--allow-owned-test-db", "1",
  ]);
  assert.deepEqual(command, { runId: RUN_ID, scenario: "command" });
  const collapse = parseCliArgs([
    "--scenario", "collapse", "--run-id", RUN_ID, "--allow-owned-test-db", "1",
  ]);
  assert.deepEqual(collapse, { runId: RUN_ID, scenario: "collapse" });
  assert.throws(() =>
    parseCliArgs(["--scenario", "unknown-future", "--run-id", RUN_ID, "--allow-owned-test-db", "1"])
  );
  assert.throws(() =>
    parseCliArgs(["--scenario", "command", "--run-id", RUN_ID])
  );
});

test("buildExpectedCopyText orders by name then external_result_id", () => {
  const text = buildExpectedCopyText("29/11/2026 10:00", [
    { external_result_id: "b", name: "Hb", value: "12" },
    { external_result_id: "a", name: "Hb", value: "11" },
    { external_result_id: "c", name: "Alfa", value: "1" },
  ]);
  assert.equal(
    text,
    "Resultados laboratoriais — 29/11/2026 10:00\nAlfa: 1\nHb: 11\nHb: 12"
  );
});

test("buildExpectedCopyText groups by clinical order including 0 and puts Outros last", () => {
  const text = buildExpectedCopyText("29/11/2026 10:00", [
    { external_result_id: "4", name: "PCR", value: "3,2" },
    {
      external_result_id: "3",
      name: "Sódio",
      value: "138",
      exam_group_label: "Eletrólitos",
      exam_group_order: 2,
      exam_item_order: 1,
    },
    {
      external_result_id: "2",
      name: "Hemoglobina",
      value: "12,3",
      exam_group_label: "Hemograma",
      exam_group_order: 0,
      exam_item_order: 1,
    },
    {
      external_result_id: "1",
      name: "Hemácias",
      value: "4,52",
      exam_group_label: "Hemograma",
      exam_group_order: 0,
      exam_item_order: 0,
    },
    {
      external_result_id: "5",
      name: "Zinco",
      value: "90",
      exam_group_label: "Outros",
      exam_group_order: 999,
      exam_item_order: 999,
    },
  ]);
  assert.equal(
    text,
    [
      "Resultados laboratoriais — 29/11/2026 10:00",
      "[Hemograma]",
      "Hemácias: 4,52",
      "Hemoglobina: 12,3",
      "[Eletrólitos]",
      "Sódio: 138",
      "[Outros]",
      "PCR: 3,2",
      "Zinco: 90",
    ].join("\n")
  );
});

test("parseCliArgs accepts horizontal and refuses unknown scenarios", () => {
  const horizontal = parseCliArgs([
    "--scenario", "horizontal", "--run-id", RUN_ID, "--allow-owned-test-db", "1",
  ]);
  assert.deepEqual(horizontal, { runId: RUN_ID, scenario: "horizontal" });
  assert.throws(() =>
    parseCliArgs(["--scenario", "unknown-future", "--run-id", RUN_ID, "--allow-owned-test-db", "1"])
  );
});

test("buildExpectedCopyText emits horizontal line when every item has a short name", () => {
  const text = buildExpectedCopyText("29/11/2026 10:00", [
    {
      external_result_id: "2", name: "Hemoglobina", value: "9,8",
      exam_short_name: "Hb", exam_group_label: "Hemograma",
      exam_group_order: 0, exam_item_order: 1,
    },
    {
      external_result_id: "1", name: "HEMÁCIAS", value: "3,35",
      exam_short_name: "HEMÁCIAS", exam_group_label: "Hemograma",
      exam_group_order: 0, exam_item_order: 0,
    },
    { external_result_id: "3", name: "PCR", value: "12", exam_short_name: "PCR" },
  ]);
  assert.equal(
    text,
    "Resultados laboratoriais — 29/11/2026 10:00\nHEMÁCIAS: 3,35; Hb: 9,8; PCR: 12;"
  );
});

test("buildExpectedCopyText degrades to grouped when one item lacks a short name", () => {
  const text = buildExpectedCopyText("29/11/2026 10:00", [
    {
      external_result_id: "1", name: "Hemoglobina", value: "9,8",
      exam_short_name: "Hb", exam_group_label: "Hemograma",
      exam_group_order: 0, exam_item_order: 1,
    },
    {
      external_result_id: "2", name: "Sódio", value: "136",
      exam_group_label: "Eletrólitos", exam_group_order: 2, exam_item_order: 1,
    },
  ]);
  assert.equal(
    text,
    [
      "Resultados laboratoriais — 29/11/2026 10:00",
      "[Hemograma]",
      "Hemoglobina: 9,8",
      "[Eletrólitos]",
      "Sódio: 136",
    ].join("\n")
  );
});

test("buildExpectedCopyText uses the name when the short name is blank or equals it", () => {
  const text = buildExpectedCopyText("29/11/2026 10:00", [
    {
      external_result_id: "1", name: "Hemoglobina", value: "9,8",
      exam_short_name: "   ", exam_group_label: "Hemograma",
      exam_group_order: 0, exam_item_order: 1,
    },
    {
      external_result_id: "2", name: "PCR", value: "12", exam_short_name: "PCR",
      exam_group_label: "Hemograma", exam_group_order: 0, exam_item_order: 2,
    },
  ]);
  assert.equal(
    text,
    "Resultados laboratoriais — 29/11/2026 10:00\nHemoglobina: 9,8; PCR: 12;"
  );
});

test("buildExpectedCopyText suppresses header for a single classified group", () => {
  const text = buildExpectedCopyText("29/11/2026 10:00", [
    {
      external_result_id: "2",
      name: "Hemoglobina",
      value: "12,3",
      exam_group_label: "Hemograma",
      exam_group_order: 1,
      exam_item_order: 2,
    },
    {
      external_result_id: "1",
      name: "Hemácias",
      value: "4,52",
      exam_group_label: "Hemograma",
      exam_group_order: 1,
      exam_item_order: 1,
    },
  ]);
  assert.equal(
    text,
    "Resultados laboratoriais — 29/11/2026 10:00\nHemácias: 4,52\nHemoglobina: 12,3"
  );
});
