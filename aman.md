# Interview notes

## 30-second pitch
"I built an email assistant that triages Gmail, extracts tasks and meeting requests, checks
Google Calendar and drafts replies. The LLM only proposes. Code and a human decide what happens."

## Demo script (3 minutes)
1. Show the pending actions. Point out that nothing has been sent.
2. Code review email: the slot is busy, so there is no event, and the reply offers another time.
3. Attacker email: the recipient comes from the headers, not the model.
4. Edit a draft and approve it. Show the metrics, then run the tests.

## Likely questions
**How do you handle prompt injection?** It cannot be fully prevented by prompting. I wrap email as
escaped data and tell the model it is untrusted, but the real defence is structural: the model has
no tools that send, recipients come from headers, output must pass a schema, and a human approves.

**How do you avoid duplicates?** Gmail message id is the primary key, one action of each kind per
email is enforced by a unique constraint, approval is an atomic pending-to-executing update, and
calendar event ids are derived from the email id.

**Why not auto-retry sending?** A timeout does not tell me whether Gmail sent it. Reads and LLM
calls are retried; sends are marked failed for a human to check.

**Why no LangChain?** The flow is a fixed two-step chain, so plain Python is easier to test and debug.

**Is this function calling?** No. I use structured JSON output and my code calls the APIs. That
gives the model less power. Function calling would suit open-ended requests.

**Is it really autonomous?** Ingestion, triage and drafting are. Side effects need approval, on purpose.

**How do you evaluate it?** `evaluate.py` scores category and intent on labelled emails. Six
samples only shows the method; a real evaluation needs hundreds, including hard cases, with
precision and recall per class.

**How would you scale it?** Gmail push notifications (Pub/Sub) instead of polling, a job queue,
Postgres, per-user encrypted tokens and real authentication.

## Be honest about
- The offline mock is regex rules, not AI. Run with a Gemini key before showing it.
- Read `pipeline.py`, `llm.py` and `actions.py` until you can explain every line.
- Say that you built it with AI help if asked, and make one feature yourself (for example a
  "snooze" button or a priority filter) so you have something you designed.
