"""All authentication and authorization lives here.

Identity is checked against the source data for the claimed role. A caller may
only act on students in `Caller.student_ids`; every tool goes through
`student_for` or `session_for`, so no id from the request is ever trusted.
"""
from dataclasses import dataclass

from .errors import ToolError
from .store import Store
from .timeutil import parse_stored_datetime

ROLES = ("teen", "parent", "coach")


@dataclass(frozen=True)
class Caller:
    id: str
    role: str
    student_ids: frozenset


class Dataset:
    """One request's consistent view of the data, with messy rows cleaned."""

    def __init__(self, store: Store):
        self.students = {s["student_id"]: s for s in store.read("students.json")}
        self.parents = {p["parent_id"]: p for p in store.read("parents.json")}
        self.coaches = {c["coach_id"]: c for c in store.read("coaches.json")}
        self.sessions = _dedupe(store.read("sessions.json"), "session_id")
        self.roadmaps = {r["student_id"]: r for r in store.read("roadmaps.json")}
        self.progress = store.read("progress_logs.json")
        self.faqs = store.read("faqs.json")
        self.tasks = store.read("tasks.json")
        self.feedback = store.read("feedback.json")
        self.now = parse_stored_datetime(store.read("meta.json")["now"])


def _dedupe(rows: list, key: str) -> list:
    """The dataset repeats a session row (S057); keep the first copy."""
    seen, out = set(), []
    for r in rows:
        if r[key] not in seen:
            seen.add(r[key])
            out.append(r)
    return out


def authenticate(ds: Dataset, caller_id: str, role: str) -> Caller:
    """Prove caller_id exists in the table for `role` and compute who they may act for.
    Both sides of a relationship must agree (e.g. parent lists child AND child lists parent)."""
    if role == "teen":
        ok = caller_id in ds.students
        allowed = {caller_id}
    elif role == "parent":
        parent = ds.parents.get(caller_id)
        ok = parent is not None
        allowed = {s for s in (parent or {}).get("student_ids", [])
                   if s in ds.students and caller_id in ds.students[s]["parent_ids"]}
    elif role == "coach":
        coach = ds.coaches.get(caller_id)
        ok = coach is not None
        allowed = {s for s in (coach or {}).get("student_ids", [])
                   if s in ds.students and ds.students[s]["coach_id"] == caller_id}
    else:
        raise ToolError("invalid_request", "role must be one of: teen, parent, coach.")
    if not ok:
        raise ToolError("forbidden", f"caller_id {caller_id!r} is not a known {role}.")
    return Caller(caller_id, role, frozenset(allowed))


def student_for(ds: Dataset, caller: Caller, student_id: str) -> dict:
    """The student record, if this caller may act for them."""
    if student_id not in ds.students:
        raise ToolError("not_found", f"No student with id {student_id!r}.")
    if student_id not in caller.student_ids:
        raise ToolError("forbidden", f"You are not allowed to access student {student_id!r}.")
    return ds.students[student_id]


def session_for(ds: Dataset, caller: Caller, session_id: str) -> dict:
    """The session record, if it belongs to a student this caller may act for."""
    for s in ds.sessions:
        if s["session_id"] == session_id:
            student_for(ds, caller, s["student_id"])
            return s
    raise ToolError("not_found", f"No session with id {session_id!r}.")
