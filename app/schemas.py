"""Argument models. They validate input AND generate the JSON schemas served by GET /tools."""
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Id = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=40)]
Text = Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=2000)]


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ListStudents(Args):
    name: Optional[Annotated[str, StringConstraints(strict=True, strip_whitespace=True, min_length=1, max_length=100)]] = Field(
        None, description="Optional. Case-insensitive part of the student's name, e.g. 'aarav'. Omit to list everyone you can act for.")


class StudentOnly(Args):
    student_id: Id = Field(description="Student id such as 'ST001'. If the user has not said which student (e.g. a parent with several children), call list_students and ask; never guess.")


class ListSessions(StudentOnly):
    status: Optional[str] = Field(
        None, pattern="^(upcoming|past)$",
        description="Optional. 'upcoming' = still scheduled and starting after now. 'past' = already started. Omit for all sessions, including cancelled ones.")


class GetProgress(StudentOnly):
    from_: Optional[str] = Field(None, alias="from", description="Optional inclusive start date, YYYY-MM-DD.")
    to: Optional[str] = Field(None, description="Optional inclusive end date, YYYY-MM-DD.")


class SearchFaqs(Args):
    query: Text = Field(description="The question in plain words, e.g. 'how long is a mentor session'.")


class Reschedule(Args):
    session_id: Id = Field(description="Session id such as 'S005'. Get it from list_sessions.")
    new_datetime: Text = Field(description="New start as ISO 8601 WITH timezone offset, e.g. '2026-12-28T17:30:00+05:30'. If the user gave only a day, a time without a timezone, or something vague like 'Thursday evening', ask them; do not guess.")


class Escalate(StudentOnly):
    reason: str = Field(strict=True, pattern="^[a-z][a-z0-9_]{1,49}$",
                        description="Short snake_case category, e.g. 'mentor_change', 'schedule_conflict', 'progress_concern', 'other'.")
    summary: Text = Field(description="Plain-language summary of the problem and what the family wants, written so the coach needs no other context.")


class LogFeedback(StudentOnly):
    text: Text = Field(description="The feedback or complaint, in the user's own words.")


def clean_schema(model: type[BaseModel]) -> dict:
    """JSON schema without pydantic's auto 'title' noise."""
    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node
    schema = strip(model.model_json_schema(by_alias=True))
    schema["additionalProperties"] = False
    # Optional[...] fields render as anyOf [x, null]; collapse to x for model readers.
    for prop in schema["properties"].values():
        if "anyOf" in prop:
            inner = next(p for p in prop["anyOf"] if p.get("type") != "null")
            prop.pop("anyOf")
            prop.update(inner)
    return schema
