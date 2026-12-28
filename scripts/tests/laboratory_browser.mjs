// Thin CLI for the isolated laboratory browser rehearsal (verification.md).
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

import {
  REPO_ROOT,
  RUN_ROOT_BASE,
  assertDatabaseAbsentBeforeRun,
  assertExactDatabaseName,
  buildManifest,
  copySnapshot,
  databaseExists,
  evaluateTeardown,
  exclusiveDbName,
  findManifestDivergence,
  prepareContainerSnapshot,
  startFixture,
  startTunnel,
  stopFixture,
  validateRunArgs,
  waitForHandshake,
} from "./laboratory_browser/runtime.mjs";
import {
  runCommandScenario,
  runCorrectionScenario,
  runInitialScenario,
} from "./laboratory_browser/scenarios.mjs";
import { runCollapseScenario } from "./laboratory_browser/scenarios_collapse.mjs";
import { runHorizontalScenario } from "./laboratory_browser/scenarios_horizontal.mjs";
import { runPolV1Scenario } from "./laboratory_browser/scenarios_pol_v1.mjs";

const SUPPORTED_SCENARIOS = new Set([
  "initial",
  "correction",
  "command",
  "collapse",
  "horizontal",
  "pol-v1",
]);

export function parseCliArgs(argv) {
  let scenario = "";
  const forwarded = [];
  for (let i = 0; i < argv.length; i += 1) {
    const token = argv[i];
    if (token === "--scenario") {
      scenario = argv[i + 1] ?? "";
      forwarded.push("--scenario", "initial");
      i += 1;
    } else {
      forwarded.push(token);
    }
  }
  if (!SUPPORTED_SCENARIOS.has(scenario)) {
    throw new Error(`unsupported scenario: ${scenario}`);
  }
  const { runId } = validateRunArgs(forwarded);
  return { runId, scenario };
}

async function triggerStageInContainer(
  containerRoot,
  flagName,
  jsonName,
  timeoutMs = 30000
) {
  execFileSync("docker", [
    "exec",
    "eqmd_dev",
    "sh",
    "-lc",
    `touch ${containerRoot}/${flagName}`,
  ]);
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const raw = execFileSync(
        "docker",
        [
          "exec",
          "eqmd_dev",
          "sh",
          "-lc",
          `test -f ${containerRoot}/${jsonName} && cat ${containerRoot}/${jsonName}`,
        ],
        { encoding: "utf8" }
      );
      if (raw.trim()) return JSON.parse(raw);
    } catch {
      // Wait for fixture loop to apply stage and atomically write JSON.
    }
    await new Promise((resolve) => setTimeout(resolve, 250));
  }
  throw new Error(`timed out waiting for ${jsonName} in container`);
}

const SCENARIO_HANDLERS = {
  initial: (ctx) => runInitialScenario(ctx),
  correction: (ctx) =>
    runCorrectionScenario({
      ...ctx,
      triggerCorrection: () =>
        triggerStageInContainer(ctx.containerRoot, "apply-correction", "correction-applied.json"),
    }),
  command: (ctx) =>
    runCommandScenario({
      ...ctx,
      triggerCommand: () =>
        triggerStageInContainer(ctx.containerRoot, "run-command", "command-applied.json"),
    }),
  collapse: (ctx) =>
    runCollapseScenario({
      ...ctx,
      triggerLongRelease: () =>
        triggerStageInContainer(ctx.containerRoot, "materialize-long-release", "long-release.json"),
    }),
  horizontal: (ctx) =>
    runHorizontalScenario({
      ...ctx,
      triggerHorizontalReleases: () =>
        triggerStageInContainer(ctx.containerRoot, "materialize-horizontal-releases", "horizontal-releases.json"),
    }),
  "pol-v1": (ctx) =>
    runPolV1Scenario({
      ...ctx,
      triggerPolV1: () =>
        triggerStageInContainer(ctx.containerRoot, "materialize-pol-v1", "pol-v1-applied.json"),
    }),
};

async function runSelectedScenario(scenario, opts) {
  return SCENARIO_HANDLERS[scenario](opts);
}

