# Design decisions

Why Loan-Saathi is built the way it is. Each entry gives the context, what was decided, what was turned down,
and where the decision is enforced, so a later change can check it is not undoing one by accident. Modelling
decisions marked **(model)** are also in CLAUDE.md ("don't undo without discussing").

Figures quoted here come from scripts in the repository; the source is named each time.

---

## Who decides

### 1. The language model never decides anything
**Context.** An LLM is good at reading messy Hinglish and bad at being consistent. In early live tests Gemini
invented ages and housing the caller never mentioned.
**Decision.** The LLM only *reads* (extracts candidate answers) and *phrases* (words a reply). The question
order, every validation, the risk score, the affordability rule and the decision are deterministic code:
`server.decide()` is the model plus fixed rules.
**Turned down.** Letting the LLM run the dialogue ("agentic" flow): untestable, and a wrong turn could
change a lending outcome.
**Enforced.** The state machine in `src/converse/states.py` (`TRANSITIONS`; `transition()` raises on anything else);
`test_safety.py` ("LLM can't decide"); the LLM's result reply is dropped if it contains an amount that is
not in the decision (`_amounts_ok`).

### 2. Every extracted value quotes the caller
**Decision.** An LLM answer is kept only with an exact quote of the caller's words (`converse.quoted`);
otherwise it is dropped and logged. The quote is stored as evidence beside the value (`s["said"]`).
**Why.** It turns "the model thinks you said" into "you said", and stops invented values.
**Enforced.** `quoted()` in `_extract`; `tests/test_pii.py` also checks a quote containing a masked span is
never stored.

### 3. Nothing is assessed before the caller confirms the read-back
**Decision.** Values stay "validated" until the caller says yes to "Here's what I understood"; only then are
they "confirmed". `require_confirmed()` guards the assessment; risky values (bare numbers, ranges, -ty
words, large amounts) are read back before they are even stored.
**Enforced.** `test_confirmation.py`, `test_states.py` (forcing the state to CONFIRMED still raises).

### 4. No approval claims
**Decision.** Wording says "eligible for further review" / "pre-screening, not a final approval", never
"approved". Decision codes (`pre_approved` ...) stay unchanged for Agent Builder, but applicant-facing text
never uses them. People are referred to a "loan advisor", never an "officer".
**Enforced.** `test_safety.py` wording scan.

## The model (see CLAUDE.md for detail)

### 5. No gender or marital status (model)
`CODE_GENDER` and `NAME_FAMILY_STATUS` are excluded from both models, for fairness; Saathi never asks.

### 6. No loan term or raw annuity in the voice model (model)
Credit ÷ annuity mostly encodes the rate the lender priced in (its own risk view); a voice agent can't know
it.

### 7. Monotone in burden and debt (model)
Risk can only rise with EMI-to-income and debt-to-income. The earlier model scored huge debts as *safer*
(a confounding artefact); since retraining, 0 of 1,680 synthetic checks fail (`models/validation_report.json`).

### 8. Explanations are what-if effects, and only some are spoken (model)
Each reason is "swap in a typical value and re-predict", not SHAP (its signs misled on constrained
features). Only factors in `scoring.SPOKEN` are said; loan size and income level are confounded and stay on
the dashboard. **Age is never spoken as a reason.**

### 9. Loan amounts come from a rule, not the model (model)
The offer is the largest loan that keeps all EMIs within 50% of income (FOIR). A hard rule on top: owing
more than 24 months of income on other loans means "not right now", whatever the model says.

## Rules and configuration

### 10. The lending rules live in one file
**Context.** The FOIR limit, comfort level, debt limit, assumed interest, accepted ranges and amount limits
were constants in four modules, two of them duplicated.
**Decision.** `config/policy.yaml`, loaded and checked by `src/policy.py` at start-up; a missing or
out-of-range value stops the server with a message naming the key. Modules keep their constant names, read
from the policy.
**Not moved.** The risk-band thresholds (<5% low, <12% medium): they are chosen at training time and stored
with the model (`models/voice_model_meta.json`), so they always match the model in use.
**Enforced.** `tests/test_policy.py` (every module reads the same values; a stricter FOIR or debt limit in the
file changes the decision; a bad file stops start-up).

