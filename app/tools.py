"""The eight tools. Each is `fn(ctx, args) -> data` and raises ToolError to refuse.

Order inside every tool: authorize -> validate -> check rules -> (mutations only) commit.
Nothing is written until every check has passed.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import faq, schemas as S
from .access import Caller, Dataset, session_for, student_for
from .errors import ToolError
from .store import Store
from .timeutil import IST, parse_date_arg, parse_log_date, parse_new_datetime, parse_stored_datetime

MIN_NOTICE = timedelta(hours=12)       # FAQ F017 (newest reschedule policy)
MAX_RESCHEDULES_PER_MONTH = 3          # FAQ F017
BREAK_START, BREAK_END = (12, 30), (1, 3)  # FAQ F016: no sessions 30 Dec - 3 Jan


@dataclass
class Ctx:
    ds: Dataset
    caller: Caller
    store: Store

    def log_entry(self, tool: str, args: dict, result: dict) -> dict:
        return {"timestamp": self.ds.now.isoformat(), "tool": tool, "caller_id": self.caller.id,
                "role": self.caller.role, "args": args, "result": result}


def _display_name(name: str) -> str:
    """' aarav khanna' -> 'Aarav Khanna'. Only fixes all-lowercase words, never 'D'Souza'."""
    return " ".join(w.capitalize() if w.islower() else w for w in name.split())


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def _next_id(rows: list, key: str, prefix: str) -> str:
    n = max([int(r[key].rsplit("-", 1)[1]) for r in rows], default=0) + 1
    return f"{prefix}-{n:04d}"


def _public_session(s: dict) -> dict:
    """Family-safe view: internal_note and mentor_id are never exposed."""
    return {"session_id": s["session_id"], "student_id": s["student_id"], "type": s["type"],
            "mentor_name": s["mentor_name"], "start": s["start"], "duration_min": s["duration_min"],
            "status": s["status"], "summary": s.get("summary_for_family") or None}


def list_students(ctx: Ctx, a: S.ListStudents) -> dict:
    wanted = _norm(a.name) if a.name else None
    out = []
    for sid in sorted(ctx.caller.student_ids):
        s = ctx.ds.students[sid]
        name = _display_name(" ".join(s["name"].split()))
        if wanted and wanted not in _norm(name):
            continue
        out.append({"student_id": sid, "name": name, "grade": s["grade"],
                    "coach_id": s["coach_id"], "status": s["status"]})
    return {"students": out}


def get_roadmap(ctx: Ctx, a: S.StudentOnly) -> dict:
    student_for(ctx.ds, ctx.caller, a.student_id)
    road = ctx.ds.roadmaps.get(a.student_id)
    if road is None:
        raise ToolError("not_found", f"No roadmap is on file for {a.student_id}.")
    return {"student_id": road["student_id"], "updated_at": road["updated_at"], "goals": road["goals"]}


def list_sessions(ctx: Ctx, a: S.ListSessions) -> dict:
    student_for(ctx.ds, ctx.caller, a.student_id)
    now, out = ctx.ds.now, []
    for s in ctx.ds.sessions:
        if s["student_id"] != a.student_id:
            continue
        start = parse_stored_datetime(s["start"])
        if a.status == "upcoming" and not (s["status"] == "scheduled" and start > now):
            continue
        if a.status == "past" and not start <= now:
            continue
        out.append((start, s["session_id"], _public_session(s)))
    out.sort(key=lambda t: t[:2])
    return {"sessions": [t[2] for t in out]}


def get_progress(ctx: Ctx, a: S.GetProgress) -> dict:
    student_for(ctx.ds, ctx.caller, a.student_id)
    lo = parse_date_arg(a.from_, "from") if a.from_ else None
    hi = parse_date_arg(a.to, "to") if a.to else None
    if lo and hi and lo > hi:
        raise ToolError("invalid_request", "'from' is later than 'to'.")
    rows = []
    for e in ctx.ds.progress:
        day = parse_log_date(e["date"])
        if e["student_id"].strip().upper() != a.student_id or day is None:
            continue
        if (lo and day < lo) or (hi and day > hi):
            continue
        rows.append((day, e["log_id"], {"log_id": e["log_id"], "student_id": a.student_id,
                                         "date": day.isoformat(), "text": e["text"]}))
    rows.sort(key=lambda t: t[:2])
    return {"entries": [r[2] for r in rows]}


