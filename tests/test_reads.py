"""Read tools: data quirks found in the dataset."""
from conftest import code


def ids(resp, key):
    return [x[key] for x in resp["data"][next(iter(resp["data"]))]]


def test_name_filter_is_normalised_and_scoped(call):
    r = call("list_students", "C02", "coach", name="AARAV")
    assert ids(r, "student_id") == ["ST003", "ST011"]       # ST011 is stored as ' aarav khanna'
    assert call("list_students", "C02", "coach", name="aarav khanna")["data"]["students"][0]["name"] == "Aarav Khanna"
    assert call("list_students", "C01", "coach", name="aarav")["data"]["students"] == []   # not C01's students
    assert call("list_students", "P003", "parent", name="khanna")["data"]["students"] == []


def test_name_filter_validation(call):
    assert code(call("list_students", "C01", "coach", name="")) == "invalid_request"
    assert code(call("list_students", "C01", "coach", name=5)) == "invalid_request"


def test_unknown_argument_rejected(call):
    assert code(call("list_students", "C01", "coach", is_admin=True)) == "invalid_request"


def test_roadmap_missing_for_new_student_is_not_found(call):
    assert code(call("get_roadmap", "ST015", "teen", student_id="ST015")) == "not_found"


def test_missing_student_id_asks_for_clarification(call):
    r = call("get_roadmap", "P004", "parent")
    assert code(r) == "needs_clarification" and "ST005" in r["error"]["message"] and "ST006" in r["error"]["message"]
    assert code(call("get_roadmap", "ST001", "teen", student_id="")) == "invalid_request"
    assert code(call("get_roadmap", "ST001", "teen", student_id=1)) == "invalid_request"


def test_sessions_upcoming_uses_meta_now_and_real_instants(call):
    # now = 2026-12-21T10:00+05:30. S007 starts 06:00Z = 11:30 IST today -> still upcoming.
    r = call("list_sessions", "ST007", "teen", student_id="ST007", status="upcoming")
    assert ids(r, "session_id") == ["S007", "S040"]
    past = call("list_sessions", "ST007", "teen", student_id="ST007", status="past")
    assert ids(past, "session_id") == ["S037", "S038", "S039"]


def test_stale_scheduled_session_in_past_is_not_upcoming(call):
    up = call("list_sessions", "ST002", "teen", student_id="ST002", status="upcoming")
    assert ids(up, "session_id") == ["S020"]                   # S006 says scheduled but is 15 Dec
    assert "S006" in ids(call("list_sessions", "ST002", "teen", student_id="ST002", status="past"), "session_id")


def test_cancelled_future_session_only_in_unfiltered_list(call):
    args = dict(student_id="ST004")
    assert "S009" not in ids(call("list_sessions", "P005", "parent", status="upcoming", **args), "session_id")
    assert "S009" not in ids(call("list_sessions", "P005", "parent", status="past", **args), "session_id")
    allr = call("list_sessions", "P005", "parent", **args)
    assert "S009" in ids(allr, "session_id")
    assert ids(allr, "start") == sorted(ids(allr, "start"))  # all same offset here, so string order == time order


def test_duplicate_session_row_collapsed_and_sorted(call):
    r = call("list_sessions", "ST012", "teen", student_id="ST012")
    assert ids(r, "session_id").count("S057") == 1


def test_sessions_empty_summary_is_null_and_bad_status_rejected(call):
    s = call("list_sessions", "ST009", "teen", student_id="ST009", status="past")["data"]["sessions"]
    assert next(x for x in s if x["session_id"] == "S011")["summary"] is None
    assert code(call("list_sessions", "ST009", "teen", student_id="ST009", status="soon")) == "invalid_request"


def test_progress_range_inclusive_sorted_and_dates_normalised(call):
    r = call("get_progress", "C01", "coach", student_id="ST002")
    dates = ids(r, "date")
    assert dates == sorted(dates) and "2026-12-17" in dates     # L006 stored as 17/12/2026
    r = call("get_progress", "C01", "coach", student_id="ST002", **{"from": "2026-12-17", "to": "2026-12-17"})
    assert ids(r, "log_id") == ["L006"]
    assert "logged_by" not in r["data"]["entries"][0]


def test_progress_lowercase_student_id_row_is_found(call):
    assert "L010" in ids(call("get_progress", "ST003", "teen", student_id="ST003"), "log_id")


def test_progress_validation(call):
    assert code(call("get_progress", "ST001", "teen", student_id="ST001", **{"from": "2026-12-31", "to": "2026-01-01"})) == "invalid_request"
    assert code(call("get_progress", "ST001", "teen", student_id="ST001", **{"from": "21/12/2026"})) == "invalid_request"
    assert code(call("get_progress", "ST001", "teen", student_id="ST001", to="2026-02-30")) == "invalid_request"
    assert call("get_progress", "ST015", "teen", student_id="ST015")["data"] == {"entries": []}


def test_faq_best_match_first(call):
    assert ids(call("search_faqs", "ST004", "teen", query="how long is a mentor session"), "faq_id")[0] == "F004"
    assert ids(call("search_faqs", "ST004", "teen", query="when is the winter break"), "faq_id")[0] == "F016"


def test_faq_conflicting_policies_return_newest_only(call):
    r = ids(call("search_faqs", "P001", "parent", query="how do I reschedule a session"), "faq_id")
    assert r[0] == "F017" and "F002" not in r
    r = ids(call("search_faqs", "P001", "parent", query="what is the refund policy"), "faq_id")
    assert r[0] == "F018" and "F003" not in r


def test_internal_faqs_only_for_coaches(call):
    q = "retention discount coach can offer"
    for caller, role in [("ST001", "teen"), ("P001", "parent")]:
        assert "F020" not in ids(call("search_faqs", caller, role, query=q), "faq_id")
    assert ids(call("search_faqs", "C01", "coach", query=q), "faq_id")[0] == "F020"
    assert "F021" not in ids(call("search_faqs", "P001", "parent", query="escalation SLA"), "faq_id")


def test_faq_no_match_is_empty_and_blank_query_invalid(call):
    assert call("search_faqs", "ST001", "teen", query="quantum unicorn pizza")["data"] == {"results": []}
    assert code(call("search_faqs", "ST001", "teen", query="   ")) == "invalid_request"
    assert code(call("search_faqs", "ST001", "teen")) == "invalid_request"
