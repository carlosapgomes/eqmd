// Browser rehearsal runtime: preflight, snapshot, Django fixture, tunnel (D9).
import { execFileSync, spawn } from "node:child_process";
import { createHash, randomUUID } from "node:crypto";
import fs from "node:fs";
import net from "node:net";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const REPO_ROOT = path.resolve(
  path.dirname(fileURLToPath(import.meta.url)),
  "../../.."
);
export const RUN_ROOT_BASE = "/tmp/eqmd-lab-browser";
const EXCLUDED = new Set([
  ".git",
  ".env",
  ".claude",
  ".agents",
  ".codex",
  ".pi",
  "media",
  "logs",
  "node_modules",
  "venv",
  ".venv",
  "__pycache__",
  ".mypy_cache",
  ".pytest_cache",
  ".ruff_cache",
  "temp",
  "backups",
]);

function isExcludedName(name) {
  return (
    EXCLUDED.has(name) ||
    name.startsWith(".env") ||
    name.endsWith(".log") ||
    name.includes("credential") ||
    name.endsWith(".pem") ||
    name.endsWith(".key")
  );
}
const DEV_DATABASES = new Set(["eqmd_dev", "postgres", "test_eqmd_dev"]);

export function validateRunArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i += 1) {
    const key = argv[i];
    if (!key?.startsWith("--")) throw new Error(`invalid argument: ${key}`);
    const next = argv[i + 1];
    if (next !== undefined && !next.startsWith("--")) {
      args[key.slice(2)] = next;
      i += 1;
    } else {
      args[key.slice(2)] = "1";
    }
  }
  if (!args["allow-owned-test-db"]) {
    throw new Error("missing required --allow-owned-test-db acceptance");
  }
  const runId = args["run-id"];
  if (!runId || !randomUUID || !/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(runId)) {
    throw new Error("--run-id must be a UUID");
  }
  if (args.scenario !== "initial") {
    throw new Error(`unsupported scenario for S1: ${args.scenario}`);
  }
  return { runId, scenario: args.scenario };
}

export function exclusiveDbName(runId) {
  const name = `test_lab_browser_${runId.replace(/-/g, "")}`;
  if (DEV_DATABASES.has(name) || !name.startsWith("test_lab_browser_")) {
    throw new Error(`refusing non-exclusive database name: ${name}`);
  }
  return name;
}

// The fixture connection must be exactly the run-derived name (F-09);
// any other name with the same prefix is not ownership proof.
export function assertExactDatabaseName(actual, runId) {
  const expected = exclusiveDbName(runId);
  if (actual !== expected) {
    throw new Error(
      `database name ${actual} is not the exact run database ${expected}`
    );
  }
  return expected;
}

// Teardown verdict (F-08): success requires a normally exited fixture
// (no timeout/kill), a flushed runner log proving test-database
// destruction, and the database confirmed absent afterwards. A scenario
// failure can never be upgraded to success by teardown.
export function evaluateTeardown({
  scenarioPassed,
  fixtureExit,
  timedOut,
  killed,
  logFlushed,
  dbAbsent,
}) {
  const reasons = [];
  if (!scenarioPassed) reasons.push("scenario did not pass");
  if (fixtureExit !== 0) reasons.push(`fixture exit ${fixtureExit}`);
  if (timedOut) reasons.push("fixture did not exit normally before timeout");
  if (killed) reasons.push("fixture had to be killed");
  if (!logFlushed) reasons.push("fixture log lacks runner teardown summary");
  if (!dbAbsent) reasons.push("run database still exists after fixture exit");
  return { ok: reasons.length === 0, reasons };
}

export function sha256File(file) {
  return createHash("sha256").update(fs.readFileSync(file)).digest("hex");
}

export function buildManifest(root) {
  const manifest = {};
  const walk = (dir, prefix) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
      if (entry.isSymbolicLink()) {
        throw new Error(`refusing symlink in snapshot source: ${entry.name}`);
      }
      if (isExcludedName(entry.name)) continue;
      const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
      if (entry.isDirectory()) walk(path.join(dir, entry.name), rel);
      else if (entry.isFile()) manifest[rel] = sha256File(path.join(dir, entry.name));
    }
  };
  walk(root, "");
  return manifest;
}

