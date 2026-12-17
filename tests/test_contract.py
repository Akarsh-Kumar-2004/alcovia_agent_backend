"""Sample calls, envelope handling, GET /tools, reset."""
import json

from conftest import DATA, code, read_state


def test_sample_calls_match_exactly(client):
    for sample in json.loads((DATA / "sample_calls.json").read_text(encoding="utf-8")):
        got = client.post(f"/tools/{sample['tool']}", json=sample["request"]).json()
        assert got == sample["response"], sample["tool"]


def test_get_tools_lists_all_eight_with_schemas(client):
    tools = client.get("/tools").json()["tools"]
    assert [t["name"] for t in tools] == ["list_students", "get_roadmap", "list_sessions", "get_progress",
                                         "search_faqs", "reschedule_session", "escalate_to_coach", "log_feedback"]
    for t in tools:
        assert len(t["description"]) > 80
        assert t["input_schema"]["type"] == "object"
    by = {t["name"]: t["input_schema"] for t in tools}
    assert by["reschedule_session"]["required"] == ["session_id", "new_datetime"]
    assert by["get_progress"]["required"] == ["student_id"]
    assert set(by["get_progress"]["properties"]) == {"student_id", "from", "to"}
    assert by["list_students"].get("required", []) == []


def test_bad_envelopes_are_invalid_request(client, call):
    assert code(client.post("/tools/list_students", content="not json").json()) == "invalid_request"
    assert code(client.post("/tools/list_students", json=[1]).json()) == "invalid_request"
    assert code(client.post("/tools/list_students", json={"role": "teen"}).json()) == "invalid_request"
    assert code(client.post("/tools/list_students", json={"caller_id": "ST001", "role": "teen", "args": "x"}).json()) == "invalid_request"
    assert code(call("nope", "ST001", "teen")) == "not_found"


def test_unknown_role_value_is_invalid(call):
    assert code(call("list_students", "ST001", "admin")) == "invalid_request"


def test_missing_args_key_is_treated_as_empty(client):
    r = client.post("/tools/list_students", json={"caller_id": "ST001", "role": "teen"}).json()
    assert r["ok"] and len(r["data"]["students"]) == 1


def test_reset_restores_data_and_clears_log(env, call, client):
    call("log_feedback", "ST010", "teen", student_id="ST010", text="hello")
    call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")
    assert env.store.read_log()
    assert client.post("/reset").json() == {"ok": True, "data": {"reset": True}}
    assert env.store.read_log() == []
    assert read_state(env, "feedback.json") == [] and read_state(env, "tasks.json") == []
    assert (env.store.state_dir / "sessions.json").read_bytes() == (env.data / "sessions.json").read_bytes()
    assert call("list_sessions", "P014", "parent", student_id="ST014", status="upcoming")["data"]["sessions"][0]["start"] == "2026-12-26T18:00:00+05:30"
    # ids restart after reset
    assert call("log_feedback", "ST010", "teen", student_id="ST010", text="again")["data"]["feedback"]["feedback_id"] == "FB-0001"


def test_original_data_never_modified(env, call):
    before = (env.data / "sessions.json").read_bytes()
    call("reschedule_session", "P014", "parent", session_id="S005", new_datetime="2026-12-28T17:30:00+05:30")
    assert (env.data / "sessions.json").read_bytes() == before
