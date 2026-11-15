// Run with: node --test src/reviewView.test.js
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { hasNumber, LOW_CONFIDENCE, REVIEW_MS, reviewLabel, reviewReason } from "./reviewView.js";

test("an answer with a number is reviewed: digits or words, in three scripts", () => {
  for (const said of ["80 hazaar", "2 saal", "dedh lakh chahiye", "forty thousand", "I earn 35,000", "pachaas hazaar",
    "ek loan hai", "मुझे डेढ़ लाख चाहिए", "३५ हज़ार", "saadhe teen lakh", "EMI 4500 hai", "thirteen months"]) {
    assert.ok(hasNumber(said), said);
    assert.deepEqual(reviewReason(said), { review: true, why: "number" }, said);
  }
});

test("an answer with no number goes straight through", () => {
  for (const said of ["bike ke liye", "kiraye pe rehta hoon", "haan", "nahi", "auto chalata hoon", "I run a shop",
    "koi nahi", "apna ghar hai", "किराये पे", "done", "theek hai", "", "   "]) {
    assert.equal(hasNumber(said), false, said);
    assert.equal(reviewReason(said).review, false, said);
  }
});

test("a transcript the speech service was unsure of is reviewed, whatever it says", () => {
  assert.deepEqual(reviewReason("kiraye pe rehta hoon", 0.41), { review: true, why: "unsure" });
  assert.deepEqual(reviewReason("kiraye pe rehta hoon", LOW_CONFIDENCE), { review: false, why: "" });
  assert.deepEqual(reviewReason("kiraye pe rehta hoon", 0.95), { review: false, why: "" });
  assert.deepEqual(reviewReason("kiraye pe rehta hoon", null), { review: false, why: "" });   // no confidence given
  assert.deepEqual(reviewReason("80 hazaar", 0.95), { review: true, why: "number" });
  assert.deepEqual(reviewReason("", 0.1), { review: false, why: "" });
});

test("the wait is two seconds and the bar says why", () => {
  assert.equal(REVIEW_MS, 2000);
  assert.match(reviewLabel("number"), /Check the number/);
  assert.match(reviewLabel("unsure"), /misheard/);
});

test("the call screen reviews tap-to-talk and typed answers, never hands-free ones", () => {
  const screen = readFileSync(new URL("./components/CallScreen.jsx", import.meta.url), "utf8");
  const live = screen.slice(screen.indexOf("const onLiveEvent"), screen.indexOf("const startLive"));
  assert.ok(live.length > 200 && !live.includes("submit(") && live.includes("sendRef.current?.(heard)"),
    "hands-free sends at once");
  const tap = screen.slice(screen.indexOf("const toggleMic"), screen.indexOf("const endCall"));
  assert.ok(tap.includes("submit(heard.transcript, heard.confidence)"), "tap-to-talk goes through the review");
  assert.ok(screen.includes("submit(text)"), "typed answers go through the review");
  assert.ok(screen.includes("REVIEW_MS") && screen.includes("editReview") && screen.includes("sendReview"));
});
