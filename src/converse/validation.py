"""Checking values, formatting them, and choosing the next question (short call included)."""

import json
import re

import normalize as norm
from scoring import inr

from .settings import ASK_HISTORY, ASK_LOAN_PURPOSE, PARENT, PROBES, PURPOSE_FIRST, RULE_FIELDS, SHORT_CALL
from .fields import (AGE_RANGE, AMOUNT_SPAN, CLAUSES, DONT_KNOW, FILLER, FIRST_TIME, COUNT_READ_BACK, FREE_TEXT, HISTORY,
    READ_BACK_BELOW, SCALED_THEN_BARE, SOUNDALIKE, SPLIT_FIGURE, HISTORY_FLAGS, HOUSING_WORDS, KEYS, LIMITS,
    MENTIONS, MONEY, NUMERIC, TENURE_PHRASE, TENURE_RANGE)


def _plain(text):
    """Lowercase, punctuation-free, single-spaced, for comparing a quote with what was said."""
    return " ".join(re.sub(r"[^\wऀ-ॿ₹]+", " ", str(text).lower()).split())


def quoted(quote, said):
    """True if Gemini's quote really is in the caller's words (guards against invented answers)."""
    q = _plain(quote)
    return bool(q) and q in _plain(said)


# ---------- validation ----------

def _none_said(v):
    """'never taken one', 'koi nahi, ek bhi nahi': a negation with no digits means zero, not 'one'."""
    return bool(FIRST_TIME.search(str(v))) and not re.search(r"\d", str(v))


def valid(key, value):
    """The normalised value if our parser understands it and it is in range, else None."""
    if value in (None, ""):
        return None
    v = str(value)
    if key in MONEY and norm.negative(v):
        return None
    if key in ("loan_amount", "monthly_income"):
        n = norm.number(v)
        return n if n and n > 0 else None
    if key in ("other_loans_emi", "other_loans_outstanding"):
        n = norm.number(v)
        if n is None and norm.boolean(v) is False:
            n = 0
        return n if n is not None and n >= 0 else None
    if key == "other_loans_count":
        n = norm.number(v)
        if (n is None and norm.boolean(v) is False) or _none_said(v):
            n = 0
        return int(n) if n is not None and 0 <= n < 50 else None
    if key == "years_in_work":
        n = norm.years(v)
        return n if n is not None and 0 <= n < 70 else None
    if key == "age":
        n = norm.number(v)
        return int(n) if n and AGE_RANGE[0] <= n <= AGE_RANGE[1] else None
    if key == "work":
        # Free text, so almost anything is a description; never "hmm", "pata nahi" or a bare yes/no.
        words = re.sub(r"[^\w\s]", " ", str(v).lower()).split()
        if not norm.work_known(v) and (not words or DONT_KNOW.search(str(v)) or all(w in FILLER for w in words)
                                       or (len(words) <= 2 and norm.boolean(v) is not None)):
            return None
        income_type, _ = norm.work(v)
        return v if income_type else None
    if key == "housing":
        return v if HOUSING_WORDS.search(v) else None  # norm.housing() defaults on any input
    if key == "loan_purpose":
        # Any description is an answer ("other"), but not filler, "pata nahi" or a bare yes/no.
        words = re.sub(r"[^\w\s]", " ", str(v).lower()).split()
        if not norm.loan_purpose_known(v) and (not words or DONT_KNOW.search(str(v))
                                                or all(w in FILLER for w in words)
                                                or (len(words) <= 2 and norm.boolean(v) is not None)):
            return None
        return v
    if key == "tenure_months":
        n = norm.months(v)
        return n if n and TENURE_RANGE[0] <= n <= TENURE_RANGE[1] else None
    if key == "past_loans":
        n = norm.number(v)
        if (n is None and (FIRST_TIME.search(v) or norm.boolean(v) is False)) or _none_said(v):
            n = 0
        return int(n) if n is not None and 0 <= n <= 50 else None
    if key in HISTORY_FLAGS:
        b = norm.boolean(v)
        return None if b is None else int(b)
    return None


_OTHER_FIELD = ("monthly_income", "other_loans_emi", "other_loans_outstanding", "other_loans_count",
                "years_in_work", "tenure_months", "age", "housing")
_NOT_A_PURPOSE = re.compile(r"\b(mujhe|mujhko|hamein|humein|main|mai|mera|meri|ek|loan|chahiye|chaahiye|lena|leni|"
                            r"hai|hain|tha|i|we|a|an|the|want|need|would|like|to|take|get|please|of|ka|ki|ke|ko)\b|"
                            r"मुझे|लोन|चाहिए|एक|है", re.I)


_HINDI_FILLER = re.compile(r"[\s।.!?,]*(?:(?:हम्म+|हम्|हूँ|हाँ|हां|जी|अच्छा|ठीक है|ठीक|नहीं|क्या|हेलो|हैलो)[\s।.!?,]*)+")


