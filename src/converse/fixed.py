"""Every fixed line Saathi can say, as the exact reply text: openings, questions (plain, with "just two more",
with "last question", after "okay"), re-asks with their examples, and the fixed sentences in SAY.

scripts/pregenerate_audio.py turns each one into a clip once; at run time a reply is played from a clip only when
its text matches one of these exactly. Lines with a caller's values in them (amounts, read-backs, results) are
not here: they are synthesised live.
"""
from .dialogue import LAST_LEAD, TENURE_HINT, TWO_MORE
from .fields import BY_KEY, FIELDS
from .settings import PARENT, RULE_FIELDS
from .texts import GREETING, HELP, PRIVACY, SAY

# Said by the call screen while the server works on a slow turn (dashboard/src/components/CallScreen.jsx FILLER).
FILLERS = {"hi": "Achha, ek second.", "en": "Okay, one moment."}


def _after_lead(q):
    return q[:1].lower() + q[1:] if not q[:2].isupper() else q


def fixed_lines(lang):
    """Sorted exact reply texts for one language ("hi" = Hinglish, "en")."""
    lines = {FILLERS[lang]}
    for consent in (True, False):  # the opening: greeting + privacy line + the first question (either order)
        for first in ("loan_purpose", "loan_amount"):
            lines.add(GREETING[lang] + PRIVACY[lang][consent] + BY_KEY[first][lang])
    for f in FIELDS:
        k, q = f["key"], f[lang]
        lines.add(q)
        lines.add(TWO_MORE[lang] + q)
        lines.add(SAY["noted"][lang] + q)
        if k not in RULE_FIELDS and k not in PARENT.values():
            lines.add(LAST_LEAD[lang] + _after_lead(q))
        if k in HELP:
            brief = (f.get("brief") or {}).get(lang) or q
            lines.add(SAY["sorry"][lang] + brief + " " + HELP[k][lang])
            lines.add(SAY["retry_question"][lang] + brief + " " + HELP[k][lang])
    tenure = BY_KEY["tenure_months"][lang]
    for hint in TENURE_HINT.values():
        lines.add(tenure + hint[lang])
        lines.add(SAY["noted"][lang] + tenure + hint[lang])
    for said in SAY.values():  # whole fixed sentences (not fragments, and nothing with a value to fill in)
        text = said.get(lang) if isinstance(said, dict) else None
        if isinstance(text, str) and "{" not in text and len(text.strip()) >= 20 and text.strip()[-1] in ".?!":
            lines.add(text.strip())
    return sorted(lines)
