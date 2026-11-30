import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "..", "..");
const cronPath = path.join(repoRoot, "deploy/cron/laboratory-results.cron.example");
const runbookPath = path.join(repoRoot, "docs/deployment/laboratory-sync.md");

function read(file) {
  return readFileSync(file, "utf8");
}

function suspendedJobs(raw) {
  return raw
    .split(/\r?\n/)
    .filter((line) => line.startsWith("# LAB_SYNC_JOB "))
    .map((line) => line.slice("# LAB_SYNC_JOB ".length));
}

test("laboratory cron example is suspended by default and has 0 */3 * * * without TTY", () => {
  const raw = read(cronPath);
  const active = raw
    .split(/\r?\n/)
    .filter((line) => /^[0-9*]/.test(line));
  assert.deepEqual(active, [], "cron example must stay suspended by default");

  const jobs = suspendedJobs(raw);
  assert.equal(jobs.length, 1, "expected exactly one suspended lab sync job");
  const job = jobs[0];
  assert.match(job, /^0 \*\/3 \* \* \* /);
  assert.match(job, / exec -T /);
  assert.match(job, / python manage\.py sync_lab_results$/);
  assert.match(job, /--env-file /);
  assert.doesNotMatch(job, /HGPROXY_API_KEY/);
  assert.doesNotMatch(raw, /sync_firebase_data|update_dashboard_stats/);
});

test("laboratory cron example declares SHELL, PATH, single origin and trailing newline", () => {
  const raw = read(cronPath);
  assert.match(raw, /^SHELL=\/bin\/bash$/m);
  assert.match(raw, /^PATH=\/usr\/local\/sbin:\/usr\/local\/bin:\/usr\/sbin:\/usr\/bin:\/sbin:\/bin$/m);
  assert.ok(raw.endsWith("\n") && !raw.endsWith("\n\n"));
});

test("deployment runbook covers schedule, LocMemCache TTLs, failures and non-destructive rollback", () => {
  const doc = read(runbookPath);
  assert.match(doc, /0 \*\/3 \* \* \*/);
  assert.match(doc, /LAB_RESULTS_SYNC_ENABLED/);
  assert.match(doc, /--dry-run/);
  assert.match(doc, /exec -T/);
  assert.match(doc, /cursor_invalid/);
  assert.match(doc, /cursor_signing_unavailable/);
  assert.match(doc, /LocMemCache/);
  assert.match(doc, /300/);
  assert.match(doc, /60/);
  assert.match(doc, /rollback/i);
  assert.match(doc, /não.*exclu|preserv|sem.*exclus[aã]o/i);
  assert.match(doc, /completude|completeness|4h|4 h/i);
});
