import { afterAll, beforeAll, expect, test } from "bun:test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";

const root = resolve(import.meta.dir, "..");

function python(code, ...args) {
  const setup = "import sys, json\nsys.path[:0] = ['src', 'tests']\n";
  const result = Bun.spawnSync(["python", "-I", "-B", "-X", "utf8", "-c", setup + code, ...args], { cwd: root });
  return { code: result.exitCode, out: result.stdout.toString(), err: result.stderr.toString() };
}

let base, folder, revision, job;
beforeAll(() => {
  base = mkdtempSync(join(tmpdir(), "light-cli-"));
  const result = python(`
from pathlib import Path
from sample import sample
task, pin = sample(Path(sys.argv[1]))
print(json.dumps([str(task.root), pin, task.job["job_id"]]))
`, base);
  expect(result.err).toBe("");
  expect(result.code).toBe(0);
  [folder, revision, job] = JSON.parse(result.out);
});
afterAll(() => {
  if (base) rmSync(base, { recursive: true });
});

test("the package exposes one command and four review queries", () => {
  const result = python(`
import tomllib
from pscad_light.__main__ import READ
with open("pyproject.toml", "rb") as file:
    project = tomllib.load(file)["project"]
print(json.dumps([project["name"], project["scripts"], READ]))
`);
  expect(result.code).toBe(0);
  expect(JSON.parse(result.out)).toEqual([
    "pscad-light", { "pscad-light": "pscad_light.__main__:main" },
    ["notebook", "experiment", "evidence", "waveform"],
  ]);
});

const read = (...args) => python("import runpy\nrunpy.run_module('pscad_light', run_name='__main__')", "read", folder, ...args);

test("waveform preserves column order and exact values across shards", () => {
  const result = read(revision, "waveform", JSON.stringify({ job_id: job, pgb: [11, 1] }));
  expect(result.code).toBe(0);
  expect(result.err).toBe("");
  const page = JSON.parse(result.out);
  expect(page.waveform_job).toBe(job);
  expect(page.rows).toEqual([["0", "21", "1"], ["0.00025", "22", "2"]]);
});

test("bad revisions and unrelated jobs yield a diagnostic without data", () => {
  for (const result of [read("0".repeat(64), "notebook"), read(revision, "experiment", '{"job_id":"other"}')]) {
    expect(result.code).toBe(2);
    expect(result.out).toBe("");
    expect(result.err).toContain("error:");
    expect(result.err).not.toContain(folder);
    expect(result.err).not.toContain("Traceback");
  }
});