## The conversation

### 11. Language models in order, then our own parser
**Decision.** Groq first, then Gemini, then the deterministic Hindi/English parser, under one 3-second
deadline per use, one retry on invalid JSON, a response cache, and at most one LLM call per turn
(`src/llm/`, `converse._llm`). The provider is recorded for every turn (`llm_trail`).
**Why.** The parser alone scores 64/64 on the dev set and 50/54 on the held-out set, so the call never
depends on an LLM being up. A hung provider now costs a turn 3.0 s instead of 8.0 s
(`reports/stall_benchmark.json`). Groq's free tier allows 8,000 tokens a minute per model, a few extraction
turns, so two Groq models are configured (`GROQ_MODEL`), each with its own limit.
**Measured.** Caller stops → first audio of the reply: median 2.96 s with Groq vs 3.09 s with Gemini
(`reports/latency_benchmark.json`, scripted 13-turn call on one machine).

### 12. Personal identifiers never reach an LLM
**Decision.** `src/pii.py` masks phone, Aadhaar, PAN, IFSC, account and card numbers, email, date of birth,
a PIN code and a name the caller gives, in `converse._llm` (every provider) and once at the start of
extraction (so our parser never reads a phone number as an amount, and stored quotes carry no
identifiers). Amounts, counts and years pass unchanged.
**Turned down.** Masking only in the LLM request: the parser and the stored evidence would still see the
numbers.
**Enforced.** `tests/test_pii.py`.

### 13. One message can answer several questions
"kirana dukaan 6 saal se, ek bike loan hai 3000 EMI" fills work, years, loan count and EMI, whatever was
asked; Saathi never asks again for something just said. A side mention never *replaces* a free-text answer
already given (a housing answer "sarkari quarter" once overwrote the work; corrections go through the
correction flow). **Enforced.** `tests/test_multifield.py`.

