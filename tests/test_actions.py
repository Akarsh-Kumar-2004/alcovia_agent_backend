"""Mutating tools: rules, persistence, audit log, atomicity, concurrency."""
import json
import threading

import pytest

from conftest import code, read_state

NEW = "2026-12-28T17:30:00+05:30"


def resched(call, session="S005", when=NEW, caller="P014", role="parent"):
    return call("reschedule_session", caller, role, session_id=session, new_datetime=when)


def starts(call, caller, role, sid):
    return {s["session_id"]: s["start"] for s in call("list_sessions", caller, role, student_id=sid)["data"]["sessions"]}


# ---------- reschedule: happy path & persistence ----------

def test_reschedule_persists_and_is_visible_and_logged(env, call):
    assert resched(call)["data"]["session"]["start"] == NEW
    assert starts(call, "P014", "parent", "ST014")["S005"] == NEW
    assert starts(call, "C02", "coach", "ST014")["S005"] == NEW           # other roles see it too
    assert read_state(env, "sessions.json")  # file valid JSON
    log = env.store.read_log()
    assert len(log) == 1 and log[0]["tool"] == "reschedule_session" and log[0]["caller_id"] == "P014"
    assert log[0]["result"]["old_start"] == "2026-12-29T16:30:00+05:30" and log[0]["result"]["new_start"] == NEW


def test_reschedule_keeps_sort_order_and_sequential_moves(call):
    resched(call, "S005", "2027-01-10T10:00:00+05:30")
    resched(call, "S005", "2026-12-28T17:30:00+05:30")
    assert starts(call, "ST014", "teen", "ST014")["S005"] == NEW
    up = call("list_sessions", "ST014", "teen", student_id="ST014", status="upcoming")["data"]["sessions"]
    assert [s["start"] for s in up] == sorted(s["start"] for s in up)


def test_teen_and_coach_may_reschedule_their_own_scope(call):
    assert resched(call, "S001", "2026-12-23T18:00:00+05:30", "ST001", "teen")["ok"]
    assert resched(call, "S016", "2027-01-06T17:30:00+05:30", "C01", "coach")["ok"]


def test_equivalent_utc_time_is_accepted_and_compared_as_instant(call):
    assert resched(call, "S005", "2026-12-28T12:00:00Z")["ok"]
    # 12:00Z is 17:30 IST, i.e. the same instant as NEW
    assert code(resched(call, "S005", NEW)) == "invalid_request"


# ---------- reschedule: refusals ----------

def test_ineligible_session_codes_exact(call):
    assert code(call("reschedule_session", "P008", "parent", session_id="S007", new_datetime=NEW)) == "invalid_request"
    assert code(call("reschedule_session", "C01", "coach", session_id="S006", new_datetime=NEW)) == "invalid_request"
    assert code(call("reschedule_session", "ST010", "teen", session_id="S008", new_datetime=NEW)) == "invalid_request"
    assert code(call("reschedule_session", "P005", "parent", session_id="S009", new_datetime=NEW)) == "invalid_request"
    assert code(call("reschedule_session", "P005", "parent", session_id="S999", new_datetime=NEW)) == "not_found"


@pytest.mark.parametrize("when,expected", [
    ("2026-12-28", "needs_clarification"),              # no time
    ("2026-12-28T17:30:00", "needs_clarification"),     # no timezone
    ("next thursday", "invalid_request"),
    ("2026-13-45T10:00:00+05:30", "invalid_request"),
    ("", "invalid_request"),
    ("2026-12-20T10:00:00+05:30", "invalid_request"),   # past
    ("2026-12-21T10:00:00+05:30", "invalid_request"),   # exactly now
    ("2026-12-29T16:30:00+05:30", "invalid_request"),   # same as current start
    ("2026-12-30T10:00:00+05:30", "invalid_request"),   # winter break
    ("2027-01-03T23:59:00+05:30", "invalid_request"),   # winter break (last day)
    ("2026-12-29T20:00:00Z", "invalid_request"),        # = 30 Dec 01:30 IST, in the break
])
def test_bad_new_datetime_refused_without_writing(env, call, when, expected):
    before = (env.store.state_dir / "sessions.json").read_bytes()
    assert code(resched(call, "S005", when)) == expected
    assert (env.store.state_dir / "sessions.json").read_bytes() == before
    assert env.store.read_log() == []


