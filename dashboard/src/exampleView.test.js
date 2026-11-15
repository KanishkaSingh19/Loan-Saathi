// Run with: node --test src/exampleView.test.js
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { EXAMPLE_LABEL, exampleState, lineDelay, resultAt } from "./exampleView.js";

const data = JSON.parse(readFileSync(new URL("./exampleCall.json", import.meta.url), "utf8"));

test("the example is a whole call: questions, read-back, result, what-if", () => {
  assert.equal(data.label, EXAMPLE_LABEL);
  assert.equal(data.turns[0].who, "saathi");
  assert.ok(data.turns.some((t) => t.state === "VERIFYING_INFORMATION"), "the read-back is in it");
  assert.ok(data.turns.some((t) => t.result) && data.turns.some((t) => t.simulation));
  assert.ok(data.result.assessment.why.helping.length + data.result.assessment.why.risk.length > 0);
  assert.ok(data.result.assessment.numbers_check.passed);
  assert.match(data.what_if.label, /not a lender offer/i);
});

test("the example never claims an approval", () => {
  const text = JSON.stringify(data).toLowerCase();
  for (const word of ["approved", "sanctioned", "guaranteed", "manzoor ho gaya"]) {
    assert.ok(!text.replace(/pre_approved/g, "").includes(word), word);
  }
});

test("the screen builds up line by line", () => {
  const start = exampleState(data, 0);
  assert.deepEqual([start.shown.length, start.done, start.showResult], [0, false, false]);
  const one = exampleState(data, 1);
  assert.equal(one.shown.length, 1);
  assert.deepEqual(one.progress, data.turns[0].progress);
  const atResult = exampleState(data, resultAt(data));
  assert.ok(atResult.showResult && !atResult.showWhatIf && !atResult.done);
  assert.ok(Object.keys(atResult.fields).length >= 4);
  const end = exampleState(data, 999);
  assert.ok(end.done && end.showResult && end.showWhatIf);
  assert.equal(end.shown.length, data.turns.length);
  assert.equal(exampleState(null, 3).total, 0);
});

test("a line stays long enough to read and never too long", () => {
  assert.ok(lineDelay({ who: "caller", text: "2 saal" }) < 1000);
  assert.equal(lineDelay({ who: "saathi", text: "x".repeat(1000) }), 4200);
  assert.ok(lineDelay({ who: "saathi", text: "Aapko kitne ka loan chahiye?" }) > 1200);
});