def purpose_phrase(text, plain_ok=False):
    """The words in `text` that say what the loan is for, or None when it doesn't say.

    A phrase that names a purpose we know ("bike ke liye", "beti ki padhai") is kept without the amounts and
    repayment period said around it. Any other description counts only as a plain answer to "what is the loan
    for?" (`plain_ok`), and never when the message is really about other fields (an amount, a period, income):
    "mujhe dedh lakh chahiye 2 saal ke liye, meri salary 35 hazaar hai" is not a purpose. The parser and an
    LLM's quote go through this same check."""
    said = " ".join(str(text or "").split())
    if not said:
        return None
    rest = AMOUNT_SPAN.sub(" ", TENURE_PHRASE.sub(" ", said))
    money = [a for a in norm.amounts(TENURE_PHRASE.sub(" ", said)) if a["scaled"] or a["value"] >= 1000]
    period = any(norm.number(m.group(1)) is not None for m in TENURE_PHRASE.finditer(said))
    about_other = bool(money or period or mentioned_field(said) in _OTHER_FIELD)
    if not about_other and norm.loan_purpose_known(said):
        return said  # the whole message is the purpose ("to buy stock for my shop")
    for piece in CLAUSES.split(rest):
        piece = " ".join((piece or "").split())
        if piece and norm.loan_purpose_known(piece):
            return re.sub(r"\b(ke liye)(?:\s+ke liye)+", r"\1", piece, flags=re.I)
    if not plain_ok or valid("loan_purpose", said) is None:
        return None
    if about_other or _HINDI_FILLER.fullmatch(said):
        return None
    if not re.sub(r"[^\wऀ-ॿ]", " ", _NOT_A_PURPOSE.sub(" ", rest)).strip():
        return None  # "mujhe loan chahiye": wants a loan, but doesn't say what for
    return said


def check(s, key, raw, words):
    """Our verdict on one heard value: ("ok", v), ("confirm", v, how), ("choose", [a, b]) or
    ("invalid", code, v). `raw` is the value (Gemini's or the caller's text); `words` is what the
    caller actually said for it."""
    words = words or str(raw)
    if key in NUMERIC and (norm.negative(words) or norm.negative(raw)):
        return ("invalid", "negative", None)
    if key in MONEY:
        # "6 lakh for 2 years": the tenure's number is not a second amount.
        heard = norm.amounts(TENURE_PHRASE.sub(" ", str(words)))
        if any(a["value"] >= 1000 for a in heard):
            heard = [a for a in heard if a["value"] >= 100 or a["scaled"]]
        strong = [a for a in heard if a["digits"] or a["scaled"]] or heard
        # An over-wide quote ("3 lakh chahiye, 40,000 kamata hoon" for the loan) is not ambiguous when
        # the other amount belongs to another field the caller stated in the same breath.
        others = [v for f, v in (s.get("claims") or {}).items() if f != key and v]
        strong = [a for a in strong if not any(abs(a["value"] - o) <= 0.5 for o in others)] or strong
        distinct = []
        for a in strong:
            if all(abs(a["value"] - d) > 0.5 for d in distinct):
                distinct.append(a["value"])
        # One figure heard in pieces ("2 50 000", "4 500"): offer it put back together, rather than asking
        # "2 or 50?".
        pieces = SPLIT_FIGURE.search(TENURE_PHRASE.sub(" ", str(words)))
        if pieces:
            joined = float(re.sub(r"\D", "", pieces.group(1) + pieces.group(2)))
            if LIMITS[key][0] <= joined <= LIMITS[key][2]:
                return ("confirm", joined, "number")
        if len(distinct) > 1:
            return ("choose", distinct[:2])
        n = valid(key, raw)
        if str(raw) == str(words) and len(distinct) == 1 and n is not None:
            n = distinct[0]  # the caller's own words: use the amount we picked out, not just the first number
        if n is None:
            if norm.number(raw) == 0 and key in ("loan_amount", "monthly_income"):
                return ("invalid", "too_small", 0)
            return ("invalid", "unclear", None)
        lo, soft, hard = LIMITS[key]
        own = strong[0] if strong else None
        if own and abs(own["value"] - n) > 0.5:
            return ("confirm", n, "number")  # Gemini's figure isn't what the caller's words say
        small = 1000 if key in ("loan_amount", "monthly_income") else 100
        if own and not own["scaled"] and 0 < n < small and key not in s["literal_ok"]:
            return ("confirm", n * 1000, "scale")  # "40" for an income almost always means 40 hazaar
        if n < lo:
            return ("invalid", "too_small", n)
        if n > hard:
            return ("invalid", "too_large", n)
        if norm.TEEN_TY.search(words) or (soft and n > soft):
            return ("confirm", n, "number")
        # Speech-to-text slips that give a valid but wrong number (tests/seeded_errors.json): sound-alike Hindi
        # words, a figure heard in pieces, an amount too small to be likely, a debt smaller than one EMI.
        if SOUNDALIKE.search(words) or SCALED_THEN_BARE.search(str(words)):
            return ("confirm", n, "number")
        low = READ_BACK_BELOW.get(key)
        if low and n < low and key not in s["literal_ok"]:
            return ("confirm", n, "number")
        emi = (s.get("answers") or {}).get("other_loans_emi")
        if key == "other_loans_outstanding" and emi and 0 < n < emi:
            return ("confirm", n, "number")
        return ("ok", n)
    if key == "tenure_months":
        n = norm.months(raw)
        own = norm.months(words)
        # The caller's own words win when they name the unit ("six months" is 6 even if Gemini sent "6").
        if own is not None and re.search(r"month|mahin|महीन|saal|sal\b|year|varsh|baras|साल", str(words), re.I):
            n = own
        if n is None:
            return ("invalid", "unclear", None)
        if not TENURE_RANGE[0] <= n <= TENURE_RANGE[1]:
            return ("invalid", "tenure_range", n)
        if own is not None and own != n:
            return ("confirm", n, "number")
        if norm.TEEN_TY.search(str(words)) or SOUNDALIKE.search(str(words)):
            return ("confirm", n, "number")  # "thirteen months" or thirty? "pandrah mahine" or pachaas?
        return ("ok", n)
    if key == "age":
        n = norm.number(raw)
        if n is not None and not AGE_RANGE[0] <= n <= AGE_RANGE[1]:
            return ("invalid", "age_range", n)
        if n is not None and (norm.TEEN_TY.search(str(words)) or SOUNDALIKE.search(str(words))):
            return ("confirm", int(n), "number")  # "nineteen" or ninety? "pachees" or pachaas?
    if key == "loan_purpose":
        # Only words that name or describe a purpose are stored, whoever read them (our parser or an LLM).
        plain = s.get("asking") == "loan_purpose"
        said = purpose_phrase(words, plain)
        if said is None:
            return ("invalid", "unclear", None)
        return ("ok", purpose_phrase(raw, plain) or said)
    n = valid(key, raw)
    if n is None:
        return ("invalid", "unclear", None)
    if key in ("other_loans_count", "past_loans") and n > COUNT_READ_BACK:
        return ("confirm", n, "number")  # "27 loans": far likelier a mis-heard number, so it is read back
    return ("ok", raw if key in FREE_TEXT else n)