### 14. A short call, with the same decisions
**Decision.** The questions the rules read come first (loan, tenure, income, other loans). A question only
the risk model reads (work, years, history, housing, age) is asked only while some answer to it could still
move the risk band: every possible answer to the remaining questions is scored in one batch (~0.1 s), plus
all-riskiest and all-safest together. Skipped questions are listed as `not_needed`; changing a rule answer
brings them back; a follow-up never comes before its question; if scoring fails, everything is asked.
**Measured.** `src/bench_call_length.py`: mean caller turns to the result 14.43 → 13.04 on 200 seeded random
applicants (13.17 → 11.83 on the 12 study personas; both include the loan-purpose question), with the same decision, band and offer for all 215
applicants (`reports/call_length.json`).
**Trade-off.** The explanation can differ (an unasked question can't appear as a reason), and the risk
percentage can move within the band. The decision does not.

### 15. Recovery: spell out the options, then offer a way out
One failed answer: the question again with its options or examples, plus buttons on the web call (buttons send
ordinary words, so the same parser, quote and read-back apply). Two: an optional question is offered a skip
or the advisor; a required one goes to error recovery. A precise refusal ("18 to 100") gets one more go.
**Enforced.** `tests/test_recovery_loop.py`.

### 16. Work is read back as a category
Free-text work maps to a category the caller hears back (shop owner / self-employed, salaried, driver,
farmer, daily-wage worker, ...), with their own words kept beside it. The model still gets its own
categories, unchanged for every keyword it knew. **Enforced.** `tests/test_work_category.py`.

### 17. The call has no dead end
After the result Saathi offers a what-if, the advisor, or a new check. A finished call can reopen only into
the what-if simulator (`COMPLETED -> WHAT_IF`); nothing is collected or assessed again in an ended call.
**Enforced.** `tests/test_after_call.py`, `test_states.py`.

### 18. "Don't know" stays unknown
History questions answered "pata nahi" are skipped and stay None; training blanked 10% of answers so the
model has a learned "not answered" branch. Never turn an unknown into a "no". (Short-call skips use the same
branch.)

### 22. What the loan is for shapes guidance, never the decision
Saathi asks first what the loan is for, as a lender would, and uses it only for a tenure hint and the document
checklist (`src/documents.py`). It is stored as `loan_purpose`, never `loan_type`: that name is the model's own
Home Credit contract-type input, and a caller's answer must not reach the model. Decisions, bands and offers are
identical with or without it (`tests/test_loan_purpose.py`, 80 random applicants x 5 purposes). The checklist
names documents; Saathi never asks for them, their numbers, or copies, and identifiers said aloud are masked.
**Callers often open with the amount instead.** A message that fills other fields ("dedh lakh chahiye 2 saal ke
liye, salary 35 hazaar") is acknowledged ("Theek hai, ₹1,50,000, 24 mahine, ₹35,000 kamaai.") and the purpose asked
again, never "I couldn't understand". Only words that name or describe a purpose are stored (`purpose_phrase`, the
same check for our parser and an LLM's quote), and a purpose named later replaces a stored value that names none.
Asking the amount first was measured (`PURPOSE_FIRST=0`, `src/bench_call_length.py`): 12.98 caller turns either
way on 215 applicants, for callers who answer what is asked and for callers who open with the amount, with every
decision, band and offer the same (`reports/call_length.json`, `question_order`). Neither is shorter, so the
purpose stays first. **Enforced.** `tests/test_first_answer.py`.

### 23. Questions are answered from fixed text, in the caller's language
A caller who asks "EMI kya hota hai?" or "Will my loan be approved?" gets an answer in the language they asked in,
then the call goes on from where it was. The answers are written and tested in `src/converse/faq.py` from the
policy's own numbers rather than generated by an LLM, so they can't promise an approval, name a lender or invent
a rate; a question without a fixed answer gets "a loan advisor can answer that". Questions never count as failed
answers, an advisor request or language switch always wins, a number makes it an answer ("EMI 3000 hai?"), and
after a result a question about their own numbers goes to the simulator. Hinglish and English only (Hindi in
Devanagari is read as Hindi); more languages would need checked translations of every line.

### 24. Fixed lines are spoken from clips; live speech is cached by hash
**Decision.** `scripts/pregenerate_audio.py` synthesises every fixed line once (`src/converse/fixed.py`: openings,
questions, re-asks, fixed sentences) and `/v1/tts/stream` plays a clip when the reply matches one exactly. Live
output is kept by a hash of the spoken text, language, voice, model, speed and rate (`src/tts_cache.py`): in memory
for every line, on disk only for lines without digits, since a line with a number is about one caller.
**Measured.** `reports/tts_cache_benchmark.json`, one run each of the scripted 13-turn call, parser only: reply to
first audio 769 ms -> 9 ms (median), caller stops to first audio 1,700 ms -> 956 ms (median), 1,944 ms -> 1,639 ms
(P90); 10 of 13 replies came from clips.
**Limits.** A reply phrased by an LLM rarely matches a fixed line, so with Groq or Gemini answering, mainly the
opening and the fixed sentences are helped; that case is not measured. The clips (about 40 MB a language, raw PCM)
are not in the repository or the Docker image, so a fresh deployment has only the run-time cache until the script
is run there. **Enforced.** `tests/test_tts_cache.py`.

## Evaluation

### 19. Dev and held-out extraction sets are reported apart
The 64 dev cases (`tests/extraction_cases.json`) are the ones the parser was fixed against, so 64/64 there
says little. 54 held-out cases (`tests/extraction_heldout.json`) were written and committed (0cbb4d8) after
the parser was frozen and before any run, and are never used to tune it: first run 51/54, and 50/54 since the sound-alike read-back (decision 25) made one more case a read-back
(`reports/extraction_benchmark_heldout.json`). Fixing a held-out miss makes it a dev case; a fresh held-out
set is then needed.

### 20. Benchmarks and tests never call an LLM by accident
Tests and the parser benchmark set `GROQ_DISABLED=1` (an empty key can't do it on Windows, where "" unsets
the variable for child processes and the key in `.env` returned). Live-LLM runs are opt-in
(`LIVE_LLM_TESTS=1`, `bench_latency.py`).

### 25. Seeded speech-to-text errors: caught, or stored silently?
**Context.** A speech service can return a valid but wrong number ("forty" for "fourteen", "hazaar" for "lakh", a
missing zero). The extraction benchmark can't see that: the parser reads the wrong words correctly.
**Decision.** `tests/seeded_errors.json` holds 50 hand-written mistakes of five kinds and 30 clean controls, half
dev and half held-out; `src/bench_seeded_errors.py` types what was "heard" into the real conversation code and
counts whether the wrong value was read back, refused, read correctly anyway, or stored without a question. The
checks were tuned on the dev half only: a read-back for sound-alike Hindi numbers, for -teen/-ty words in periods
and ages, for a figure heard in pieces, for amounts below `amounts.*.read_back_below` in `config/policy.yaml`, and
for a debt smaller than one EMI.
**Measured.** `reports/seeded_errors.json`: before the checks 9/25 on dev and 9/25 on held-out; after, 23/25 on dev
and 21/25 on held-out. Clean answers questioned: 2/15 on dev, 1/15 on held-out (1/15 and 0/15 before).
**Trade-off.** Every extra read-back costs a caller one "haan". The mistakes still stored silently are ones no
single answer reveals ("15,000" for "1,50,000"); the final "here's what I understood" card is the last line of
defence for those. The cases are not recordings, so this says which mistakes are caught, not how often they
happen. **Enforced.** `tests/test_seeded_errors.py`.

## Deployment

### 21. Free hosting, honest limits
The API runs on a free Render web service (Docker); Hugging Face Docker Spaces turned out to need a paid
plan. A free service sleeps after 15 idle minutes, so the dashboard is also a static site on Render's CDN
(`loan-saathi-web`), which loads at once and pings `/health` on load to wake the API. `/dashboard/` on the API
still works. See `deploy/DEPLOY.md`.

### 26. A call has a spend budget, and a call we fail is not counted
**Decision.** Each web call may make `CALL_BUDGET` (default 60) speech-to-text, text-to-speech and language-model
calls (`src/budget.py`); a normal call needs about 13 of each. At the cap Saathi ends the call politely and offers
a loan advisor: nothing is assessed and no advisor is called for the caller. The call leaves through error
recovery, because no state may jump from collecting answers straight to completed. `GET /v1/budget` (staff only)
shows today's calls to each provider; it is an in-memory tally that restarts with the server, not a billing
record. A clip played from the audio cache spends nothing.
**A failed call is given back.** When a public call fails because of a speech provider (a 502 from Gnani) or our
own server (an exception in a turn), it is removed once from that network's daily limit
(`PUBLIC_CALLS_PER_IP_DAY`) and the caller is told. A language model failing is not a failed call: the parser
answers. The caller's address is held in memory only for this and is never stored with the call.
**Enforced.** `tests/test_budget.py`.

### 27. The result on WhatsApp: a summary and a link, for callers who chose to save
**Decision.** After a result, a caller who agreed to save their answers can have it sent to their WhatsApp
(`POST /v1/result/whatsapp`, `src/result_share.py`): the status, the EMI they can afford, next steps, and a link
that opens the saved result and its what-if simulator (`GET /v1/shared/{token}`). The link's token is its only key,
is stored only as a hash, and stops working when the saved call is purged (the existing retention period). The
message is built from the decision already made and is refused if it would contain approval wording.
**The phone number is not kept.** It is used once to send; only a salted hash is stored, to limit one number to
three results a day. It is not in the call, the database or the logs.
**Limits.** WhatsApp delivers a plain message only to a number that messaged the business in the last 24 hours;
sending to anyone else needs a message template approved by Meta, which this project does not have. When WhatsApp
is not set up, or does not accept the message, the caller is told nothing was sent and gets the link on screen.
Sending to a real phone has not been tested: the tests use a fake WhatsApp. **Enforced.** `tests/test_result_share.py`.

## Open questions
- Devanagari number words for years and hundreds ("पंद्रह साल से", "बारह सौ") are not parsed (held-out misses).
- No figures from real first-time borrowers yet: every measurement above is scripted or synthetic.
- The per-network public call limit (20 a day) is low for a demo room; raising it is a product call.
