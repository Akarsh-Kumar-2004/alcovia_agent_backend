"""Time helpers. The only source of "now" is meta.json (passed in by the caller)."""
import re
from datetime import date, datetime, timedelta, timezone

from .errors import ToolError

IST = timezone(timedelta(hours=5, minutes=30))

_DATETIME = re.compile(
    r"^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d{1,6})?)?(Z|[+-]\d{2}:\d{2})?$"
)
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DMY_DATE = re.compile(r"^\d{2}/\d{2}/\d{4}$")


def parse_stored_datetime(value: str) -> datetime:
    """Parse a timestamp from the dataset (always carries an offset or Z)."""
    return datetime.fromisoformat(value)


def parse_new_datetime(value: str) -> datetime:
    """Parse a caller-supplied datetime. Refuses to guess a missing time or timezone."""
    if _ISO_DATE.match(value):
        raise ToolError("needs_clarification", "new_datetime has a date but no time. Ask the user for the exact time and timezone.")
    if not _DATETIME.match(value):
        raise ToolError("invalid_request", "new_datetime must be ISO 8601, e.g. 2026-12-28T17:30:00+05:30.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise ToolError("invalid_request", "new_datetime is not a real date and time.")
    if parsed.tzinfo is None:
        raise ToolError("needs_clarification", "new_datetime has no timezone offset. Ask the user which timezone they mean (the program runs on IST, +05:30).")
    return parsed


def parse_date_arg(value: str, name: str) -> date:
    """Strict YYYY-MM-DD for tool arguments."""
    if not _ISO_DATE.match(value):
        raise ToolError("invalid_request", f"{name} must be a date in YYYY-MM-DD format.")
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolError("invalid_request", f"{name} is not a real calendar date.")


def parse_log_date(value) -> date | None:
    """Progress logs mix YYYY-MM-DD and DD/MM/YYYY (Indian order). None if unreadable."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        if _ISO_DATE.match(value):
            return date.fromisoformat(value)
        if _DMY_DATE.match(value):
            d, m, y = value.split("/")
            return date(int(y), int(m), int(d))
    except ValueError:
        return None
    return None
