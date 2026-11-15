// Pure helpers for "Hear an example call" (components/ExampleCall.jsx). The example is a recorded run of the
// real conversation code for a made-up caller (scripts/build_example_call.py -> exampleCall.json); nothing here
// talks to the server. Tested with `npm test`.

export const EXAMPLE_LABEL = "Example — not your result";

/**
 * How long a line stays on screen before the next one, in ms: long enough to read, never a long wait.
 * @param {{ who: string, text: string }} turn
 */
export function lineDelay(turn) {
  const base = turn.who === "caller" ? 700 : 900;
  return Math.min(4200, base + 26 * String(turn.text || "").length);
}

/**
 * What the screen shows after `count` lines: the lines so far, the answers captured so far, the question
 * counter, and whether the result and the what-if have been reached.
 * @param {any} data exampleCall.json
 * @param {number} count how many lines have been shown
 */
export function exampleState(data, count) {
  const turns = data?.turns || [];
  const n = Math.max(0, Math.min(turns.length, Math.floor(count) || 0));
  const shown = turns.slice(0, n);
  let fields = {};
  let progress = null;
  for (const t of shown) {
    if (t.who !== "saathi") continue;
    fields = t.fields || fields;
    progress = t.progress || null;
  }
  return {
    shown,
    fields,
    progress,
    done: n >= turns.length,
    showResult: shown.some((t) => t.result),
    showWhatIf: shown.some((t) => t.simulation),
    total: turns.length,
  };
}

/** The index (line count) at which the result first shows, for "Skip to the result". @param {any} data */
export function resultAt(data) {
  const i = (data?.turns || []).findIndex((t) => t.result);
  return i < 0 ? (data?.turns || []).length : i + 1;
}
