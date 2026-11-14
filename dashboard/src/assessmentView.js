// Pure helpers for the applicant-facing assessment (components/Assessment.jsx).
// The server sends every number with its `source`; these only shape it for display.
// Tested with `npm test` (node --test, no browser needed).

// Short tag shown next to an explanation in "Why did I get this result?" (numbers use the
// server's own `source_text`).
export const SOURCE_TAGS = {
  you: "You told us",
  rules: "Affordability rule",
  model: "Risk model factor",
  calc: "Calculated by Loan-Saathi",
  calc_range: "Range across lenders' rates",
  math: "Calculated by Loan-Saathi",
  estimate: "Estimated",
  default: "Default",
};

export const STATUS_TONE = { within: "good", pressure: "warn", not_now: "bad", paused: "info" };

export const CHECK_MARKS = {
  pass: { icon: "✓", label: "Passed", tone: "good" },
  flag: { icon: "!", label: "Flagged", tone: "warn" },
  fail: { icon: "✕", label: "Needs attention", tone: "bad" },
  na: { icon: "–", label: "Not applicable", tone: "muted" },
};

export const BAND_TONE = { low: "good", medium: "warn", high: "bad" };

const clamp = (x) => Math.max(0, Math.min(100, Number(x) || 0));

/**
 * Widths for the income bar: existing EMIs, the new EMI, and what is left, as % of income.
 * When EMIs exceed income the two EMI parts are scaled to fill the bar and `over` is true.
 * @param {{existing_emi?: number, new_emi?: number, limit?: number}} shares
 */
export function incomeBar(shares) {
  const existing = Math.max(0, Number(shares?.existing_emi) || 0);
  const fresh = Math.max(0, Number(shares?.new_emi) || 0);
  const used = existing + fresh;
  const scale = used > 100 ? 100 / used : 1;
  const e = existing * scale;
  const n = fresh * scale;
  return {
    existing: e,
    new: n,
    remaining: Math.max(0, 100 - e - n),
    used,
    over: used > 100,
    limit: clamp(shares?.limit ?? 50),
    overLimit: used > (shares?.limit ?? 50),
  };
}

/** One sentence that answers "can I handle this repayment?" for screen readers and the bar caption. */
export function barSummary(bar) {
  const used = Math.round(bar.used);
  if (bar.over) return `Your EMIs would be more than your whole income (${used}% of it).`;
  return `All EMIs together would use ${used}% of your monthly income; the safe limit is ${Math.round(bar.limit)}%.`;
}

const PICTURE_ROWS = [
  ["monthly_income", "Monthly income"],
  ["existing_emi", "Existing monthly obligations"],
  ["requested_loan", "Requested loan"],
  ["tenure", "Repayment period"],
  ["new_emi", "Estimated new EMI"],
  ["total_obligations", "Total monthly obligations"],
  ["remaining_income", "Remaining monthly income"],
  ["existing_debt", "Still owed on other loans"],
];
// Rows that close the sum: income - all EMIs = what is left.
export const TOTAL_ROWS = new Set(["total_obligations", "remaining_income"]);

/** Rows for "Your borrowing picture", in reading order, skipping anything the server didn't send. */
export function pictureRows(picture) {
  if (!picture) return [];
  return PICTURE_ROWS.filter(([key]) => picture[key]).map(([key, label]) => ({
    key,
    label,
    ...picture[key],
    negative: key === "remaining_income" && picture[key].value < 0,
    total: TOTAL_ROWS.has(key),
  }));
}

/** Completeness split into what Loan-Saathi knows and what it doesn't. */
export function completenessGroups(items) {
  const list = items || [];
  return {
    known: list.filter((i) => i.state === "known"),
    gaps: list.filter((i) => i.state !== "known"),
  };
}

/** Safety checks with display marks, plus whether any check paused the assessment. */
export function safetyRows(safety) {
  const checks = (safety?.checks || []).map((c) => ({ ...c, mark: CHECK_MARKS[c.state] || CHECK_MARKS.na }));
  return { checks, paused: checks.some((c) => c.state === "fail") };
}

/**
 * What opens under a reason: the caller's own words for the answers it used, and the rule or model factor.
 * Null when the server sent neither (older saved results), so the reason then shows as plain text.
 * @param {{ basis?: string, quotes?: { label: string, said: string }[] } | null | undefined} item
 */
export function evidenceFor(item) {
  const quotes = (item?.quotes || []).filter((q) => q && q.said && q.label)
    .map((q) => ({ label: q.label, said: String(q.said) }));
  const basis = item?.basis || "";
  return basis || quotes.length ? { quotes, basis } : null;
}

/**
 * "All 14 numbers checked against your answers and our rules", only when the server's check ran and passed.
 * N is the server's own count of comparisons; a failed or missing check shows nothing.
 * @param {{ checked?: number, passed?: boolean, against_answers?: boolean } | null | undefined} check
 */
export function numbersCheckText(check) {
  if (!check || check.passed !== true || !(check.checked > 0)) return "";
  const against = check.against_answers ? "your answers and our rules" : "our rules";
  return `All ${check.checked} numbers checked against ${against}`;
}
