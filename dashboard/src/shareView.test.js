// Run with: node --test src/shareView.test.js
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { mobileDigits, resultToken, validUntil } from "./shareView.js";

test("only an Indian mobile number is accepted, however it is typed", () => {
  for (const raw of ["9876543210", "+91 98765 43210", "098765-43210", "91 9876543210"]) {
    assert.equal(mobileDigits(raw), "9876543210", raw);
  }
  for (const raw of ["12345", "5876543210", "98765432101", "", "phone"]) assert.equal(mobileDigits(raw), "", raw);
});

test("a result link's token is read from the address, and nothing odd is accepted", () => {
  assert.equal(resultToken("?result=AbC_def-1234567890xyz"), "AbC_def-1234567890xyz");
  assert.equal(resultToken("?study=1&result=AbC_def-1234567890xyz"), "AbC_def-1234567890xyz");
  assert.equal(resultToken(""), "");
  assert.equal(resultToken("?result=short"), "");
  assert.equal(resultToken("?result=<script>alert(1)</script>"), "");
});

test("the expiry is shown as a date", () => {
  assert.match(validUntil(1797206400), /^Valid until \d{1,2} \w{3} 2026$/);
  assert.equal(validUntil(0), "");
});

test("the share control is offered only for a saved result, and the shared page calls nothing with a key", () => {
  const screen = readFileSync(new URL("./components/CallScreen.jsx", import.meta.url), "utf8");
  assert.ok(screen.includes("call?.consent && result"), "only when the caller agreed to save");
  const page = readFileSync(new URL("./components/SharedResult.jsx", import.meta.url), "utf8");
  assert.ok(page.includes("Not a lender") && page.includes("fetchShared") && !page.includes("apiKey="));
});