def search_faqs(ctx: Ctx, a: S.SearchFaqs) -> dict:
    hits = faq.search(faq.current_faqs(ctx.ds.faqs, ctx.caller.role), a.query)
    return {"results": [{"faq_id": f["faq_id"], "question": f["question"], "answer": f["answer"],
                         "updated_at": f["updated_at"]} for f in hits]}


def _in_winter_break(moment: datetime) -> bool:
    md = (moment.astimezone(IST).month, moment.astimezone(IST).day)
    return md >= BREAK_START or md <= BREAK_END


def _overlaps(start: datetime, minutes: int, other: dict) -> bool:
    o_start = parse_stored_datetime(other["start"])
    return start < o_start + timedelta(minutes=other["duration_min"]) and o_start < start + timedelta(minutes=minutes)


def reschedule_session(ctx: Ctx, a: S.Reschedule) -> dict:
    ds, now = ctx.ds, ctx.ds.now
    session = session_for(ds, ctx.caller, a.session_id)
    old_start = parse_stored_datetime(session["start"])
    if session["status"] != "scheduled":
        raise ToolError("invalid_request", f"Session {a.session_id} is {session['status']}; only scheduled sessions can be moved.")
    if old_start <= now:
        raise ToolError("invalid_request", f"Session {a.session_id} has already started or passed and cannot be moved.")
    new_start = parse_new_datetime(a.new_datetime)
    if new_start <= now:
        raise ToolError("invalid_request", "new_datetime must be in the future.")
    if new_start == old_start:
        raise ToolError("invalid_request", "new_datetime is the same as the current start time.")
    if old_start - now < MIN_NOTICE:
        raise ToolError("invalid_request", "Sessions need at least 12 hours' notice to reschedule; this one starts too soon. Suggest the user contact the coach.")
    if _in_winter_break(new_start):
        raise ToolError("invalid_request", "There are no sessions from 30 December to 3 January. Ask for a different date.")
    month = (now.astimezone(IST).year, now.astimezone(IST).month)
    done = sum(1 for e in ctx.store.read_log()
               if e["tool"] == "reschedule_session" and e["result"]["student_id"] == session["student_id"]
               and (parse_stored_datetime(e["timestamp"]).astimezone(IST).year,
                    parse_stored_datetime(e["timestamp"]).astimezone(IST).month) == month)
    if done >= MAX_RESCHEDULES_PER_MONTH:
        raise ToolError("invalid_request", f"{session['student_id']} has already used {MAX_RESCHEDULES_PER_MONTH} reschedules this month.")
    for other in ds.sessions:
        if other["session_id"] == session["session_id"] or other["status"] != "scheduled":
            continue
        if (other["student_id"] == session["student_id"] or other["mentor_id"] == session["mentor_id"]) \
                and _overlaps(new_start, session["duration_min"], other):
            raise ToolError("invalid_request", "That time overlaps another scheduled session for the student or the mentor.")
    session["start"] = new_start.isoformat()
    result = {"session_id": session["session_id"], "student_id": session["student_id"],
              "old_start": old_start.isoformat(), "new_start": session["start"]}
    ctx.store.commit({"sessions.json": ds.sessions}, ctx.log_entry("reschedule_session", {"session_id": a.session_id, "new_datetime": a.new_datetime}, result))
    return {"session": _public_session(session)}


def escalate_to_coach(ctx: Ctx, a: S.Escalate) -> dict:
    student = student_for(ctx.ds, ctx.caller, a.student_id)
    coach = ctx.ds.coaches.get(student["coach_id"])
    if not coach or a.student_id not in coach["student_ids"]:
        raise ToolError("not_found", f"{a.student_id} has no assigned coach on record.")
    task = {"task_id": _next_id(ctx.ds.tasks, "task_id", "T"), "student_id": a.student_id,
            "coach_id": coach["coach_id"], "reason": a.reason}
    record = {**task, "summary": a.summary, "status": "open", "created_by": ctx.caller.id,
              "created_by_role": ctx.caller.role, "created_at": ctx.ds.now.isoformat()}
    ctx.store.commit({"tasks.json": ctx.ds.tasks + [record]},
                     ctx.log_entry("escalate_to_coach", {"student_id": a.student_id, "reason": a.reason}, task))
    return {"task": task}


