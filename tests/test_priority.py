"""M4 - tests for the Priority Score (proposal Appendix A) and the ML suggestion."""
import pytest
from conftest import client, incident_id_for, login_as, submit

from app import ml_model
from app.priority import BANDS, WEIGHTS, band_for, factors, priority


def test_weights_add_up_to_100_percent():
    assert sum(WEIGHTS.values()) == pytest.approx(1.0)
    assert WEIGHTS == {"severity": 0.30, "road": 0.20, "sensitive": 0.20, "duplicates": 0.15, "time": 0.15}


@pytest.mark.parametrize("score, band", [
    (100, "Critical"), (75, "Critical"), (74, "High"), (50, "High"),
    (49, "Medium"), (25, "Medium"), (24, "Low"), (0, "Low"),
])
def test_band_edges(score, band):
    assert band_for(score) == band


def test_highest_and_lowest_possible_scores():
    assert priority(100, "main", "hospital", 6, 7)[0] == 100
    # side road (30) is the lowest road value: 0.20 * 30 = 6, plus 1 report: 0.15 * 100/6 = 2.5
    assert priority(0, "side", "none", 1, 0)[0] == round(6 + 2.5)


def test_each_factor_has_its_own_weight():
    base = priority(0, "side", "none", 1, 0)[0]
    assert priority(100, "side", "none", 1, 0)[0] - base == 30          # severity 30%
    assert priority(0, "main", "none", 1, 0)[0] - base == 14            # road 20% of (100 - 30)
    assert priority(0, "side", "hospital", 1, 0)[0] - base == 20        # hospital 20%
    assert priority(0, "side", "school", 1, 0)[0] - base == 16          # school = 80 -> 16


def test_duplicates_and_time_stop_at_their_maximum():
    assert factors(50, "side", "none", 6, 7)["duplicates"] == 100
    assert factors(50, "side", "none", 20, 7)["duplicates"] == 100      # 6 or more reports = full marks
    assert factors(50, "side", "none", 1, 7)["time"] == 100
    assert factors(50, "side", "none", 1, 30)["time"] == 100            # 7 or more days = full marks
    assert factors(50, "side", "none", 3, 3.5)["duplicates"] == 50
    assert factors(50, "side", "none", 3, 3.5)["time"] == 50


def test_bad_values_are_kept_in_range():
    assert factors(500, "side", "none", 1, 0)["severity"] == 100
    assert factors(-5, "side", "none", 1, 0)["severity"] == 0
    assert factors(50, "unknown road", "zoo", 1, 0)["road"] == 30       # unknown = side road
    assert factors(50, "unknown road", "zoo", 1, 0)["sensitive"] == 0


def test_more_reports_and_more_days_raise_the_score():
    one_report = priority(60, "side", "none", 1, 0)[0]
    four_reports = priority(60, "side", "none", 4, 0)[0]
    after_a_week = priority(60, "side", "none", 4, 7)[0]
    assert one_report < four_reports < after_a_week


def test_reasons_explain_the_score():
    reasons = priority(85, "main", "school", 3, 2)[2]
    for part in ("severity 85/100", "main road", "school within 200 m", "3 report(s)", "2 day(s) pending"):
        assert part in reasons


def test_ml_suggestion_is_always_a_valid_band():
    for case in [(95, "main", "hospital", 6, 7), (5, "side", "none", 1, 0), (50, "main", "school", 2, 3)]:
        assert ml_model.predict_band(*case) in BANDS


def test_new_report_gets_appendix_a_score():
    officer = login_as("officer", "officer123")
    tracking_id = submit(7.4000, 80.3000, severity=90, road_type="main", sensitive="hospital").json()["tracking_id"]
    incident = client.get(f"/api/incidents/{incident_id_for(tracking_id, officer)}", headers=officer).json()
    expected_score, expected_band, _ = priority(90, "main", "hospital", 1, 0)
    assert incident["score"] == expected_score and incident["band"] == expected_band


def test_a_duplicate_report_raises_the_score():
    officer = login_as("officer", "officer123")
    first = submit(7.5000, 80.4000, pattern=1, leak_type="burst pipe", severity=60).json()
    score_before = client.get(f"/api/incidents/{incident_id_for(first['tracking_id'], officer)}",
                              headers=officer).json()["score"]
    second = submit(7.50002, 80.40002, pattern=1, leak_type="burst pipe", severity=60).json()
    assert second["merged"]
    incident = client.get(f"/api/incidents/{incident_id_for(first['tracking_id'], officer)}", headers=officer).json()
    assert incident["report_count"] == 2 and incident["score"] > score_before


def test_officer_override_is_not_changed_by_recalculation():
    officer = login_as("officer", "officer123")
    tracking_id = submit(7.6000, 80.5000, severity=10).json()["tracking_id"]
    incident_id = incident_id_for(tracking_id, officer)
    assert client.post(f"/api/incidents/{incident_id}/override", headers=officer,
                       json={"band": "Critical", "reason": "school children walk here"}).status_code == 200
    client.get("/api/incidents", headers=officer)           # the queue recalculates open incidents
    incident = client.get(f"/api/incidents/{incident_id}", headers=officer).json()
    assert incident["band"] == "Critical" and incident["overridden"]
    # an override needs a band from the list and a reason
    assert client.post(f"/api/incidents/{incident_id}/override", headers=officer,
                       json={"band": "Urgent", "reason": "x"}).status_code == 400
    assert client.post(f"/api/incidents/{incident_id}/override", headers=officer,
                       json={"band": "Low", "reason": "  "}).status_code == 400