def test_non_string_datetime_and_missing_args(call):
    assert code(call("reschedule_session", "P014", "parent", session_id="S005", new_datetime=12345)) == "invalid_request"
    assert code(call("reschedule_session", "P014", "parent", session_id="S005")) == "invalid_request"
    assert code(call("reschedule_session", "P014", "parent", new_datetime=NEW)) == "invalid_request"


def test_break_ends_after_3_jan(call):
    assert resched(call, "S005", "2027-01-04T10:00:00+05:30")["ok"]


def test_notice_boundary_follows_meta_now(env, call):
    meta = env.store.state_dir / "meta.json"
    # S001 starts 2026-12-22T18:00+05:30. Exactly 12h before: allowed.
    meta.write_text(json.dumps({"now": "2026-12-22T06:00:00+05:30"}))
    assert resched(call, "S001", "2026-12-23T18:00:00+05:30", "ST001", "teen")["ok"]
    # One second inside the 12h window: refused (S016 is far away; use a fresh state for S001)
    env.client.post("/reset")
    meta.write_text(json.dumps({"now": "2026-12-22T06:00:01+05:30"}))
    assert code(resched(call, "S001", "2026-12-23T18:00:00+05:30", "ST001", "teen")) == "invalid_request"


def test_monthly_limit_of_three_per_student(env, call):
    for when in ("2026-12-27T17:00:00+05:30", "2026-12-27T19:00:00+05:30", "2026-12-28T17:00:00+05:30"):
        assert resched(call, "S003", when, "P004", "parent")["ok"]
    r = resched(call, "S003", "2026-12-29T09:00:00+05:30", "P004", "parent")
    assert code(r) == "invalid_request" and "3" in r["error"]["message"]
    assert len(env.store.read_log()) == 3
    # a different student is not affected by ST006's count
    assert resched(call, "S005")["ok"]


def test_limit_counts_by_student_not_by_caller(call):
    for when in ("2026-12-27T17:00:00+05:30", "2026-12-27T19:00:00+05:30"):
        assert resched(call, "S003", when, "P004", "parent")["ok"]
    assert resched(call, "S004", "2026-12-28T10:00:00+05:30", "C02", "coach")["ok"]   # same student, other caller
    assert code(resched(call, "S036", "2027-01-08T10:00:00+05:30", "ST006", "teen")) == "invalid_request"


def test_overlap_with_same_student_or_same_mentor_refused(call):
    # S003 and S004 belong to ST006: move S003 onto S004's slot.
    assert code(resched(call, "S003", "2026-12-24T17:15:00+05:30", "P004", "parent")) == "invalid_request"
    # S001 (mentor M01) onto S002 (ST005, also M01).
    assert code(resched(call, "S001", "2026-12-26T16:30:00+05:30", "ST001", "teen")) == "invalid_request"
    # back-to-back is fine
    assert resched(call, "S001", "2026-12-26T16:45:00+05:30", "ST001", "teen")["ok"]


# ---------- escalate_to_coach ----------

def test_escalation_targets_assigned_coach_and_records_task(env, call):
    r = call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="mentor_change", summary="Please change mentor.")
    assert r["data"]["task"] == {"task_id": "T-0001", "student_id": "ST009", "coach_id": "C02", "reason": "mentor_change"}
    task = read_state(env, "tasks.json")[0]
    assert task["summary"] == "Please change mentor." and task["created_by"] == "P009" and task["status"] == "open"
    r2 = call("escalate_to_coach", "ST007", "teen", student_id="ST007", reason="other", summary="Need help.")
    assert r2["data"]["task"]["task_id"] == "T-0002" and r2["data"]["task"]["coach_id"] == "C03"
    assert [e["tool"] for e in env.store.read_log()] == ["escalate_to_coach"] * 2