def log_feedback(ctx: Ctx, a: S.LogFeedback) -> dict:
    student_for(ctx.ds, ctx.caller, a.student_id)
    fb = {"feedback_id": _next_id(ctx.ds.feedback, "feedback_id", "FB"), "student_id": a.student_id}
    record = {**fb, "text": a.text, "submitted_by": ctx.caller.id, "submitted_by_role": ctx.caller.role,
              "created_at": ctx.ds.now.isoformat()}
    ctx.store.commit({"feedback.json": ctx.ds.feedback + [record]},
                     ctx.log_entry("log_feedback", {"student_id": a.student_id}, fb))
    return {"feedback": fb}


# name -> (function, args model, description read by the model)
REGISTRY = {
    "list_students": (list_students, S.ListStudents,
        "List the students the current user can act for: a teen sees only themselves, a parent their linked children, a coach their assigned students. "
        "Call this first to find a student_id, especially for parents with several children. Optional 'name' filters by part of the name. "
        "Returns student_id, name, grade, coach_id, status. An empty list means no match; do not guess another student."),
    "get_roadmap": (get_roadmap, S.StudentOnly,
        "Get a student's roadmap: goals, each with milestones (status done / in_progress / not_started, due_date). Use for 'what is left on the roadmap' questions. "
        "Errors: forbidden = not your student; not_found = unknown student or no roadmap on file (say so, do not invent one)."),
    "list_sessions": (list_sessions, S.ListSessions,
        "List a student's mentor sessions sorted by start time, earliest first, each with session_id, mentor_name, start (ISO with offset), duration_min, status, summary. "
        "status='upcoming' returns scheduled sessions that start after now; 'past' returns sessions that have already started; omit for everything, including cancelled. "
        "Use this to find the session_id before reschedule_session. Internal mentor notes are never included."),
    "get_progress": (get_progress, S.GetProgress,
        "Get a student's dated progress log entries sorted by date, earliest first. Optional 'from' and 'to' (YYYY-MM-DD, both inclusive) limit the range. "
        "An empty list means nothing was logged in that range, not that nothing happened."),
    "search_faqs": (search_faqs, S.SearchFaqs,
        "Search program FAQs (fees, refunds, reschedule rules, workshops, winter break...). Best match first; each has updated_at. "
        "Only current policies are returned. An empty result means the FAQs do not answer the question: tell the user, and offer escalate_to_coach."),
    "reschedule_session": (reschedule_session, S.Reschedule,
        "Move one scheduled, future session to a new time. ACTION: changes the family's calendar, so confirm the exact new date, time and timezone with the user first and never guess. "
        "Refused (invalid_request) when the session is not scheduled or already started, new_datetime is in the past, less than 12 hours' notice before the current start, "
        "falls in the 30 Dec-3 Jan break, would be the student's 4th reschedule this month, or overlaps another session. "
        "needs_clarification = new_datetime lacks a time or timezone. forbidden = session belongs to someone else. Nothing is sent to anyone."),
    "escalate_to_coach": (escalate_to_coach, S.Escalate,
        "Create a task for the student's assigned coach (looked up by the system; you cannot choose the coach). Use for things tools cannot do or answer: mentor change, "
        "concerns, questions the FAQs do not cover. ACTION: tell the user the coach will follow up; no message is sent now. Returns task_id, student_id, coach_id, reason."),
    "log_feedback": (log_feedback, S.LogFeedback,
        "Record feedback or a complaint about a student's experience so the team can review it. ACTION: stores the user's text; nothing is sent to anyone and no reply is promised. "
        "Use escalate_to_coach instead when the user wants someone to act or respond."),
}
