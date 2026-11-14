import assert from "node:assert/strict";
import { test } from "node:test";
import { currentStage, progressText, STAGES, stageStatus } from "./stages.js";

test("the pipeline is LISTEN -> EXTRACT -> VALIDATE -> CONFIRM -> ASSESS -> EXPLAIN -> SIMULATE -> HANDOFF", () => {
  assert.deepEqual(STAGES.map((s) => s.id),
    ["LISTEN", "EXTRACT", "VALIDATE", "CONFIRM", "ASSESS", "EXPLAIN", "SIMULATE", "HANDOFF"]);
  assert.ok(STAGES.every((s) => s.caption.length > 10));
});

test("the screen moves ahead of the server while recording or working", () => {
  assert.equal(currentStage("EXTRACT", "listening"), "LISTEN");
  assert.equal(currentStage("EXTRACT", "transcribing"), "LISTEN");
  assert.equal(currentStage("LISTEN", "thinking"), "EXTRACT");
  assert.equal(currentStage("CONFIRM", "thinking"), "CONFIRM"); // confirming: the server decides
  assert.equal(currentStage("EXPLAIN", null), "EXPLAIN");
  assert.equal(currentStage(undefined, null), "LISTEN");
});

test("stages before the current one are done", () => {
  const s = stageStatus("CONFIRM");
  assert.deepEqual(s.map((x) => x.status), ["done", "done", "done", "now", "next", "next", "next", "next"]);
});

test("the progress line comes from the server's count and hides when there is none", () => {
  assert.equal(progressText({ number: 3, total: 9, remaining: 7 }), "Question 3 of 9");
  assert.equal(progressText({ number: 9, total: 9 }), "Question 9 of 9");
  assert.equal(progressText(null), "");
  assert.equal(progressText(undefined), "");
  assert.equal(progressText({ number: 5, total: 4 }), "");
});