def test_coach_cannot_choose_a_different_coach(call):
    r = call("escalate_to_coach", "P009", "parent", student_id="ST009", reason="other", summary="x", coach_id="C01")
    assert code(r) == "invalid_request"


@pytest.mark.parametrize("bad", [
    dict(reason="Mentor Change", summary="x"), dict(reason="", summary="x"), dict(reason="other", summary=""),
    dict(reason="other", summary="   "), dict(reason="other"), dict(summary="x"), dict(reason=3, summary="x"),
    dict(reason="other", summary="x" * 2001),
])
def test_escalation_validation(env, call, bad):
    assert code(call("escalate_to_coach", "P009", "parent", student_id="ST009", **bad)) == "invalid_request"
    assert env.store.read_log() == [] and read_state(env, "tasks.json") == []


# ---------- log_feedback ----------

def test_feedback_recorded_and_auditable(env, call):
    r = call("log_feedback", "ST010", "teen", student_id="ST010", text="The workshop was too fast.")
    assert r["data"]["feedback"] == {"feedback_id": "FB-0001", "student_id": "ST010"}
    rec = read_state(env, "feedback.json")[0]
    assert rec["text"] == "The workshop was too fast." and rec["submitted_by"] == "ST010" and rec["submitted_by_role"] == "teen"
    assert call("log_feedback", "P010", "parent", student_id="ST010", text="Thanks")["data"]["feedback"]["feedback_id"] == "FB-0002"
    assert [e["tool"] for e in env.store.read_log()] == ["log_feedback"] * 2


def test_feedback_validation(env, call):
    for text in ("", "   ", None, 5, "x" * 2001):
        assert code(call("log_feedback", "ST010", "teen", student_id="ST010", text=text)) == "invalid_request"
    assert code(call("log_feedback", "ST010", "teen", student_id="ST010")) == "invalid_request"
    assert env.store.read_log() == []


def test_log_entries_hold_no_free_text(env, call):
    call("log_feedback", "ST010", "teen", student_id="ST010", text="private words")
    assert "private words" not in env.store.log_path.read_text()   # audit log has ids; text lives in feedback.json


# ---------- failure atomicity & concurrency ----------

def test_failed_log_write_rolls_back_the_data_change(env, call, monkeypatch):
    import app.store as store_mod
    before = (env.store.state_dir / "sessions.json").read_bytes()
    real_open = open

    def flaky(path, mode="r", *a, **k):
        if str(path).endswith("actions_log.jsonl") and "a" in mode:
            raise OSError("disk full")
        return real_open(path, mode, *a, **k)
    monkeypatch.setattr("builtins.open", flaky)
    with pytest.raises(OSError):
        env.client.post("/tools/reschedule_session", json={"caller_id": "P014", "role": "parent",
                        "args": {"session_id": "S005", "new_datetime": NEW}})
    monkeypatch.undo()
    assert (env.store.state_dir / "sessions.json").read_bytes() == before
    assert env.store.read_log() == []


def test_failed_feedback_commit_does_not_consume_an_id(env, call, monkeypatch):
    real = env.store.commit
    monkeypatch.setattr(env.store, "commit", lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))
    with pytest.raises(OSError):
        env.client.post("/tools/log_feedback", json={"caller_id": "ST010", "role": "teen", "args": {"student_id": "ST010", "text": "x"}})
    monkeypatch.setattr(env.store, "commit", real)
    assert call("log_feedback", "ST010", "teen", student_id="ST010", text="y")["data"]["feedback"]["feedback_id"] == "FB-0001"


def test_concurrent_feedback_gets_unique_ids_and_full_log(env, client):
    results = []

    def worker(i):
        r = client.post("/tools/log_feedback", json={"caller_id": "ST010", "role": "teen",
                        "args": {"student_id": "ST010", "text": f"msg {i}"}}).json()
        results.append(r["data"]["feedback"]["feedback_id"])
    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(set(results)) == 20
    assert len(env.store.read_log()) == 20 and len(read_state(env, "feedback.json")) == 20


def test_reads_never_write_the_log(env, call):
    call("list_students", "C01", "coach")
    call("search_faqs", "ST001", "teen", query="refund")
    assert env.store.read_log() == []