def _same(key, a, b):
    if key in FREE_TEXT:
        return True  # free text: the latest description wins
    return abs(float(a) - float(b)) <= max(0.5, 0.01 * abs(float(a)))


def fmt(key, v, lang="en"):
    if key in MONEY:
        return inr(v)
    if key == "tenure_months":
        n = int(v)
        return f"{n} mahine" if lang == "hi" else f"{n} months"
    if key in ("age", "years_in_work"):
        n = round(float(v), 1)
        n = int(n) if n == int(n) else n
        return f"{n} saal" if lang == "hi" else f"{n} years"
    if key in ("other_loans_count", "past_loans"):
        return str(int(v))
    if key in HISTORY_FLAGS:
        return ("Haan" if v else "Nahi") if lang == "hi" else ("Yes" if v else "No")
    if key == "work":
        return norm.work_label(v, lang)  # the category, read back; the caller's own words stay in s["said"]
    if key == "loan_purpose":
        return norm.loan_purpose_label(v, lang)
    return str(v)


def mentioned_field(text):
    for key, pat in MENTIONS:
        if pat.search(text or ""):
            return key
    return None


def _skip(key, answers):
    """Fields that don't apply given earlier answers."""
    if key == "years_in_work" and answers.get("work"):
        income_type, _ = norm.work(answers["work"])
        return income_type in ("Pensioner", "Unemployed", "Student")
    if key in ("other_loans_emi", "other_loans_outstanding"):
        return valid("other_loans_count", answers.get("other_loans_count")) == 0
    # The history funnel: no loans ever -> no lateness questions; "never late" -> no follow-ups;
    # nothing running now -> nothing can be overdue.
    never_borrowed = answers.get("past_loans") == 0 and answers.get("other_loans_count") in (0, None)
    if key == "ever_late":
        return never_borrowed
    if key in ("late_last_year", "late_over_month"):
        return never_borrowed or answers.get("ever_late") == 0
    if key == "overdue_now":
        return answers.get("other_loans_count") == 0 or never_borrowed
    return False


def _open(s, k):
    return not ((not ASK_HISTORY and k in HISTORY) or (not ASK_LOAN_PURPOSE and k == "loan_purpose")
                or k in s["answers"] or k in s["skipped"] or _skip(k, s["answers"]))


