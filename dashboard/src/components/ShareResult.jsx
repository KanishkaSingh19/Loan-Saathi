import { useState } from "react";
import { ApiError, shareResult } from "../api";
import { mobileDigits } from "../shareView";

// "Send to my WhatsApp": shown only when the caller agreed to save their answers. The number is used once to
// send and is not stored (the server keeps a salted hash to limit repeats). If WhatsApp isn't set up, or
// doesn't accept the message, the caller still gets the link.

/** @param {{ apiKey: string, onUnauthorized?: () => void }} props */
export default function ShareResult({ apiKey, onUnauthorized = undefined }) {
  const [phone, setPhone] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(/** @type {any} */ (null));
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const ready = mobileDigits(phone) !== "";

  const submit = async (e) => {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    try {
      setDone(await shareResult(apiKey, mobileDigits(phone)));
      setPhone("");
    } catch (err) {
      if (err?.name === "Unauthorized") onUnauthorized?.();
      setError(err instanceof ApiError ? err.message : "Saathi couldn't reach the server. Please try again.");
    } finally {
      setBusy(false);
    }
  };

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(done.link);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  return (
    <section className="share-result" aria-labelledby="share-title">
      <h3 id="share-title">Send this to my WhatsApp</h3>
      {done ? (
        <div role="status">
          <p className={done.sent ? "share-ok" : "muted small"}>{done.note}</p>
          <p className="share-link">
            <a href={done.link} target="_blank" rel="noreferrer">Open my result</a>
            <button type="button" className="btn" onClick={copy}>{copied ? "Copied" : "Copy link"}</button>
          </p>
          <p className="muted small">The link works for {done.valid_days} days, then the saved result is deleted.</p>
        </div>
      ) : (
        <form onSubmit={submit}>
          <p className="muted small">
            A short summary and a link to this result and its what-if simulator. Your number is used to send it and
            is not stored.
          </p>
          <div className="share-row">
            <label className="sr-only" htmlFor="share-phone">Your 10-digit mobile number</label>
            <input id="share-phone" type="tel" inputMode="numeric" autoComplete="tel-national" value={phone}
              onChange={(e) => setPhone(e.target.value)} placeholder="10-digit mobile number" maxLength={16} />
            <button type="submit" className="btn primary" disabled={!ready || busy}>{busy ? "Sending…" : "Send"}</button>
          </div>
          {error ? <p className="call-error" role="alert">{error}</p> : null}
        </form>
      )}
    </section>
  );
}
