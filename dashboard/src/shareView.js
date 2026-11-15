// Pure helpers for "Send to my WhatsApp" and the page a result link opens. Tested with `npm test`.

/**
 * The digits of an Indian mobile number as typed ("+91 98765 43210" -> "9876543210"), or "" if it isn't one yet.
 * Mirrors src/result_share.py normalize_phone; the server checks again.
 * @param {string} raw
 */
export function mobileDigits(raw) {
  let d = String(raw || "").replace(/\D/g, "");
  if (d.length === 12 && d.startsWith("91")) d = d.slice(2);
  else if (d.length === 11 && d.startsWith("0")) d = d.slice(1);
  return d.length === 10 && "6789".includes(d[0]) ? d : "";
}

/**
 * The token in a result link (…/?result=TOKEN), or "" when the page was opened normally.
 * @param {string} search window.location.search
 */
export function resultToken(search) {
  const token = new URLSearchParams(search || "").get("result") || "";
  return /^[A-Za-z0-9_-]{16,80}$/.test(token) ? token : "";
}

/**
 * "Valid until 14 Dec 2026" from the server's expiry (seconds since 1970).
 * @param {number} expires
 */
export function validUntil(expires) {
  if (!(expires > 0)) return "";
  const d = new Date(expires * 1000);
  return `Valid until ${d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}`;
}
