// Thin CLI for the isolated laboratory browser rehearsal (verification.md).
import fs from "node:fs";
import path from "node:path";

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
import { runInitialScenario } from "./laboratory_browser/scenarios.mjs";

const { runId } = validateRunArgs(process.argv.slice(2));
const runRoot = path.join(RUN_ROOT_BASE, runId);
if (fs.existsSync(runRoot)) {
  throw new Error(`refusing to reuse existing run root: ${runRoot}`);
}
fs.mkdirSync(runRoot);
// Synthetic browser credential: generated per run, kept only in memory and
// passed to the fixture via environment; never written to disk or logs.
const { randomBytes } = await import("node:crypto");
const browserPassword = randomBytes(24).toString("hex");

const result = { run_id: runId, scenario: "initial", status: "failed" };
let fixture;
let tunnel;
let scenarioPassed = false;
try {
  // F-10: manifest the ORIGIN worktree first, then prove the hostile
  // copy and the container-served code match it exactly.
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
  // F-09: refuse a pre-existing run database BEFORE the Django runner
  // (started with --noinput) could ever touch it.
  assertDatabaseAbsentBeforeRun(result.database);
  result.database_absent_before_run = true;

  fixture = startFixture(containerRoot, runId, runRoot, browserPassword);
  const handshake = await waitForHandshake(fixture.child);
  delete handshake.password;
  fs.writeFileSync(path.join(runRoot, "handshake.json"), JSON.stringify(handshake, null, 2));
  assertExactDatabaseName(handshake.database, runId);
  tunnel = await startTunnel(handshake.port, containerRoot);
  const scenarioResult = await runInitialScenario({
    baseUrl: tunnel.url,
    handshake,
    runRoot,
    password: browserPassword,
  });
  result.assertions = scenarioResult.assertions;
  result.screenshot = scenarioResult.screenshot;
  scenarioPassed = true;
} catch (error) {
  result.error = String(error?.message ?? error);
  console.error(`[laboratory-browser] ${result.error}`);
} finally {
  if (tunnel) await tunnel.close().catch(() => {});
  if (fixture && result.container_root) {
    try {
      const { execFileSync } = await import("node:child_process");
      execFileSync("docker", ["exec", "eqmd_dev", "sh", "-lc", `touch ${result.container_root}/browser-done`]);
    } catch { /* fixture may already be gone */ }
  }
  if (fixture) {
    // F-08: sentinel first, then wait for the fixture's NORMAL exit
    // (runner destroys the test DB). Success is decided afterwards.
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
  fs.writeFileSync(path.join(runRoot, "result.json"), JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
}
process.exit(result.status === "passed" ? 0 : 1);
