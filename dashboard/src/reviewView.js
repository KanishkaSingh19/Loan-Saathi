// Review before sending (tap-to-talk and typed answers; hands-free calls are unchanged).
// A heard or typed answer that contains a number, or that the speech service was unsure of, is shown for two
// seconds with Edit and Send before it goes to Saathi: a wrong number is the costliest thing to mishear.
// Pure helpers, tested with `npm test`.

export const REVIEW_MS = 2000;
export const LOW_CONFIDENCE = 0.6;

const DIGIT = /[0-9०-९]/;
// Number words in English, Hinglish and Hindi: units, tens, and the scale words amounts are said with.
const NUMBER_WORD = new RegExp(
  "(?<![a-z])(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|" +
  "sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|" +
  "lakhs?|lacs?|crores?|half|" +
  "ek|do|teen|chaar|char|paanch|panch|chhe|chhah|che|saat|aath|nau|das|gyarah|barah|baarah|terah|chaudah|pandrah|" +
  "solah|satrah|atharah|unnees|bees|pachees|pachis|tees|chalis|chaalis|pachaas|pachas|saath|sattar|assi|nabbe|" +
  "sau|hazaar|hazar|hajar|dedh|dhai|adhai|saadhe|sadhe|sava|paune)(?![a-z])|" +
  "एक|दो|तीन|चार|पांच|पाँच|छह|सात|आठ|नौ|दस|बीस|तीस|चालीस|पचास|साठ|सत्तर|अस्सी|नब्बे|सौ|हज़ार|हजार|लाख|करोड़|डेढ़|ढाई|साढ़े",
  "i");

/** True when the text has a number in it, as digits or as words. @param {string} text */
export function hasNumber(text) {
  const t = String(text || "");
  return DIGIT.test(t) || NUMBER_WORD.test(t);
}

/**
 * Should this answer be shown before it is sent?
 * @param {string} text what was heard or typed
 * @param {number | null | undefined} confidence the speech service's confidence (0 to 1), when it gives one
 * @returns {{ review: boolean, why: "" | "number" | "unsure" }}
 */
export function reviewReason(text, confidence = null) {
  if (!String(text || "").trim()) return { review: false, why: "" };
  if (typeof confidence === "number" && confidence >= 0 && confidence < LOW_CONFIDENCE) {
    return { review: true, why: "unsure" };
  }
  return hasNumber(text) ? { review: true, why: "number" } : { review: false, why: "" };
}

/** What the review bar says before the answer. @param {string} why "number" or "unsure" */
export function reviewLabel(why) {
  return why === "unsure" ? "I may have misheard. Sending in 2 seconds:" : "Check the number. Sending in 2 seconds:";
}