async function main() {
  const { runId, scenario } = parseCliArgs(process.argv.slice(2));
  fs.mkdirSync(RUN_ROOT_BASE, { recursive: true });
  const runRoot = path.join(RUN_ROOT_BASE, runId);
  if (fs.existsSync(runRoot)) {
    throw new Error(`refusing to reuse existing run root: ${runRoot}`);
  }
  fs.mkdirSync(runRoot);
  const { randomBytes } = await import("node:crypto");
  const browserPassword = randomBytes(24).toString("hex");

  const result = { run_id: runId, scenario, status: "failed" };
  let fixture;
  let tunnel;
  let scenarioPassed = false;
  try {
    const originManifest = buildManifest(REPO_ROOT);
    const snapshotHost = path.join(runRoot, "snapshot-host");
    copySnapshot(REPO_ROOT, snapshotHost);
    const hostManifest = buildManifest(snapshotHost);
    const hostDivergence = findManifestDivergence(originManifest, hostManifest);
    result.manifest_source = "origin";
    result.manifest_host_divergence = hostDivergence;
    if (hostDivergence.length > 0) {
      throw new Error(
        `snapshot-host diverges from origin: ${hostDivergence.slice(0, 10).join(", ")}`
      );
    }
    fs.writeFileSync(
      path.join(runRoot, "manifest.json"),
      JSON.stringify(originManifest, null, 2)
    );
    const containerRoot = prepareContainerSnapshot(runRoot, originManifest);
    result.container_root = containerRoot;
    result.database = exclusiveDbName(runId);
    assertDatabaseAbsentBeforeRun(result.database);
    result.database_absent_before_run = true;

    fixture = startFixture(containerRoot, runId, runRoot, browserPassword);
    const handshake = await waitForHandshake(fixture.child);
    delete handshake.password;
    fs.writeFileSync(
      path.join(runRoot, "handshake.json"),
      JSON.stringify(handshake, null, 2)
    );
    assertExactDatabaseName(handshake.database, runId);
    tunnel = await startTunnel(handshake.port, containerRoot);
    const scenarioResult = await runSelectedScenario(scenario, {
      baseUrl: tunnel.url,
      handshake,
      runRoot,
      password: browserPassword,
      containerRoot,
    });
    result.assertions = scenarioResult.assertions;
    result.screenshot = scenarioResult.screenshot;
    if (scenarioResult.screenshots) result.screenshots = scenarioResult.screenshots;
    if (scenarioResult.correction) result.correction = scenarioResult.correction;
    if (scenarioResult.command) result.command = scenarioResult.command;
    if (scenarioResult.collapse) result.collapse = scenarioResult.collapse;
    if (scenarioResult.horizontal) result.horizontal = scenarioResult.horizontal;
    if (scenarioResult.pol_v1) result.pol_v1 = scenarioResult.pol_v1;
    scenarioPassed = true;
  } catch (error) {
    result.error = String(error?.message ?? error);
    console.error(`[laboratory-browser] ${result.error}`);
  } finally {
    if (tunnel) await tunnel.close().catch(() => {});
    if (fixture && result.container_root) {
      try {
        execFileSync("docker", [
          "exec",
          "eqmd_dev",
          "sh",
          "-lc",
          `touch ${result.container_root}/browser-done`,
        ]);
      } catch {
        /* fixture may already be gone */
      }
    }
    if (fixture) {
      const teardown = await stopFixture(fixture.child);
      result.fixture_exit = teardown.exitCode;
      await new Promise((resolve) => setTimeout(resolve, 500));
      const fixtureLog = fs.existsSync(path.join(runRoot, "fixture.log"))
        ? fs.readFileSync(path.join(runRoot, "fixture.log"), "utf8")
        : "";
      const logFlushed =
        fixtureLog.includes("Destroying test database for alias 'default'") &&
        /Ran \d+ test/.test(fixtureLog);
      let dbAbsent = false;
      if (result.database) {
        try {
          dbAbsent = !databaseExists(result.database);
        } catch {
          dbAbsent = false;
        }
      }
      const verdict = evaluateTeardown({
        scenarioPassed,
        fixtureExit: teardown.exitCode,
        timedOut: teardown.timedOut,
        killed: teardown.killed,
        logFlushed,
        dbAbsent,
      });
      result.teardown = {
        timed_out: teardown.timedOut,
        killed: teardown.killed,
        log_flushed: logFlushed,
        database_absent_after: dbAbsent,
        ok: verdict.ok,
        reasons: verdict.reasons,
      };
      if (verdict.ok) {
        result.status = "passed";
      } else if (!result.error) {
        result.error = `teardown not proven: ${verdict.reasons.join("; ")}`;
      }
    }
    fs.writeFileSync(
      path.join(runRoot, "result.json"),
      JSON.stringify(result, null, 2)
    );
    console.log(JSON.stringify(result));
  }
  process.exit(result.status === "passed" ? 0 : 1);
}

if (
  process.argv[1] &&
  import.meta.url === pathToFileURL(process.argv[1]).href
) {
  await main();
}