export function findManifestDivergence(expected, actual) {
  const divergent = [];
  for (const file of new Set([...Object.keys(expected), ...Object.keys(actual)])) {
    if (expected[file] !== actual[file]) divergent.push(file);
  }
  return divergent.sort();
}

function assertNoSymlinks(root) {
  const walk = (dir) => {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (isExcludedName(entry.name)) continue;
      if (entry.isSymbolicLink()) {
        throw new Error(`refusing symlink in snapshot source: ${full}`);
      }
      if (entry.isDirectory()) walk(full);
    }
  };
  walk(root);
}

export function copySnapshot(source, destination) {
  if (fs.existsSync(destination)) {
    throw new Error(`refusing: snapshot destination already exists: ${destination}`);
  }
  // Fail closed on links BEFORE copying (F-10): a symlinked source file
  // must never silently disappear from the served snapshot.
  assertNoSymlinks(source);
  fs.mkdirSync(destination);
  fs.cpSync(source, destination, {
    recursive: true,
    filter: (src) => !isExcludedName(path.basename(src)),
  });
  return destination;
}

function dockerExec(args, options = {}) {
  return execFileSync("docker", ["exec", ...args], {
    encoding: "utf8",
    maxBuffer: 64 * 1024 * 1024,
    ...options,
  });
}

export function prepareContainerSnapshot(runRoot, manifest) {
  const containerRoot = `/tmp/eqmd-lab-browser-${path.basename(runRoot)}`;
  // Non-destructive: refuse an existing container root before any mutation.
  dockerExec(["eqmd_dev", "sh", "-lc", `test ! -e ${containerRoot}`]);
  dockerExec(["eqmd_dev", "sh", "-lc", `mkdir ${containerRoot}`]);
  execFileSync("docker", ["cp", `${runRoot}/snapshot-host/.`, `eqmd_dev:${containerRoot}/`], { encoding: "utf8" });
  // Verify the served code by hashing it inside the container.
  const listing = dockerExec([
    "-w", containerRoot, "eqmd_dev", "sh", "-lc",
    "find . -type f -not -path './.git/*' | LC_ALL=C sort | while read -r f; do sha256sum \"$f\"; done",
  ]);
  const actual = {};
  for (const line of listing.split("\n")) {
    const match = line.match(/^([0-9a-f]{64})  \.\/(.+)$/);
    if (match) actual[match[2]] = match[1];
  }
  const divergent = findManifestDivergence(manifest, actual);
  if (divergent.length > 0) {
    throw new Error(`snapshot divergence in container: ${divergent.slice(0, 10).join(", ")}`);
  }
  return containerRoot;
}

export function startFixture(containerRoot, runId, runRoot, password) {
  const dbName = exclusiveDbName(runId);
  const env = [
    "-e", "DJANGO_SETTINGS_MODULE=apps.labresults.tests.browser_settings",
    "-e", `LAB_BROWSER_RUN=1`,
    "-e", `LAB_BROWSER_RUN_ID=${runId}`,
    "-e", `LAB_BROWSER_ROOT=${runRoot}`,
    "-e", `DATABASE_TEST_NAME=${dbName}`,
    "-e", `LAB_BROWSER_SENTINEL=${containerRoot}/browser-done`,
    // Synthetic credential travels only in process memory/env, never to
    // stdout, logs, handshake.json or any persisted artifact.
    "-e", `LAB_BROWSER_PASSWORD=${password}`,
  ];
  const child = spawn(
    "docker",
    ["exec", "-w", containerRoot, ...env, "eqmd_dev", "python", "manage.py", "test",
     "apps.labresults.tests.browser_fixture.LaboratoryBrowserFixture", "--noinput"],
    { stdio: ["ignore", "pipe", "pipe"] }
  );
  const log = fs.createWriteStream(path.join(runRoot, "fixture.log"));
  child.stdout.pipe(log);
  child.stderr.pipe(log);
  return { child, dbName };
}

