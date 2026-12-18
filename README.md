# Alcovia tool layer

FastAPI service exposing the eight assistant tools: `POST /tools/{name}`, `GET /tools`, `POST /reset`.

## Run

```
pip install -r requirements.txt
python -m uvicorn app.main:app --port 8000
```
Tests: `python -m pytest -q` (each test uses its own temp copy of the data). Run a **single worker**: the lock is in-process.

`data/` is the pristine dataset and is never written. Live state is copied to `state/` (gitignored), including `actions_log.jsonl`, `tasks.json` and `feedback.json`. `POST /reset` recopies `data/` and empties all three.

## How a request flows
1. `main.py`: body must be a JSON object with `caller_id`, `role`, `args`; the tool must exist.
2. One lock: one request at a time, so files cannot be corrupted.
3. `access.py`: load the data fresh, drop duplicate rows, read "now" from `meta.json`.
4. Authenticate: `caller_id` must exist in the table for the claimed role.
5. `schemas.py`: Pydantic rejects unknown, missing or mistyped args (these models also generate `GET /tools`).
6. Authorize: every tool goes through `student_for` / `session_for`, the only place permissions live.
7. `tools.py`: run the tool. Read tools return only what the caller may see; action tools validate everything, then write via `store.py` (atomic writes, rollback). `faq.py` does the FAQ ranking.

## What I found in the data
- Duplicate FAQs with conflicting policies: reschedule (F002: 24h/2 per month vs newer F017: 12h/3 per month) and refund (F003 vs newer F018). Newest wins, the old one is hidden.
- Internal-only FAQs (F020, F021): coaches only.
- `sessions.json`: S057 appears twice; some starts are UTC (`Z`); S006 says `scheduled` but is dated 15 Dec; S009 is cancelled in the future; internal notes hold private family details and a prompt-injection string (S010). Notes and `mentor_id` are never returned.
- Progress logs: dates mix `YYYY-MM-DD` and `DD/MM/YYYY` (read as day-first), and L010 has `st003`. Both are normalised.
- ST011's name is `" aarav khanna"` (cleaned for display; name search ignores case/spacing). ST015 has no roadmap. ST013 is paused.
- Student/parent/coach links are consistent in both directions; code still requires both sides to agree.

## Permission decisions
- Identity is checked against the table for the claimed role (teen id = student id). Wrong role, unknown id: `forbidden`.
- Teen: self. Parent: linked children. Coach: assigned students. This applies to every tool, including session ids (looked up, then checked via the session's student).
- Unknown student/session id: `not_found`; someone else's: `forbidden`.
- All three roles may use all eight tools within their scope. Teens and coaches may also reschedule; this is my assumption, since the brief only shows a parent.
- Missing `student_id` gives `needs_clarification` and lists only the caller's own students.

## Rules enforced
- "Now" is `meta.json` only. Upcoming = `scheduled` and starts after now; past = started at or before now (so S006 is past, not upcoming; cancelled sessions only show in the unfiltered list).
- Reschedule refused (`invalid_request`) if: not `scheduled`, already started, new time in the past or unchanged, <12h before the current start, inside 30 Dec–3 Jan (FAQ F016, checked in IST), more than 3 reschedules this month for that student (counted from the action log), or overlapping another scheduled session of the same student or mentor. Date-only or no-timezone input gives `needs_clarification`.
- Escalation: the coach is looked up from the student; the caller cannot pick one. Reason is a snake_case token (examples are in the schema, not a closed list).
- Mutations validate everything first, then write data and log together; if the log append fails the data file is restored.

## Assumptions and limits
- All responses are HTTP 200; success is `ok`. The log holds ids, not free text (text is in `tasks.json` / `feedback.json`).
- No duplicate suppression: the same feedback sent twice is stored twice.
- The monthly count only sees reschedules made through this service (the dataset has no history).
- Existing S068 (3 Jan) falls in the break; I left the data as is.
- FAQ search is keyword scoring, not semantic; no match returns an empty list.
- Single process only; no cross-process file lock.
