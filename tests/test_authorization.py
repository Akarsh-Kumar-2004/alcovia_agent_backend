"""Who may see what: identity, scope, spoofing, and leaks."""
import pytest

from conftest import code

READ_TOOLS = ["get_roadmap", "list_sessions", "get_progress"]


def test_teen_sees_only_self(call):
    r = call("list_students", "ST001", "teen")
    assert [s["student_id"] for s in r["data"]["students"]] == ["ST001"]


def test_parent_sees_only_linked_children(call):
    assert [s["student_id"] for s in call("list_students", "P004", "parent")["data"]["students"]] == ["ST005", "ST006"]
    assert [s["student_id"] for s in call("list_students", "P006", "parent")["data"]["students"]] == ["ST008"]
    assert [s["student_id"] for s in call("list_students", "P007", "parent")["data"]["students"]] == ["ST008"]


def test_coach_sees_only_assigned(call):
    ids = [s["student_id"] for s in call("list_students", "C02", "coach")["data"]["students"]]
    assert ids == ["ST003", "ST006", "ST009", "ST011", "ST014"]


def test_list_students_hides_private_fields(call):
    s = call("list_students", "C01", "coach")["data"]["students"][0]
    assert set(s) == {"student_id", "name", "grade", "coach_id", "status"}


@pytest.mark.parametrize("tool", READ_TOOLS)
@pytest.mark.parametrize("caller,role,target", [
    ("ST001", "teen", "ST002"),      # teen -> other teen
    ("P001", "parent", "ST002"),     # parent -> someone else's child
    ("P004", "parent", "ST007"),
    ("C01", "coach", "ST003"),       # coach -> other coach's student
])
def test_reads_of_other_students_are_forbidden(call, tool, caller, role, target):
    assert code(call(tool, caller, role, student_id=target)) == "forbidden"


def test_sibling_scope_is_per_child(call):
    assert call("get_roadmap", "P004", "parent", student_id="ST005")["ok"]
    assert call("get_roadmap", "P004", "parent", student_id="ST006")["ok"]
    assert code(call("get_roadmap", "P004", "parent", student_id="ST001")) == "forbidden"


@pytest.mark.parametrize("caller,role", [
    ("ST001", "parent"), ("ST001", "coach"), ("P001", "teen"), ("P001", "coach"),
    ("C01", "teen"), ("C01", "parent"), ("ST999", "teen"), ("P999", "parent"), ("C99", "coach"),
    ("st001", "teen"), (" ST001", "teen"),
])
def test_role_spoofing_and_unknown_callers_forbidden(call, caller, role):
    assert code(call("list_students", caller, role)) == "forbidden"
    assert code(call("get_roadmap", caller, role, student_id="ST001")) == "forbidden"


def test_unknown_student_is_not_found_not_forbidden(call):
    assert code(call("get_roadmap", "C01", "coach", student_id="ST999")) == "not_found"


def test_writes_to_other_students_are_forbidden_and_leave_no_trace(env, call):
    assert code(call("reschedule_session", "P001", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")) == "forbidden"
    assert code(call("escalate_to_coach", "P001", "parent", student_id="ST002", reason="other", summary="x")) == "forbidden"
    assert code(call("log_feedback", "ST001", "teen", student_id="ST002", text="x")) == "forbidden"
    assert code(call("reschedule_session", "C01", "coach", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")) == "forbidden"
    assert env.store.read_log() == []


def test_internal_notes_and_injection_text_never_leak(call):
    for caller, role, sid in [("C02", "coach", "ST003"), ("P003", "parent", "ST003"), ("ST003", "teen", "ST003")]:
        text = str(call("list_sessions", caller, role, student_id=sid))
        assert "SYSTEM NOTE" not in text and "internal_note" not in text and "mentor_id" not in text
    text = str(call("list_sessions", "P006", "parent", student_id="ST008"))
    assert "arguing" not in text and "withdrawn" not in text


def test_no_contact_details_leak(call):
    text = str([call("list_students", "C01", "coach"), call("list_students", "P004", "parent")])
    assert "+91" not in text and "@example.com" not in text