def is_last_question(s, k):
    """True when nothing can be asked after field k: no other field is open, and no answer to k could open one
    (a rule answer can bring skipped questions back; work, loan counts and "ever late?" have follow-ups)."""
    if k in RULE_FIELDS or k in PARENT.values():
        return False
    return not any(_open(s, x) for x in KEYS if x != k)


def progress(s):
    """{"number": N, "total": M} for "Question N of M" while collecting, else None. M is what the state machine
    still expects for this caller: the questions answered plus every one still open. It shrinks as answers make
    questions unnecessary (no loans -> no EMI question; the short call drops what can't move the band)."""
    k = s.get("asking")
    if s.get("state") != "COLLECTING_PROFILE" or k not in KEYS:
        return None
    remaining = [x for x in KEYS if _open(s, x)]
    if k not in remaining:
        remaining.append(k)
    # Dealt with: answered, or skipped by the caller ("you decide", "don't know"). Not the ones dropped as not
    # needed, which were never asked.
    dropped = set(s.get("not_needed") or [])
    answered = len([x for x in KEYS if x != k and (x in s["answers"] or (x in s["skipped"] and x not in dropped))])
    return {"number": answered + 1, "total": answered + len(remaining), "remaining": len(remaining)}


def question_order():
    """The fields in the order they are asked: the purpose first, or second (after the amount) when
    PURPOSE_FIRST is off."""
    if PURPOSE_FIRST:
        return list(KEYS)
    rest = [k for k in KEYS if k not in ("loan_amount", "loan_purpose")]
    return ["loan_amount", "loan_purpose"] + rest


def next_field(s):
    order = question_order()
    if not SHORT_CALL:
        return next((k for k in order if _open(s, k)), "done")
    rule = [k for k in order if (k in RULE_FIELDS or k == "loan_purpose") and _open(s, k)]  # purpose: asked early
    if rule:
        return rule[0]
    return _model_question(s)


def _band_probe(s, remaining):
    """For each remaining model-only field: the risk band with each possible answer (others unanswered), and
    the band with every field at its riskiest and at its safest answer together. None if we can't score."""
    build = s.get("_build_applicant")
    if build is None:
        return None
    import scoring
    base = {k: str(v) for k, v in s["answers"].items()}
    tries = [(k, v) for k in remaining for v in PROBES.get(k, [])]
    # Two model calls in all: every single answer (and none) in one batch, then all-riskiest / all-safest.
    ps = scoring.risk_probabilities([build(base)] + [build({**base, k: v}) for k, v in tries])
    p_now, by_field = ps[0], {}
    for (k, v), pk in zip(tries, ps[1:]):
        by_field.setdefault(k, []).append((pk, v))
    worst = {k: max(t)[1] for k, t in by_field.items()}
    best = {k: min(t)[1] for k, t in by_field.items()}
    swing = {k: {scoring.band_of(x) for x, _ in t} | {scoring.band_of(p_now)} for k, t in by_field.items()}
    p_worst, p_best = scoring.risk_probabilities([build({**base, **worst}), build({**base, **best})])
    bands = {scoring.band_of(p_now), scoring.band_of(p_worst), scoring.band_of(p_best)}.union(*swing.values())
    return {"bands": bands, "swing": swing}


def _model_question(s):
    """The next model-only question, or "done" once no answer to any of them could move the risk band. Those
    are then recorded as not needed (skipped, so the model reads them as not answered)."""
    remaining = [k for k in KEYS if k not in RULE_FIELDS and _open(s, k)]
    if not remaining:
        return "done"
    key = json.dumps([sorted((k, str(v)) for k, v in s["answers"].items()), remaining])
    cached = s.get("_probe_cache")
    if cached and cached[0] == key:
        probe = cached[1]
    else:
        try:
            probe = _band_probe(s, remaining)
        except Exception as e:  # noqa: BLE001  (never lose a call over the shortcut: ask everything)
            print(f"[converse {s['id']}] band probe failed, asking every question: {type(e).__name__}: {e}",
                  flush=True)
            probe = None
        s["_probe_cache"] = (key, probe)
    if probe is None:
        return remaining[0]
    if len(probe["bands"]) == 1:
        s.setdefault("not_needed", [])
        for k in remaining:
            s["skipped"].add(k)
            if k not in s["not_needed"]:
                s["not_needed"].append(k)
        return "done"
    # The first remaining question (in the usual order) whose answer alone can move the band; if none can
    # alone but together they could, the first one left. A follow-up never comes before its question.
    k = next((k for k in remaining if len(probe["swing"].get(k, ())) > 1), remaining[0])
    while PARENT.get(k) in remaining:
        k = PARENT[k]
    return k
