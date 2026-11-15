import { useEffect, useRef, useState } from "react";
import data from "../exampleCall.json";
import { SAID_LABELS, showAnswer } from "../constants";
import { EXAMPLE_LABEL, exampleState, lineDelay, resultAt } from "../exampleView";
import { resultHero } from "../resultView";
import { progressText } from "../stages";
import Assessment from "./Assessment";

// "Hear an example call": a recorded run of the real conversation code for a made-up caller, replayed line by
// line. No server, no speech service, no keys: the whole call is in the bundle (exampleCall.json).

/** @param {{ onClose: () => void, onStart: () => void }} props */
export default function ExampleCall({ onClose, onStart }) {
  const still = typeof window !== "undefined" && window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
  const [count, setCount] = useState(still ? data.turns.length : 1);
  const [playing, setPlaying] = useState(!still);
  const end = useRef(/** @type {HTMLDivElement | null} */ (null));
  const view = exampleState(data, count);

  useEffect(() => {
    if (!playing || view.done) return undefined;
    const timer = setTimeout(() => setCount((c) => c + 1), lineDelay(data.turns[count - 1] || { who: "saathi", text: "" }));
    return () => clearTimeout(timer);
  }, [playing, count, view.done]);

  useEffect(() => {
    if (!still) end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [count, still]);

  const hero = view.showResult ? resultHero(data.result) : null;
  const rows = Object.entries(view.fields);
  return (
    <main className="layout call-layout example-call" aria-labelledby="example-title">
      <div className="example-banner" role="note">
        <strong id="example-title">{EXAMPLE_LABEL}</strong>
        <span>{data.note}</span>
        <div className="example-actions">
          {!view.done ? (
            <button type="button" className="btn" onClick={() => setPlaying((p) => !p)}>{playing ? "Pause" : "Play"}</button>
          ) : null}
          {!view.showResult ? (
            <button type="button" className="btn" onClick={() => { setPlaying(false); setCount(resultAt(data)); }}>
              Skip to the result
            </button>
          ) : null}
          {!view.done ? (
            <button type="button" className="btn" onClick={() => { setPlaying(false); setCount(data.turns.length); }}>
              Show everything
            </button>
          ) : null}
          <button type="button" className="btn primary" onClick={onStart}>Talk to Saathi yourself</button>
          <button type="button" className="btn link-quiet" onClick={onClose}>Back</button>
        </div>
      </div>

      <section className="panel example-chat" aria-label="The example conversation">
        {progressText(view.progress) && !view.showResult ? (
          <p className="progress-line">{progressText(view.progress)}</p>
        ) : null}
        <div className="chat" aria-live="polite">
          {view.shown.map((m, i) => (
            <div key={i} className={`bubble ${m.who}`}>
              <span className="bubble-who">{m.who === "caller" ? "Caller (example)" : "Saathi"}</span>
              {m.text}
            </div>
          ))}
          <div ref={end} />
        </div>
      </section>

      <aside className="panel example-told" aria-label="What the example caller told Saathi">
        <h3 className="panel-title">What the caller has told Saathi</h3>
        {rows.length ? (
          <dl className="example-fields">
            {rows.map(([field, f]) => (
              <div key={field}>
                <dt>{SAID_LABELS[field] || field}</dt>
                <dd>
                  {showAnswer(field, f.value)}
                  {f.status === "confirmed" ? null : <span className="to-confirm"> to confirm</span>}
                </dd>
              </div>
            ))}
          </dl>
        ) : <p className="muted small">Nothing yet. Saathi has just asked its first question.</p>}
        {hero ? (
          <section className={`result-hero tone-${hero.tone}`}>
            <p className="example-tag">{EXAMPLE_LABEL}</p>
            <p className="result-status">{hero.title}</p>
            {hero.sentence ? <p className="result-sentence">{hero.sentence}</p> : null}
            {hero.emiText ? (
              <p className="result-emi"><span>{hero.emiLabel}</span><strong>{hero.emiText}</strong></p>
            ) : null}
          </section>
        ) : null}
        {view.showWhatIf ? (
          <section className="example-whatif">
            <h3>What-if the caller asked</h3>
            <p className="muted small">&ldquo;{data.what_if.asked}&rdquo;</p>
            <dl className="example-fields">
              <div><dt>Loan amount</dt><dd>{data.what_if.loan_amount_text}</dd></div>
              <div><dt>Repayment period</dt><dd>{data.what_if.tenure_text}</dd></div>
              <div><dt>Estimated EMI</dt><dd>{data.what_if.emi_text}</dd></div>
              {data.what_if.emi_share != null ? (
                <div><dt>All EMIs</dt><dd>{data.what_if.emi_share}% of income</dd></div>
              ) : null}
              <div><dt>Assessment</dt><dd>{data.what_if.status_text}</dd></div>
            </dl>
            <p className="muted small">{data.what_if.label}</p>
          </section>
        ) : null}
      </aside>

      {view.showResult ? (
        <section className="panel assessment-panel span-all">
          <p className="example-tag">{EXAMPLE_LABEL}</p>
          <Assessment assessment={data.result.assessment} lang={data.language} example />
        </section>
      ) : null}
    </main>
  );
}