export function waitForHandshake(child, timeoutMs = 180000) {
  return new Promise((resolve, reject) => {
    let buffer = "";
    const timer = setTimeout(() => reject(new Error("timed out waiting for fixture handshake")), timeoutMs);
    child.stdout.on("data", (chunk) => {
      buffer += chunk.toString();
      const line = buffer.split("\n").find((l) => l.startsWith("LAB_BROWSER_HANDSHAKE "));
      if (line) {
        clearTimeout(timer);
        resolve(JSON.parse(line.slice("LAB_BROWSER_HANDSHAKE ".length)));
      }
    });
    child.on("exit", (code) => {
      clearTimeout(timer);
      reject(new Error(`fixture exited before handshake with code ${code}`));
    });
  });
}

export function startTunnel(port, containerRoot) {
  return new Promise((resolve) => {
    const server = net.createServer((socket) => {
      const tunnel = spawn(
        "docker",
        ["exec", "-i", "-w", containerRoot, "-e", "LAB_BROWSER_TARGET_HOST=127.0.0.1", "-e", `LAB_BROWSER_TARGET_PORT=${port}`,
         "eqmd_dev", "python", "apps/labresults/tests/browser_tunnel.py"],
        { stdio: ["pipe", "pipe", "pipe"] }
      );
      socket.pipe(tunnel.stdin);
      tunnel.stdout.pipe(socket);
      tunnel.on("error", () => socket.destroy());
      socket.on("error", () => tunnel.kill());
    });
    server.listen(0, "127.0.0.1", () => {
      resolve({
        server,
        url: `http://127.0.0.1:${server.address().port}`,
        close: () => new Promise((done) => server.close(done)),
      });
    });
  });
}

// Read-only catalog check (verification.md preflight 6): confirms whether
// the exact run database already exists, without creating/dropping it.
// Uses psycopg2 already installed in eqmd_dev; credentials stay inside
// the container environment and are never printed.
export function databaseExists(dbName) {
  const code = [
    "import os,sys,psycopg2",
    "conn=psycopg2.connect(host=os.environ['DATABASE_HOST'],dbname=os.environ['DATABASE_NAME'],user=os.environ['DATABASE_USER'],password=os.environ['DATABASE_PASSWORD'],port=os.environ.get('DATABASE_PORT','5432'))",
    "cur=conn.cursor()",
    "cur.execute('SELECT 1 FROM pg_database WHERE datname=%s',(sys.argv[1],))",
    "print('1' if cur.fetchone() else '0')",
    "conn.close()",
  ].join("; ");
  const out = execFileSync("docker", ["exec", "eqmd_dev", "python", "-c", code, dbName], {
    encoding: "utf8",
    maxBuffer: 1024 * 1024,
  });
  return out.trim() === "1";
}

export function assertDatabaseAbsentBeforeRun(dbName) {
  if (databaseExists(dbName)) {
    throw new Error(
      `refusing to reuse existing database before runner: ${dbName}`
    );
  }
  return dbName;
}

// F-08: the normal path waits for the fixture to exit on its own after
// the completion sentinel (Django runner destroys the test database and
// flushes its summary). Signals are only a timeout fallback and always
// surface as a failed teardown, never as the success path.
export async function stopFixture(child, timeoutMs = 180000) {
  if (child.exitCode !== null) {
    return { exitCode: child.exitCode, timedOut: false, killed: false };
  }
  const exited = new Promise((resolve) => {
    child.on("exit", (code) => resolve(code));
  });
  const timer = new Promise((resolve) =>
    setTimeout(() => resolve("timeout"), timeoutMs)
  );
  const first = await Promise.race([exited, timer]);
  if (first !== "timeout") {
    return { exitCode: first, timedOut: false, killed: false };
  }
  child.kill("SIGTERM");
  const secondTimer = new Promise((resolve) =>
    setTimeout(() => resolve("timeout"), 10000)
  );
  const second = await Promise.race([exited, secondTimer]);
  if (second !== "timeout") {
    return { exitCode: second, timedOut: true, killed: false };
  }
  child.kill("SIGKILL");
  const code = await exited;
  return { exitCode: code, timedOut: true, killed: true };
}
