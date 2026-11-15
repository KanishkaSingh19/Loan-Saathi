import { useEffect, useState } from "react";
import { fetchShared, simulateShared } from "../api";
import { resultHero } from "../resultView";
import { validUntil } from "../shareView";
import Assessment from "./Assessment";

// The page a result link opens (…/?result=TOKEN, sent to the caller's WhatsApp): their saved estimate and its
// what-if simulator. The token in the link is the only key; no sign-in, and it expires with the saved result.

/** @param {{ token: string, onStart: () => void }} props */
export default function SharedResult({ token, onStart }) {
  const [state, setState] = useState(/** @type {{ data?: any, error?: string }} */ ({}));

  useEffect(() => {
    let alive = true;
    fetchShared(token)
      .then((data) => { if (alive) setState({ data }); })
      .catch((err) => { if (alive) setState({ error: err?.message || "This link could not be opened." }); });
    return () => { alive = false; };
  }, [token]);

  if (state.error) {
    return (
      <main className="layout call-layout shared-result">
        <section className="panel shared-note" role="alert">
          <h2>This result can&rsquo;t be opened</h2>
          <p>{state.error}</p>
          <button type="button" className="btn primary" onClick={onStart}>Check again with Saathi</button>
        </section>
      </main>
    );
  }
  if (!state.data) {
    return <main className="layout call-layout shared-result"><p className="muted" role="status">Opening your result…</p></main>;
  }
  const { result, language, expires, label } = state.data;
  const hero = resultHero(result);
  return (
    <main className="layout call-layout shared-result" aria-labelledby="shared-title">
      <section className="panel shared-note">
        <h2 id="shared-title">Your saved Loan-Saathi estimate</h2>
        <p className="muted">{label || "Your saved estimate. Not a lender's decision."} {validUntil(expires)}.</p>
        {hero ? (
          <div className={`result-hero tone-${hero.tone}`}>
            <p className="result-status">{hero.title}</p>
            {hero.sentence ? <p className="result-sentence">{hero.sentence}</p> : null}
            {hero.emiText ? (
              <p className="result-emi"><span>{hero.emiLabel}</span><strong>{hero.emiText}</strong></p>
            ) : null}
          </div>
        ) : null}
        <button type="button" className="btn" onClick={onStart}>Start a new check</button>
      </section>
      <section className="panel assessment-panel span-all">
        <Assessment assessment={result.assessment} lang={language} example
          simulateWith={(opts) => simulateShared(token, opts)} />
      </section>
    </main>
  );
}
