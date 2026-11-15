"""Send a caller their result on WhatsApp, with a link back to it.

Only for a caller who agreed to their answers being saved. The message is a short summary (status, the EMI they
can afford, next steps) and a link to the saved result and its what-if simulator, valid for as long as the saved
call is kept. Everything in it comes from the decision already made; nothing is recalculated and nothing claims an
approval. The phone number is used once, to send, and only a salted hash of it is kept (to limit repeats): it is
never stored or logged in plain text.
"""
import hashlib
import re
import secrets

OK_DECISIONS = ("pre_approved", "needs_review", "counter_offer")
BANNED = re.compile(r"\b(approved|approval granted|sanctioned|guaranteed|manzoor|mil gaya|mil gayi)\b", re.I)


def normalize_phone(raw):
    """An Indian mobile number as WhatsApp wants it ("919876543210"), or None. Accepts +91, 91, a leading 0,
    spaces and dashes."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] not in "6789":
        return None
    return "91" + digits


def phone_hash(wa_id, salt):
    """What is kept instead of the number: enough to limit repeats, useless for reading the number back."""
    return hashlib.sha256(f"loan-saathi-share:{salt}:{wa_id}".encode()).hexdigest()[:32]


def new_token():
    return secrets.token_urlsafe(18)


def token_id(token):
    """The stored id of a link: a hash, so the database holds no usable link."""
    return hashlib.sha256(f"loan-saathi-result:{token}".encode()).hexdigest()


def link(base, token):
    return f"{str(base).rstrip('/')}/?result={token}"


def message(result, url, lang="en", days=30):
    """The WhatsApp text for a result. Raises ValueError if it would claim an approval (it never should)."""
    a = result.get("assessment") or {}
    hi = lang == "hi"
    status = (a.get("outcome") or {}).get("title") or a.get("status_text") or ""
    afford = a.get("affordability") or {}
    lines = ["Loan-Saathi: aapka pre-screening andaaza (lender ka faisla nahi)." if hi
             else "Loan-Saathi: your pre-screening estimate (not a lender's decision)."]
    if status:
        lines.append(f"Status: {status}")
    if isinstance(afford.get("value"), (int, float)):
        can = afford["text"] if afford["value"] > 0 else ("abhi nayi EMI ki gunjaish nahi" if hi
                                                          else "no room for a new EMI right now")
        lines.append(f"Nayi EMI jo aap bhar sakte hain: {can}" if hi else f"EMI you can afford for a new loan: {can}")
    if result.get("offer_amount") and result.get("offer_emi_range_text"):
        lines.append((f"{result['offer_amount_text']}, {result['tenure_months']} mahine: EMI lagbhag "
                      f"{result['offer_emi_range_text']} mahina" if hi else
                      f"{result['offer_amount_text']} over {result['tenure_months']} months: EMI about "
                      f"{result['offer_emi_range_text']} a month"))
    docs = result.get("documents_text") or ""
    if result.get("decision") in OK_DECISIONS:
        lines.append((f"Aage: yeh taiyaar rakhiye: {docs}. " if docs else "Aage: ") +
                     "Lender documents ki jaanch ke baad hi faisla karega." if hi else
                     (f"Next: keep these ready: {docs}. " if docs else "Next: ") +
                     "A lender decides only after checking your documents.")
    else:
        tips = result.get("tips_hi" if hi else "tips") or result.get("tips") or ""
        lines.append(((f"Isme madad karega: {tips}. " if tips else "") +
                      "3 se 6 mahine baad dobara check kijiye.") if hi else
                     ((f"What would help: {tips}. " if tips else "") + "Check again in 3 to 6 months."))
    lines.append((f"Aapka result aur what-if ({days} din tak): {url}" if hi
                  else f"Your result and what-if simulator (valid {days} days): {url}"))
    text = "\n".join(lines)
    if BANNED.search(text):
        raise ValueError("the result message would claim an approval")
    return text


PUBLIC_KEYS = ("decision", "risk_band", "offer_amount", "offer_amount_text", "offer_emi_range_text", "tenure_months",
               "documents", "documents_note", "assessment")


def public_result(result):
    """What a result link shows: the borrower-facing parts of the decision, nothing internal."""
    return {k: result.get(k) for k in PUBLIC_KEYS}
